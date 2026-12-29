"""FS-0303: parameters read from a direct costing run or a plan version, and the log of their manual changes."""

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_round

from odoo.addons.cmc_base.models.cmc_utils import qty_rounding

from .cmc_cvr import _DERIVING, PARAMETERS, SOURCE_KEYS

LINE_PARAMETERS = ("price_unit", "variable_unit")
CHANGED = [("price_unit", "Unit price"), ("variable_unit", "Unit variable cost"), ("fixed_cost", "Fixed cost"), ("volume", "Volume")]


def differs(value, other):
    return bool(float_compare(value, other, precision_digits=6))


class CmcCvrAnalysis(models.Model):
    _inherit = "cmc.cvr.analysis"

    source_type = fields.Selection(
        [("manual", "Manual"), ("margin_run", "Direct costing run"), ("version", "Budget / forecast version")],
        string="Source", default="manual", required=True,
    )
    margin_run_id = fields.Many2one("cmc.margin.run", string="Direct Costing Run", check_company=True, index="btree_not_null")
    version_id = fields.Many2one(
        "cmc.plan.version", string="Version", check_company=True,
        domain="[('version_type', 'in', ('budget', 'forecast')), ('company_id', '=', company_id)]",
    )
    object_type = fields.Selection([("product", "Product"), ("product_family", "Product family"), ("company", "Company")], string="Object")
    product_id = fields.Many2one("product.product")
    categ_id = fields.Many2one("product.category", string="Product Family")
    common_fixed_share = fields.Monetary(string="Share of Common Fixed Costs")
    source_json = fields.Json(string="Values Read", readonly=True)
    source_warning = fields.Char(compute="_compute_source_warning")
    change_reason = fields.Char(string="Reason of the Change", copy=False)
    change_ids = fields.One2many("cmc.cvr.change", "analysis_id", string="Parameter Changes", readonly=True)

    @api.depends("source_type", "margin_run_id.cmc_confirmed")
    def _compute_source_warning(self):
        for rec in self:
            pending = rec.source_type != "manual" and rec.margin_run_id and not rec.margin_run_id.cmc_confirmed
            rec.source_warning = self.env._("The chosen run is only Computed: the parameters might change") if pending else False

    # ---- proposals --------------------------------------------------------

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        company = self.env["res.company"].browse(values.get("company_id") or self.env.company.id)
        for name, value in (("tax_rate", company.cmc_target_tax_rate), ("mix_basis", company.cmc_cvr_mix_basis)):
            if name in fields_list:
                values.setdefault(name, value)
        return values

    def _cmc_complete_vals(self, vals):
        vals = dict(vals)
        company = self.env["res.company"].browse(vals.get("company_id") or self.default_get(["company_id"])["company_id"])
        vals.setdefault("tax_rate", company.cmc_target_tax_rate)
        vals.setdefault("mix_basis", company.cmc_cvr_mix_basis)
        # the declared share of common costs is part of the fixed cost
        if vals.get("common_fixed_share") and "fixed_cost" not in vals and vals.get("source_type", "manual") == "manual":
            vals["fixed_cost"] = vals["common_fixed_share"]
        return self._cmc_propose_range(vals) if vals.get("cost_function_id") else vals

    def _cmc_read_source(self, resolve=True):
        """{run, label, figures: {parameter: value}, lines: {product id: figures}}; None while the choice is incomplete.
        `resolve` looks up the run of a version again. Also used by the form, hence the ``_origin``."""
        self.ensure_one()
        run = self.margin_run_id._origin
        if self.source_type == "version":
            version = self.version_id._origin
            if not version:
                return None
            if resolve or not run:
                run = self.env["cmc.margin.run"].search(
                    [("version_id", "=", version.id), ("company_id", "=", self.company_id.id), ("state", "=", "done")],
                    order="cmc_confirmed desc, write_date desc, id desc", limit=1)
                if not run:
                    raise UserError(self.env._("No direct costing run is computed for the version %s.", version.display_name))
        products = self.line_ids.product_id._origin
        if self.is_multiproduct:
            incomplete = not products
        else:
            incomplete = (
                not self.object_type or (self.object_type == "product" and not self.product_id)
                or (self.object_type == "product_family" and not self.categ_id))
        if not run or incomplete:
            return None
        if run.company_id != self.company_id._origin:
            raise UserError(self.env._("The run %s belongs to another company.", run.display_name))
        if run.state != "done":
            raise UserError(self.env._("The run %s is not computed: compute it first.", run.display_name))
        label = "%s (%s)" % (self.version_id.display_name, run.name) if self.source_type == "version" else run.name
        read = {"run": run, "lines": {}}
        if self.is_multiproduct:
            figures = run._cmc_object_figures("product", products.ids)
            for product in products:
                self._cmc_check_sold(figures[product.id]["quantity"], product.display_name, run)
            read["figures"] = self._cmc_read_mix(figures, read["lines"])
        else:
            read["figures"] = self._cmc_read_object(run)
        read["label"] = label
        return read

    def _cmc_check_source_chosen(self):
        """«Load» and «Compute» name what is still to choose; a save never does."""
        for rec in self.filtered(lambda rec: rec.source_type != "manual"):
            names = ["version_id"] if rec.source_type == "version" else ["margin_run_id"]
            if not rec.is_multiproduct:
                names.append("object_type")
                names += {"product": ["product_id"], "product_family": ["categ_id"]}.get(rec.object_type, [])
            missing = next((name for name in names if not rec[name]), None)
            if missing:
                raise UserError(self.env._(
                    "Choose the %s: there is nothing to read from the source yet.", rec._fields[missing]._description_string(self.env)))
            if rec.is_multiproduct and not rec.line_ids:
                raise UserError(self.env._("Choose the products in the Mix tab: there is nothing to read from the source yet."))

    def action_recompute(self):
        self._cmc_check_source_chosen()
        return super().action_recompute()

    def _cmc_check_sold(self, quantity, name, run):
        if float_compare(quantity, 0.0, precision_rounding=qty_rounding(self.env)) <= 0:
            raise UserError(self.env._("%(object)s has no quantity sold in the run %(run)s: no unit price.", object=name, run=run.display_name))

    def _cmc_unit_figures(self, figures):
        quantity = figures["quantity"]
        return {
            "price_unit": float_round(figures["revenue"] / quantity, precision_digits=6),
            "variable_unit": float_round(figures["variable"] / quantity, precision_digits=6),
        }

    def _cmc_read_object(self, run):
        if self.object_type == "company":
            facts = run._cmc_facts()
            figures = {"quantity": 0.0, "revenue": 0.0, "variable": 0.0}
            fixed = 0.0
            for fact in facts:
                if fact["bucket"] == "revenue":
                    figures["quantity"] += fact["quantity"]
                    figures["revenue"] += fact["amount"]
                elif fact["bucket"].startswith("variable"):
                    figures["variable"] += fact["amount"]
                else:
                    fixed += fact["amount"]
            name = self.company_id.display_name
        else:
            record = (self.product_id if self.object_type == "product" else self.categ_id)._origin
            figures = run._cmc_object_figures(self.object_type, record.ids)[record.id]
            fixed = figures["specific"] + figures["specific_2"] + figures["specific_3"]
            name = record.display_name
        self._cmc_check_sold(figures["quantity"], name, run)
        return {
            **self._cmc_unit_figures(figures), "volume": float_round(figures["quantity"], precision_rounding=qty_rounding(self.env)),
            "fixed_cost": self.currency_id.round(fixed + self.common_fixed_share),
        }

    def _cmc_read_mix(self, figures, lines):
        """Fill `lines` and return the figures of the header."""
        totals = {key: sum(values[key] for values in figures.values()) for key in ("quantity", "revenue", "specific", "specific_2", "specific_3")}
        basis = "quantity" if self.mix_basis == "quantity" else "revenue"
        for product_id, values in figures.items():
            lines[product_id] = {
                **self._cmc_unit_figures(values), "qty": values["quantity"],
                "mix_pct": float_round(values[basis] / totals[basis] * 100, precision_digits=6) if totals[basis] else 0.0,
            }
        fixed = totals["specific"] + totals["specific_2"] + totals["specific_3"] + self.common_fixed_share
        return {
            "fixed_cost": self.currency_id.round(fixed), "planned_revenue": self.currency_id.round(totals["revenue"]),
            "volume": float_round(totals["quantity"], precision_rounding=qty_rounding(self.env)),
        }

    def _cmc_sync_source(self, reason, given=(), line_given=None, header=False, lines=None, shares=False, keep_corrections=False):
        """Read the source and write what was not `given` (header) or `line_given` ({product id: fields}); a parameter given with
        another value is a change. `lines` = the lines whose price, variable cost and quantity are read. `keep_corrections`: the source is
        the same (only the products changed), so a logged correction of the header is not overwritten."""
        self.ensure_one()
        read = self._cmc_read_source(resolve=header)
        if not read:
            # nothing to compare with yet: a figure typed now still moves away from the last one read
            self._cmc_log(self._cmc_typed_changes(given, lines or (), line_given), reason)
            return
        source = read["label"]
        changes, values = [], {}
        if header:
            for name, figure in read["figures"].items():
                if name not in given:
                    if not (keep_corrections and name in PARAMETERS and self._cmc_correction(name)):
                        values[name] = figure
                elif name in PARAMETERS and differs(self[name], figure):
                    changes.append((name, False, figure, self[name]))
            values["source_json"] = {
                name: {"value": figure, "source": source} for name, figure in read["figures"].items() if name in PARAMETERS}
            values["margin_run_id"] = read["run"].id
            values.update({name: read["run"][name] for name in ("date_from", "date_to") if name not in given})
        lines = lines if lines is not None else self.line_ids.browse()
        for line in self.line_ids:
            figures = read["lines"].get(line.product_id.id)
            if not figures:
                continue
            keys = (line_given or {}).get(line.product_id.id, ())
            line_values = {}
            if line in lines:
                for name in (*LINE_PARAMETERS, "qty"):
                    if name not in keys:
                        line_values[name] = figures[name]
                    elif name in LINE_PARAMETERS and differs(line[name], figures[name]):
                        changes.append((name, line.product_id.id, figures[name], line[name]))
                line_values["source_json"] = {name: {"value": figures[name], "source": source} for name in LINE_PARAMETERS}
            if (line in lines or shares) and "mix_pct" not in keys:
                line_values["mix_pct"] = figures["mix_pct"]
            if line_values:
                line.with_context(cmc_deriving=_DERIVING).write(line_values)
        if values:
            self.with_context(cmc_deriving=_DERIVING).write(values)
        self._cmc_log(changes, reason)

    def action_load_source(self):
        self.check_access("write")
        self._cmc_check_source_chosen()
        for rec in self.filtered(lambda rec: rec.source_type != "manual"):
            rec._cmc_sync_source("", header=True, lines=rec.line_ids, shares=True)
        self._refresh_range_warning()
        self._build_curve()
        return True

    # ---- values read from the source --------------------------------------

    def _cmc_moves_source(self, vals):
        return any(
            self._fields[name].convert_to_write(self[name], self) != (vals[name] or False) for name in SOURCE_KEYS if name in vals)

    def _cmc_typed_changes(self, given, lines=(), line_given=None):
        """`_cmc_log` changes of the figures typed (`given` header fields, `line_given` = {product id: fields}) against the ones read."""
        read = self.source_json or {}
        changes = [
            (name, False, read[name]["value"], self[name])
            for name in PARAMETERS if name in given and name in read and differs(self[name], read[name]["value"])
        ]
        for line in lines:
            read = line.source_json or {}
            changes += [
                (name, line.product_id.id, read[name]["value"], line[name])
                for name in (line_given or {}).get(line.product_id.id, ()) if name in read and differs(line[name], read[name]["value"])
            ]
        return changes

    def _cmc_check_source_json(self, given):
        context = self.env.context
        if given and context.get("cmc_deriving") is not _DERIVING and context.get("cmc_cvr_copy") is not _DERIVING:
            raise UserError(self.env._("The values read from the source are written by the system only."))

    @api.model_create_multi
    def create(self, vals_list):
        self._cmc_check_source_json("default_source_json" in self.env.context or any(vals.get("source_json") for vals in vals_list))
        return super().create(vals_list)

    def write(self, vals):
        self._cmc_check_source_json("source_json" in vals)
        return super().write(vals)

    # ---- hooks of create and write ----------------------------------------

    @api.model
    def _cmc_given_lines(self, commands):
        """{product id: fields typed} of the line commands; on a new line an empty figure is not typed."""
        given = {}
        for command in commands or []:
            if command[0] == 0 and command[2].get("product_id"):
                given[command[2]["product_id"]] = {name for name, value in command[2].items() if value}
            elif command[0] == 1:
                line = self.env["cmc.cvr.line"].browse(command[1])
                given[command[2].get("product_id") or line.product_id.id] = set(command[2])
        return given

    def _cmc_after_create(self, vals_list, reasons):
        for rec, vals, reason in zip(self, vals_list, reasons):
            if rec.source_type == "manual":
                continue
            # why the values: the form saves a 0 for every figure nobody typed
            given = {name for name, value in vals.items() if value}
            rec._cmc_sync_source(reason, given, self._cmc_given_lines(vals.get("line_ids")), header=True, lines=rec.line_ids, shares=True)

    def _cmc_before_write(self):
        return {
            rec.id: {
                "source": [rec[name] for name in SOURCE_KEYS], "basis": rec.mix_basis, "share": rec.common_fixed_share,
                "lines": {(line.id, line.product_id.id) for line in rec.line_ids},
                **{name: rec[name] for name in PARAMETERS},
            }
            for rec in self
        }

    def _cmc_after_write(self, before, vals, reason):
        line_given = self._cmc_given_lines(vals.get("line_ids"))
        for rec in self:
            old = before[rec.id]
            reload = old["source"] != [rec[name] for name in SOURCE_KEYS]
            lines = {(line.id, line.product_id.id) for line in rec.line_ids}
            delta = rec.common_fixed_share - old["share"]
            if rec.source_type != "manual" and (reload or (rec.is_multiproduct and lines != old["lines"])):
                new_ids = [line_id for line_id, product_id in lines - old["lines"]]
                rec._cmc_sync_source(
                    reason, vals.keys(), line_given, header=True, shares=True, keep_corrections=not reload,
                    lines=rec.line_ids if reload else rec.line_ids & rec.line_ids.browse(new_ids))
                continue
            values = {}
            if delta and "fixed_cost" not in vals:
                values["fixed_cost"] = rec.fixed_cost + delta
            source = dict(rec.source_json or {})
            if rec.source_type == "manual":
                if reload and source:
                    values["source_json"] = False
                source = {}
            elif delta and "fixed_cost" in source:
                source["fixed_cost"] = {**source["fixed_cost"], "value": source["fixed_cost"]["value"] + delta}
                values["source_json"] = source
            if values:
                rec.with_context(cmc_deriving=_DERIVING).write(values)
            rec._cmc_log([
                (name, False, source[name]["value"], rec[name])
                for name in PARAMETERS if name in vals and name in source and differs(rec[name], old[name])
            ], reason)
            if rec.source_type != "manual" and old["basis"] != rec.mix_basis and rec.is_multiproduct:
                rec._cmc_sync_source(reason, line_given=line_given, shares=True)

    def _cmc_correction(self, name):
        """The last logged change of a header parameter, while the value typed then is still the one of the analysis."""
        last = self.change_ids.filtered(lambda change: change.parameter == name and not change.product_id).sorted(
            lambda change: (change.date, change.id), reverse=True)[:1]
        if last and not differs(last.new_value, self[name]) and differs(last.new_value, last.original_value):
            return last
        return last.browse()

    def _cmc_log(self, changes, reason):
        """`changes` = [(parameter, product id, value read, new value)]; every one needs the reason typed with it."""
        if not changes:
            return
        if not reason:
            raise UserError(self.env._("Enter the reason for the change of the parameter"))
        # why sudo: the log is written by the system only, the users read it
        self.env["cmc.cvr.change"].sudo().create([{
            "analysis_id": self.id, "parameter": parameter, "product_id": product, "original_value": original, "new_value": new,
            "reason": reason,
        } for parameter, product, original, new in changes])

    # ---- form ---------------------------------------------------------------

    @api.onchange("source_type", "margin_run_id", "version_id", "object_type", "product_id", "categ_id", "is_multiproduct", "common_fixed_share")
    def _onchange_cvr_source(self):
        if self.source_type == "manual":
            return
        read = self._cmc_read_source()
        if not read:
            return
        self.update({**read["figures"], "margin_run_id": read["run"], "date_from": read["run"].date_from, "date_to": read["run"].date_to})
        for line in self.line_ids:
            line.update(read["lines"].get(line.product_id._origin.id, {}))

    @api.onchange("mix_basis")
    def _onchange_cvr_mix_basis(self):
        if self.source_type == "manual" or not self.is_multiproduct:
            return
        read = self._cmc_read_source(resolve=False)
        for line in self.line_ids if read else []:
            figures = read["lines"].get(line.product_id._origin.id)
            if figures:
                line.mix_pct = figures["mix_pct"]


