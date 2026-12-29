import statistics
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_compare, format_amount, format_date, format_datetime

from .cmc_margin_run import DIMENSION_MODELS, dimension_value

VARIABLES = ("variable_industrial", "variable_commercial", "variable_indirect", "variable_unattributed")
# rows the Responsible never reads: they are, or give away, figures of the company
COMPANY_ROWS = {"common", "not_specific", "unclassified", "result"}
# rows without a value on the columns
TOTAL_ONLY_ROWS = {"fixed", "common", "not_specific", "unclassified", "result"}
RATIO_ROWS = ("cm1_unit", "cm1_pct", "cm1_share")


class CmcMarginStatement(models.TransientModel):
    """FS-0301: the margin statement of a run, read on demand by any dimension."""

    _name = "cmc.margin.statement"
    _inherit = ["cmc.reclass.mixin"]
    _description = "Margin Statement"

    run_id = fields.Many2one("cmc.margin.run", required=True, ondelete="cascade", domain="[('state', '=', 'done')]")
    compare_id = fields.Many2one(
        "cmc.margin.run", string="Compare With", ondelete="set null",
        domain="[('state', '=', 'done'), ('id', '!=', run_id), ('company_id', '=', company_id)]",
    )
    # why related_sudo=False: a run id of another company must not give away its name and period
    company_id = fields.Many2one(related="run_id.company_id", related_sudo=False)
    currency_id = fields.Many2one(related="run_id.currency_id", related_sudo=False)
    name = fields.Char(related="run_id.name", related_sudo=False)
    date_from = fields.Date(related="run_id.date_from", related_sudo=False)
    date_to = fields.Date(related="run_id.date_to", related_sudo=False)
    dimension = fields.Selection("_cmc_dimensions", required=True, default="product")
    group_by = fields.Selection("_cmc_dimensions", string="Group By")
    volume_threshold = fields.Float(help="0 = the median volume of the objects sold.")
    margin_threshold = fields.Float(string="Margin % Threshold", help="0 = the average margin % of the company.")
    ranking_json = fields.Json(compute="_compute_ranking_json")
    matrix_json = fields.Json(compute="_compute_matrix_json")

    @api.model
    def _cmc_dimensions(self):
        labels = dict(self.env["cmc.cost.object.type"]._fields["object_type"]._description_selection(self.env))
        labels["center"] = self.env._("Responsibility center")
        return [(key, labels[key]) for key in self.env["cmc.margin.run"]._cmc_dimension_refs(self.env.company)]

    @api.depends("run_id", "compare_id", "dimension", "group_by")
    def _compute_cmc_reclass_json(self):
        return super()._compute_cmc_reclass_json()

    # ---- screen ------------------------------------------------------------

    @api.depends("run_id", "dimension")
    def _compute_ranking_json(self):
        for statement in self:
            statement.ranking_json = {"rows": statement._cmc_ranking()} if statement.run_id.state == "done" and statement.dimension else False

    @api.depends("run_id", "dimension", "volume_threshold", "margin_threshold")
    def _compute_matrix_json(self):
        for statement in self:
            statement.matrix_json = statement._cmc_matrix() if statement.run_id.state == "done" and statement.dimension else False

    @api.onchange("dimension")
    def _onchange_dimension(self):
        if self.group_by == self.dimension:
            self.group_by = False

    @api.model
    def action_open_last(self):
        """The statement of the last computed run of the company, an actual one first."""
        Run = self.env["cmc.margin.run"]
        domain = [("state", "=", "done"), ("company_id", "=", self.env.company.id)]
        run = Run.search([*domain, ("version_id", "=", False)], limit=1) or Run.search(domain, limit=1)
        if not run:
            raise UserError(self.env._("There is no computed direct costing run yet: the statement is read from one."))
        return self._cmc_open(run)

    @api.model
    def _cmc_open(self, run):
        vals = {"run_id": run.id}
        levels = run.scheme_id._cmc_level_types()
        # the second level of the scheme (the family) shows the margins above the product at once
        if len(levels) > 1 and levels[1].object_type in dict(self._cmc_dimensions()):
            vals["group_by"] = levels[1].object_type
        return {
            "type": "ir.actions.act_window", "name": self.env._("Margin Statement"), "res_model": self._name,
            "res_id": self.create(vals).id, "view_mode": "form", "views": [(False, "form")],
        }

    def _cmc_subtitle(self):
        run = self.run_id
        return " · ".join((
            run.name,
            "%s → %s" % (format_date(self.env, run.date_from), format_date(self.env, run.date_to)),
            run.version_id.display_name if run.version_id else self.env._("Actual"),
            run.scheme_id.name,
            self.env._("Confirmed") if run.cmc_confirmed else self.env._("Computed"),
            self.env._("Amounts in %s", run.currency_id.name),
        ))

    # ---- print -----------------------------------------------------------------

    def _cmc_print(self):
        """What the screen shows, laid out for paper: header, check line and the columns split in blocks that fit a page."""
        self.ensure_one()
        data = self._cmc_reclass()
        if not data:
            raise UserError(self.env._("Compute the run before printing its statement."))
        run = self.run_id
        columns = [column for column in data["columns"] if not column["key"].startswith("total:")]
        columns.append({"key": "total", "label": data["total_label"]})
        columns += [column for column in data["columns"] if column["key"].startswith("total:")]
        rows = []
        for row in data["rows"]:
            values = dict(row["values"] or {}, total=row["total"])
            if row.get("optional") and not any(values.values()):
                continue
            cells = {}
            for column in columns:
                value = values.get(column["key"])
                kind = "points" if row["kind"] == "percent" and column.get("variance_of") else row["kind"]
                digits = 0 if row.get("format") == "number" and value is not None and float(value).is_integer() else data["digits"]
                if kind == "points" and value is not None:
                    # the dash of the amounts; + 0.0 turns a -0.0 into 0.0
                    cells[column["key"]] = "%.1f p.p." % (round(value, 1) + 0.0)
                    cells[column["key"]] = cells[column["key"]].replace(".", ",", 1).replace("-", "–")
                else:
                    cells[column["key"]] = self._reclass_fmt(value, kind, "", digits)
            rows.append({"label": row["label"], "kind": row["kind"], "cells": cells})
        # a column, its comparison and its variance stay in the same block
        size = 6 if self.compare_id else 7
        dimensions = dict(self._cmc_dimensions())
        info = [
            (self.env._("Period"), "%s → %s" % (format_date(self.env, run.date_from), format_date(self.env, run.date_to))),
            (self.env._("Version"), run.version_id.display_name if run.version_id else self.env._("Actual")),
            (self.env._("Scheme"), run.scheme_id.display_name),
            (self.env._("Dimension"), dimensions.get(self.dimension)),
            (self.env._("Group By"), dimensions.get(self.group_by) or self.env._("None")),
        ]
        if self.compare_id:
            info.append((self.env._("Compare With"), self.compare_id.display_name))
        check = False
        # the totals of the run are figures of the company: not for a Responsible
        if not self._cmc_restricted():
            classified = run.variable_total + run.specific_total + run.common_total + run.unclassified_total
            amounts = {
                "input": run.input_total, "classified": classified, "difference": classified - run.input_total,
                "tolerance": run.company_id.cmc_margin_tolerance,
            }
            check = self.env._(
                "Check: input costs %(input)s, classified costs %(classified)s, difference %(difference)s (tolerance %(tolerance)s).",
                **{key: format_amount(self.env, run.currency_id.round(value), run.currency_id) for key, value in amounts.items()})
        return {
            "title": data["title"], "subtitle": data["subtitle"], "info": info, "check": check, "rows": rows, "note": data["note"],
            "blocks": [columns[index:index + size] for index in range(0, len(columns), size)],
            "printed": self.env._("Printed on %(date)s by %(user)s", date=format_datetime(self.env, fields.Datetime.now()), user=self.env.user.name),
        }

    # ---- form of the statement ---------------------------------------------

    def _cmc_restricted(self):
        user = self.env.user
        return not self.env.su and not user.has_group("cmc_base.group_cmc_direction")

    def _cmc_form(self):
        """Dimension keys, their levels in the scheme of the run and the form of the statement: simple, scheme or other."""
        self.ensure_one()
        Run = self.env["cmc.margin.run"]
        refs = Run._cmc_dimension_refs(self.run_id.company_id)
        scheme_refs = [Run._cmc_type_ref(object_type) for object_type in self.run_id.scheme_id._cmc_level_types()]
        ref, group_ref = refs.get(self.dimension), refs.get(self.group_by)
        if not ref:
            raise UserError(self.env._("%s is not a dimension of this company.", self.dimension))
        level = scheme_refs.index(ref) + 1 if ref in scheme_refs else 0
        group_level = scheme_refs.index(group_ref) + 1 if group_ref in scheme_refs else 0
        return {
            "form": "simple" if not scheme_refs and ref != "center_id" else "scheme" if level else "other",
            "ref": ref, "group_ref": group_ref, "level": level, "group_level": max(level, group_level) if group_ref else 0,
            "levels": len(scheme_refs),
        }

    def _cmc_row_specs(self, form, depth):
        """[(key, label, kind, {base: sign})]"""
        _ = self.env._
        cost = dict.fromkeys(VARIABLES, -1)
        rows = [
            ("quantity", _("Quantity"), "info", {"quantity": 1}),
            ("revenue", _("Revenue"), "revenue", {"revenue": 1}),
            ("variable_industrial", _("Industrial variable costs"), "subtract", {"variable_industrial": 1}),
            ("variable_commercial", _("Commercial variable costs"), "subtract", {"variable_commercial": 1}),
            ("variable_indirect", _("Indirect variable costs"), "subtract", {"variable_indirect": 1}),
            ("variable_unattributed", _("Indirect variable costs not attributed"), "subtract", {"variable_unattributed": 1}),
            ("variable", _("Variable costs"), "subtract", dict.fromkeys(VARIABLES, 1)),
            ("cm1", _("1st contribution margin"), "subtotal", {"revenue": 1, **cost}),
            ("cm1_unit", _("1st margin per unit"), "info", {}),
            ("cm1_pct", _("1st margin %"), "percent", {}),
            ("cm1_share", _("Share of the 1st margin %"), "percent", {}),
        ]
        margin = {"revenue": 1, **cost}
        if form == "simple":
            margin["fixed"] = -1
            rows.append(("fixed", _("Fixed costs"), "subtract", {"fixed": 1}))
            rows.append(("unclassified", _("Unclassified costs"), "subtract", {"unclassified": 1}))
        elif form == "scheme":
            ordinals = {1: _("2nd contribution margin"), 2: _("3rd contribution margin"), 3: _("4th contribution margin")}
            for level in range(1, depth + 1):
                margin["specific_%s" % level] = -1
                rows.append(("specific_%s" % level, _("Specific fixed costs of level %s", level), "subtract", {"specific_%s" % level: 1}))
                rows.append(("cm%s" % (level + 1), ordinals[level], "subtotal", dict(margin)))
            margin.update(common=-1, unclassified=-1)
            rows.append(("common", _("Common fixed costs"), "subtract", {"common": 1}))
            rows.append(("unclassified", _("Unclassified costs"), "subtract", {"unclassified": 1}))
        else:
            margin["specific_dimension"] = -1
            rows.append(("specific_dimension", _("Specific fixed costs of the dimension"), "subtract", {"specific_dimension": 1}))
            rows.append(("cm2", _("2nd contribution margin"), "subtotal", dict(margin)))
            margin.update(not_specific=-1, unclassified=-1)
            rows.append(("not_specific", _("Fixed costs not specific to this dimension"), "subtract", {"not_specific": 1}))
            rows.append(("unclassified", _("Unclassified costs"), "subtract", {"unclassified": 1}))
        rows.append(("result", _("Result"), "result", margin))
        return rows

    @staticmethod
    def _cmc_base_of(fact, form):
        bucket = fact["bucket"]
        if bucket == "variable_indirect" and not (fact["driver_id"] or fact["product_id"] or fact["categ_id"]):
            return "variable_unattributed"
        if bucket in ("specific", "common"):
            if form["form"] == "simple":
                return "fixed"
            if form["form"] == "scheme":
                return "specific_%s" % fact["level"] if bucket == "specific" else "common"
            # why the common ones on a center: common to the products, they are still the costs of the center they are booked on
            own = bucket == "specific" or form["ref"] == "center_id"
            return "specific_dimension" if own and dimension_value(fact, form["ref"]) else "not_specific"
        return bucket

    def _cmc_on_column(self, fact, form, level):
        """Whether a fact can sit on a column of the given level of the scheme."""
        if fact["bucket"] == "common" and form["ref"] == "center_id":
            return bool(fact["center_id"])
        if fact["bucket"] in ("common", "unclassified"):
            return False
        if fact["bucket"] != "specific":
            return True
        if form["form"] == "scheme":
            return fact["level"] <= level
        return form["form"] == "other" and bool(dimension_value(fact, form["ref"]))

    def _cmc_accumulate(self, facts, form):
        """{column: {base: amount}}; a column is "total", ("group", gid) or ("member", id, gid)."""
        columns = defaultdict(lambda: defaultdict(float))
        for fact in facts:
            base = self._cmc_base_of(fact, form)
            targets = ["total"]
            gid = dimension_value(fact, form["group_ref"]) or 0 if form["group_ref"] else None
            if form["group_ref"] and self._cmc_on_column(fact, form, form["group_level"]):
                targets.append(("group", gid))
            if self._cmc_on_column(fact, form, form["level"]):
                targets.append(("member", dimension_value(fact, form["ref"]) or 0, gid))
            for target in targets:
                columns[target][base] += fact["amount"]
                if base == "revenue":
                    columns[target]["quantity"] += fact["quantity"]
        return columns

    @staticmethod
    def _cmc_cell(key, components, amounts, total_cm1):
        if key in RATIO_ROWS:
            cm1 = amounts.get("revenue", 0.0) - sum(amounts.get(base, 0.0) for base in VARIABLES)
            denominator = {"cm1_unit": amounts.get("quantity", 0.0), "cm1_pct": amounts.get("revenue", 0.0), "cm1_share": total_cm1}[key]
            return cm1 / denominator * (1 if key == "cm1_unit" else 100) if denominator else 0.0
        return sum(sign * amounts.get(base, 0.0) for base, sign in components.items())

    def _cmc_table(self, facts, form, specs):
        """(columns accumulated, {row key: {column: value}}) of the facts of one run."""
        columns = self._cmc_accumulate(facts, form)
        total = columns["total"]
        total_cm1 = total.get("revenue", 0.0) - sum(total.get(base, 0.0) for base in VARIABLES)
        table = {}
        for key, _label, _kind, components in specs:
            level = self._cmc_row_level(key)
            cells = {"total": self._cmc_cell(key, components, total, total_cm1)}
            if key not in TOTAL_ONLY_ROWS:
                for column, amounts in columns.items():
                    if column == "total":
                        continue
                    column_level = form["group_level"] if column[0] == "group" else form["level"]
                    if form["form"] != "scheme" or level <= column_level:
                        cells[column] = self._cmc_cell(key, components, amounts, total_cm1)
            table[key] = cells
        return columns, table

    def _cmc_column_heads(self, columns, form):
        """[(column, key, label)]: the members of each group, then the group."""
        members = [column for column in columns if column != "total" and column[0] == "member"]
        groups = [column for column in columns if column != "total" and column[0] == "group"]
        names = {}
        for ref, ids in ((form["ref"], {column[1] for column in members}),
                         (form["group_ref"], {column[1] for column in groups} | {column[2] for column in members})):
            if ref:
                names[ref] = self._cmc_record_names(ref, [record_id for record_id in ids if record_id])
        none = self.env._("Not set")

        def order(ref, record_id):
            return (not record_id, names[ref].get(record_id, ""), record_id or 0)

        repeated = defaultdict(int)
        for column in members:
            repeated[column[1]] += 1
        heads = []
        group_ids = {column[1] for column in groups} | {column[2] for column in members}
        ordered = sorted(group_ids, key=lambda gid: order(form["group_ref"], gid)) if form["group_ref"] else [None]
        for gid in ordered:
            for column in sorted((column for column in members if column[2] == gid), key=lambda column: order(form["ref"], column[1])):
                key = "%s-%s" % (self.dimension, column[1])
                # a member in two groups needs two keys
                key = "%s@%s" % (key, gid) if repeated[column[1]] > 1 else key
                heads.append((column, key, names[form["ref"]].get(column[1]) or none))
            if ("group", gid) in groups:
                heads.append((("group", gid), "%s-%s" % (self.group_by, gid), names[form["group_ref"]].get(gid) or none))
        return heads

    def _cmc_record_names(self, ref, ids):
        model = DIMENSION_MODELS.get(ref) or self.env["account.analytic.line"]._fields[ref].comodel_name
        # why sudo: the names on a statement the user may read
        return {record.id: record.display_name for record in self.env[model].sudo().browse(ids)}

    def _cmc_reclass(self):
        self.ensure_one()
        run = self.run_id
        if not run or run.state != "done":
            return False
        run.check_access("read")
        form = self._cmc_form()
        facts = run._cmc_facts()
        other_facts = []
        if self.compare_id:
            self.compare_id.check_access("read")
            other_facts = self.compare_id._cmc_facts()
        specs = self._cmc_row_specs(form["form"], max([form["levels"], *(fact["level"] for fact in facts + other_facts)]))
        columns, table = self._cmc_table(facts, form, specs)
        compared = {}
        if self.compare_id:
            other_columns, compared = self._cmc_table(other_facts, form, specs)
            for column in other_columns:
                columns[column]  # union of the columns of the two runs
        heads = self._cmc_column_heads(columns, form)
        payload_columns = []
        for column, key, label in heads:
            group = column[0] == "group"
            payload_columns.append({"key": key, "label": label, "group": group})
            if compared:
                payload_columns += [
                    {"key": "%s:compare" % key, "label": self.env._("%s - compare", label), "group": group},
                    {"key": "%s:variance" % key, "label": self.env._("%s - variance", label), "group": group, "drill": False,
                     "variance_of": key},
                ]
        restricted = self._cmc_restricted()
        # the total of a Responsible is the total of his centers, not of the company
        total_label = self.env._("Total of your centers") if restricted else self.env._("Total")
        if compared:
            payload_columns += [
                {"key": "total:compare", "label": self.env._("%s - compare", total_label)},
                {"key": "total:variance", "label": self.env._("%s - variance", total_label), "drill": False, "variance_of": "total"},
            ]
        rows = []
        for key, label, kind, _components in specs:
            if restricted and key in COMPANY_ROWS:
                continue
            if key == "unclassified" and form["form"] == "simple" and not table[key]["total"] and not compared.get(key, {}).get("total"):
                continue
            if key == "variable_indirect":
                label = self._cmc_indirect_label(label, facts)
            cells, values, favourable = table[key], {}, {}
            # a cost rising is unfavourable
            sign = -1 if kind == "subtract" else 1
            targets = [(column, head) for column, head, _label in heads] + [("total", "total")]
            for column, head in targets:
                column_level = 0 if column == "total" else form["group_level"] if column[0] == "group" else form["level"]
                if column != "total" and (key in TOTAL_ONLY_ROWS or (form["form"] == "scheme" and self._cmc_row_level(key) > column_level)):
                    continue
                amount = cells.get(column, 0.0)
                if column != "total":
                    values[head] = amount
                if compared:
                    other = compared[key].get(column, 0.0)
                    values["%s:compare" % head] = other
                    values["%s:variance" % head] = variance = (amount - other) * sign
                    favourable[head] = float_compare(variance, 0.0, precision_digits=6) >= 0
            row = {"key": key, "label": label, "kind": kind, "values": values or None, "total": cells["total"], "drill": key not in RATIO_ROWS}
            if key in ("variable_indirect", "variable_unattributed"):
                row["optional"] = True
            if key == "quantity":
                row["format"] = "number"
            if compared:
                row["favourable"] = favourable
            rows.append(row)
        payload = self._reclass_payload(self.env._("Margin Statement"), payload_columns, rows)
        # no symbol in the cells: the currency is in the subtitle
        payload.update(currency="", total_label=total_label, subtitle=self._cmc_subtitle(), digits=self.currency_id.decimal_places, drill="action_drill_down", sticky=True)
        payload["note"] = self.env._(
            "A negative margin is no reason to drop an object: to decide that, use the differential analysis (avoidable fixed costs against the 1st margin).")
        if restricted and form["ref"] == "center_id":
            # the rule of the facts hides them: his 2nd margin is higher than the one the Direction reads
            payload["note"] = "%s. %s" % (self.env._("The common costs booked on the center are not included"), payload["note"])
        if restricted and form["ref"] != "center_id":
            payload["note"] = "%s. %s" % (
                self.env._("The fixed costs of your centers that no column of this view can take are not included"), payload["note"])
        if compared:
            payload["note"] = "%s. %s" % (self.env._("A variance is the effect on the result: a higher cost is negative"), payload["note"])
        return payload

    @staticmethod
    def _cmc_row_level(key):
        """Lowest level of the scheme a column needs to show the row."""
        if key.startswith("specific_") and key[-1].isdigit():
            return int(key[-1])
        return int(key[2]) - 1 if key in ("cm2", "cm3", "cm4") else 0

    def _cmc_indirect_label(self, label, facts):
        drivers = self.env["cmc.cost.driver"].browse({fact["driver_id"] for fact in facts if fact["driver_id"]})
        # why sudo: the name of the driver on a statement the user may read
        return "%s (%s)" % (label, ", ".join(drivers.sudo().mapped("name"))) if drivers else label

    # ---- ranking and matrix --------------------------------------------------

    def _cmc_ranking(self):
        """[{id, name, quantity, revenue, cm1, cm1_pct, cm1_unit, cm1_share}] by descending 1st margin."""
        self.ensure_one()
        form = dict(self._cmc_form(), group_ref=None)
        columns = self._cmc_accumulate(self.run_id._cmc_facts(), form)
        total = columns.pop("total", {})
        total_cm1 = total.get("revenue", 0.0) - sum(total.get(base, 0.0) for base in VARIABLES)
        names = self._cmc_record_names(form["ref"], [column[1] for column in columns if column[1]])
        ranking = [{
            "id": column[1], "name": names[column[1]], "quantity": amounts.get("quantity", 0.0), "revenue": amounts.get("revenue", 0.0),
            "cm1": amounts.get("revenue", 0.0) - sum(amounts.get(base, 0.0) for base in VARIABLES),
            **{key: self._cmc_cell(key, {}, amounts, total_cm1) for key in RATIO_ROWS},
        } for column, amounts in columns.items() if column[1]]
        return sorted(ranking, key=lambda row: (-row["cm1"], row["name"]))

    def _cmc_matrix(self):
        """{volume_threshold, margin_threshold, rows}: the objects sold, by volume and margin %; equal to a threshold is high."""
        self.ensure_one()
        sold = [row for row in self._cmc_ranking() if row["quantity"] or row["revenue"]]
        volume = self.volume_threshold or (statistics.median(row["quantity"] for row in sold) if sold else 0.0)
        margin = self.margin_threshold
        if not margin:
            total = self._cmc_accumulate(self.run_id._cmc_facts(), dict(self._cmc_form(), group_ref=None))["total"]
            revenue = total.get("revenue", 0.0)
            margin = (revenue - sum(total.get(base, 0.0) for base in VARIABLES)) / revenue * 100 if revenue else 0.0
        quadrants = {(True, True): "star", (False, True): "push", (True, False): "reprice", (False, False): "review"}
        return {
            "volume_threshold": volume, "margin_threshold": margin,
            "rows": [{
                "id": row["id"], "name": row["name"], "quantity": row["quantity"], "cm1_pct": row["cm1_pct"],
                "quadrant": quadrants[(
                    float_compare(row["quantity"], volume, precision_digits=6) >= 0,
                    float_compare(row["cm1_pct"], margin, precision_digits=6) >= 0,
                )],
            } for row in sold],
        }

    # ---- drill-down ------------------------------------------------------------

    def action_drill_down(self, row_key, column_key="total"):
        """The current source lines of a cell: their sum is the figure, unless they changed after Compute."""
        self.ensure_one()
        column_key, _sep, suffix = column_key.partition(":")
        if suffix == "variance":
            raise UserError(self.env._("A variance has no source lines: open the two figures it compares."))
        run = self.compare_id if suffix == "compare" else self.run_id
        run.check_access("read")
        restricted = self._cmc_restricted()
        if restricted and row_key in COMPANY_ROWS:
            raise AccessError(self.env._("This figure of the company is not in your perimeter."))
        form = self._cmc_form()
        specs = {key: (label, kind, components) for key, label, kind, components in self._cmc_row_specs(form["form"], 3)}
        if row_key not in specs or row_key in RATIO_ROWS:
            raise UserError(self.env._("This figure has no source lines: open the margin or the quantity it comes from."))
        label, kind, components = specs[row_key]
        bases = {"revenue"} if row_key == "quantity" else set(components)
        column, _sep, gid = column_key.partition("@")
        dimension, _sep, record_id = column.partition("-")
        perimeter = set(self.env.user.cmc_perimeter_center_ids.ids) if restricted else None
        matched = []
        for row in run._cmc_fact_rows(as_user=True):
            # the Responsible reads what the rule of the facts lets him read: his centers, never the common costs
            if self._cmc_base_of(row, form) not in bases or (restricted and (row["center_id"] not in perimeter or row["bucket"] == "common")):
                continue
            if column_key != "total":
                is_group = dimension == self.group_by and dimension != self.dimension
                ref = form["group_ref"] if is_group else form["ref"]
                level = form["group_level"] if is_group else form["level"]
                if not self._cmc_on_column(row, form, level) or (dimension_value(row, ref) or 0) != int(record_id):
                    continue
                if gid and (dimension_value(row, form["group_ref"]) or 0) != int(gid):
                    continue
            matched.append(row)
        name = "%s - %s" % (run.display_name, label)
        drivers = self.env["cmc.cost.driver"].browse({row["driver_id"] for row in matched if row["driver_id"]})
        if drivers:
            name = self.env._("%(name)s (the figure is a share by driver: %(drivers)s)", name=name, drivers=", ".join(drivers.sudo().mapped("name")))
        figure = "quantity" if row_key == "quantity" else "cost" if kind == "subtract" else "amount"
        return run._cmc_source_action(name, sorted({line_id for row in matched for line_id in row["ids"]}), figure)
