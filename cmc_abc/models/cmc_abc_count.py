"""FS-0403: counting rules, «Count from the system», intermediate cost objects and the lock of the quantities a confirmed run read."""
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command
from odoo.tools import float_compare, float_round, format_date, formatLang

from odoo.addons.cmc_base.models.cmc_utils import largest_remainder, month_end, month_range, month_start, qty_rounding

from .cmc_abc_document import OBJECT_MODELS

FEEDER_KEY = "cmc_abc_document"
# why: only the engine (feeders, carry-forward) skips the locked months silently; an object() cannot travel over RPC
FEEDING = object()
LOCKING_FIELDS = {"date", "version_id", "company_id", "quantity", "driver_id", "center_id", "cost_object_id"}


class CmcAbcCountRule(models.Model):
    _name = "cmc.abc.count.rule"
    _inherit = ["cmc.abc.document.mixin"]
    _description = "ABC Counting Rule"
    _order = "driver_id, id"

    driver_id = fields.Many2one("cmc.cost.driver", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="driver_id.company_id", store=True, index=True)
    count_kind = fields.Selection(
        [("documents", "Number of documents"), ("sum", "Sum of a field"), ("distinct", "Distinct cost objects")],
        string="What to Count", required=True, default="documents",
    )
    sum_field = fields.Char(string="Field to Add Up")
    divisor = fields.Float(default=1.0, help="Unit conversion of the sum: 60 turns minutes into hours.", aggregator=None)
    date_window = fields.Selection(
        [("period", "Month"), ("year", "From 1 January")], string="Window", required=True, default="period",
    )
    object_path = fields.Char(string="Path to the Cost Object", help="E.g. partner_id or order_line.product_id.")
    cost_object_id = fields.Many2one("cmc.cost.object", string="Always on the Object", index=True, ondelete="restrict")
    object_type = fields.Selection(
        [("product", "Product"), ("customer", "Customer"), ("supplier", "Supplier"), ("project", "Project"), ("channel", "Channel"),
         ("order", "Order")], string="Object Type", help="Empty: by what the path ends on.",
    )

    @api.constrains(
        "document_model", "document_domain", "date_field", "count_kind", "sum_field", "divisor", "object_path", "cost_object_id", "object_type")
    def _check_reader(self):
        super()._check_reader()
        for rule in self:
            if bool(rule.object_path) == bool(rule.cost_object_id):
                raise ValidationError(self.env._("Define what to count and which cost object to attribute it to."))
            model = rule._cmc_document_env()
            if rule.count_kind == "sum":
                field = rule._cmc_walk_field(model, rule.sum_field)
                if not field or field.type not in ("integer", "float", "monetary") or not field.store:
                    raise ValidationError(self.env._("The field to add up is not valid: give a stored number of the document."))
            if rule.object_path:
                field = rule._cmc_walk_field(model, rule.object_path, to_one=False)
                if not field or not field.relational or field.comodel_name not in OBJECT_MODELS or (
                    rule.object_type == "supplier" and field.comodel_name != "res.partner"
                ):
                    raise ValidationError(self.env._(
                        "The path to the cost object is not valid: end it on a product, a partner, a project, a sales team or a sales order."))
            if rule.divisor <= 0:
                raise ValidationError(self.env._("The divisor must be greater than zero."))

    def write(self, vals):
        drivers = self.driver_id
        res = super().write(vals)
        if "driver_id" in vals:
            drivers._check_count_rules()
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_except_last_rule(self):
        for driver in self.driver_id.filtered(lambda d: d.active and d.source == "documents"):
            if not driver.count_rule_ids - self:
                raise UserError(self.env._("Define what to count and which cost object to attribute it to."))

    def _register_hook(self):
        super()._register_hook()
        # why here: the modules of the documents may load after this one, so the data files cannot know them
        self.env["cmc.cost.driver"]._cmc_ship_count_rules()

    def _cmc_count(self, company, months):
        """({(driver id, month, object key): quantity}, number of documents without a cost object); key = (type, model, id)."""
        totals, distinct, lost = defaultdict(float), set(), set()
        for rule in self.filtered(lambda r: r.document_model in self.env):
            start_of = {month: month.replace(month=1) if rule.date_window == "year" else month for month in months}
            documents = rule._cmc_documents(min(start_of.values()), month_end(months[-1]), company)
            dated = []
            for document in documents:
                dated.append((fields.Date.to_date(rule._cmc_value(document, rule.date_field)), document))
            keys_of = {}
            if rule.cost_object_id:
                # why sudo: engine; the object is the one the Controller chose on the rule
                target = rule.cost_object_id.sudo()
                keys_of = dict.fromkeys(documents.ids, [(target.object_type, target.res_model, target.res_id)])
            else:
                for document in documents:
                    records = rule._cmc_path_records(document, rule.object_path)
                    keys_of[document.id] = [(rule._cmc_object_type(r._name), r._name, r.id) for r in records]
            for month in months:
                end = month_end(month)
                for day, document in dated:
                    if not start_of[month] <= day <= end:
                        continue
                    keys = keys_of[document.id]
                    if not keys:
                        lost.add((rule.id, document.id))
                    elif rule.count_kind == "distinct":
                        distinct.update((rule.driver_id.id, month, key) for key in keys)
                    else:
                        value = 1.0
                        if rule.count_kind == "sum":
                            value = rule._cmc_value(document, rule.sum_field) / rule.divisor
                        for key in keys:
                            totals[(rule.driver_id.id, month, key)] += value / len(keys)
        for slot in distinct:
            totals[slot] += 1.0
        return totals, len(lost)


