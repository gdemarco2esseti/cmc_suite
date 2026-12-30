import logging

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.cmc_base.models.account_analytic_line import CMC_AUTO
from odoo.addons.cmc_base.models.cmc_utils import company_day

_logger = logging.getLogger(__name__)

MP_XMLID = "cmc_base.cmc_element_mp"


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    cmc_center_id = fields.Many2one(
        "account.analytic.account",
        string="CMC Cost Center",
        index="btree_not_null",
        check_company=True,
        domain="['&', ('company_id', 'in', [False, company_id]),"
        " '|', ('cmc_center_type', '!=', False), ('cmc_is_period', '=', True)]",
        help="Cost center that absorbs the direct material (MP) cost of this "
        "manufacturing order in management control. Must belong to the root "
        "analytic plan and to the company of the order.",
    )

    # why: the materials stay on the center that first bore them, whatever `cmc_center_id` says later (RN-141)
    cmc_booked_center_id = fields.Many2one(
        "account.analytic.account", string="CMC Booked Cost Center", readonly=True, copy=False,
    )

    @api.constrains("cmc_center_id", "company_id")
    def _check_cmc_center_id(self):
        """Explicit company + plan check on the cost center.

        ``mrp.production`` does not declare ``_check_company_auto``, so the
        ``check_company=True`` above is inert on its own, and the cost lines are
        posted through ``sudo()`` so the analytic record rule never gets a
        chance to block a cross-company center either. Enforcing it here is the
        only thing standing between a mis-typed center and cross-company cost
        leakage. The analytic-plan check lives here too: it is a CONTROLLING
        misconfiguration, it must surface when the controller sets the center,
        not in the face of a shop-floor operator closing the order.
        """
        for production in self:
            center = production.cmc_center_id
            if not center:
                continue
            if center.company_id and center.company_id != production.company_id:
                raise ValidationError(self.env._(
                    "CMC cost center %(center)s belongs to company "
                    "%(center_company)s and cannot absorb the cost of a "
                    "manufacturing order of %(company)s.",
                    center=center.display_name,
                    center_company=center.company_id.display_name,
                    company=production.company_id.display_name,
                ))
            if center.plan_id._column_name() != "account_id":
                raise ValidationError(self.env._(
                    "CMC cost center %(center)s must belong to the root "
                    "analytic plan to absorb manufacturing cost.",
                    center=center.display_name,
                ))

    def _post_inventory(self, cancel_backorder=False):
        closing = self.filtered(lambda mo: mo.state != "done")
        res = super()._post_inventory(cancel_backorder=cancel_backorder)
        done = self.filtered(lambda mo: mo.state == "done")
        # why: core writes the closing only after the inventory; until then `date_finished` is the planned end
        (closing & done).write({"date_finished": fields.Datetime.now()})
        done._cmc_create_material_lines()
        done.workorder_ids._cmc_sync_processing_pair(at_done=True)
        return res

    def _post_labour(self):
        res = super()._post_labour()
        # why sudo: the shop-floor user closing the order has no CMC/analytic
        # rights; only CMC metadata is written. Core posts the entry (creating
        # its analytic lines, auto-classified on the way) and links the times
        # only afterwards, so the entry is flagged here, entry-wide (expense AND
        # WIP side): the flag on the journal items re-excludes the lines core
        # rebuilds later, the twins already created are excluded and wiped now.
        items = (
            self.sudo()
            .workorder_ids.time_ids.account_move_line_id.move_id.line_ids
        )
        items.filtered(lambda item: not item.cmc_excluded).write({"cmc_excluded": True})
        twins = items.analytic_line_ids.filtered(lambda line: not line.cmc_excluded)
        if twins:
            twins.with_context(cmc_auto_classify=CMC_AUTO).write({
                "cmc_excluded": True,
                "cmc_behavior": False,
                "cmc_cost_element_id": False,
                "cmc_directness": "indirect",
                "cmc_classified_manually": False,
                "cmc_bridge_source": False,
            })
        return res

    def _cmc_cost_days(self):
        """{production id: day of its costs}: the last end among its work orders done, else its closing (DL-551, DL-552).

        Core dates the order at the end of the last work order of the list only: with that one cancelled, or ended before the
        others, `date_finished` is the planned end or the wrong one until the closing. Never past the closing: the calendar can
        move the end of a work order already done."""
        ends = dict(self.env["mrp.workorder"]._read_group(
            [("production_id", "in", self.ids), ("state", "=", "done")], ["production_id"], ["date_finished:max"],
        ))
        return {mo.id: company_day(mo.company_id, min(ends.get(mo) or mo.date_finished, mo.date_finished)) for mo in self}

    def _cmc_create_material_lines(self):
        """Align the direct material (MP) cost of each consumed move of the orders with its value, on the MO cost center.

        The lines of a move are the ones linked by ``cmc_mrp_move_id`` and the ones core booked on that center
        (``_create_analytic_move``, e.g. with a project): the latter are classified and adopted while their month is open,
        never duplicated. Batched, idempotent, in sudo, never blocking the shop floor (FS-0112).
        """
        # why sudo: a shop-floor user closing an order has no rights on analytic lines; the lines are system-derived
        productions = self.sudo().browse(self.ids)
        # why one recordset: the moves of all the orders are read together
        moves = productions._cmc_material_moves().filtered(lambda move: move.state == "done")
        if not moves:
            return True
        AL = self.env["account.analytic.line"].sudo()
        mp = AL._cmc_element_ref(MP_XMLID)
        booked_lines = AL.search([("cmc_mrp_move_id", "in", moves.ids)], order="id")
        booked = booked_lines.grouped("cmc_mrp_move_id")
        # why: orders booked before the center was remembered have it on their lines
        line_centers = {}
        for line in booked_lines:
            move = line.cmc_mrp_move_id
            line_centers.setdefault((move.unbuild_id.mo_id or move.raw_material_production_id).id, line.cmc_center_id)
        open_ids = set(moves.analytic_account_line_ids._cmc_open_lines().ids)
        object_ids = productions._cmc_product_object_ids()
        cost_days = productions._cmc_cost_days()
        plan, adopted, first_bookings = [], [], {}
        for move in moves:
            # M89: the components an unbuild gave back leave the cost, opposite to the consumption
            unbuilt = bool(move.unbuild_id)
            production = move.unbuild_id.mo_id if unbuilt else move.raw_material_production_id
            lines = booked.get(move, AL)
            center = production.cmc_booked_center_id or line_centers.get(production.id) or production.cmc_center_id
            if not center:
                continue
            if not lines and center.plan_id._column_name() != "account_id":
                # a constraint already refuses this at configuration time; if a legacy record slipped through, do not block
                _logger.warning(
                    "CMC: manufacturing order %s points at cost center %s, which is not on the root analytic plan: "
                    "no material cost booked.", production.name, center.display_name,
                )
                continue
            value = -abs(move.value) if unbuilt else move.value
            core_lines = move.analytic_account_line_ids.filtered(lambda line: line.cmc_center_id == center)
            if not (lines or core_lines) and production.company_id.currency_id.is_zero(value):
                continue
            if not production.cmc_booked_center_id:
                # why also with core lines of a closed month only: they are not adopted, nothing else records the center
                first_bookings[production.id] = center.id
            adopted += [
                (line.id, {**self._cmc_adopt_vals(line, move, mp), "cmc_cost_object_id": object_ids[production.id]})
                for line in core_lines - lines if line.id in open_ids
            ]
            # why not today: a correction made later belongs to the day of the other costs of the order
            day = company_day(production.company_id, move.date) if unbuilt else cost_days[production.id]
            quantity = move._get_valued_qty()
            # the natural SVL sign: a return credits the material cost
            plan.append((lines | core_lines, -value, -quantity if unbuilt else quantity, {
                "name": move.product_id.display_name or production.name, "account_id": center.id,
                "company_id": production.company_id.id, "date": day, "product_id": move.product_id.id, "ref": production.name,
                "cmc_mrp_move_id": move.id, "cmc_cost_object_id": object_ids[production.id],
                "cmc_cost_element_id": mp.id if mp else False, "cmc_behavior": "variable", "cmc_directness": "direct",
            }))
        if adopted:
            AL._cmc_write_batched(adopted)
        AL._cmc_settle(plan, rewrite=True)
        for center_id in set(first_bookings.values()):
            productions.browse([mo_id for mo_id, booked_id in first_bookings.items() if booked_id == center_id]).write(
                {"cmc_booked_center_id": center_id}
            )
        return True

    def _cmc_material_moves(self):
        """Consumed components plus the components an unbuild gave back (M89)."""
        return self.move_raw_ids | self.unbuild_ids.produce_line_ids

    def _cmc_product_object_ids(self):
        """{production id: cost object id} of the finished product, in the MO company (AD-106)."""
        Object = self.env["cmc.cost.object"]
        result = {}
        for company, productions in self.grouped("company_id").items():
            objects = Object._cmc_ensure_objects(productions.product_id, company=company)
            by_product = dict(zip(productions.product_id.ids, objects.ids))
            result.update({mo.id: by_product[mo.product_id.id] for mo in productions})
        return result

    @api.model
    def _cmc_adopt_vals(self, line, move, element):
        """Classification to stamp on a core-created analytic line we adopt."""
        vals = {"cmc_mrp_move_id": move.id}
        if line.cmc_classified_manually:
            return vals
        # the forced classification below is no bridge profile's to withdraw
        vals["cmc_bridge_source"] = False
        # the element is FORCED, not filled: the line is a raw-material
        # consumption whatever the account mapping or a rule may have guessed.
        if element:
            vals["cmc_cost_element_id"] = element.id
        current = {
            "cmc_behavior": line.cmc_behavior or False,
            "cmc_directness": line.cmc_directness or False,
            "cmc_cost_element_id": line.cmc_cost_element_id.id,
        }
        filled = dict(current)
        line._cmc_fill(filled, "variable", "direct", False)
        vals.update({fname: value for fname, value in filled.items() if value != current[fname]})
        return vals
