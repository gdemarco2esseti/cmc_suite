"""FS-0106 RF-INT-005 + FS-0101 AC-11 (DL-031, DL-036, DL-047) - reclassification of a period, preview then apply.

CONTRACT (docs/plans/2026-12-21-fase2-01-lotto-B.md §4.5)
- Wizard ``cmc.reclassify.wizard`` (``company_id``, ``date`` first of the month, ``preview_done``,
  ``preview_line_ids`` -> ``cmc.reclassify.preview.line``: ``move_line_id``, ``amount``, ``before`` Char, ``after`` Char,
  ``rule_id``; ``line_count``, ``total_amount``).
- ``action_preview()`` (Analyst): ``_cmc_reclassify_diff(company, date_from, date_to)``, no write.
- ``action_apply()``: Controller only («Only a Controller can apply a reclassification.»); without a preview of the same
  period «Run the preview of the same period before applying.»; closed month -> ``_cmc_check_open`` (lot A message);
  then ``_cmc_reclassify_apply(company, date_from, date_to)``.

Numbers: FS-0106 AC-13 - November 2026 open, bill of Studio Fiscale Gamma 2,000.00 on 63.10 routed to AMM by R-030;
R-029 (priority 29: 63.10 + Studio Fiscale Gamma -> COM). FS-0101 AC-11 - 1,500.00 on 66.99 in the queue, 66.99
mapped on N.OND.01 from 01/01/2026, reclassification of November: queue -1,500.00, analytic +1,500.00.

Each wizard is created by the user who presses its buttons: a transient record is readable only by its creator.
"""

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import tagged

from .f2_01b_common import CLOSED_OCT, DEC, NOV, NOV_DAY, NOV_END, OCT, OCT_DAY, F201bCommon


