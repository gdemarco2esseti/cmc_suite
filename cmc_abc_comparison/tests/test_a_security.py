"""Security review of spec 04: the Responsible in the comparison (FS-0411 par. 3, DL-498)."""

from lxml import etree

from odoo.exceptions import AccessError
from odoo.tests.common import tagged

from odoo.addons.cmc_abc.tests.test_a_security import view_specification

from .test_a_fs0411 import ComparisonCase

LINE, DETAIL = "cmc.abc.comparison.line", "cmc.abc.comparison.detail"


@tagged("post_install", "-at_install")
class TestSecurityComparison(ComparisonCase):
    """Product X is worked by two centers: the machines of one Responsible and the paint shop of another."""

    @classmethod
    def _c_build(cls):
        cls.shop = cls._c_shop(2027, {
            "X": {"volume": 750, "materials": 20, "labour": 3, "hours": 1125, "setups": 75, "moves": 12, "inspections": 150, "paint": 100},
            "P": {"volume": 5, "paint": 10},
        }, paint=500)
        cls.costing, cls.abc = cls._c_costing(cls.shop), cls._c_abc(cls.shop)

    def test_activity_rows_of_his_centers_only(self):
        comparison = self._c_comparison()
        line = self._c_line(comparison, self.shop.products["X"])
        self.assertEqual(line.detail_ids.activity_id.center_id, self.shop.plant | self.shop.paint)
        for role, center in (("chief", self.shop.plant), ("other_chief", self.shop.paint)):
            with self.subTest(role=role):
                env = self.env(user=self.users[role])
                details = env[DETAIL].search([("line_id", "=", line.id)])
                views = env[LINE].get_views([(False, "list"), (False, "form")])["views"]
                self.env.flush_all()
                self.env.invalidate_all()
                for view in views.values():
                    env[LINE].browse(line.id).web_read({"display_name": {}, **view_specification(etree.fromstring(view["arch"]))})
                self.assertTrue(details.filtered("activity_id"))
                self.assertEqual(details.sudo().activity_id.center_id, center)
                self.assertFalse(details.sudo().center_id - center)
                for fname in ("main_activity_id", "main_activity_amount"):
                    with self.assertRaises(AccessError):
                        env[LINE].browse(line.id).read([fname])
        self.assertTrue(line.with_user(self.direction).main_activity_id)

    def test_blind_campaign_hides_the_comparison(self):
        comparison = self._c_comparison()
        chief = self.env(user=self.users["chief"])
        lines = chief[LINE].search([("comparison_id", "=", comparison.id)])
        details = chief[DETAIL].search([("line_id", "in", lines.ids)])
        model = self.env["cmc.abc.model"].create({
            "name": "Next", "company_id": self.e_company.id, "kind": "strategic", "date_from": "2028-01-01", "date_to": "2028-12-31",
            "assumptions": "one average salary",
        })
        campaign = self.env(user=self.controller)["cmc.abc.campaign"].create({"name": "Judge", "model_id": model.id})
        campaign.action_cmc_open()
        self.env.flush_all()
        self.env.invalidate_all()
        for records in (lines, details):
            with self.subTest(model=records._name):
                self.assertFalse(chief[records._name].search([]))
                with self.assertRaises(AccessError):
                    records.read()
                self.assertTrue(self.env(user=self.direction)[records._name].search([]))
        campaign.action_cmc_close()
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(chief[LINE].search([("comparison_id", "=", comparison.id)]), lines)
