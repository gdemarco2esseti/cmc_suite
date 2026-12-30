"""The time groups inside the ABC run: their used cost enters the activities, the engine of cmc_abc carries it to the objects."""
from collections import Counter, defaultdict
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, formatLang

from odoo.addons.cmc_abc.models.cmc_abc import CmcAbcRun as AbcRun
from odoo.addons.cmc_base.models.cmc_utils import month_range, spread


class TimePlan:
    """What the time groups bring into one compute; travels in the context of the engine."""

    def __init__(self, groups):
        self.groups = groups
        self.resources = dict.fromkeys(groups.resource_ids.ids, 0.0)  # filled by stage 1 with the ledger cost
        self.timed = set()  # activities with a time equation
        self.objects = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0]))  # activity -> object (False: none) -> [cost, minutes]
        self.costs, self.capacity, self.flows, self.warnings = [], [], [], []
        self.spending = self.volume = 0.0


class CmcAbcRun(models.Model):
    _inherit = "cmc.abc.run"

    time_cost_ids = fields.One2many("cmc.abc.time.cost", "run_id", string="Costs per Document")
    time_capacity_ids = fields.One2many("cmc.abc.time.capacity", "run_id", string="Capacity Usage")

    _cmc_result_fields = (*AbcRun._cmc_result_fields, "time_cost_ids", "time_capacity_ids")

    def _cmc_time_plan(self):
        return self.env.context.get("cmc_time_plan")

    def _cmc_build_results(self):
        groups = self.model_id.time_group_ids.filtered("resource_ids")
        if not groups:
            return super()._cmc_build_results()
        if not (self.date_from and self.date_to):
            raise UserError(self.env._("Set the period of the run: the capacity of the time groups is monthly."))
        grouped = self.resource_line_ids.resource_id.filtered("time_group_id")
        if grouped:
            raise UserError(self.env._(
                "These resources supply a time group, remove their resource drivers: %s", ", ".join(grouped.mapped("name"))))
        plan = TimePlan(groups)
        # the quantities of the drivers up to now, for every month of the run: they say whether a document is a unit of the driver.
        # why sudo: engine, as the prefill of the edges
        self.env["cmc.measure.quantity"].sudo()._cmc_refresh_feeders(self.date_from, self.date_to, company=self.company_id)
        res = super(CmcAbcRun, self.with_context(cmc_time_plan=plan))._cmc_build_results()
        self.env["cmc.abc.time.cost"].create(plan.costs)
        self.env["cmc.abc.time.capacity"].create(plan.capacity)
        self.write({
            "spending_variance": self.currency_id.round(self.spending_variance + plan.spending),
            "volume_variance": self.currency_id.round(self.volume_variance + plan.volume),
        })
        return res

    # ---- the extension points of the engine -----------------------------------

    def _cmc_resources_elsewhere(self):
        plan = self._cmc_time_plan()
        return plan.resources if plan else super()._cmc_resources_elsewhere()

    def _cmc_extra_activity_costs(self):
        rows = super()._cmc_extra_activity_costs()
        plan = self._cmc_time_plan()
        return rows + self._cmc_time_rows(plan) if plan else rows

    def _cmc_capacity_terms(self, activities, caps):
        terms = super()._cmc_capacity_terms(activities, caps)
        plan = self._cmc_time_plan()
        # the capacity of a timed activity is that of its group
        return {act_id: term for act_id, term in terms.items() if act_id not in plan.timed} if plan else terms

    def _cmc_propagate_activities(self, edges, stage1, caps, rounding):
        plan = self._cmc_time_plan()
        if not plan:
            return super()._cmc_propagate_activities(edges, stage1, caps, rounding)
        direct = set(self._cmc_direct(self.env["cmc.abc.activity"].browse(sorted(plan.timed))).ids)
        clash = direct & {edge["activity_id"] for edge in edges if edge["cost_object_id"]}
        if clash:
            raise UserError(self.env._(
                "These activities have a time equation, they take no network edges to the objects: %s",
                ", ".join(self.env["cmc.abc.activity"].browse(sorted(clash)).mapped("name"))))
        time_edges = [
            {"id": ("time", act_id, oid), "activity_id": act_id, "source_object_id": False, "target_activity_id": False,
             "cost_object_id": oid, "driver_qty": cost, "driver_id": False}
            for act_id, objects in plan.objects.items() if act_id in direct
            for oid, (cost, _minutes) in objects.items() if cost
        ]
        rows, flows, acc = super()._cmc_propagate_activities(edges + time_edges, stage1, caps, rounding)
        acc.pop(False, None)  # documents without a cost object: their flow below is unallocated
        # the engine spread the cost by the cost of the documents (exact to the cent): the figures shown are minutes
        rates = {}
        for row in rows:
            act_id = row["activity_id"]
            if act_id in direct and act_id in plan.objects:
                minutes = sum(m for _cost, m in plan.objects[act_id].values())
                if minutes:
                    rates[act_id] = row["total_cost"] / minutes
                    row.update(used_qty=minutes, rate=rates[act_id], fixed_rate=row["fixed_cost"] / minutes,
                               variable_rate=row["variable_cost"] / minutes, in_minutes=True, **self._cmc_minutes_in_driver_units(plan, row, minutes))
        for flow in flows:
            act_id = flow.get("source_activity_id")
            if act_id in rates and flow["stage"] == "object":
                oid = flow["target_object_id"]
                flow.update(driver_qty=plan.objects[act_id][oid][1], rate=rates[act_id])
                if not oid:
                    flow["stage"] = "unallocated"
                    del flow["target_object_id"]
        return rows, flows + plan.flows, acc

    @api.model
    def _cmc_direct(self, activities):
        """Of the timed activities, those that reach the objects by their documents."""
        return activities.filtered(lambda a: a.activity_type == "primary" and not a.is_sustaining)

    def _cmc_prefill_activities(self, activities):
        """A timed activity takes no network edge to the objects: the equations charge them."""
        groups = self.model_id.time_group_ids.filtered("resource_ids")
        timed = self.env["cmc.abc.time.equation"].search([("group_id", "in", groups.ids)]).activity_id
        return super()._cmc_prefill_activities(activities) - self._cmc_direct(timed)

    def _cmc_minutes_in_driver_units(self, plan, row, minutes):
        """Values of ``driver_unit_qty`` and ``driver_unit_assumed`` of a timed activity: the cases of the table in DL-535."""
        driver = self.env["cmc.cost.driver"].browse(row["driver_id"] or [])
        if driver.measure_type == "duration" and driver.uom_id:
            hour = self.env.ref("uom.product_uom_hour")
            hours = hour._compute_quantity(minutes / 60.0, driver.uom_id, round=False) if driver.uom_id._has_common_reference(hour) else 0.0
            return {"driver_unit_qty": hours}
        if driver and driver.measure_type != "transaction":
            return {"driver_unit_qty": 0.0}
        documents, objects, counted = self._cmc_documents_and_driver(plan, row["activity_id"], driver)
        if counted is not None and float_compare(counted, objects, precision_digits=2):
            return {"driver_unit_qty": 0.0}
        # cost and minutes include the documents without a cost object, the driver does not: the rate is of a document, not of its unit
        return {"driver_unit_qty": documents, "driver_unit_assumed": bool(driver) and (counted is None or documents != objects)}

    def _cmc_documents_and_driver(self, plan, activity_id, driver):
        """(timed documents of the activity, those with a cost object, quantity of the driver in the period or None when nobody knows it).
        A unit of the driver is a document only when the last two are the same number: a driver may count only some of the documents, or
        their lines, and it leaves out those without a cost object (DL-545)."""
        costs = [cost for cost in plan.costs if cost["activity_id"] == activity_id]
        documents, objects = (
            len({(cost["document_model"], cost["document_id"]) for cost in rows}) for rows in (costs, [c for c in costs if c["cost_object_id"]]))
        counted = sum(self._cmc_edge_quantities(driver)[driver.id].values()) if driver else None
        if driver and not counted:
            source = driver._cmc_effective_driver()
            if source.source == "documents" and source.count_rule_ids:
                # months where the quantities are not written, closed ones: what the rules count now. why sudo: engine, as the feeders
                totals, _lost = source.sudo().count_rule_ids._cmc_count(self.company_id, month_range(self.date_from, self.date_to))
                counted = sum(totals.values())
            elif not source.cmc_component_ids:  # a weighted index is never a number of documents by itself
                counted = None
        return documents, objects, counted

    def _cmc_warnings(self):
        warnings = super()._cmc_warnings()
        plan = self._cmc_time_plan()
        if not plan:
            return warnings
        mute = self.activity_cost_ids.filtered(lambda r: r.in_minutes and r.driver_id and r.used_qty and not r.driver_unit_qty).activity_id
        if mute:
            names = []
            for activity in mute:
                _documents, objects, counted = self._cmc_documents_and_driver(plan, activity.id, activity.driver_id)
                names.append(self.env._("%(activity)s (%(driver)s %(counted)g, documents %(documents)s)", activity=activity.name,
                                        driver=activity.driver_id.name, counted=counted, documents=objects)
                             if counted is not None and activity.driver_id.measure_type == "transaction" else activity.name)
            warnings.append(self.env._(
                "Minutes cannot be told in the unit of the driver of these activities: no rate is published for them. "
                "Use a driver that counts the documents of the time equation, or a duration driver in hours: %s", ", ".join(names)))
        return warnings + plan.warnings

    def _cmc_executions_qty(self, row, executions):
        # the used quantity of a timed activity is in minutes: fewer executions keep the average minutes of a document
        rows = self.time_cost_ids.filtered(lambda r: r.activity_id == row.activity_id) if row.in_minutes else self.time_cost_ids.browse()
        documents = len({(r.document_model, r.document_id) for r in rows})
        return executions * row.used_qty / documents if documents else super()._cmc_executions_qty(row, executions)

    def _cmc_object_executions(self):
        # a driver of time keeps its hours: only what is counted in documents has executions
        counted = self.activity_cost_ids.filtered(lambda r: r.driver_unit_qty and r.driver_id.measure_type in (False, "transaction")).activity_id
        groups = self.env["cmc.abc.time.cost"]._read_group(
            [("run_id", "=", self.id), ("activity_id", "in", counted.ids), ("cost_object_id", "!=", False)],
            ["activity_id", "cost_object_id", "document_model"], ["document_id:count_distinct"])
        documents = defaultdict(float)
        for activity, obj, _model, count in groups:
            documents[activity.id, obj.id] += count
        return {**super()._cmc_object_executions(), **documents}

    def _cmc_resources_outside_activities(self):
        return super()._cmc_resources_outside_activities() + sum(r.actual_cost - r.used_cost for r in self.time_capacity_ids)

    # ---- documents and groups ---------------------------------------------------

    def _cmc_time_documents(self, plan):
        """{group id: {activity id: [row vals without cost]}} of every document the equations of the groups time."""
        equations = self.env["cmc.abc.time.equation"].search(
            [("group_id", "in", plan.groups.ids), ("activity_id.active", "=", True)])
        found, lost = defaultdict(lambda: defaultdict(list)), set()
        self._cmc_warn_gaps(equations, plan)
        for equation in equations:
            plan.timed.add(equation.activity_id.id)
            valid_from, valid_to = equation._cmc_validity()
            start, end = max(self.date_from, valid_from), min(self.date_to, valid_to)
            if start > end:
                continue
            documents = equation._cmc_documents(start, end, self.company_id)
            times = equation._cmc_evaluate(documents)
            targets = {document.id: equation._cmc_path_records(document, equation.object_path) for document in documents}
            by_model = defaultdict(dict)
            for records in targets.values():
                for record in records:
                    by_model[record._name][record.id] = record
            object_of = {}
            for model, records in by_model.items():
                recordset = self.env[model].browse(records)
                objects = self.env["cmc.cost.object"]._cmc_ensure_objects(
                    recordset, company=self.company_id, object_type=equation._cmc_object_type(model))
                object_of.update({(model, rec_id): obj.id for rec_id, obj in zip(recordset.ids, objects)})
            for document in documents:
                time = times[document.id]
                # a document shared by several rows is split in proportion to the rows of each object
                weights = Counter(object_of[(r._name, r.id)] for r in targets[document.id]) or {False: 1}
                if False in weights:
                    lost.add((equation.id, document.id))
                total = sum(weights.values())
                for oid, weight in weights.items():
                    found[equation.group_id.id][equation.activity_id.id].append({
                        "run_id": self.id, "document_model": equation.document_model, "document_id": document.id,
                        "document_name": document.display_name,
                        "date": fields.Date.to_date(equation._cmc_value(document, equation.date_field)),
                        "activity_id": equation.activity_id.id, "equation_id": equation.id, "equation_version": equation.version,
                        "group_id": equation.group_id.id, "cost_object_id": oid, "minutes": time["minutes"] * weight / total,
                        "terms": time["terms"],
                    })
        if lost:
            plan.warnings.append(self.env._(
                "%s documents have no cost object: their time is used and their cost stays unallocated.", len(lost)))
        return found

    def _cmc_warn_gaps(self, equations, plan):
        """Days of the run on which no version of an equation is valid: their documents would take no time in silence."""
        gaps = []
        for (activity, _model), versions in equations.grouped(lambda e: (e.activity_id, e.document_model)).items():
            day = self.date_from
            for start, end in sorted(version._cmc_validity() for version in versions):
                if start > day:
                    break
                if end >= self.date_to:
                    day = False
                    break
                day = max(day, end + timedelta(days=1))
            if day:
                gaps.append(activity.name)
        if gaps:
            plan.warnings.append(self.env._(
                "No time equation is valid in a part of the period: the documents of those days take no time. Activities: %s.", ", ".join(dict.fromkeys(gaps))))

    def _cmc_time_rows(self, plan):
        """Cents go from each group to its activities and from each activity to its documents (DL-424). Fills ``plan``
        and returns the activity costs of the run."""
        documents = self._cmc_time_documents(plan)
        months = len(month_range(self.date_from, self.date_to))
        rounding = self.currency_id.rounding
        rows = []
        for group in plan.groups:
            practical = group.practical_minutes * months
            if float_compare(practical, 0.0, precision_digits=2) <= 0:
                raise UserError(self.env._("The practical capacity of the group %s is missing.", group.name))
            actual = self.currency_id.round(sum(plan.resources[r] for r in group.resource_ids.ids))
            # above the capacity the documents keep this rate: the excess is a volume variance (DL-425)
            supplied = self.currency_id.round(group.standard_cost * months) if group.standard_cost else actual
            rate = supplied / practical
            weights = {("equation", act_id): sum(row["minutes"] for row in found) for act_id, found in documents[group.id].items()}
            weights.update({("share", s.activity_id.id): practical * s.percent / 100.0 for s in group.share_ids})
            used = round(sum(weights.values()), 6)
            used_cost = self.currency_id.round(used * rate)
            costs = spread(used_cost, weights, rounding) if used else dict.fromkeys(weights, 0.0)
            by_activity = defaultdict(float)
            share_cost = equation_cost = share_minutes = 0.0
            for (kind, act_id), cost in costs.items():
                by_activity[act_id] += cost
                if kind == "share":
                    share_cost += cost
                    share_minutes += weights[(kind, act_id)]
                    continue
                equation_cost += cost
                found = documents[group.id][act_id]
                minutes = {index: row["minutes"] for index, row in enumerate(found)}
                parts = spread(cost, minutes, rounding) if sum(minutes.values()) else dict.fromkeys(minutes, 0.0)
                for index, row in enumerate(found):
                    row["cost"] = parts[index]
                    target = plan.objects[act_id][row["cost_object_id"]]
                    target[0] = self.currency_id.round(target[0] + parts[index])
                    target[1] += row["minutes"]
                plan.costs += found
            resource = group.resource_ids if len(group.resource_ids) == 1 else group.resource_ids.browse()
            center = group.resource_ids.center_id
            rows += [
                {"activity_id": act_id, "fixed_amount": cost, "variable_amount": 0.0, "source_resource_id": resource.id,
                 "center_id": center.id if len(center) == 1 else False}
                for act_id, cost in by_activity.items() if cost
            ]
            self._cmc_time_capacity(plan, group, {
                "practical_minutes": practical, "supplied_cost": supplied, "actual_cost": actual, "rate": rate, "used_minutes": used,
                "used_cost": used_cost, "share_minutes": share_minutes, "share_cost": share_cost,
                "equation_minutes": used - share_minutes, "equation_cost": equation_cost,
            })
        return rows

    def _cmc_time_capacity(self, plan, group, vals):
        """The capacity row of a group and the flows of the part of its cost no activity holds."""
        practical, used, rate = vals["practical_minutes"], vals["used_minutes"], vals["rate"]
        supplied, used_cost, actual = vals["supplied_cost"], vals["used_cost"], vals["actual_cost"]
        over = float_compare(used, practical, precision_digits=2) > 0
        unused_minutes = 0.0 if over else round(practical - used, 6)
        unused = 0.0 if over else self.currency_id.round(supplied - used_cost)
        volume = self.currency_id.round(used_cost - supplied) if over else 0.0
        spending = self.currency_id.round(supplied - actual)
        plan.volume += volume
        plan.spending += spending
        plan.capacity.append({
            **vals, "run_id": self.id, "group_id": group.id, "responsibility_id": group.responsibility_id.id,
            "unit_count": group.unit_count, "unused_minutes": unused_minutes, "unused_cost": unused,
            "unused_percent": unused_minutes / practical * 100.0, "utilization_rate": used / practical * 100.0,
            "used_fte": used / practical * group.unit_count, "unused_fte": unused_minutes / practical * group.unit_count,
            "over_minutes": round(used - practical, 6) if over else 0.0,
            "gap_note": self.env._("unused capacity or untracked activity") if unused else False,
            "difference": self.currency_id.round(supplied - used_cost - unused + volume),
        })
        outside = self.currency_id.round(actual - used_cost)
        if outside:
            plan.flows.append(self._cmc_flow("resource", outside, 0.0))
        if unused:
            plan.flows.append(self._cmc_flow("unused", unused, 0.0, driver_qty=unused_minutes, rate=rate))
        if spending:
            plan.flows.append(self._cmc_flow("spending_variance", -spending, 0.0))
        if volume:
            plan.flows.append(self._cmc_flow("volume_variance", -volume, 0.0))
        if over:
            plan.warnings.append(self.env._(
                "The group %(name)s used %(used)s minutes out of %(practical)s (%(percent)s%%): review the practical capacity or the times.",
                name=group.name, used=formatLang(self.env, used, digits=0), practical=formatLang(self.env, practical, digits=0),
                percent=formatLang(self.env, used / practical * 100.0, digits=2),
            ))


