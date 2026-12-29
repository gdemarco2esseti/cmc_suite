"""RN-134 (DL-225): the revenue center of the company is a cost center."""

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged
from odoo.tools.safe_eval import safe_eval

from .f2_01b_common import F201bCommon


@tagged("post_install", "-at_install")
class TestRevenueCenter(F201bCommon):
    def test_revenue_center_must_be_a_cost_center(self):
        with self.env.cr.savepoint(), self.assertRaisesRegex(ValidationError, "must be a cost center"):
            self.company.cmc_revenue_center_id = self.c101
        self.company.cmc_revenue_center_id = self.com
        self.assertEqual(self.company.cmc_revenue_center_id, self.com)

    def test_revenue_center_domain_lists_cost_centers_only(self):
        field = self.env["res.company"]._fields["cmc_revenue_center_id"]
        found = self.env["account.analytic.account"].search(safe_eval(field.get_description(self.env)["domain"], {"id": self.company.id}))
        self.assertIn(self.com, found)
        self.assertNotIn(self.c101, found)