class CmcAbcCount(models.TransientModel):
    _name = "cmc.abc.count"
    _description = "Count Driver Quantities from the System"

    date_from = fields.Date(required=True, default=lambda self: month_start(fields.Date.context_today(self)))
    date_to = fields.Date(required=True, default=fields.Date.context_today)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    driver_ids = fields.Many2many(
        "cmc.cost.driver", string="Drivers", domain="[('source', '=', 'documents')]", help="Empty: every active driver with a counting rule.",
    )
    line_ids = fields.One2many("cmc.abc.count.line", "count_id", string="Counted Quantities", readonly=True)
    warning = fields.Text(readonly=True)

    def action_cmc_count(self):
        self.ensure_one()
        self.check_access("write")
        if self.company_id not in self.env.companies:
            raise AccessError(self.env._("You can count the documents of your companies only."))
        if self.date_to < self.date_from:
            raise UserError(self.env._("The period ends before it starts."))
        drivers = (self.driver_ids or self.env["cmc.cost.driver"].search([("source", "=", "documents")])).filtered(
            lambda d: d.source == "documents" and d.company_id.id in (False, self.company_id.id))
        months = month_range(self.date_from, self.date_to)
        # why sudo: engine; the facts are written as the feeders write them
        Fact = self.env["cmc.measure.quantity"].sudo()
        if Fact._cmc_abc_locked([(self.company_id.id, driver.id, month) for driver in drivers for month in months]):
            raise UserError(self.env._("Confirmed run: reset it to draft to change the quantities."))
        rows, lost = Fact.with_context(cmc_abc_feeding=FEEDING)._cmc_abc_load_documents(drivers, months, self.company_id)
        self.write({
            "line_ids": [Command.clear()] + [Command.create(row) for row in rows],
            "warning": self.env._("%s documents have no cost object and are not counted.", lost) if lost else False,
        })
        return {
            "type": "ir.actions.act_window", "name": self.env._("Count from Odoo"), "res_model": self._name, "res_id": self.id,
            "views": [(False, "form")], "target": "new",
        }


class CmcAbcCountLine(models.TransientModel):
    _name = "cmc.abc.count.line"
    _description = "Counted Driver Quantity"
    _order = "driver_id, date, id"

    count_id = fields.Many2one("cmc.abc.count", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="count_id.company_id")
    driver_id = fields.Many2one("cmc.cost.driver", required=True)
    cost_object_id = fields.Many2one("cmc.cost.object", required=True)
    date = fields.Date(string="Month")
    previous_quantity = fields.Float(digits="Product Unit", aggregator=None)
    quantity = fields.Float(digits="Product Unit", aggregator=None)
    difference = fields.Float(digits="Product Unit", aggregator=None)
    is_changed = fields.Boolean(string="Changed")


