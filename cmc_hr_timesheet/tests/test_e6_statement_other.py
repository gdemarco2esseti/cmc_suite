"""Lot E6: the core timesheet amounts never land in the row OTHER «Other analytic lines without accounting» of the reconciliation
statement (FS-0107 AC-05 «il totale non include l'importo delle righe di foglio ore core e coincide con la riconciliazione»;
ADR coverage FS-0107: «Timesheet cost lines are already excluded from row OTHER (cost base adds project_id = False)»).

Verification of the architect's claim: expected GREEN today (cmc_hr_timesheet ``_cmc_cost_base_domain`` adds
``project_id = False``, and OTHER is built on the cost base). If red, the fix is an informative claim outside K (AD-201 style).
"""

from odoo.tests.common import TransactionCase, tagged

from .e6_common import OCT, OCT_END, E6Mixin


@tagged("post_install", "-at_install")
class TestE6StatementOther(E6Mixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e6_setup("Other")
        cls.anna = cls._employee("A. Bianchi")
        # 100 h on C-101 + 50 internal: hr_timesheet values them -4.800,00 (the real producer of the amounts)
        cls.timesheets = cls._log(cls.anna, cls.c101, 100.0) | cls._log(cls.anna, cls.internal, 50.0)

    def _rows(self, code):
        statement = self.env["cmc.coge.statement"].with_user(self.analyst).create(
            {"company_id": self.company.id, "date_from": OCT, "date_to": OCT_END}
        )
        statement._cmc_compute_lines()
        return statement.line_ids.filtered(lambda line: line.section == "cost" and line.code == code)

    def _open(self, row):
        action = row.action_open_lines()
        # why sudo: what the domain of the row selects is checked, not what the Analyst may read
        return self.env[action["res_model"]].sudo().with_context(active_test=False).search(action["domain"])

    def test_ac05_core_timesheets_not_in_other(self):
        """FS-0107 AC-05: before any transfer OTHER holds the 45.000,00 of payroll typed on MON (no journal item), not the
        4.800,00 of the timesheets, and does not open them."""
        self.assertAlmostEqual(-sum(self.timesheets.mapped("amount")), 4800.0, 2, msg="precondition: core values the hours")
        other = self._rows("OTHER")
        self.assertAlmostEqual(other.amount, 45000.0, 2)
        self.assertFalse(self._open(other) & self.timesheets)

    def test_ac05_after_the_transfer_other_and_k_unchanged(self):
        """FS-0107 AC-04/AC-05: after the transfer (3.200,00 moved from MON to C-101) OTHER and K are unchanged (the legs are
        claimed by row L), and the timesheets are still not in OTHER."""
        other_before, k_before = self._rows("OTHER").amount, self._rows("K").amount
        self._run()
        other = self._rows("OTHER")
        self.assertAlmostEqual(other.amount, other_before, 2)
        self.assertAlmostEqual(self._rows("K").amount, k_before, 2)
        self.assertFalse(self._open(other) & self.timesheets)