class CmcAbcTimeCost(models.Model):
    _name = "cmc.abc.time.cost"
    _inherit = ["cmc.run.result.mixin"]
    _description = "TDABC Cost per Document"
    _order = "run_id, date, document_model, document_id, id"

    run_id = fields.Many2one("cmc.abc.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    document_model = fields.Char(string="Document Type", required=True)
    document_id = fields.Many2oneReference(string="Document", model_field="document_model", required=True)
    document_name = fields.Char(string="Reference")
    date = fields.Date()
    activity_id = fields.Many2one("cmc.abc.activity", required=True, index=True)
    equation_id = fields.Many2one("cmc.abc.time.equation", index=True, ondelete="set null")
    equation_version = fields.Integer(string="Version", aggregator=None)
    group_id = fields.Many2one("cmc.abc.time.group", string="Resource Group", index=True, ondelete="restrict")
    cost_object_id = fields.Many2one("cmc.cost.object", index=True)
    minutes = fields.Float()
    cost = fields.Monetary()
    terms = fields.Json(string="Terms Detail")
    terms_text = fields.Char(string="Terms", compute="_compute_terms_text")

    can_open = fields.Boolean(compute="_compute_can_open")

    @api.depends("document_model")
    @api.depends_context("uid")
    def _compute_can_open(self):
        for row in self:
            row.can_open = self.env["cmc.abc.time.reader"]._cmc_can_read(row.document_model)

    @api.depends("terms")
    def _compute_terms_text(self):
        for row in self:
            row.terms_text = " · ".join("%s %s" % (term["name"], formatLang(self.env, term["minutes"], digits=2)) for term in row.terms or [])

    def action_cmc_open_document(self):
        self.ensure_one()
        self.check_access("read")
        return self.env["cmc.abc.time.reader"]._cmc_open_document(self.document_model, self.document_id)


class CmcAbcTimeCapacity(models.Model):
    _name = "cmc.abc.time.capacity"
    _inherit = ["cmc.run.result.mixin"]
    _description = "TDABC Capacity Usage"
    _order = "run_id, group_id, id"

    run_id = fields.Many2one("cmc.abc.run", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="run_id.company_id", store=True)
    currency_id = fields.Many2one(related="run_id.currency_id")
    group_id = fields.Many2one("cmc.abc.time.group", string="Resource Group", required=True, index=True, ondelete="restrict")
    responsibility_id = fields.Many2one("cmc.responsibility.center", string="Owner of the Unused Capacity", index=True)
    unit_count = fields.Float(string="Units")
    rate = fields.Float(string="Cost per Minute", digits=(16, 6), aggregator=None)
    supplied_cost = fields.Monetary(help="Standard cost of the period, or the actual one when the group has no standard.")
    actual_cost = fields.Monetary(help="Ledger cost of the resources of the group in the period.")
    practical_minutes = fields.Float()
    equation_minutes = fields.Float(string="Minutes by Equations")
    equation_cost = fields.Monetary(string="Cost by Equations")
    share_minutes = fields.Float(string="Minutes at Percent")
    share_cost = fields.Monetary(string="Cost at Percent")
    used_minutes = fields.Float()
    used_cost = fields.Monetary()
    unused_minutes = fields.Float()
    unused_cost = fields.Monetary()
    unused_percent = fields.Float(string="Unused (%)", aggregator=None)
    utilization_rate = fields.Float(string="Usage (%)", aggregator=None)
    used_fte = fields.Float(string="Units Used")
    unused_fte = fields.Float(string="Units Unused")
    over_minutes = fields.Float(string="Over-use (min)")
    gap_note = fields.Char(string="Gap")
    difference = fields.Monetary(help="Supplied - used - unused (+ over-use): zero.")
