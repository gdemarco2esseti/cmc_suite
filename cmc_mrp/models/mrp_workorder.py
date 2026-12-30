from odoo import Command, fields, models
from odoo.tools import float_is_zero
from odoo.tools.misc import formatLang

from odoo.addons.cmc_base.models.account_analytic_line import CMC_AUTO, CMC_GL_DETACH
from odoo.addons.cmc_base.models.cmc_control_period import CmcOperational
from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .mrp_production import company_day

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
        # why: core books and rewrites its lines on every duration change, in a closed month too (FS-0112)
        workorders = CmcOperational.on(self)
        res = super(MrpWorkorder, workorders)._create_or_update_analytic_entry()
        workorders._cmc_stamp_cost_object()
        self._cmc_sync_processing_pair()
        return res

    def _prepare_analytic_line_values(self, account_field_values, amount, unit_amount):
        # why: core gives its line no date, so it would take the day of whoever logs the time (DL-546); the lines of the
        # project and, in Enterprise, of the employee come from here too
        # why sudo: the operator may not read the calendar of the company
        return {
            **super()._prepare_analytic_line_values(account_field_values, amount, unit_amount),
            "date": company_day(self.sudo().company_id),
        }

    def _cmc_stop_timers(self):
        # why before core deletes the lines: a timer stopped afterwards books the hours again
        self.end_all()
        self.mapped("duration")

    def action_cancel(self):
        self._cmc_stop_timers()
        return super(MrpWorkorder, CmcOperational.on(self)).action_cancel()

    def unlink(self):
        self._cmc_stop_timers()
        return super(MrpWorkorder, CmcOperational.on(self)).unlink()

    def _cmc_stamp_cost_object(self):
        """Workcenter (MOD) lines belong to the finished product of the order (AD-106)."""
        # why sudo: the operator timing the work order has no analytic/CMC rights
        # why center required: an MO without CMC center is outside CMC product costing, as for MP lines and the feeder
        orders = self.sudo().filtered(lambda wo: wo.wc_analytic_account_line_ids and wo.production_id.cmc_center_id)
        object_ids = orders.production_id._cmc_product_object_ids()
        for object_id, group in orders.grouped(lambda wo: object_ids[wo.production_id.id]).items():
            lines = group.wc_analytic_account_line_ids.filtered(lambda line: line.cmc_cost_object_id.id != object_id)._cmc_open_lines()
            if lines:
                lines.write({"cmc_cost_object_id": object_id})

    def _cmc_release_closed_lines(self):
        """DL-229: the pair is born after the month of the hours was closed. The closed line leaves the work order, so it stays
        in the base of its month; in the first open month an opposite line (in the base) and a replacement (linked, so out of
        the base) take its place, and the lines of the order still add up to its cost."""
        # why sudo: the shop floor closing the order has no CdG rights; the lines are system data
        orders = CmcOperational.on(self.sudo())
        linked = orders.wc_analytic_account_line_ids | orders.mo_analytic_account_line_ids
        closed = linked - linked._cmc_open_lines()
        if not closed:
            return
        Line = closed.browse()
        links = Line._cmc_operational_link_fields()
        vals_list = []
        for line in closed:
            opposite = line._cmc_difference_vals(-line.amount, -line.unit_amount)
            vals_list.append({fname: value for fname, value in opposite.items() if fname not in links})
            vals_list.append(line._cmc_difference_vals(line.amount, line.unit_amount))
        created = Line.with_context(cmc_auto_classify=CMC_AUTO).create(vals_list)
        for order in orders:
            # why from the work order side: the closed line itself is not written
            order.write({
                fname: [Command.unlink(line.id) for line in order[fname] & closed]
                for fname in ("wc_analytic_account_line_ids", "mo_analytic_account_line_ids")
            })
        for line, opposite in zip(closed, created[::2], strict=True):
            line.with_context(cmc_gl_detach=CMC_GL_DETACH).write({"cmc_reversal_id": opposite.id})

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
            day = company_day(production.company_id, production.date_finished)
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
            }
            object_leg = {
                **common, "account_id": object_center.id, "cmc_cost_element_id": internal.id,
                "cmc_cost_object_id": object_ids[production.id], "cmc_behavior": "variable", "cmc_directness": "direct",
            }
            # why fixed: the relief of a work center is its machine cost; the behaviour of the object leg is the order's
            counter_leg = {**common, "account_id": workcenter_center.id, "cmc_cost_element_id": absorbed.id, "cmc_behavior": "fixed"}
            for leg, element, sign in ((object_leg, internal, -1), (counter_leg, absorbed, 1)):
                plan.append((current.get((wo.id, element.id), Line.browse()), sign * cost, hours, leg))
        self.env["cmc.operational.anomaly"].sudo().create(anomaly_vals)
        to_pair._cmc_release_closed_lines()
        Line._cmc_settle(plan, rewrite=True)
        to_pair.write({"cmc_has_pair": True})