class CmcMeasureQuantity(models.Model):
    _inherit = "cmc.measure.quantity"

    # ---- lock of what a confirmed versioned run read (DL-387) --------------

    @api.model
    def _cmc_abc_locked(self, keys):
        """The (company id, driver id, month) of ``keys`` a confirmed run of a model version read."""
        keys = {(company, driver, month_start(day)) for company, driver, day in keys if company and driver and day}
        if not keys:
            return set()
        days = [day for _company, _driver, day in keys]
        # why sudo: a confirmed run of anybody locks its quantities
        runs = self.env["cmc.abc.run"].sudo().search_fetch([
            ("cmc_confirmed", "=", True), ("model_id", "!=", False), ("company_id", "in", list({key[0] for key in keys})),
            ("date_from", "<=", month_end(max(days))), ("date_to", ">=", min(days)),
        ], ["company_id", "date_from", "date_to", "output_measure_id", "defect_measure_id", "traditional_driver_id"])
        if not runs:
            return set()
        read = {run.id: run.output_measure_id | run.defect_measure_id | run.traditional_driver_id for run in runs}
        for run, driver in self.env["cmc.abc.line"].sudo()._read_group(
            [("run_id", "in", runs.ids), ("driver_id", "!=", False)], ["run_id", "driver_id"]
        ):
            read[run.id] |= driver | driver.cmc_component_ids.component_driver_id
        spans = defaultdict(list)
        for run in runs:
            for driver in read[run.id]:
                spans[(run.company_id.id, driver.id)].append((month_start(run.date_from), run.date_to))
        return {key for key in keys if any(start <= key[2] <= end for start, end in spans.get(key[:2], ()))}

    def _cmc_abc_feeding(self):
        return self.env.context.get("cmc_abc_feeding") is FEEDING

    def _cmc_abc_keys(self, vals=None):
        """(company, driver, month) of each actual fact, as they are or as ``vals`` would make them."""
        vals = vals or {}
        return [
            (vals.get("company_id") or fact.company_id.id, vals.get("driver_id") or fact.driver_id.id,
             fields.Date.to_date(vals.get("date")) or fact.date)
            for fact in self if not (vals["version_id"] if "version_id" in vals else fact.version_id)
        ]

    def _cmc_abc_check_unlocked(self, keys):
        if self._cmc_abc_locked(keys):
            raise UserError(self.env._("Confirmed run: reset it to draft to change the quantities."))

    def _cmc_abc_open_facts(self):
        """The facts of ``self`` that no confirmed run holds."""
        locked = self._cmc_abc_locked(self._cmc_abc_keys())
        return self.filtered(
            lambda fact: fact.version_id or (fact.company_id.id, fact.driver_id.id, month_start(fact.date)) not in locked)

    @api.model_create_multi
    def create(self, vals_list):
        company = self.env.company.id
        keys = [
            None if vals.get("version_id") or not vals.get("date") else
            (vals.get("company_id") or company, vals.get("driver_id"), month_start(fields.Date.to_date(vals["date"])))
            for vals in vals_list
        ]
        locked = self._cmc_abc_locked([key for key in keys if key])
        if locked:
            if not self._cmc_abc_feeding():
                raise UserError(self.env._("Confirmed run: reset it to draft to change the quantities."))
            vals_list = [vals for vals, key in zip(vals_list, keys) if key not in locked]
        return super().create(vals_list)

    def write(self, vals):
        if vals.keys() & LOCKING_FIELDS:
            self._cmc_abc_check_unlocked(self._cmc_abc_keys() + self._cmc_abc_keys(vals))
        return super().write(vals)

    def unlink(self):
        if self._cmc_abc_feeding():
            return super(CmcMeasureQuantity, self._cmc_abc_open_facts()).unlink()
        self._cmc_abc_check_unlocked(self._cmc_abc_keys())
        return super().unlink()

    # ---- feeders -------------------------------------------------------------

    @api.model
    def _cmc_set_quantities(self, changes):
        if changes:
            open_facts = self.browse([fact.id for fact in changes])._cmc_abc_open_facts()
            changes = {fact: quantity for fact, quantity in changes.items() if fact in open_facts}
        return super()._cmc_set_quantities(changes)

    @api.model
    def _cmc_carry_forward_measures(self, company, month):
        return super(CmcMeasureQuantity, self.with_context(cmc_abc_feeding=FEEDING))._cmc_carry_forward_measures(company, month)

    @api.model
    def _cmc_refresh_feeders(self, date_from, date_to, company=None, keys=None):
        feeding = self.with_context(cmc_abc_feeding=FEEDING)
        res = super(CmcMeasureQuantity, feeding)._cmc_refresh_feeders(date_from, date_to, company=company, keys=keys)
        if keys is None or FEEDER_KEY in keys:
            company = company or self.env.company
            # why sudo: engine, as the other feeders
            drivers = self.env["cmc.cost.driver"].sudo().search([("source", "=", "documents"), ("company_id", "in", [False, company.id])])
            feeding.sudo()._cmc_abc_load_documents(drivers, month_range(month_start(date_from), month_end(date_to)), company)
        return res

    @api.model
    def _cmc_abc_load_documents(self, drivers, months, company):
        """Replace the counted facts of ``drivers`` in the open ``months``: (one row per counted slot, documents without object)."""
        frozen = set(self.env["cmc.control.period"]._cmc_closed_months(company, months[0], month_end(months[-1])).mapped("date"))
        months = [month for month in months if month not in frozen]
        if not (drivers and months):
            return [], 0
        totals, lost = drivers.sudo().count_rule_ids._cmc_count(company, months)  # why sudo: engine
        by_kind = defaultdict(set)
        for _driver, _month, (object_type, model, res_id) in totals:
            by_kind[(object_type, model)].add(res_id)
        object_of = {}
        for (object_type, model), ids in by_kind.items():
            records = self.env[model].browse(sorted(ids))
            objects = self.env["cmc.cost.object"]._cmc_ensure_objects(records, company=company, object_type=object_type)
            object_of.update({(object_type, model, record_id): obj.id for record_id, obj in zip(records.ids, objects)})
        digits = self.env["decimal.precision"].precision_get("Product Unit")
        rounding = qty_rounding(self.env)
        exact = defaultdict(lambda: defaultdict(float))
        for (driver, month, key), quantity in totals.items():
            exact[(driver, month)][object_of[key]] += quantity
        # the rounded shares re-sum to the documents (three thirds are 1, not 0.99)
        wanted = {
            (*slot, obj): quantity
            for slot, raw in exact.items()
            for obj, quantity in largest_remainder(float_round(sum(raw.values()), precision_rounding=rounding), raw, rounding).items()
            if quantity
        }
        existing = self.search_fetch(
            [("version_id", "=", False), ("company_id", "=", company.id), ("driver_id", "in", drivers.ids), ("date", "in", months),
             ("center_id", "=", False), ("cost_object_id", "!=", False)],
            ["driver_id", "date", "cost_object_id", "origin", "feeder_key", "quantity", "company_id", "version_id"],
        )
        found = {(fact.driver_id.id, fact.date, fact.cost_object_id.id): fact for fact in existing}
        counted = {slot: fact for slot, fact in found.items() if fact.origin == "automatic" and fact.feeder_key == FEEDER_KEY}
        before = {(driver, month) for driver, month, _obj in counted}
        rows, changes, vanished, new = [], {}, self.browse(), []
        for slot in sorted(wanted.keys() | counted.keys()):
            fact = counted.get(slot)
            if not fact and slot in found:
                continue  # typed, imported or loaded by another feeder: it stays
            driver, month, obj = slot
            previous, quantity = (fact.quantity if fact else 0.0), wanted.get(slot, 0.0)
            differs = bool(float_compare(previous, quantity, precision_digits=digits))
            rows.append({
                "driver_id": driver, "cost_object_id": obj, "date": month, "previous_quantity": previous, "quantity": quantity,
                "difference": quantity - previous, "is_changed": differs and (driver, month) in before,
            })
            if not fact:
                new.append({
                    "driver_id": driver, "cost_object_id": obj, "date": month, "company_id": company.id, "quantity": quantity,
                    "origin": "automatic", "feeder_key": FEEDER_KEY,
                })
            elif not quantity:
                vanished |= fact
            elif differs:
                changes[fact] = quantity
        vanished.unlink()
        self._cmc_set_quantities(changes)
        self.create(new)
        return rows, lost

    # ---- drill-back ----------------------------------------------------------

    def action_cmc_open_documents(self):
        """The documents behind a counted quantity, read again from the rules (DL-388)."""
        self.ensure_one()
        fact_object = self.cost_object_id.sudo()  # why sudo: the registry row only says which record it stands for
        for rule in self.driver_id.count_rule_ids.filtered(lambda r: r.document_model in self.env):
            start = self.date.replace(month=1) if rule.date_window == "year" else self.date
            documents = rule._cmc_documents(start, month_end(self.date), self.company_id)
            if rule.cost_object_id:
                if rule.cost_object_id != self.cost_object_id:
                    continue
            else:
                documents = documents.filtered(lambda d, rule=rule: any(
                    (rule._cmc_object_type(r._name), r._name, r.id) == (fact_object.object_type, fact_object.res_model, fact_object.res_id)
                    for r in rule._cmc_path_records(d, rule.object_path)))
            if documents:
                self.env[rule.document_model].check_access("read")
                return {
                    "type": "ir.actions.act_window", "name": self.env._("Source Documents"), "res_model": rule.document_model,
                    "view_mode": "list,form", "views": [(False, "list"), (False, "form")], "domain": [("id", "in", documents.ids)],
                    "context": {"active_test": False},
                }
        raise UserError(self.env._("No document of the system stands behind this quantity."))


