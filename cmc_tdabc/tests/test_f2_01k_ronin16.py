"""RN-135 (DL-225): the Direction opens the TDABC activity form."""

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.tests.f2_01k_common import F201kMixin


@tagged("post_install", "-at_install")
class TestF201kRonin16Tdabc(F201kMixin, TransactionCase):
    def test_direction_reads_the_activity_form(self):
        self._f2k_setup("F2KTD16")
        resource = self.env["cmc.tdabc.resource"].create({"name": "F2K16 ufficio", "company_id": self.company.id})
        activity = self.env["cmc.tdabc.activity"].create(
            {"name": "F2K16 ordine", "code": "F2K16", "resource_id": resource.id, "company_id": self.company.id}
        )
        _arch, spec = self._f2k_form(self.direction, "cmc.tdabc.activity")
        self.assertIn("cmc_tdabc_can_edit", spec)
        [values] = activity.with_user(self.direction).web_read(spec)
        self.assertFalse(values["cmc_tdabc_can_edit"])
