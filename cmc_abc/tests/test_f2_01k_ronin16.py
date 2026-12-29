"""RN-135 (DL-225): the Responsible opens the driver of his measures with ABC installed."""

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.tests.f2_01k_common import F201kMixin


@tagged("post_install", "-at_install")
class TestF201kRonin16Abc(F201kMixin, TransactionCase):
    def test_responsible_and_direction_read_the_driver_form(self):
        self._f2k_setup("F2KA16")
        Driver = self.env["cmc.cost.driver"]
        part, driver = Driver.create([
            {"name": "F2KA16 parte", "code": "F2KA16P", "company_id": self.company.id},
            {"name": "F2KA16 indice", "code": "F2KA16I", "company_id": self.company.id},
        ])
        driver.write({"cmc_component_ids": [(0, 0, {"component_driver_id": part.id, "weight": 2.0})]})
        for user, sees_components in ((self.neri, False), (self.direction, True)):
            _arch, spec = self._f2k_form(user, "cmc.cost.driver")
            self.assertEqual("cmc_component_ids" in spec, sees_components, user.login)
            self.env.invalidate_all()
            [values] = driver.with_user(user).web_read(spec)
            self.assertEqual(values["id"], driver.id)