class CmcCvrLine(models.Model):
    _inherit = "cmc.cvr.line"

    source_json = fields.Json(string="Values Read", readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        self.env["cmc.cvr.analysis"]._cmc_check_source_json(
            "default_source_json" in self.env.context or any(vals.get("source_json") for vals in vals_list))
        lines = super().create(vals_list)
        if self.env.context.get("cmc_parent") is _DERIVING:
            return lines
        given = {vals.get("product_id"): {name for name, value in vals.items() if value} for vals in vals_list}
        for analysis, new in lines.grouped("analysis_id").items():
            if analysis.source_type != "manual" and analysis.is_multiproduct:
                reason = self.env.context.get("cmc_change_reason")
                analysis._cmc_sync_source(reason, line_given=given, header=True, lines=new, shares=True, keep_corrections=True)
        return lines

    def write(self, vals):
        self.env["cmc.cvr.analysis"]._cmc_check_source_json("source_json" in vals)
        context = self.env.context
        watched = [name for name in LINE_PARAMETERS if name in vals]
        if not watched or context.get("cmc_deriving") is _DERIVING or context.get("cmc_reload") is _DERIVING:
            return super().write(vals)
        before = {(line.id, name): line[name] for line in self for name in watched}
        res = super().write(vals)
        for analysis, lines in self.grouped("analysis_id").items():
            if analysis.source_type != "manual":
                analysis._cmc_log([
                    (name, line.product_id.id, line.source_json[name]["value"], line[name])
                    for line in lines if line.source_json
                    for name in watched if differs(line[name], before[line.id, name])
                ], context.get("cmc_change_reason"))
        return res


class CmcCvrChange(models.Model):
    _name = "cmc.cvr.change"
    _description = "CVR Parameter Change"
    _order = "date desc, id desc"

    analysis_id = fields.Many2one("cmc.cvr.analysis", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="analysis_id.company_id", store=True, index=True)
    parameter = fields.Selection(CHANGED, required=True)
    product_id = fields.Many2one("product.product")
    original_value = fields.Float(string="Value Read", digits=(16, 6))
    new_value = fields.Float(digits=(16, 6))
    user_id = fields.Many2one("res.users", required=True, default=lambda self: self.env.uid)
    date = fields.Datetime(required=True, default=fields.Datetime.now)
    reason = fields.Char(required=True)
