"""Fix anomalie pre-corso, corsia C6 (cmc_job_costing): job cost run on the cost base, warnings, lifecycle.

CONTRACT (DISPATCH_fix.md par. 1 K3 + par. 3 "C6"; ADR_fix.md AD-124, M68, M69, M70, F03)
- M68 / AD-124 (K3): the job cost run reads costs on the ONE cost base
  ``account.analytic.line._cmc_cost_base_domain()`` (with the ``cmc_account`` override: with a GL account the
  account type decides, a vendor refund stays a cost recovery): direct costs (``cmc_job_cost_run.py:125``) and
  overhead actual (``:327``). A revenue line stamped on the job, or on an overhead center, never lowers a cost.
  "Load center cost" of ``cmc.job.rate`` goes through ``_cmc_cost_groups`` (base applied in cmc_base, B2).
- ``cmc.job.cost.run.compute_warning`` Text (readonly, copy=False, a declared output: cleared on reset):
  - M69: hours whose line carries more than one CMC center (several center plans) -> one center is taken,
    deterministically, and the warning gives the COUNT of such lines;
  - M70: a job of the run without analytic account -> revenue 0 and the warning names the job.
- F03 (B1 mixin): a computed job cost run is deleted only after a reset.

Risk 1 of the ADR (AD-124 changes figures): on the ``common.py`` fixture the invoices with analytic
distribution on the job accounts (``common.py:281-296``) produce analytic lines WITHOUT the job cost-object
stamp (only timesheets are stamped by ``cmc_hr_timesheet``), so direct costs are 1200 (J1) / 400 (J2) before AND
after AD-124: recorded by ``test_m68_fixture_invoices_do_not_change_direct_cost``.
"""

from datetime import date

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import D_MID, JobCase


