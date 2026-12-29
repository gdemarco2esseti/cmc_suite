from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestCmcSuiteInstall(TransactionCase):
    """The umbrella's whole job is installing the 19 suite modules together.
    This pins that the cascade actually resolves: xmlid collisions and menu
    parent-resolution problems between siblings only show up at install time."""

    def test_every_suite_module_is_installed(self):
        expected = [
            "cmc_base",
            "cmc_abc",
            "cmc_tdabc",
            "cmc_full_costing",
            "cmc_direct_costing",
            "cmc_joint_costs",
            "cmc_account",
            "cmc_hr_timesheet",
            "cmc_mrp",
            "cmc_fin_analysis",
            "cmc_budget",
            "cmc_job_costing",
            "cmc_standard_cost",
            "cmc_profitability",
            "cmc_target_lcc",
            "cmc_process_costing",
            "cmc_abb",
            "cmc_scenario",
            "cmc_kpi",
            # auto_install: not in the manifest, installed with kpi + mrp
            "cmc_kpi_mrp",
            # auto_install: full costing with manufacturing and with stock valuation (sales only where Sales is installed)
            "cmc_full_costing_decision",
            # auto_install: direct costing with budget and with full costing
            "cmc_direct_costing_budget",
            # auto_install: ABC with full costing
            "cmc_abc_comparison",
            "cmc_full_costing_margin",
            "cmc_full_costing_mrp",
            "cmc_full_costing_stock",
        ]
        modules = self.env["ir.module.module"].search([("name", "in", expected)])
        self.assertEqual(
            set(modules.mapped("name")), set(expected), "a suite module is missing"
        )
        not_installed = modules.filtered(lambda m: m.state != "installed")
        self.assertFalse(
            not_installed.mapped("name"),
            "installing cmc_suite must install the whole suite",
        )

    def test_root_menu_is_unique(self):
        """Every module hangs its section under the same root: a duplicate root
        would split the app in two in the Apps menu."""
        roots = self.env["ir.ui.menu"].search(
            [("parent_id", "=", False), ("name", "ilike", "Cost Management")]
        )
        self.assertEqual(len(roots), 1, "expected exactly one CMC root menu")
