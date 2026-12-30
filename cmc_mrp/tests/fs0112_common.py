"""Shared fixture of the FS-0112 tests of cmc_mrp: materials at 20.00, work centers at 100.00 per hour, a project of the MO."""

from contextlib import nullcontext
from datetime import date, datetime, time

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time

from odoo import Command
from odoo.fields import Domain

from .e5_common import NO_LIMIT, E5Common

OCT = date(2026, 10, 1)
OCT_20 = date(2026, 10, 20)
OCT_END = date(2026, 10, 31)
NOV = date(2026, 11, 1)
# what a closed month freezes on a line
FROZEN = ["amount", "unit_amount", "date", "account_id", "cmc_competence_date", "cmc_cost_element_id", "cmc_cost_object_id", "cmc_behavior", "cmc_directness"]


class Fs0112MrpCommon(E5Common):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.next_month = cls.month + relativedelta(months=1)
        category = cls.env["product.category"].sudo().create({"name": "FS0112 components"})
        category.with_company(cls.company).write({"property_cost_method": "standard", "property_valuation": "periodic"})
        cls.material = cls.env["product.product"].sudo().create(
            {"name": "FS0112 material", "is_storable": True, "categ_id": category.id}
        )
        cls.material.with_company(cls.company).standard_price = 20.0
        # why _update_available_quantity: on-hand stock without a stock move, so without any cost
        cls.env["stock.quant"].sudo()._update_available_quantity(cls.material, cls.warehouse.lot_stock_id, 1000.0)
        # no CdG center on the work center: no pair, the core line is the cost (DL-213)
        cls.wc_plain = cls.env["mrp.workcenter"].sudo().create({
            "name": "FS0112 plain", "costs_hour": 100.0, "company_id": cls.company.id, "analytic_distribution": {str(cls.man.id): 100},
        })
        cls.wc_bare = cls.env["mrp.workcenter"].sudo().create(
            {"name": "FS0112 without distribution", "costs_hour": 100.0, "company_id": cls.company.id}
        )

    # ---- helpers ------------------------------------------------------------------------------------------------------

    def _close_month(self, month):
        return self._close(month, threshold=NO_LIMIT)

    def _material_mo(self, qty=1.0):
        """A confirmed MO for MON that consumes 25 pieces at 20.00: 500.00 of materials."""
        bom = self.env["mrp.bom"].sudo().create({
            "product_tmpl_id": self.p1.product_tmpl_id.id, "product_qty": 1.0, "company_id": self.company.id,
            "bom_line_ids": [Command.create({"product_id": self.material.id, "product_qty": 25.0})],
        })
        mo = self.env["mrp.production"].with_user(self.production_user).create(
            {"product_id": self.p1.id, "product_qty": qty, "bom_id": bom.id, "company_id": self.company.id}
        )
        # why sudo: the center of the MO is CdG configuration
        mo.sudo().cmc_center_id = self.mon
        mo.action_confirm()
        return mo

    def _consume(self, mo):
        production = mo.with_user(self.production_user)
        production.qty_producing = 1.0
        for move in production.move_raw_ids:
            move.quantity = move.product_uom_qty
            move.picked = True

    def _finish(self, mo, day=None):
        """The operator closes the order, now or at noon of `day`: the costs are of the day of the closing (DL-551)."""
        # why noon: near midnight the UTC date and the date of the user differ
        with freeze_time(datetime.combine(day, time(12))) if day else nullcontext():
            mo.with_user(self.production_user).with_context(skip_consumption=True).button_mark_done()
        self.env.flush_all()
        mo.invalidate_recordset()
        self.assertEqual(mo.state, "done", "precondition: the MO is done")

    def _correct_material(self, mo, qty):
        mo.move_raw_ids.with_user(self.production_user).quantity = qty
        self.env.flush_all()
        self.assertAlmostEqual(mo.move_raw_ids.sudo().value, qty * 20.0, places=2, msg="precondition: the value of the move follows")

    def _account_lines(self, account, **domain):
        """The lines on `account`, whichever field links them to their document."""
        return self.env["account.analytic.line"].sudo().search(
            [("account_id", "=", account.id)] + [(fname, "=", value) for fname, value in domain.items()], order="date, id",
        )

    def _material_lines(self):
        return self._account_lines(self.mon, product_id=self.material.id)

    def _cost_base(self, month):
        """{(account, amount, date)} of every line of the company in the cost base of `month`, sorted."""
        AL = self.env["account.analytic.line"].sudo()
        lines = AL.search(
            Domain(AL._cmc_cost_base_domain()) & Domain("company_id", "=", self.company.id)
            & Domain("date", ">=", month) & Domain("date", "<", month + relativedelta(months=1))
        )
        return sorted((line.account_id.code, line.amount, line.date) for line in lines)

    def _project(self, account):
        module = self.env["ir.module.module"].sudo().search([("name", "=", "project_mrp_account"), ("state", "=", "installed")])
        if not module:
            self.skipTest("project_mrp_account is not installed: core books nothing on the project of an MO")
        return self.env["project.project"].sudo().create(
            {"name": "FS0112 project", "account_id": account.id, "company_id": self.company.id}
        )

    def _project_workorder(self, workcenter):
        """A work order of an MO of the project C-101, 60 minutes logged by the operator at 100.00 per hour."""
        project = self._project(self.c101)
        mo = self._mo([(workcenter, 60.0)], center=False)
        mo.sudo().project_id = project
        workorder = mo.workorder_ids.with_user(self.production_user)
        workorder.duration = 60.0
        self.env.flush_all()
        return workorder

    def _month_lines(self, month):
        """Every line of the company in `month`, in the cost base or not."""
        return self.env["account.analytic.line"].sudo().search([
            ("company_id", "=", self.company.id), ("date", ">=", month), ("date", "<", month + relativedelta(months=1)),
        ], order="id")
