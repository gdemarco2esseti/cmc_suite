"""Lot E6: «Progetti che generano manodopera diretta» (FS-0107 §5.2; contract §1).

Company setting ``cmc_labour_project_scope``: ``marked`` "Projects marked as jobs" (default: today's rule, the project's
Timesheet Usage = ``job``) / ``job_plan`` "Projects on the jobs plan" (the project's analytic account belongs to the plan of the
company's cost-object type ``job``, E1; ``excluded`` still excludes). Projects outside the scope are not transferred.
"""

from odoo.tests.common import TransactionCase, tagged

from .e6_common import E6Mixin


@tagged("post_install", "-at_install")
class TestE6ProjectScope(E6Mixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e6_setup("Scope")
        roots = cls.env["account.analytic.plan"].search([("parent_id", "=", False)])
        cls.jobs_plan = roots.filtered(lambda p: p._column_name() != "account_id")[:1] or cls.env["account.analytic.plan"].create(
            {"name": "E6 Commesse"}
        )
        cls.env["cmc.cost.object.type"].create({"company_id": cls.company.id, "object_type": "job", "plan_id": cls.jobs_plan.id})
        acc_c201 = cls.env["account.analytic.account"].create({"name": "C-201 E6", "plan_id": cls.jobs_plan.id, "company_id": cls.company.id})
        cls.c201 = cls.env["project.project"].create({"name": "C-201", "account_id": acc_c201.id, "company_id": cls.company.id})
        cls.anna = cls._employee("A. Bianchi")
        # C-101 is marked job on the default plan, C-201 sits on the jobs plan
        cls._log(cls.anna, cls.c101, 40.0)
        cls._log(cls.anna, cls.c201, 20.0)

    def test_setting_default_and_in_settings(self):
        """FS-0107 §5.2: the setting exists per company, default «marked» (nothing changes on existing databases)."""
        self.assertEqual(self.company.cmc_labour_project_scope, "marked")
        self.assertIn("cmc_labour_project_scope", self.env["res.config.settings"]._fields)
        self.assertEqual(set(dict(self.env["res.company"]._fields["cmc_labour_project_scope"].selection)), {"marked", "job_plan"})

    def test_marked_projects_generate_labour(self):
        """Scope «marked»: both projects are marked job → C-101 1.280,00 and C-201 640,00 at 32,00 €/h."""
        self.assertEqual(self.c201.cmc_timesheet_usage, "job", "precondition: the computed usage of a project off the centres")
        run = self._run()
        self.assertAlmostEqual(self._mod(run, self.c101), 1280.0, 2)
        self.assertAlmostEqual(self._mod(run, self.c201), 640.0, 2)

    def test_job_plan_scope_transfers_the_jobs_plan_only(self):
        """Scope «job_plan»: only C-201 (on the jobs plan) receives labour; C-101's 40 h are not transferred and MON is
        relieved of 640,00 only."""
        self.company.cmc_labour_project_scope = "job_plan"
        run = self._run()
        self.assertAlmostEqual(self._mod(run, self.c201), 640.0, 2)
        self.assertAlmostEqual(self._mod(run, self.c101), 0.0, 2)
        self.assertAlmostEqual(self._relief(run), 640.0, 2)

    def test_job_plan_scope_still_honours_excluded(self):
        """FS-0107 §5.3 «Escluso: ignorate»: C-201 on the jobs plan but excluded → nothing transferred."""
        self.company.cmc_labour_project_scope = "job_plan"
        self.c201.cmc_timesheet_usage = "excluded"
        run = self._run()
        self.assertFalse(run.posted_line_ids)

    def test_job_plan_scope_without_job_type_plan_transfers_nothing_and_says_why(self):
        """Contract §1: «job_plan» without a plan on the cost-object type «job» → nothing transferred and the warning
        "Set the analytic plan of the cost object type Job: no project generates direct labour"."""
        self.company.cmc_labour_project_scope = "job_plan"
        self.env["cmc.cost.object.type"].search([("company_id", "=", self.company.id), ("object_type", "=", "job")]).unlink()
        run = self._run()
        self.assertFalse(run.posted_line_ids)
        self.assertIn("Set the analytic plan of the cost object type Job: no project generates direct labour", self._warnings(run))
