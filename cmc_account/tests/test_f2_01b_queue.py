"""FS-0106 RF-INT-003/004 (DL-034, DL-037, DL-047) - the queue of unclassified journal items and the forcings.

CONTRACT (docs/plans/2026-12-21-fase2-01-lotto-B.md §4.3, §4.5)
- ``cmc.unclassified.item``: one row per (journal item, reason): ``move_line_id``, ``move_id``, ``account_id``,
  ``partner_id``, ``company_id``, ``date``, ``amount`` (positive cost, residual share), ``reason`` (unmapped / no_rule /
  closed_center / asset_without_center / employee_without_center / no_employee_cost), ``reason_detail``, ``age``
  (today - date, not stored), ``is_old`` (age > ``res.company.cmc_queue_old_days``, default 10), ``user_id`` (default
  ``cmc_queue_accountant_id`` for «unmapped», ``cmc_queue_analyst_id`` for the others). Only ``user_id`` is writable.
  ACL: Analyst / Controller read + write user_id; nobody without CdG.
- ``account.analytic.line._cmc_queue_action()`` opens the queue.
- Wizard ``cmc.force.classification.wizard`` (``item_id`` | ``move_line_id``, ``destination_id``, ``element_id``,
  ``cmc_behavior``, ``cmc_directness``, ``reason``): ``action_apply()`` -> «Give the reason for the forcing.» without
  reason (AC-08); else a ``cmc.manual.classification`` with ``forced_destination=True`` and the suite rebuilt.
- ``cmc.manual.classification``: ``reason``, ``forced_destination``, ``active``, ``cancelled_by_id``,
  ``cancelled_on``; ``action_cancel()`` (Analyst) keeps the history.
- Period close: the «Unclassified» blocking check = |sum amount| of the queue items of the month (DL-034).

Numbers: FS-0106 AC-07..10 - bill 2026/1187, 1,500.00 on 66.99 (not mapped) posted on 23/10/2026; the Analyst opens
the queue on 01/11/2026 (age 9 days); forcing on SG «Quota associativa di categoria».
"""

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import freeze_time, new_test_user, tagged

from .f2_01b_common import CLOSED_OCT, OCT, OCT_23, OCT_DAY, F201bCommon

FORCE_REASON = "Quota associativa di categoria"


