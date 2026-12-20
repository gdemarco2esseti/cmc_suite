"""FS-0107 (E4, lot L3) seen from job costing: AD-137, the labour transfer does not move the job cost sheet.

Job costing values the hours of a job at the resource-center rate (``cmc.job.rate``) and reads direct costs and the
overhead pool from the analytic lines. The labour transfer of ``cmc_hr_timesheet`` posts, for the same hours, a MOD
leg on the job (object = project, ``project_id`` empty) and a counter leg on the employee's center: read as ordinary
lines they would count the labour twice in ``other_direct_cost`` and shrink ``overhead_actual``. AD-137: job costing
ignores the transfer legs (``cmc_job_cost_run.py`` direct costs and ``_cmc_overhead_actual``,
``cmc_job_rate.action_cmc_load_center_cost``) and keeps valuing the hours as today -> identical figures.

Fixture: ``common`` (March 2026). The transfer runs in employee mode (AD-139 default): Anna (center OH, the overhead
pool) 10 h x 30 = 300 on J1; Bruno (center Z) 25 h x 25 = 625 on J1 and 8 h x 25 = 200 on J2. Without AD-137, J1's
other direct cost would go 200 -> 1.125, J2's 0 -> 200, and the overhead actual 750 -> 450.
Contract of the transfer: ``cmc_hr_timesheet/tests/test_acc_fs0107.py``.
"""

from odoo.tests.common import tagged

from .common import D_FROM, D_MID, D_TO, JobCase


@tagged("post_install", "-at_install")
class TestAccFs0107JobCosting(JobCase):
    def _labour_transfer(self):
        su = self.su
        for model, fname in (("hr.employee", "cmc_center_id"), ("res.company", "cmc_labour_rate_mode"),
                             ("project.project", "cmc_timesheet_usage")):
            self.assertTrue(fname in su[model]._fields, "FS-0107 contract: %s.%s is missing" % (model, fname))
        self.assertTrue("cmc.labour.transfer" in su.registry, "FS-0107 contract: cmc.labour.transfer is missing")
        self.company_a.sudo().cmc_labour_rate_mode = "employee"
        su["hr.employee"].browse(self.anna.id).cmc_center_id = self.oh
        su["hr.employee"].browse(self.bruno.id).cmc_center_id = self.z
        su["project.project"].browse((self.j1 | self.j2 | self.j3).ids).cmc_timesheet_usage = "job"
        transfer = su["cmc.labour.transfer"].create(
            {"name": "Manodopera marzo", "company_id": self.company_a.id, "date_from": D_FROM, "date_to": D_TO}
        )
        transfer.action_compute()
        self.assertEqual(transfer.state, "done")
        self.assertTrue(transfer.posted_line_ids, "precondition: the transfer posted its legs")
        return transfer

    def test_ad137_job_sheet_identical_after_the_labour_transfer(self):
        """AD-137 / FS-0107 AC-04: J1 and J2 keep hours, direct costs, labour at the center rate and job cost; the run
        keeps overhead actual 750 (the 300 relieved from OH are not overhead savings)."""
        expected_j1 = {
            "hours": 35.0, "direct_material_cost": 1000.0, "other_direct_cost": 200.0, "labour_cost": 1650.0,
            "overhead_applied": 525.0, "job_cost": 3375.0,
        }
        expected_j2 = {
            "hours": 8.0, "direct_material_cost": 400.0, "other_direct_cost": 0.0, "labour_cost": 320.0,
            "overhead_applied": 120.0, "job_cost": 840.0,
        }
        run = self._run()
        self.assertRecordValues(self._sheet(run, self.j1), [expected_j1])
        self.assertRecordValues(self._sheet(run, self.j2), [expected_j2])
        self.assertRecordValues(run, [{"overhead_actual": 750.0}])
        run.action_reset_to_draft()
        self._labour_transfer()
        run.action_compute()
        self.assertRecordValues(self._sheet(run, self.j1), [expected_j1])
        self.assertRecordValues(self._sheet(run, self.j2), [expected_j2])
        self.assertRecordValues(run, [{"overhead_actual": 750.0, "overhead_variance": -105.0}])

    def test_ad137_load_center_cost_reads_the_gross_cost(self):
        """AD-137: the center cost behind a computed resource rate is the gross cost of Z (2.000 of expenses in
        March), before and after the transfer relieves Z of Bruno's 825; the core timesheet amounts on Z are not
        cost either (AD-135)."""
        self.su["account.analytic.line"].create({
            "name": "spese reparto Z", "account_id": self.aa_oh.id, self.ccol: self.z.id, "amount": -2000.0,
            "company_id": self.company_a.id, "cmc_behavior": "fixed", "cmc_directness": "indirect", "date": D_MID,
        })
        self._labour_transfer()
        self.rate_z.action_cmc_load_center_cost()
        self.assertAlmostEqual(self.rate_z.special_cost, 2000.0, 2)
