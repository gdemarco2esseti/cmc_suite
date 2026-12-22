"""Lot E5 across the bridges: row L and QC-05 count the labour transfers AND the work orders (FS-0110 row L «manodopera ±…,
lavorazioni ±540,00 … 0,00», QC-05 «Trasferimenti di manodopera e lavorazioni a somma zero»; AD-202, AD-203).

Contract: docs/plans/2026-12-21-lotto-E5-contract.md §4, §5. cmc_hr_timesheet and cmc_mrp do not depend on each other: only the
suite sees both. Both legs come from their real producers (``cmc.labour.transfer.action_compute``, the MO done by the Production
user); only the orphan legs of the blocking case are hand-built, on purpose.
"""

from odoo.fields import Domain
from odoo.tests.common import tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE
from odoo.addons.cmc_mrp.tests.e5_common import E5Common


@tagged("post_install", "-at_install")
class TestE5AllTransfers(E5Common):
    def _labour_transfer(self):
        """FS-0107: 2 hours of an employee of MAN (30.00 €/h) on the job C-101, transferred for the month."""
        # why sudo: HR and project configuration, not the subject of these tests
        self.company.sudo().cmc_labour_rate_mode = "employee"
        employee = self.env["hr.employee"].sudo().create({"name": "E5 Mario", "hourly_cost": 30.0, "company_id": self.company.id})
        employee.cmc_center_id = self.man
        project = self.env["project.project"].sudo().create({
            "name": "E5 Commessa C-101", "account_id": self.c101.id, "cmc_timesheet_usage": "job", "company_id": self.company.id,
        })
        AL = self.env["account.analytic.line"].sudo()
        # the gross cost of MAN, so the relief has something to relieve
        AL.create({"name": "E5 paghe", "date": self.today, "amount": -1000.0, "account_id": self.man.id, "cmc_behavior": "fixed",
                   "company_id": self.company.id})
        AL.create({"name": "work", "project_id": project.id, "employee_id": employee.id, "unit_amount": 2.0, "date": self.today})
        run = self.env["cmc.labour.transfer"].sudo().create(
            {"name": "E5 manodopera", "company_id": self.company.id, "date_from": self.month, "date_to": self.month_end}
        )
        run.action_compute()
        self.assertTrue(run.posted_line_ids, "precondition: the labour transfer posted its legs")
        return run

    def _statement_l(self):
        statement = self.env["cmc.coge.statement"].with_user(self.analyst).create(
            {"company_id": self.company.id, "date_from": self.month, "date_to": self.month_end}
        )
        statement._cmc_compute_lines()
        return statement.line_ids.filtered(lambda line: line.section == "cost" and line.code == "L")

    def _qc05(self):
        # FS-0108 (lotto E5): find-or-create, the db may already hold the period of the month
        Period = self.env["cmc.control.period"]
        period = Period.search([("company_id", "=", self.company.id), ("version_id", "=", False), ("date", "=", self.month)])
        period = period or self._period(self.month)
        period.with_user(self.analyst).action_cmc_run_quality_checks()
        return period.quality_result_ids.filtered(lambda result: result.code == "QC-05")

    def test_row_l_holds_labour_and_work_orders(self):
        """FS-0110 §8.1 «L. manodopera ±…, lavorazioni ±540,00 — 0,00»: one row, both kinds of legs, sum 0.00."""
        run = self._labour_transfer()
        mo = self._done_mo([(self.wc_line, 60.0)], [720.0])
        rows = self._statement_l()
        self.assertEqual(len(rows), 1, "one row L")
        self.assertAlmostEqual(rows.amount, 0.0, places=2)
        action = rows.action_open_lines()
        found = self.env[action["res_model"]].sudo().with_context(active_test=False).search(action["domain"])
        self.assertEqual(found, run.posted_line_ids | self._legs(mo.workorder_ids))

    def test_qc05_counts_labour_and_work_orders(self):
        """FS-0110 QC-05 (blocking, locked): an orphan labour leg of 10.00 and an orphan work-order leg of 5.00 give 15.00;
        the labour part survives the move of QC-05 to cmc_account."""
        run = self._labour_transfer()
        wo = self._done_mo([(self.wc_line, 60.0)], [720.0]).workorder_ids
        self.assertEqual(self._qc05().state, "passed", "precondition: balanced transfers pass")
        AL = self.env["account.analytic.line"].sudo().with_context(cmc_run_state=CMC_RUN_STATE)
        # legs without counter leg: what a broken transfer leaves (no producer writes them); the sentinel lets the test write them
        AL.create([
            {"name": "E5 orfana manodopera", "date": self.month_end, "amount": -10.0, "account_id": self.c101.id,
             "company_id": self.company.id, "cmc_labour_transfer_id": run.id, "cmc_is_relocation": True},
            {"name": "E5 orfana lavorazione", "date": self.today, "amount": -5.0, "account_id": self.prd.id,
             "company_id": self.company.id, "cmc_workorder_id": wo.id, "cmc_is_relocation": True},
        ])
        result = self._qc05()
        self.assertEqual(result.state, "blocking")
        self.assertAlmostEqual(abs(result.amount), 15.0, places=2)

    def test_ad203_predicate_covers_both_bridges(self):
        """AD-203: one predicate, OR of the link fields of both bridges; the capacity pools exclude both."""
        run = self._labour_transfer()
        legs = run.posted_line_ids | self._legs(self._done_mo([(self.wc_line, 60.0)], [720.0]).workorder_ids)
        AL = self.env["account.analytic.line"].sudo()
        self.assertEqual(AL.search(Domain(AL._cmc_transfer_leg_domain()) & Domain("id", "in", legs.ids)), legs)
        self.assertEqual(AL.search(Domain(AL._cmc_capacity_excluded_domain()) & Domain("id", "in", legs.ids)), legs)
