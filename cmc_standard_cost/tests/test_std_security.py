"""AD-115 - security of cmc_standard_cost, exercised AS the role (never only as the superuser).

CONTRACT: common.py §6.
"""

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from .common import Y_FROM, Y_TO, StdCase


@tagged("post_install", "-at_install")
class TestStdSecurity(StdCase):
    def _user_version(self):
        version = self.Version.with_user(self.user).create(
            {"name": "STD by user", "version_type": "standard", "company_id": self.company.id, "date_from": Y_FROM, "date_to": Y_TO}
        )
        self.env["cmc.standard.price"].with_user(self.user).create({"version_id": version.id, "product_id": self.a.id, "price": 4.0})
        return version

    def test_user_builds_draft_standard(self):
        # AD-115: a controlling user prefills the rate table and rolls up the cards of a draft standard
        version = self._user_version()
        version.action_cmc_std_prefill_rates(self.budget.with_user(self.user))
        version.action_cmc_std_rollup(self.f.with_user(self.user))
        self.assertTrue(version.card_ids.filtered(lambda card: card.product_id == self.f))
        version.card_ids.line_ids[:1].price = 1.0

    def test_user_cannot_approve(self):
        # AD-104: only a manager approves a standard version
        version = self._user_version()
        version.action_cmc_std_prefill_rates(self.budget.with_user(self.user))
        version.action_cmc_std_rollup(self.f.with_user(self.user))
        with self.assertRaises(AccessError):
            version.action_approve()
        version.with_user(self.manager).action_approve()
        self.assertEqual(version.state, "done")

    def test_roll_up_without_mrp_rights(self):
        # AD-115: Analyst and Controlling Manager build a standard with no manufacturing rights, from the picker to the cards
        for user in (self.user, self.manager):
            self.assertFalse(user.has_group("mrp.group_mrp_user"), "precondition: no manufacturing rights")
            with self.assertRaises(AccessError):
                self.bom_f.with_user(user).read(["product_qty"])
            version = self._std_version(name="STD %s" % user.login, approve=False, products=self.k)
            wizard = self.env["cmc.standard.rollup.wizard"].with_user(user).create({"version_id": version.id, "product_ids": self.g.ids})
            picker = safe_eval(wizard._fields["product_ids"].domain)
            found = self.env["product.product"].with_user(user).search(picker)
            self.assertIn(self.g, found)
            self.assertNotIn(self.a, found, "a purchased component has no bill of materials")
            wizard.action_rollup()
            # G has F as sub-assembly: two levels of bills of materials and operations
            self.assertAlmostEqual(self._card(version, self.g).unit_cost, 38.0, places=4)
            self.assertAlmostEqual(self._card(version, self.f).unit_cost, 32.0, places=4)
            card = self._card(version, self.g).with_user(user)
            self.assertTrue(card.web_read({"bom_id": {"fields": {"display_name": {}}}})[0]["bom_id"]["display_name"])

    def test_roll_up_ignores_the_boms_of_another_company(self):
        # AD-115: a bill of materials of a company the Analyst cannot access never prices a card
        company_b = self.env["res.company"].create({"name": "STD company B boms"})
        self.env.user.company_ids = [Command.link(company_b.id)]
        bom_b = self._bom(self.f, [(self.c, 100)], company=company_b)
        bom_b.sequence = -1
        version = self._std_version(approve=False, products=self.k)
        wizard = self.env["cmc.standard.rollup.wizard"].with_user(self.user).create({"version_id": version.id, "product_ids": self.f.ids})
        wizard.action_rollup()
        self.assertEqual(self._card(version, self.f).bom_id, self.bom_f)
        self.assertAlmostEqual(self._card(version, self.f).unit_cost, 32.0, places=4)

    def test_roll_up_times_operations_on_the_version_company_only(self):
        # RN-001: an operation timed on the past work orders, on a bill of materials shared by the companies, takes the
        # times of the company of the version only
        company_b = self.env["res.company"].create({"name": "STD company B times"})
        self.wc1.write({"company_id": False, "resource_calendar_id": False})
        shared = self._product("STD shared")
        bom = self._bom(shared, [(self.a, 1)], [(self.wc1, 60.0)])
        bom.company_id = False
        bom.operation_ids.time_mode = "auto"
        self._done_mo(shared, bom, 10.0, duration=100.0)
        mo_b = self._done_mo(shared, bom, 10.0, duration=200.0)
        # why SQL: the work orders of another company, without a second full MRP setup
        self.env.flush_all()
        self.env.cr.execute("UPDATE mrp_production SET company_id = %s WHERE id = %s", [company_b.id, mo_b.id])
        self.env.invalidate_all()
        self.assertAlmostEqual(bom.operation_ids.sudo().time_total, 15.0, places=4, msg="precondition: core alone mixes the companies")
        version = self._std_version(approve=False, products=self.k)
        version.with_user(self.user).action_cmc_std_rollup(shared.with_user(self.user))
        labour = self._card(version, shared).line_ids.filtered(lambda line: line.line_type == "labour")
        self.assertAlmostEqual(labour.quantity, 10.0 / 60.0, places=4)

    def test_user_computes_variance_run_results_read_only(self):
        # AD-115: a user computes the variances; the results are written by Compute only
        run = self._run(self._std_version(), user=self.user)
        self.assertTrue(run.line_ids)
        with self.assertRaises(UserError):  # AccessError subclasses UserError
            run.line_ids[:1].price_variance = 0.0
        with self.assertRaises(UserError):  # AccessError subclasses UserError
            run.absorption_ids[:1].unlink()
        with self.assertRaises(UserError):  # AccessError subclasses UserError
            self.env["cmc.standard.variance.line"].with_user(self.user).create({"run_id": run.id, "line_type": "material"})

    def test_analyst_without_mrp_rights_computes_variances(self):
        # AD-115: the controlling user reads costs without operational rights on manufacturing; unbuilds included
        version = self._std_version()
        unbuild = self.env["mrp.unbuild"].create({"product_id": self.f.id, "mo_id": self.mo_f.id, "product_qty": 2.0, "product_uom_id": self.f.uom_id.id})
        unbuild.action_unbuild()
        self.assertFalse(self.user.has_group("mrp.group_mrp_user"), "precondition: the Analyst has no manufacturing rights")
        with self.assertRaises(AccessError):
            unbuild.with_user(self.user).read(["product_qty"])
        run = self._run(version, user=self.user)
        reference = self._run(version)
        self.assertEqual(self._vline(run, self.mo_f, "material", component=self.a).output_qty, 8.0)
        fnames = ["std_amount_total", "actual_amount_total", "variance_total", "skipped_count"]
        self.assertEqual(run.read(fnames, load=False)[0] | {"id": 0}, reference.read(fnames, load=False)[0] | {"id": 0})
        self.assertEqual(len(run.line_ids), len(reference.line_ids))
        # the results open for him, order name included; the order itself is not his to change
        rows = run.line_ids.web_read({"production_id": {"fields": {"display_name": {}}}, "total_variance": {}})
        self.assertIn(self.mo_f.display_name, [row["production_id"]["display_name"] for row in rows])
        with self.assertRaises(AccessError):
            self.mo_f.with_user(self.user).write({"origin": "STD"})

    def test_analyst_variances_stay_in_the_run_company(self):
        # AD-115: the orders of a company the Analyst cannot access never enter his run
        version = self._std_version()
        company_b = self.env["res.company"].create({"name": "STD company B orders"})
        self.env.user.company_ids = [Command.link(company_b.id)]
        mo_b = self.mo_f.copy({"company_id": self.company.id})
        # why SQL: a done order of another company with the same product and center, without a second full MRP setup
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE mrp_production SET company_id = %s, state = 'done', cmc_center_id = %s, date_finished = %s WHERE id = %s",
            [company_b.id, self.z.id, self.mo_f.date_finished, mo_b.id],
        )
        self.env.invalidate_all()
        run = self._run(version, user=self.user)
        self.assertIn(self.mo_f, run.sudo().line_ids.production_id)
        self.assertNotIn(mo_b, run.sudo().line_ids.production_id)
        with self.assertRaises(AccessError):
            self._run(version, user=self.user, company_id=company_b.id)

    def test_outsider_has_no_access(self):
        # AD-115: no CMC group, no standard cost data
        version = self._std_version()
        with self.assertRaises(AccessError):
            self._card(version, self.f).with_user(self.outsider).read(["unit_cost"])
        with self.assertRaises(AccessError):
            self.env["cmc.standard.rate"].with_user(self.outsider).search([])
        with self.assertRaises(AccessError):
            self.env["cmc.standard.variance.run"].with_user(self.outsider).search([])

    def test_other_company_cards_invisible(self):
        # AD-115: a user of company B does not see the standard of company A
        self._std_version()
        company_b = self.env["res.company"].create({"name": "STD company B"})
        user_b = new_test_user(
            self.env, login="std_user_b", groups="base.group_user,cmc_base.group_cmc_user,mrp.group_mrp_user",
            company_id=company_b.id, company_ids=[Command.set(company_b.ids)],
        )
        for model in ("cmc.standard.card", "cmc.standard.card.line", "cmc.standard.rate", "cmc.standard.price"):
            self.assertFalse(self.env[model].with_user(user_b).search([]), model)

    def test_other_company_variance_runs_invisible(self):
        # AD-115: variance runs and results are company-scoped
        self._run(self._std_version())
        company_b = self.env["res.company"].create({"name": "STD company B runs"})
        user_b = new_test_user(
            self.env, login="std_user_b2", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=company_b.id, company_ids=[Command.set(company_b.ids)],
        )
        for model in ("cmc.standard.variance.run", "cmc.standard.variance.line", "cmc.standard.absorption.line"):
            self.assertFalse(self.env[model].with_user(user_b).search([]), model)