@tagged("post_install", "-at_install")
class TestFixCourseC6Job(JobCase):
    # ---- helpers ------------------------------------------------------------------------------------

    def _bill(self, lines, day, move_type="in_invoice"):
        """A posted vendor bill / refund on the expense account, analytic distribution on the given accounts."""
        data = self.company_data
        move = self.env["account.move"].with_company(data["company"]).create({
            "move_type": move_type, "partner_id": self.partner_a.id, "invoice_date": day, "date": day,
            "journal_id": data["default_journal_purchase"].id,
            "invoice_line_ids": [
                Command.create({
                    "name": "job purchase", "quantity": 1.0, "price_unit": amount,
                    "account_id": data["default_account_expense"].id, "tax_ids": [Command.clear()],
                    "analytic_distribution": {str(aa.id): pct for aa, pct in distribution.items()},
                })
                for amount, distribution in lines
            ],
        })
        move.action_post()
        return move

    def _stamp(self, move, cost_object, element=None):
        """The analytic lines of `move` stamped on the job as a classification rule does (AD-106)."""
        lines = move.line_ids.analytic_line_ids
        self.assertTrue(lines, "the posted move has no analytic line")
        # why su: the stamp is the classification engine's write, not the subject here
        lines.sudo().write({"cmc_cost_object_id": cost_object.id, **({"cmc_cost_element_id": element.id} if element else {})})
        return lines

    # ---- M68 / AD-124: the cost base -------------------------------------------------------------------

    def test_m68_fixture_invoices_do_not_change_direct_cost(self):
        # M68 / ADR risk 1: the fixture revenue (5000 - 500 + 400 on AA1) is not stamped: direct 1200 before and after
        revenue_lines = self.su["account.analytic.line"].search([("account_id", "=", self.aa1.id), ("amount", ">", 0)])
        self.assertTrue(revenue_lines, "the fixture invoices put revenue on the job account")
        self.assertFalse(revenue_lines.cmc_cost_object_id, "fixture revenue lines carry no job stamp")
        run = self._run()
        self.assertRecordValues(self._sheet(run, self.j1), [{
            "direct_material_cost": 1000.0, "other_direct_cost": 200.0, "direct_cost": 1200.0, "revenue": 4900.0,
        }])
        self.assertRecordValues(self._sheet(run, self.j2), [{"direct_cost": 400.0, "revenue": 2100.0}])

    def test_m68_revenue_stamped_on_the_job_is_not_a_cost_reduction(self):
        # M68 / AD-124: an invoice line stamped on the job is revenue of the job, not a negative cost
        move = self._invoice(self.company_data, [(2000.0, {self.aa1: 100})], date(2026, 3, 12))
        lines = self._stamp(move, self.obj_j1)
        self.assertFalse(lines.cmc_behavior, "precondition: an unclassified revenue line")
        run = self._run()
        self.assertRecordValues(self._sheet(run, self.j1), [{
            "direct_material_cost": 1000.0, "other_direct_cost": 200.0, "direct_cost": 1200.0, "period_direct_cost": 1200.0,
        }])

    def test_m68_vendor_refund_on_the_job_stays_a_cost_recovery(self):
        # M68 / AD-124 (guard): the shared base, not "amount < 0": a vendor refund reduces the material cost
        self._stamp(self._bill([(300.0, {self.aa1: 100})], D_MID), self.obj_j1, self.mp)
        self._stamp(self._bill([(100.0, {self.aa1: 100})], D_MID, move_type="in_refund"), self.obj_j1, self.mp)
        run = self._run()
        self.assertRecordValues(self._sheet(run, self.j1), [{"direct_material_cost": 1200.0, "direct_cost": 1400.0}])

    def test_m68_revenue_on_overhead_center_does_not_lower_actual(self):
        # M68 / AD-124: overhead actual is the cost of the pool: an unclassified income of 300 on OH is not netted
        line = self.su["account.analytic.line"].create({
            "name": "recharge income", "account_id": self.aa_oh.id, self.ccol: self.oh.id, "amount": 300.0,
            "company_id": self.company_a.id, "cmc_directness": "indirect", "date": D_MID,
        })
        self.assertFalse(line.cmc_behavior, "precondition: an unclassified positive line")
        run = self._run()
        self.assertRecordValues(run, [{"overhead_applied": 645.0, "overhead_actual": 750.0, "overhead_variance": -105.0}])

    def test_m68_load_center_cost_ignores_revenue(self):
        # M68 / AD-124 (guard, B2 through _cmc_cost_groups): a revenue line on center Z leaves its special cost
        self.su["account.analytic.line"].create({
            "name": "income on Z", "account_id": self.aa_oh.id, self.ccol: self.z.id, "amount": 500.0,
            "company_id": self.company_a.id, "date": D_MID,
        })
        # FS-0107 AD-135 (L3): the core timesheet amounts on Z are no cost either; Z's only cost is this expense
        self.su["account.analytic.line"].create({
            "name": "expense on Z", "account_id": self.aa_oh.id, self.ccol: self.z.id, "amount": -300.0,
            "company_id": self.company_a.id, "cmc_behavior": "fixed", "date": D_MID,
        })
        self.rate_z.action_cmc_load_center_cost()
        self.assertAlmostEqual(self.rate_z.special_cost, 300.0, places=2)

    # ---- M69 / M70: warnings of the run ------------------------------------------------------------------

    def test_m69_hours_with_two_centers_counted_once_with_warning(self):
        # M69: a timesheet carrying a center on two plans is costed once, on one center, and the run says how many
        plan2 = self.su["account.analytic.plan"].create({"name": "C6 centers bis"})
        col2 = plan2._column_name()
        w = self.su["account.analytic.account"].create(
            {"name": "C6 W", "plan_id": plan2.id, "cmc_center_type": "final", "company_id": self.company_a.id}
        )
        # same rates as Z on W, so the labour does not depend on which center is taken
        self._rate(self.su, w, 40.0)
        self._rate(self.su, w, 55.0, category=self.senior)
        for employee, hours in ((self.anna, 3.0), (self.bruno, 2.0)):
            self.su["account.analytic.line"].create({
                "name": "two centers", "project_id": self.j1.id, "employee_id": employee.id, "unit_amount": hours,
                "date": D_MID, self.ccol: self.z.id, col2: w.id,
            })
        run = self._run()
        self.assertRecordValues(self._sheet(run, self.j1), [{"hours": 40.0, "labour_cost": 1650.0 + 3 * 55.0 + 2 * 40.0}])
        self.assertTrue(run.compute_warning, "hours on two centers must be reported")
        self.assertIn("2", run.compute_warning)

    def test_m69_no_warning_on_a_clean_run(self):
        # M69 / M70 (guard): the fixture has one center per line and analytic accounts on every job
        self.assertFalse(self._run().compute_warning)

    def test_m70_job_without_analytic_account_is_reported(self):
        # M70: without an analytic account the job revenue is 0 silently: the run names the job
        no_account = self.su["project.project"].create(
            {"name": "C6 Commessa senza conto", "company_id": self.company_a.id, "allow_timesheets": False}
        )
        self.assertFalse(no_account.account_id)
        run = self._run(project_ids=[Command.set((self.j1 | no_account).ids)])
        self.assertRecordValues(self._sheet(run, no_account), [{"revenue": 0.0}])
        self.assertIn("C6 Commessa senza conto", run.compute_warning or "")

    def test_m70_warning_cleared_on_reset(self):
        # M69 / M70 / AD-125: the warning is an output of Compute, gone with the results
        no_account = self.su["project.project"].create(
            {"name": "C6 Commessa senza conto", "company_id": self.company_a.id, "allow_timesheets": False}
        )
        run = self._run(project_ids=[Command.set((self.j1 | no_account).ids)])
        self.assertTrue(run.compute_warning)
        run.action_reset_to_draft()
        self.assertFalse(run.compute_warning)

    # ---- F03: lifecycle ----------------------------------------------------------------------------------

    def test_f03_computed_job_run_needs_reset_before_unlink(self):
        # F03 (B1 mixin) as the CMC manager (the Controlling User has no unlink on runs: A13, not in this lane)
        run = self._run()
        with self.assertRaises(UserError):
            run.unlink()
        run.action_reset_to_draft()
        run.unlink()
        self.assertFalse(run.exists())
