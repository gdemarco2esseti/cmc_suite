"""UX test fixes of lot B1 and DL-052 on the totals of the classification.

Numbers: October 2026 closed (threshold 0), bill of 28/10 for 1,500.00 on 66.99 forced to SG -> in the totals of November
distributed 1,500.00 and unclassified 0.00; the totals of October do not move.
"""

from odoo.tests.common import tagged

from .f2_01b_common import NOV, NOV_END, OCT, OCT_28, OCT_END, F201bCommon


@tagged("post_install", "-at_install")
class TestF201bUxFixes(F201bCommon):
    def setUp(self):
        super().setUp()
        self._map(self.acc_consulting, self.n_con)

    def test_load_starter_plan_accepts_selected_ids(self):
        # the list header button passes the selected ids (here none)
        result = self.env["cmc.cost.element"].with_user(self.controller).action_load_starter_plan([])
        self.assertEqual(result["tag"], "display_notification")

    def test_completeness_total_is_the_sum_of_the_lines(self):
        # the proposals nobody confirmed count as unmapped: header total = sum of the rows (2,300.00 in the UX test)
        self._bill(self.acc_other, 1500.00, day=OCT_28)
        self._bill(self.acc_energy, 800.00, day=OCT_28)
        self.env["cmc.account.mapping"].sudo().create({
            "company_id": self.company.id, "account_id": self.acc_energy.id, "date_from": OCT, "outcome": "mapped",
            "element_id": self.n_ene.id, "state": "proposed",
        })
        wizard = self.env["cmc.mapping.completeness.wizard"].with_user(self.controller).create({"company_id": self.company.id, "date": OCT})
        self.assertEqual({line.status for line in wizard.line_ids}, {"unmapped", "proposed"})
        self.assertAlmostEqual(wizard.total_unmapped, 2300.00, places=2)
        self.assertAlmostEqual(wizard.total_unmapped, sum(wizard.line_ids.mapped("amount")), places=2)

    def test_display_names(self):
        wizard = self.env["cmc.mapping.completeness.wizard"].with_user(self.controller).create({"company_id": self.company.id, "date": OCT})
        self.assertIn("Mapping completeness", wizard.display_name)
        self.assertIn("2026", wizard.display_name)
        mapping = self._map(self.acc_other, self.n_ond)
        self.assertEqual(mapping.display_name, "%s → %s" % (self.acc_other.code, self.n_ond.display_name))
        excluded = self._map(self.acc_interest, reason="financial")
        self.assertTrue(excluded.display_name.startswith("%s → " % self.acc_interest.code))
        self.assertNotIn("cmc.account.mapping", excluded.display_name)

    def test_starter_plan_names_are_translated_in_active_languages(self):
        self.env["res.lang"]._activate_lang("it_IT")
        company = self.env["res.company"].create({"name": "F2B UX plan"})
        Element = self.env["cmc.cost.element"].with_company(company)
        Element.action_load_starter_plan()
        nature = Element.search([("company_id", "=", company.id), ("code", "=", "N.MAT.01")])
        self.assertEqual(nature.name, "Direct raw materials")
        self.assertEqual(nature.with_context(lang="it_IT").name, "Materie prime dirette")

    def test_propose_returns_the_count(self):
        self.env["cmc.cost.element"].with_user(self.controller).action_load_starter_plan()
        result = self.env["cmc.account.mapping"].with_user(self.analyst).action_propose([])
        self.assertEqual(result["tag"], "display_notification")
        self.assertRegex(result["params"]["message"], r"^\d+ proposals created\.$")

    def test_totals_of_november_count_the_late_line(self):
        # DL-052: the forced late line of 28/10 is distributed in November; October stays as it was
        Line = self.env["account.move.line"].with_user(self.controller)
        self._close(OCT, threshold=0)
        bill = self._bill(self.acc_other, 1500.00, day=OCT_28)
        before = Line._cmc_classification_totals(self.company, OCT, OCT_END)
        self.env["cmc.force.classification.wizard"].with_user(self.analyst).create({
            "move_line_id": self._gl_lines(bill, self.acc_other).id, "destination_id": self.sg.id, "reason": "UX",
        }).action_apply()
        november = Line._cmc_classification_totals(self.company, NOV, NOV_END)
        self.assertAlmostEqual(november["gl_total"], 1500.00, places=2)
        self.assertAlmostEqual(november["classified"], 1500.00, places=2)
        self.assertAlmostEqual(november["queue"], 0.0, places=2)
        self.assertAlmostEqual(november["difference"], 0.0, places=2)
        self.assertEqual(Line._cmc_classification_totals(self.company, OCT, OCT_END), before)
