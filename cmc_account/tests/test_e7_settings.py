"""E7 lesson: the revenue routing is switched from the Settings page, and its center stays a cost center (RN-138)."""

from lxml import etree

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import tagged

from .e7_common import E7Common


@tagged("post_install", "-at_install")
class TestE7Settings(E7Common):
    def _save_settings(self, **values):
        """What the page sends: the values in the order of the fields of the view."""
        Settings = self.env["res.config.settings"].with_company(self.company)
        arch = etree.fromstring(Settings.get_view(view_type="form")["arch"])
        order = [node.get("name") for node in arch.iter("field")]
        names = sorted(values, key=order.index)
        self.assertEqual(names[0], "cmc_revenue_routing", "the switch comes before the center on the page")
        Settings.create({"company_id": self.company.id, **{name: values[name] for name in names}}).execute()

    def test_routing_switched_on_from_the_settings(self):
        self._save_settings(cmc_revenue_routing=True, cmc_revenue_center_id=self.ven.id)
        self.assertRecordValues(self.company, [{"cmc_revenue_routing": True, "cmc_revenue_center_id": self.ven.id}])

    def test_routing_switched_off_and_center_cleared(self):
        self._save_settings(cmc_revenue_routing=True, cmc_revenue_center_id=self.ven.id)
        self._save_settings(cmc_revenue_routing=False, cmc_revenue_center_id=False)
        self.assertRecordValues(self.company, [{"cmc_revenue_routing": False, "cmc_revenue_center_id": False}])

    def test_routing_without_center_still_refused(self):
        with self.env.cr.savepoint(), self.assertRaisesRegex(ValidationError, "Indicate the revenue center"):
            self._save_settings(cmc_revenue_routing=True, cmc_revenue_center_id=False)

    def test_center_in_use_keeps_its_role(self):
        self.company.write({"cmc_revenue_routing": True, "cmc_revenue_center_id": self.ven.id})
        with self.env.cr.savepoint(), self.assertRaisesRegex(ValidationError, "must stay a cost center"):
            self.ven.cmc_center_type = False
        self.ven2.cmc_center_type = False

    def test_center_typed_by_typology_keeps_its_role(self):
        self.ven.write({"cmc_center_typology": "functional", "cmc_center_level": "final", "cmc_cost_destination": "period"})
        self.company.write({"cmc_revenue_routing": True, "cmc_revenue_center_id": self.ven.id})
        with self.env.cr.savepoint(), self.assertRaisesRegex(ValidationError, "must stay a cost center"):
            self.ven.write({
                "cmc_center_typology": False, "cmc_center_level": False, "cmc_cost_destination": False,
                "cmc_center_type": False, "cmc_is_period": False,
            })

    def test_settings_of_one_company_leave_the_other_alone(self):
        other = self.setup_other_company(name="E7 other")["company"]
        self._save_settings(cmc_revenue_routing=True, cmc_revenue_center_id=self.ven.id)
        self.assertRecordValues(other, [{"cmc_revenue_routing": False, "cmc_revenue_center_id": False}])

    def test_user_without_settings_rights_changes_nothing(self):
        Settings = self.env["res.config.settings"].with_user(self.analyst).with_company(self.company)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            Settings.create({"company_id": self.company.id, "cmc_revenue_routing": True, "cmc_revenue_center_id": self.ven.id})
        self.assertFalse(self.company.cmc_revenue_routing)