@tagged("post_install", "-at_install")
class TestF201bQueue(F201bCommon):
    """FS-0106 US-04/05: the Analyst knows every day how much is missing, and resolves the single cases with a reason."""

    def setUp(self):
        super().setUp()
        # the engine is on: the company has a mapping (DL-035); 66.99 stays unmapped
        self._map(self.acc_consulting, self.n_con)
        self.company.sudo().write({"cmc_queue_accountant_id": self.accountant.id, "cmc_queue_analyst_id": self.analyst.id})
        self.bill = self._bill(self.acc_other, 1500.00, day=OCT_23)

    def _item(self):
        items = self._queue(self.bill)
        self.assertEqual(len(items), 1, "precondition: the 1,500.00 line is in the queue")
        return items

    def _force(self, reason=FORCE_REASON, user=None, **vals):
        wizard = self.env["cmc.force.classification.wizard"].with_user(user or self.analyst).create({
            "item_id": self._item().id, "destination_id": self.sg.id, "reason": reason, **vals,
        })
        return wizard.action_apply()

    def _forcing(self, active=True):
        return self.env["cmc.manual.classification"].sudo().with_context(active_test=False).search([
            ("move_line_id", "=", self._gl_lines(self.bill, self.acc_other).id), ("active", "=", active),
        ])

    # ---- AC-07 ------------------------------------------------------------------------------------

    def test_ac07_queue_row_seen_by_the_analyst(self):
        # FS-0106 AC-07: on 01/11/2026 the queue shows 1 row, 1,500.00, «Conto non mappato», 9 days, assigned to the Contabile
        with freeze_time("2026-11-01"):
            items = self.env["cmc.unclassified.item"].with_user(self.analyst).search([("company_id", "=", self.company.id)])
            self.assertRecordValues(items, [{
                "move_id": self.bill.id, "account_id": self.acc_other.id, "partner_id": self.partner_a.id,
                "amount": 1500.00, "reason": "unmapped", "age": 9, "is_old": False, "user_id": self.accountant.id,
                "date": OCT_23,
            }])

    def test_ac07_old_after_the_company_days(self):
        # spec §6: «giorni oltre i quali una riga in coda è vecchia» (default 10)
        self.assertEqual(self.company.cmc_queue_old_days, 10)
        with freeze_time("2026-11-03"):
            item = self._item()
            item.invalidate_recordset(["age", "is_old"])
            self.assertRecordValues(item, [{"age": 11, "is_old": True}])

    def test_no_rule_assigned_to_the_analyst(self):
        # FS-0106 §5.3: default assignee the Analyst for every reason but «unmapped»
        self._map(self.acc_energy, self.n_ene)
        bill = self._bill(self.acc_energy, 14000.00)
        self.assertRecordValues(self._queue(bill), [{"reason": "no_rule", "user_id": self.analyst.id, "amount": 14000.00}])

    def test_queue_action_opens_the_new_queue(self):
        # §4.3: «Coda dei non classificati» opens on the journal-item queue
        action = self.env["account.analytic.line"].with_user(self.analyst)._cmc_queue_action()
        self.assertEqual(action["res_model"], "cmc.unclassified.item")

    def test_reason_selection(self):
        # FS-0106 §5.3 motives (+ DL-039 «No employee cost»)
        keys = dict(self.env["cmc.unclassified.item"]._fields["reason"].selection)
        self.assertEqual(set(keys), {
            "unmapped", "no_rule", "closed_center", "asset_without_center", "employee_without_center", "no_employee_cost",
        })

    # ---- rights ---------------------------------------------------------------------------------------

    def test_analyst_changes_only_the_assignee(self):
        # §4.3: «Unico campo scrivibile dall'utente: user_id»
        item = self._item().with_user(self.analyst)
        item.user_id = self.controller
        self.assertEqual(item.user_id, self.controller)
        with self.assertRaises(UserError):
            item.write({"amount": 1.0})
        self.assertEqual(self._item().amount, 1500.00)

    def test_queue_refused_without_cdg(self):
        # §5.1: the queue is CdG data; an accountant without CdG groups does not read it
        with self.assertRaises(AccessError):
            self.env["cmc.unclassified.item"].with_user(self.accountant).search([])
        with self.assertRaises(AccessError):
            self.env["account.analytic.line"].with_user(self.accountant)._cmc_queue_action()

    def test_queue_of_another_company_hidden(self):
        # §5.1: record rule «company_id in company_ids»
        other = self.setup_other_company(name="F2B queue other")["company"]
        outsider = new_test_user(
            self.env, login="f2b_queue_outsider", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=other.id, company_ids=[(6, 0, other.ids)],
        )
        self.assertFalse(self.env["cmc.unclassified.item"].with_user(outsider).search([]))

    # ---- AC-08 / AC-09 forcing ------------------------------------------------------------------------

    def test_ac08_forcing_without_reason_refused(self):
        # FS-0106 AC-08: «Indica il motivo della forzatura»
        with self.assertRaisesRegex(UserError, r"Give the reason for the forcing\."):
            self._force(reason=False)
        self.assertTrue(self._queue(self.bill))
        self.assertFalse(self._forcing())

    def test_ac09_forcing_with_reason(self):
        # FS-0106 AC-09: SG, origin «Forcing», author/date/reason; queue empty; nature empty while 66.99 is unmapped
        self._force()
        self.assertRecordValues(self._suite(self.bill), [{
            "account_id": self.sg.id, "amount": -1500.00, "cmc_origin": "forced", "cmc_cost_element_id": False,
        }])
        forcing = self._forcing()
        self.assertRecordValues(forcing, [{
            "reason": FORCE_REASON, "forced_destination": True, "center_id": self.sg.id, "create_uid": self.analyst.id,
        }])
        self.assertTrue(forcing.create_date)
        self.assertEqual(self._suite(self.bill).cmc_forcing_id, forcing)
        self.assertFalse(self._queue(self.bill))

    # ---- AC-10 cancel ------------------------------------------------------------------------------------

    def test_ac10_cancel_forcing_back_to_queue_with_history(self):
        # FS-0106 AC-10: «Annulla forzatura» -> back in the queue «Conto non mappato»; history keeps the cancelled one
        self._force()
        forcing = self._forcing()
        forcing.with_user(self.analyst).action_cancel()
        self.assertRecordValues(self._queue(self.bill), [{"reason": "unmapped", "amount": 1500.00}])
        self.assertFalse(self._suite(self.bill))
        self.assertRecordValues(self._forcing(active=False), [{
            "reason": FORCE_REASON, "cancelled_by_id": self.analyst.id, "active": False,
        }])
        self.assertTrue(forcing.cancelled_on)

    def test_cancelled_forcing_allows_a_new_one(self):
        # DL-037: the unique index is partial (WHERE active): the history does not block a new forcing
        self._force()
        self._forcing().with_user(self.analyst).action_cancel()
        self._force(reason="Second thought")
        self.assertEqual(len(self._forcing()), 1)
        self.assertEqual(len(self._forcing(active=False)), 1)

    # ---- closed period ---------------------------------------------------------------------------------

    def test_forcing_in_closed_month_refused(self):
        # FS-0106 §7.2: «Forzatura su un periodo chiuso» -> «Il periodo di ottobre 2026 è chiuso per la versione Consuntivo»
        self._close(OCT, threshold=10**9)
        with self.assertRaisesRegex(UserError, CLOSED_OCT):
            self._force()

    def test_close_blocked_by_the_queue(self):
        # FS-0105 AC-04 on the new queue (DL-034): 1,500.00 in the October queue, threshold 0 -> close refused
        period = self._period(OCT)
        with self.assertRaises(UserError) as caught:
            period.with_user(self.controller).action_close()
        message = str(caught.exception)
        self.assertIn("The period cannot be closed: 1 blocking check(s) not passed", message)
        self.assertIn("Unclassified", message)
        self.assertIn("1,500.00", message)
        self.assertEqual(period.state, "open")

    def test_forced_line_does_not_block_the_close(self):
        # DL-034: a forcing without nature nor behavior empties the queue, and the queue is what blocks
        self._force()
        self.assertFalse(self._suite(self.bill).cmc_behavior, "the forced line has no behavior")
        period = self._period(OCT)
        period.with_user(self.controller).action_close()
        self.assertEqual(period.state, "closed")

    def test_queue_of_november_does_not_block_october(self):
        # DL-013 on the new queue: only the items of the month count
        self._bill(self.acc_other, 900.00, day=OCT_DAY.replace(month=11))
        self._force()
        period = self._period(OCT)
        period.with_user(self.controller).action_close()
        self.assertEqual(period.state, "closed")