class CmcAbcIntermediate(models.Model):
    _name = "cmc.abc.intermediate"
    _description = "ABC Intermediate Cost Object"
    _order = "name, id"

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    # not required in the database: the cost object states the rule, with a message the user can read
    cost_object_driver_id = fields.Many2one("cmc.cost.driver", string="Cost-Object Driver")
    cost_object_id = fields.Many2one("cmc.cost.object", string="Cost Object", readonly=True, copy=False, index=True)

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for company, group in records.grouped("company_id").items():
            objects = self.env["cmc.cost.object"]._cmc_ensure_objects(group, company=company, object_type="intermediate")
            for record, obj in zip(group, objects):
                record.cost_object_id = obj
                obj.write({"cost_role": "intermediate", "cost_object_driver_id": record.cost_object_driver_id.id})
        return records

    def write(self, vals):
        res = super().write(vals)
        if "cost_object_driver_id" in vals:
            self.cost_object_id.write({"cost_object_driver_id": vals["cost_object_driver_id"]})
        if "name" in vals:
            self.cost_object_id.invalidate_recordset(["display_name"])
        return res

    def unlink(self):
        objects = self.cost_object_id
        # why sudo: any use by anybody keeps the object
        if (
            self.env["cmc.measure.quantity"].sudo().search_count([("cost_object_id", "in", objects.ids)], limit=1)
            or self.env["cmc.abc.line"].sudo().search_count(
                ["|", ("source_object_id", "in", objects.ids), ("cost_object_id", "in", objects.ids)], limit=1)
            or self.env["cmc.abc.result"].sudo().search_count([("cost_object_id", "in", objects.ids)], limit=1)
        ):
            raise UserError(self.env._("An intermediate object with quantities or runs cannot be deleted."))
        res = super().unlink()
        objects.sudo().unlink()  # why sudo: the registry has no delete right, and this row served this record only
        return res


