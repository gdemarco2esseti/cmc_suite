"""Shared fixture of the lot E5 tests (FS-0108 work orders as zero-sum transfers, FS-0110 row L and QC-05; AD-202..AD-206).

Contract: docs/plans/2026-12-21-lotto-E5-contract.md. On top of ``F201bCommon`` («Alfa Meccanica», centres MON, MAN, ...):

- the production centre PRD (where the MO cost lands, ``mrp.production.cmc_center_id``);
- the work centres of FS-0108 §7: «Linea montaggio» 45.00 €/h (core distribution on MON, so core books its own line too) and
  «Collaudo» 30.00 €/h (no cost centre, AC-03);
- consumable products at cost 0: the only money of an MO is its processing;
- the actors of FS-0108 §3 without any CdG group: a Production user (``mrp.group_mrp_user``) and a Production manager.

``setUpClass`` uses core fields only; what the contract adds (work-centre cost centre) is written in ``setUp`` through
``_e5_configure``, so each test goes red on its own.
"""

from odoo import Command, fields
from odoo.fields import Domain
from odoo.tests.common import new_test_user

from odoo.addons.cmc_account.tests.f2_01b_common import F201bCommon
from odoo.addons.cmc_base.models.cmc_utils import month_end, month_start

NO_LIMIT = 1e9
INTERNAL_XMLID = "cmc_mrp.cmc_element_internal_processing"
ABSORBED_XMLID = "cmc_mrp.cmc_element_absorbed_processing"
MACHINE_HOURS_XMLID = "cmc_mrp.cmc_measure_machine_hours"


class E5Common(F201bCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # why one timezone: near midnight the day of the test user and the one of the company would differ
        cls.env = cls.env(context={**cls.env.context, "tz": "Europe/Rome"})
        cls.company.resource_calendar_id.tz = "Europe/Rome"
        cls.today = fields.Date.context_today(cls.env["res.users"])
        cls.month = month_start(cls.today)
        cls.month_end = month_end(cls.today)
        cls.prd = cls.env["account.analytic.account"].create({
            "name": "E5 Produzione", "code": "PRD", "plan_id": cls.plan.id, "cmc_center_type": "final",
            "company_id": cls.company.id,
        })
        cls.warehouse = cls._e5_warehouse(cls.company)
        Workcenter = cls.env["mrp.workcenter"].sudo()
        cls.wc_line = Workcenter.create({
            "name": "Linea montaggio", "costs_hour": 45.0, "company_id": cls.company.id,
            # core books its own work-centre line on MON (mrp_account _create_or_update_analytic_entry)
            "analytic_distribution": {str(cls.mon.id): 100},
        })
        cls.wc_test = Workcenter.create({"name": "Collaudo", "costs_hour": 30.0, "company_id": cls.company.id})
        Product = cls.env["product.product"].sudo()
        cls.p1 = Product.create({"name": "E5 Valvola P1", "default_code": "E5P1", "type": "consu"})
        cls.comp = Product.create({"name": "E5 Componente", "default_code": "E5C1", "type": "consu"})
        common = {"company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)]}
        cls.production_user = new_test_user(
            cls.env, login="e5_production", name="E5 Responsabile produzione", groups="base.group_user,mrp.group_mrp_user", **common,
        )
        cls.production_manager = new_test_user(
            cls.env, login="e5_production_manager", name="E5 Capo produzione", groups="base.group_user,mrp.group_mrp_manager",
            **common,
        )

    def setUp(self):
        super().setUp()
        self._e5_configure()

    def _e5_configure(self):
        """The CdG configuration of FS-0108 §5.2 (contract §1): «Linea montaggio» relieves MON."""
        self.wc_line.sudo().cmc_center_id = self.mon

    # ---- fixtures -----------------------------------------------------------------------------------------------------

    @classmethod
    def _e5_warehouse(cls, company):
        Warehouse = cls.env["stock.warehouse"].sudo()
        return Warehouse.search([("company_id", "=", company.id)], limit=1) or Warehouse.create(
            {"name": "E5 %s" % company.name, "code": "E5W%s" % company.id, "company_id": company.id}
        )

    def _bom(self, operations, company=None):
        """A BoM of P1 with one operation per (work centre, expected minutes)."""
        return self.env["mrp.bom"].sudo().create({
            "product_tmpl_id": self.p1.product_tmpl_id.id, "product_qty": 1.0, "type": "normal",
            "company_id": (company or self.company).id,
            "bom_line_ids": [Command.create({"product_id": self.comp.id, "product_qty": 1.0})],
            "operation_ids": [
                Command.create({"name": "E5 op %s" % index, "workcenter_id": workcenter.id, "time_cycle_manual": minutes})
                for index, (workcenter, minutes) in enumerate(operations)
            ],
        })

    def _mo(self, operations, center=None, user=None, company=None):
        """A confirmed MO of P1 created by the Production user; `center` = the CdG centre of the MO (PRD unless False)."""
        user = user or self.production_user
        bom = self._bom(operations, company=company)
        mo = self.env["mrp.production"].with_user(user).create({
            "product_id": self.p1.id, "product_qty": 1.0, "bom_id": bom.id, "company_id": (company or self.company).id,
        })
        if center is not False:
            # why sudo: the MO centre is CdG configuration, not the shop floor's (existing field of cmc_mrp)
            mo.sudo().cmc_center_id = center or self.prd
        mo.action_confirm()
        self.assertEqual(len(mo.workorder_ids), len(operations), "precondition: one work order per operation")
        return mo

    def _complete(self, mo, minutes, user=None):
        """What the Production user does: log `minutes` [one per work order, in operation order], consume, mark done."""
        production = mo.with_user(user or self.production_user)
        for workorder, duration in zip(production.workorder_ids.sorted("id"), minutes, strict=True):
            workorder.duration = duration
        production.qty_producing = 1.0
        for move in production.move_raw_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        production.with_context(skip_consumption=True).button_mark_done()
        mo.invalidate_recordset()
        self.assertEqual(mo.state, "done", "precondition: the MO is done")
        return mo

    def _done_mo(self, operations, minutes, **kwargs):
        user = kwargs.pop("user", None)
        return self._complete(self._mo(operations, user=user, **kwargs), minutes, user=user)

    def _day(self, mo):
        """The day `mo` was done, for the company."""
        return fields.Date.context_today(self.env["res.users"], mo.date_finished)

    # ---- readers ------------------------------------------------------------------------------------------------------

    def _legs(self, workorders):
        """The suite legs of `workorders`, object leg (cost, negative) first (sudo: checked as stored)."""
        AL = self.env["account.analytic.line"]
        self.assertIn("cmc_workorder_id", AL._fields, "contract §2: account.analytic.line.cmc_workorder_id")
        return AL.sudo().search([("cmc_workorder_id", "in", workorders.ids)], order="date, amount, id")

    def _ref(self, xmlid):
        record = self.env.ref(xmlid, raise_if_not_found=False)
        self.assertTrue(record, "contract: %s is declared" % xmlid)
        return record

    def _anomalies(self, workorders):
        return self.env["cmc.operational.anomaly"].sudo().with_context(active_test=False).search([
            ("res_model", "=", "mrp.workorder"), ("res_id", "in", workorders.ids),
        ])

    def _in_cost_base(self, lines):
        AL = self.env["account.analytic.line"].sudo()
        return AL.search(Domain(AL._cmc_cost_base_domain()) & Domain("id", "in", lines.ids))
