"""Lot D1, ronin round 15 - DL-121: the section 11 message never names a record of a company the user does not have."""

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, tagged

from .f2_01k_common import CENTER_MSG, MANAGER_FIELD, OCT_DAY, F201kMixin


@tagged("post_install", "-at_install")
class TestF201kRonin15(F201kMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f2k_setup("F2KR")
        cls.beta = cls.env["res.company"].create({"name": "F2KR Beta", "currency_id": cls.company.currency_id.id})
        cls.beta_center = cls._f2k_center("BETA-SECRET", company=cls.beta)
        cls.beta_line = cls._f2k_cost(cls.beta_center, 100.0, OCT_DAY)

    def test_rn039_other_company_does_not_name_the_center(self):
        # DL-121: the multi-company rule fails too -> the core message, which names no record
        with self.assertRaises(AccessError) as caught:
            self.beta_line.with_user(self.bianchi).read(["amount"])
        self.assertNotIn("BETA-SECRET", str(caught.exception))

    def test_rn039_own_company_outside_perimeter_names_the_center(self):
        self._f2k_require(MANAGER_FIELD)
        line = self.oct_lines.filtered(lambda line: line.account_id == self.ver)
        with self.assertRaisesRegex(AccessError, CENTER_MSG % "VER"):
            line.with_user(self.bianchi).read(["amount"])

    def test_rn039_log_line_is_written(self):
        # the core writes this line on every refusal: the perimeter message keeps it
        self._f2k_require(MANAGER_FIELD)
        line = self.oct_lines.filtered(lambda line: line.account_id == self.ver)
        with self.assertLogs("odoo.addons.cmc_base.models.ir_rule", "INFO") as logs, self.assertRaises(AccessError):
            line.with_user(self.bianchi).read(["amount"])
        self.assertTrue(any("Access Denied by record rules" in m for m in logs.output))