class CmcAbcModel(models.Model):
    _inherit = "cmc.abc.model"

    driver_count = fields.Integer(string="Activity Drivers", compute="_compute_driver_count")
    driver_warning = fields.Text(compute="_compute_driver_count")

    @api.depends("max_driver_count", "activity_ids.active", "activity_ids.node_type", "activity_ids.driver_id")
    def _compute_driver_count(self):
        counts = {
            model.id: count for model, count in self.env["cmc.abc.activity"]._read_group(
                [("model_id", "in", self.ids), ("node_type", "=", "activity")], ["model_id"], ["driver_id:count_distinct"])
        }
        for model in self:
            model.driver_count = counts.get(model.id, 0)
            model.driver_warning = self.env._(
                "The model uses %(count)s drivers: consider sharing them among activities triggered by the same event.", count=model.driver_count,
            ) if model.driver_count > model.max_driver_count else False


class CmcAbcRun(models.Model):
    _inherit = "cmc.abc.run"

    def action_cmc_prefill_lines(self):
        """Adds the object -> object edges of the intermediate objects the activity edges (or another intermediate) feed."""
        res = super().action_cmc_prefill_lines()
        auto = self.env.context.get("cmc_prefill_auto")
        old = self.line_ids.filtered(lambda ln: ln.source_object_id.cost_role == "intermediate")
        kept = old.filtered(lambda ln: auto and not ln.prefilled)  # by an automatic refresh, the edges the user touched
        old -= kept
        seen = self.env["cmc.cost.object"]
        pending = self.line_ids.filtered("activity_id").cost_object_id.filtered(lambda o: o.cost_role == "intermediate")
        families = self._cmc_intermediate_members()
        lines = []
        while pending:
            seen |= pending
            quantities = self._cmc_edge_quantities(pending.cost_object_driver_id)
            edges = [
                {"source_object_id": source.id, "cost_object_id": target, "driver_id": driver.id, "driver_qty": qty, "prefilled": True}
                for source in pending - kept.source_object_id for driver in source.cost_object_driver_id._cmc_effective_driver()
                for target, qty in quantities.get(source.cost_object_driver_id.id, {}).items()
                if target != source.id and (source.id not in families or target in families[source.id])
            ]
            lines += edges
            targets = self.env["cmc.cost.object"].browse([edge["cost_object_id"] for edge in edges])
            targets |= kept.filtered(lambda ln: ln.source_object_id in pending).cost_object_id
            pending = targets.filtered(lambda o: o.cost_role == "intermediate") - seen
        if lines or old:
            self.with_context(cmc_edges_from_facts=True).line_ids = [Command.delete(ln.id) for ln in old] + [Command.create(vals) for vals in lines]
        return res

    def _cmc_intermediate_members(self):
        """{intermediate cost object id: ids it may pass cost to}; an object that is not listed feeds any."""
        return {}

    def _cmc_compute(self):
        if self.model_id and self.date_from and self.date_to:
            typed = self.line_ids.filtered(lambda ln: not ln.prefilled)
            if typed != self.line_ids or self._cmc_prefill_activities(self._cmc_driver_activities()) - typed.activity_id:
                # activities without an edge, or with edges read from the quantities: as the button, but what the user typed stays
                self.with_context(cmc_prefill_auto=True).action_cmc_prefill_lines()
        done = super()._cmc_compute()
        if not self.model_id or done is False:
            return done
        idle = self.flow_ids.filtered(lambda f: f.stage == "unallocated").source_activity_id
        for row in self.activity_cost_ids.filtered(lambda r: r.activity_id in idle and r.driver_id and not r.used_qty):
            months = [format_date(self.env, day, date_format="MMMM yyyy") for day in (self.date_from, self.date_to)]
            raise UserError("%s %s" % (self.env._(
                "Driver %(driver)s has zero quantity but activity %(activity)s costs %(amount)s.",
                driver=row.driver_id.name, activity=row.activity_id.name,
                amount=formatLang(self.env, row.total_cost, currency_obj=self.currency_id),
            ), self.env._(
                "No quantity in %(period)s: enter it in Cost Base > Driver Quantities or use Count from Odoo on the run, then compute again.",
                period=months[0] if months[0] == months[1] else " - ".join(months),
            )))

    def _cmc_edge_driver_warning(self, edges):
        # an edge counted in the substitute of a wish-list driver is the expected one, not a mismatch
        activities = self.env["cmc.abc.activity"].browse({e["activity_id"] for e in edges if e["activity_id"]})
        own = {activity.id: activity.driver_id for activity in activities}
        edges = [
            {**edge, "driver_id": own[edge["activity_id"]].id}
            if edge["activity_id"] and own[edge["activity_id"]].in_wish_list
            and edge["driver_id"] == own[edge["activity_id"]].substitute_driver_id.id else edge
            for edge in edges
        ]
        return super()._cmc_edge_driver_warning(edges)