@tagged("post_install", "-at_install")
class TestF201bReclassify(F201bCommon):
    """FS-0106 US-06: see the effect of a new rule on the open period, then apply it, without surprises."""

    def setUp(self):
        super().setUp()
        self._map(self.acc_consulting, self.n_con)
        self.r030 = self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        # FS-0101 §8.2: once 66.99 is mapped, a rule of FS-0106 sends it to SG
        self.r090 = self._rule("R-090", self.sg, sequence=90, account=self.acc_other)
        self.bill = self._bill(self.acc_consulting, 2000.00, day=NOV_DAY, partner=self.partner_gamma)
        self.assertEqual(self._suite(self.bill).account_id, self.amm, "precondition: AMM through R-030")

    def _wizard(self, user, month=NOV):
        return self.env["cmc.reclassify.wizard"].with_user(user).create({"company_id": self.company.id, "date": month})

    def _r029(self):
        return self._rule("R-029", self.com, sequence=29, account=self.acc_consulting, partner_id=self.partner_gamma.id)

    def _november_analytic(self):
        lines = self.env["account.analytic.line"].sudo().search([
            ("company_id", "=", self.company.id), ("date", ">=", NOV), ("date", "<=", NOV_END),
        ])
        return -sum(lines.mapped("amount"))

    def _november_queue(self):
        return sum(self._queue().filtered(lambda item: NOV <= item.date <= NOV_END).mapped("amount"))

    # ---- AC-13 ----------------------------------------------------------------------------------------

    def test_ac13_preview_shows_the_change_and_writes_nothing(self):
        # FS-0106 AC-13: preview of November -> 1 row, 2,000.00, from AMM (R-030) to COM (R-029); nothing changed yet
        r029 = self._r029()
        wizard = self._wizard(self.analyst)
        wizard.action_preview()
        self.assertTrue(wizard.preview_done)
        self.assertEqual(wizard.line_count, 1)
        self.assertAlmostEqual(wizard.total_amount, 2000.00, places=2)
        row = wizard.preview_line_ids
        self.assertRecordValues(row, [{
            "move_line_id": self._gl_lines(self.bill, self.acc_consulting).id, "amount": 2000.00, "rule_id": r029.id,
        }])
        self.assertIn("AMM", row.before)
        self.assertIn("R-030", row.before)
        self.assertIn("COM", row.after)
        self.assertIn("R-029", row.after)
        self.assertRecordValues(self._suite(self.bill), [{"account_id": self.amm.id, "cmc_rule_id": self.r030.id}])

    def test_ac13_apply_moves_the_line(self):
        # FS-0106 AC-13: after «Applica» the line is on COM with origin «Regola R-029»
        r029 = self._r029()
        wizard = self._wizard(self.controller)
        wizard.action_preview()
        wizard.action_apply()
        self.assertRecordValues(self._suite(self.bill), [{
            "account_id": self.com.id, "amount": -2000.00, "cmc_origin": "rule", "cmc_rule_id": r029.id,
        }])

    def test_rule_statistics(self):
        # FS-0106 §5.1 «Righe classificate nel periodo aperto»: 1 row, 2,000.00
        self.assertEqual(self.r030.classified_count, 1)
        self.assertAlmostEqual(self.r030.classified_amount, 2000.00, places=2)

    def test_apply_refused_to_the_analyst(self):
        # DL-047: the Analyst previews, the Controller applies
        self._r029()
        wizard = self._wizard(self.analyst)
        wizard.action_preview()
        with self.assertRaisesRegex(AccessError, r"Only a Controller can apply a reclassification\."):
            wizard.action_apply()
        self.assertEqual(self._suite(self.bill).account_id, self.amm)

    def test_apply_needs_the_preview_of_the_same_period(self):
        # FS-0106 §11: «l'Applica è disponibile solo dopo un'anteprima dello stesso periodo»
        self._r029()
        wizard = self._wizard(self.controller)
        with self.assertRaisesRegex(UserError, r"Run the preview of the same period before applying\."):
            wizard.action_apply()
        wizard.action_preview()
        wizard.date = DEC
        with self.assertRaisesRegex(UserError, r"Run the preview of the same period before applying\."):
            wizard.action_apply()
        self.assertEqual(self._suite(self.bill).account_id, self.amm)

    def test_apply_refused_on_a_closed_month(self):
        # FS-0106 §11: «Niente classificazioni né forzature su periodi chiusi»
        self.oct_bill = self._bill(self.acc_consulting, 1000.00, day=OCT_DAY)
        self._close(OCT, threshold=10**9)
        self._r029()
        wizard = self._wizard(self.controller, month=OCT)
        # the preview of a closed month may be shown or refused (§4.5 leaves it open); the apply is refused
        with self.assertRaisesRegex(UserError, CLOSED_OCT):
            wizard.action_preview()
            wizard.action_apply()
        self.assertEqual(self._suite(self.oct_bill).account_id, self.amm)

    # ---- FS-0101 AC-11 ------------------------------------------------------------------------------

    def test_fs0101_ac11_map_then_reclassify(self):
        # FS-0101 AC-11: 66.99 mapped on N.OND.01 from 01/01/2026 + reclassification of November
        # -> the line is classified on N.OND.01, the queue -1,500.00, the analytic total +1,500.00
        queued = self._bill(self.acc_other, 1500.00, day=NOV_DAY)
        self.assertEqual(self._queue(queued).reason, "unmapped")
        queue_before, analytic_before = self._november_queue(), self._november_analytic()
        self._map(self.acc_other, self.n_ond, user=self.analyst)
        self.assertTrue(self._queue(queued), "US-05: a new mapping changes nothing until the reclassification")
        wizard = self._wizard(self.controller)
        wizard.action_preview()
        wizard.action_apply()
        self.assertRecordValues(self._suite(queued), [{
            "account_id": self.sg.id, "amount": -1500.00, "cmc_cost_element_id": self.n_ond.id, "cmc_rule_id": self.r090.id,
        }])
        self.assertAlmostEqual(self._november_queue(), queue_before - 1500.00, places=2)
        self.assertAlmostEqual(self._november_analytic(), analytic_before + 1500.00, places=2)

    # ---- cost of access ------------------------------------------------------------------------------

    def test_preview_queries_do_not_grow_with_lines(self):
        # §6: «query dell'anteprima costanti» - 1 bill line vs 1 + 30 bill lines in November
        self._r029()
        MoveLine = self.env["account.move.line"].with_user(self.analyst)
        # warm-up: the first call of the user pays once its groups, access rights and record rules (ormcache); the
        # comparison is about volume, so both measures start from the same warm cache
        MoveLine._cmc_reclassify_diff(self.company, NOV, NOV_END)
        self.env.invalidate_all()
        with self._capture_queries() as small:
            MoveLine._cmc_reclassify_diff(self.company, NOV, NOV_END)
        self._bill(self.acc_consulting, 100.00, day=NOV_DAY, partner=self.partner_gamma, lines=30)
        self._rule("R-028", self.mon, sequence=28, account=self.acc_consulting)
        self.env.invalidate_all()
        with self._capture_queries() as large:
            diff = MoveLine._cmc_reclassify_diff(self.company, NOV, NOV_END)
        self.assertEqual(len(large), len(small), "the preview reads the period in batch")
        self.assertTrue(diff, "R-028 changes the 31 lines of November")
