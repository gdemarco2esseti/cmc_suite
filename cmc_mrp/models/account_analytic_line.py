from odoo import api, fields, models
from odoo.fields import Domain

from odoo.addons.cmc_base.models.account_analytic_line import CMC_AUTO

MOD_XMLID = "cmc_base.cmc_element_mod"
# why a sentinel: core books, rewrites and deletes its work-centre lines as the shop floor works, possibly in a closed month;
# they are no figure of the suite (AD-204), so the closed-month guard does not apply to what runs under it
CORE_WORKCENTER = object()


class AccountAnalyticLine(models.Model):
    _inherit = "account.analytic.line"

    cmc_mrp_move_id = fields.Many2one(
        "stock.move",
        string="CMC Consumption Move",
        index="btree_not_null",
        ondelete="set null",  # never destroy an accounting-derived line we merely adopted
        copy=False,
        help="Manufacturing consumption move this management-control material "
        "cost line was posted from (or adopted for); the link is what prevents "
        "double imputation.",
    )

    cmc_workorder_id = fields.Many2one(
        "mrp.workorder", string="CMC Work Order", index="btree_not_null", ondelete="restrict", readonly=True, copy=False,
        help="Work order whose processing this system leg transfers (FS-0108).",
    )
    # why the inverse of the core relation: the core work-centre lines are told apart by it, in a domain
    cmc_wc_workorder_ids = fields.Many2many(
        "mrp.workorder", "mrp_workorder_wc_analytic_rel", "account_analytic_line_id", "mrp_workorder_id",
        string="Core Work Orders", copy=False, readonly=True,
        # why: the cost base is read by users with no right on work orders (cockpit, reports); the domain on it is a plain "any"
        bypass_search_access=True,
    )

    @api.model_create_multi
    def create(self, vals_list):
        # why here: the twin must be excluded BEFORE the classification that
        # runs at the end of create, and core rebuilds analytic lines in many
        # places (repost, distribution edit, reversal); the journal item is the
        # one record that survives all of them.
        item_ids = {vals["move_line_id"] for vals in vals_list if vals.get("move_line_id")}
        # why sudo: read of a CMC flag by whoever posts the entry
        excluded = set(
            self.env["account.move.line"].sudo().browse(item_ids).filtered("cmc_excluded").ids
        )
        if not excluded:
            return super().create(vals_list)
        twin_pos = [i for i, vals in enumerate(vals_list) if vals.get("move_line_id") in excluded]
        plain_pos = [i for i in range(len(vals_list)) if i not in set(twin_pos)]
        # only the twins take the superuser shortcut; the caller's other lines
        # are created as the caller, with every check
        plain = super().create([vals_list[i] for i in plain_pos]) if plain_pos else self.browse()
        twin_vals = [
            dict({k: v for k, v in vals_list[i].items() if k != "cmc_bridge_source"},
                 cmc_excluded=True, cmc_directness="indirect")
            for i in twin_pos
        ]
        # why sudo: cmc_excluded is superuser-only; the value is derived from
        # the journal item, never taken from the caller. The caller's own create
        # rights are checked before (ACL) and on the records created (rules):
        # the shortcut must not let a user create lines they could not create.
        self.check_access("create")
        # CMC_AUTO: the system values above are no manual classification
        twins = super(AccountAnalyticLine, self.sudo().with_context(cmc_auto_classify=CMC_AUTO)).create(twin_vals).with_env(self.env)
        twins.check_access("create")
        ids = [None] * len(vals_list)
        for pos, record in zip(plain_pos, plain):
            ids[pos] = record.id
        for pos, record in zip(twin_pos, twins):
            ids[pos] = record.id
        return self.browse(ids)

    @api.model
    def _cmc_classify_trigger_fields(self):
        # M60: directness depends on the cost object, which the work order stamps after the line is created
        return super()._cmc_classify_trigger_fields() | {"category", "cmc_cost_object_id"}

    def _cmc_is_mrp_labour(self):
        """A native manufacturing-order LABOR line.

        ``category == 'manufacturing_order'`` alone is not a labor test: with
        ``project_mrp_account`` installed, the raw-material consumption moves of
        an MO get the very same category
        (project_mrp_account/models/stock_move.py:17). Keying on the category
        alone books MATERIALS as direct LABOR -- the prime cost would be right
        in total and wrong in every one of its two components.

        What actually separates the two is the unit: ``mrp_account`` always
        books workcenter time in hours (mrp_account/models/mrp_workorder.py:35),
        while a consumption line is always booked in the product's own unit.
        """
        self.ensure_one()
        if self.category != "manufacturing_order":
            return False
        if not self.product_uom_id:
            # core always stamps the product's unit on a consumption line, so a
            # unit-less manufacturing line cannot be material.
            return True
        # same reference mrp_account itself uses to stamp the unit
        return self.product_uom_id == self.env.ref("uom.product_uom_hour")

    def _cmc_is_mrp_direct_labour(self):
        # M60/M90: labour is direct only with a cost object on a productive center (shared K12 rule);
        # a unit-less line is a hand-built one (no workcenter time) and keeps the plain labour profile
        return self._cmc_is_mrp_labour() and (not self.product_uom_id or self._cmc_is_direct_labour())

    @api.model
    def _cmc_bridge_profiles(self):
        # labour (MOD) booked by mrp_account on workcenter time: direct when the K12 predicate holds, else indirect
        return super()._cmc_bridge_profiles() + [
            {"key": "mrp_labour", "match": "_cmc_is_mrp_direct_labour", "element": MOD_XMLID, "behavior": "variable", "directness": "direct"},
            {"key": "mrp_labour_indirect", "match": "_cmc_is_mrp_labour", "element": MOD_XMLID, "behavior": "variable", "directness": "indirect"},
        ]

    @api.model
    def _cmc_relocation_link_fields(self):
        return (*super()._cmc_relocation_link_fields(), "cmc_workorder_id")

    @api.model
    def _cmc_operational_link_fields(self):
        return (*super()._cmc_operational_link_fields(), "cmc_workorder_id", "cmc_wc_workorder_ids")

    @api.model
    def _cmc_transfer_leg_domain(self):
        return Domain(super()._cmc_transfer_leg_domain()) | Domain("cmc_workorder_id", "!=", False)

    @api.model
    def _cmc_replaced_by_pair_domain(self):
        # why: AD-204 / DL-213, a core work-centre line is replaced by the pair of its work order only when the pair exists,
        # i.e. the work centre and the order have a CdG centre (stored flag of the order); otherwise it stays in the base.
        # One NOT EXISTS, whatever the lines
        return Domain("cmc_wc_workorder_ids", "any", [("cmc_has_pair", "=", True)])

    @api.model
    def _cmc_cost_base_domain(self):
        return super()._cmc_cost_base_domain() + list(~Domain(self._cmc_replaced_by_pair_domain()))

    def _cmc_unpaired(self):
        """Without the core work-centre lines a pair replaces: those are no figure of the suite and are the only lines the
        closed-month guard lets core handle (AD-204, DL-215)."""
        if self.env.context.get("cmc_core_workcenter") is not CORE_WORKCENTER:
            return self
        # why sudo: the operator timing the work order reads the flag, not the order
        return self.filtered(lambda line: not line.sudo().cmc_wc_workorder_ids.filtered("cmc_has_pair"))

    def _cmc_period_keys(self, day=None):
        return super(AccountAnalyticLine, self._cmc_unpaired())._cmc_period_keys(day)

    def _cmc_shift_late_lines(self):
        super(AccountAnalyticLine, self._cmc_unpaired())._cmc_shift_late_lines()

    def unlink(self):
        # why kept: core deletes its line when the order is cancelled; a line of a closed month stays (AD-206), the shop floor is never refused
        if self.env.context.get("cmc_core_workcenter") is CORE_WORKCENTER:
            unpaired = self._cmc_unpaired()
            self -= unpaired - unpaired._cmc_open_lines()
        return super().unlink()

    @api.model
    def _cmc_source_fields(self):
        return (*super()._cmc_source_fields(), "cmc_mrp_move_id")
