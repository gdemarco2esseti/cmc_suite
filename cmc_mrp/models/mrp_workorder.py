from odoo import Command, fields, models
from odoo.tools import float_is_zero
from odoo.tools.misc import formatLang

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .account_analytic_line import CORE_WORKCENTER

INTERNAL_XMLID = "cmc_mrp.cmc_element_internal_processing"
ABSORBED_XMLID = "cmc_mrp.cmc_element_absorbed_processing"
MISSING_CENTER = "missing_workcenter_center"


class MrpWorkorder(models.Model):
    _inherit = "mrp.workorder"

    # why a plain flag: the pair is decided once, when the order is done and its legs are posted (DL-215); a flag computed from
    # today's centres would move closed months without writing a line. The cost base reads it with a plain condition, which
    # needs no access to the work centre or the MO of whoever reads the base
    cmc_has_pair = fields.Boolean(
        string="Has CMC Pair", index=True, copy=False, readonly=True,
        help="The processing of this work order was transferred by a pair of legs when the order was done.",
    )

    def _create_or_update_analytic_entry(self):
        # why the sentinel: core rewrites its work-centre line on every duration change, in a closed month too (AD-204)
        res = super(MrpWorkorder, self.with_context(cmc_core_workcenter=CORE_WORKCENTER))._create_or_update_analytic_entry()
        self.with_context(cmc_core_workcenter=CORE_WORKCENTER)._cmc_stamp_cost_object()
        self._cmc_sync_processing_pair()
        return res

    def action_cancel(self):
        return super(MrpWorkorder, self.with_context(cmc_core_workcenter=CORE_WORKCENTER)).action_cancel()

    def unlink(self):
        return super(MrpWorkorder, self.with_context(cmc_core_workcenter=CORE_WORKCENTER)).unlink()

    def _cmc_stamp_cost_object(self):
        """Workcenter (MOD) lines belong to the finished product of the order (AD-106)."""
        # why sudo: the operator timing the work order has no analytic/CMC rights
        # why center required: an MO without CMC center is outside CMC product costing, as for MP lines and the feeder
        orders = self.sudo().filtered(lambda wo: wo.wc_analytic_account_line_ids and wo.production_id.cmc_center_id)
        object_ids = orders.production_id._cmc_product_object_ids()
        for object_id, group in orders.grouped(lambda wo: object_ids[wo.production_id.id]).items():
            lines = group.wc_analytic_account_line_ids.filtered(lambda line: line.cmc_cost_object_id.id != object_id)
            if lines:
                lines.write({"cmc_cost_object_id": object_id})

    def _prepare_analytic_line_values(self, account_field_values, amount, unit_amount):
        # why the link at creation: a core line born in a closed month moves to the first open one instead of being refused
        # (AD-206), and the base knows from the start whether a pair replaces it
        vals = super()._prepare_analytic_line_values(account_field_values, amount, unit_amount)
        vals["cmc_wc_workorder_ids"] = [Command.link(self.id)]
        return vals

    def _create_or_update_analytic_entry_for_record(self, value, hours):
        """A core line without pair in a closed month is never rewritten: the difference is a new line, which AD-206 dates in
        the first open month (RN-107 of lot E4, DL-215)."""
        lines = self.wc_analytic_account_line_ids
        if self.cmc_has_pair or lines <= lines._cmc_open_lines():
            return super()._create_or_update_analytic_entry_for_record(value, hours)
        Line = self.env["account.analytic.line"].sudo()
        columns = Line._get_plan_fnames()
        # why a pass on no lines: it returns what each account should hold in total
        wanted = self.env["account.analytic.account"]._perform_analytic_distribution(
            self.workcenter_id.analytic_distribution, value, hours, Line.browse(), self,
        )
        booked = lines.grouped(lambda line: tuple(line[column].id for column in columns))
        currency, rounding = self.company_id.currency_id, self.env.ref("uom.product_uom_hour").rounding
        delta_vals = []
        for vals in wanted:
            group = booked.get(tuple(vals.get(column) or 0 for column in columns), Line.browse())
            delta, delta_hours = currency.round(vals["amount"] - sum(group.mapped("amount"))), vals["unit_amount"] - sum(group.mapped("unit_amount"))
            if not (currency.is_zero(delta) and float_is_zero(delta_hours, precision_rounding=rounding)):
                delta_vals.append({**vals, "amount": delta, "unit_amount": delta_hours})
        if delta_vals:
            self.sudo().wc_analytic_account_line_ids += Line.create(delta_vals)

    def _cmc_sync_processing_pair(self, at_done=False):
        """AD-204 / DL-215: align the zero-sum pair of each work order of a done MO with its core cost; idempotent, batched.

        The pair is posted once, at done (`at_done`) and only when both centres exist then: no late pair. A pair keeps its
        accounts, whatever the centres are today. The first leg is rewritten while its month is open; a change after the close
        is a delta pair dated at the MO, which AD-206 moves to the first open month."""
        # why sudo: the shop floor closing the order has no CdG rights; the pair is system data
        # why browse(ids): a lazy x2many prefetch (production.workorder_ids) would read the work orders one by one
        orders = self.sudo().browse(self.ids).filtered(
            lambda wo: wo.production_id.state == "done" and (wo.cmc_has_pair or wo.production_id.cmc_center_id)
        )
        if not orders:
            return
        Line = self.env["account.analytic.line"].sudo().with_context(cmc_run_state=CMC_RUN_STATE)
        internal, absorbed = Line._cmc_element_ref(INTERNAL_XMLID), Line._cmc_element_ref(ABSORBED_XMLID)
        hour = self.env.ref("uom.product_uom_hour")
        object_ids = orders.production_id._cmc_product_object_ids()
        found = Line.with_context(active_test=False).search([("cmc_workorder_id", "in", orders.ids)], order="id")
        current = found.grouped(lambda line: (line.cmc_workorder_id.id, line.cmc_cost_element_id.id))
        anomalies = self.env["cmc.operational.anomaly"].sudo().with_context(active_test=False).search([
            ("res_model", "=", "mrp.workorder"), ("res_id", "in", orders.ids), ("kind", "=", MISSING_CENTER),
        ]).grouped("res_id")
        plan, anomaly_vals, to_pair = [], [], self.browse()
        for wo in orders:
            production, paired = wo.production_id, wo.cmc_has_pair
            currency = wo.company_id.currency_id
            cost, hours = currency.round(wo._cal_cost()), wo.duration / 60.0
            day = (production.date_finished or fields.Datetime.now()).date()
            legs = current.get((wo.id, internal.id), Line.browse())
            anomaly = anomalies.get(wo.id, self.env["cmc.operational.anomaly"])
            # why the booked legs: a centre removed or changed later does not move the pair
            object_center = legs[:1].account_id or production.cmc_center_id
            workcenter_center = current.get((wo.id, absorbed.id), Line.browse())[:1].account_id or wo.workcenter_id.cmc_center_id
            # why no archive when the centre is set later: the anomaly stays in the queue, a person closes it (DL-215)
            if not paired and not workcenter_center and not legs and cost:
                message = self.env._(
                    "The work center %(workcenter)s has no cost center: %(hours)s hours not transferred",
                    workcenter=wo.workcenter_id.display_name, hours=formatLang(self.env, hours, digits=2),
                )
                vals = {"name": message, "quantity": hours, "amount": cost, "date": day, "active": True}
                if not anomaly:
                    vals.update({
                        "company_id": wo.company_id.id, "kind": MISSING_CENTER, "product_id": production.product_id.id,
                        "res_model": "mrp.workorder", "res_id": wo.id,
                    })
                    anomaly_vals.append(vals)
                elif any(anomaly[name] != value for name, value in vals.items()):
                    anomaly.write(vals)
            if not (paired or (at_done and workcenter_center and cost)):
                continue
            if not paired:
                to_pair |= wo
            common = {
                "name": "%s - %s" % (production.name, wo.display_name), "date": day, "company_id": wo.company_id.id,
                "product_uom_id": hour.id, "cmc_workorder_id": wo.id, "cmc_is_relocation": True,
                # why: without it the timesheet default looks the employee of the user up once per line
                "employee_id": False,
            }
            object_leg = {
                **common, "account_id": object_center.id, "cmc_cost_element_id": internal.id,
                "cmc_cost_object_id": object_ids[production.id], "cmc_behavior": "variable", "cmc_directness": "direct",
            }
            # why fixed: the relief of a work center is its machine cost; the behaviour of the object leg is the order's
            counter_leg = {**common, "account_id": workcenter_center.id, "cmc_cost_element_id": absorbed.id, "cmc_behavior": "fixed"}
            for leg, element, sign in ((object_leg, internal, -1), (counter_leg, absorbed, 1)):
                plan.append((leg, current.get((wo.id, element.id), Line.browse()), sign * cost, hours))
        self.env["cmc.operational.anomaly"].sudo().create(anomaly_vals)
        self._cmc_write_pairs(Line, plan)
        to_pair.write({"cmc_has_pair": True})

    def _cmc_write_pairs(self, Line, plan):
        """plan: (leg values, booked legs, wanted amount, wanted hours): create, rewrite in an open month, or add a delta."""
        first = Line.browse().union(*(booked[:1] for _vals, booked, _amount, _hours in plan))
        open_ids = set(first._cmc_open_lines().ids)
        create_vals, write_vals = [], []
        for vals, booked, amount, hours in plan:
            delta, delta_hours = amount - sum(booked.mapped("amount")), hours - sum(booked.mapped("unit_amount"))
            if not booked:
                create_vals.append({**vals, "amount": amount, "unit_amount": hours})
            elif not (booked.company_id.currency_id.is_zero(delta) and not delta_hours):
                if booked[0].id in open_ids:
                    write_vals.append((booked[0].id, {"amount": booked[0].amount + delta, "unit_amount": booked[0].unit_amount + delta_hours}))
                else:
                    create_vals.append({**vals, "amount": delta, "unit_amount": delta_hours})
        if write_vals:
            Line._cmc_write_batched(write_vals)
        if create_vals:
            Line.create(create_vals)
