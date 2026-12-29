"""DL-057 - security review of lot B1 (W1-W6, I1, I2, I4), each refusal tried AS the role, never as self.env.

CONTRACT (docs/decisioni.md DL-057)
- W1: ``account.account.cmc_cost_element_id`` has ``groups="cmc_base.group_cmc_user"``; the inverse refuses whoever is
  not Analyst or Controller and never touches an exclusion (it is changed from the mapping).
- W2: the engine contexts (``cmc_gl_outcomes``, ``cmc_gl_posting``, ``cmc_gl_memo``) are module object sentinels: a
  value coming from the client does not open the guard.
- W3: the reclassification checks that the company is among the user's before the sudo; ``preview_done`` is written by
  the server only; at apply the diff is computed again and must match the preview, else the preview is asked again.
- W4: ``date_to`` is a field protected by the closed months; changing the dates of an exclusion drops its approval.
- W5: the mappings have the rule ``company_id in company_ids`` (not ``parent_of``); ``action_approve`` checks the
  company before the sudo.
- I1: the statistics of a rule only for the CdG users and on the user's companies; split lines readable by CdG users only.
- I2: ``check_company`` on the destination of the forcing and the center of the manual classification.
- I4: the «accountant» assignee of the queue is chosen among the CdG users.
(W6 lives in cmc_hr_timesheet/tests/test_f2_01b_employee_rule_privacy.py.)
"""

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from .f2_01b_common import CLOSED_OCT, JAN, NOV, NOV_DAY, NOV_END, OCT, OCT_DAY, F201bCommon

FORCE_REASON = "Quota associativa di categoria"
RUN_PREVIEW = r"[Pp]review"


@tagged("post_install", "-at_install")
class TestF201bSecurity(F201bCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        common = {"company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)]}
        # an accounting administrator without any CdG group (W1)
        cls.account_admin = new_test_user(
            cls.env, login="f2bsec_acc_admin", name="F2B Amministratore contabile",
            groups="base.group_user,account.group_account_manager", **common,
        )
        # an Analyst who is also accounting administrator: the account form is writable for him (W1, no ACL shortcut)
        cls.analyst_admin = new_test_user(
            cls.env, login="f2bsec_analyst_admin", name="F2B Analista contabile",
            groups="base.group_user,account.group_account_manager,cmc_base.group_cmc_user", **common,
        )
        cls.internal = new_test_user(cls.env, login="f2bsec_internal", name="F2B Interno", groups="base.group_user", **common)

        # W5 / I1: a branch of the company, with its own Analyst and Controller
        cls.branch = cls.env["res.company"].create({"name": "F2B Filiale", "parent_id": cls.company.id})
        branch = {"company_id": cls.branch.id, "company_ids": [Command.set(cls.branch.ids)]}
        cls.branch_analyst = new_test_user(
            cls.env, login="f2bsec_branch_analyst", name="F2B Analista filiale",
            groups="base.group_user,cmc_base.group_cmc_user", **branch,
        )
        cls.branch_controller = new_test_user(
            cls.env, login="f2bsec_branch_controller", name="F2B Controller filiale",
            groups="base.group_user,cmc_base.group_cmc_manager", **branch,
        )

        # W3 / I2: an independent company B the users of the company do not belong to
        cls.data_b = cls.setup_other_company(name="F2B Beta")
        cls.company_b = cls.data_b["company"]
        cls.center_b = cls.env["account.analytic.account"].create({
            "name": "F2B B-MON", "code": "B-MON", "plan_id": cls.plan.id, "cmc_center_type": "final", "company_id": cls.company_b.id,
        })
        cls.nature_b = cls.env["cmc.cost.element"].create({"name": "Oneri B", "code": "N.OND.B", "company_id": cls.company_b.id})
        # I2: an Analyst of both companies: he can read the center of B, so only check_company can refuse the mix
        cls.analyst_ab = new_test_user(
            cls.env, login="f2bsec_analyst_ab", name="F2B Analista A+B", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.company.id, company_ids=[Command.set((cls.company | cls.company_b).ids)],
        )

    def setUp(self):
        super().setUp()
        # the engine is on: the company has a mapping (DL-035)
        self._map(self.acc_consulting, self.n_con)

    # ---- helpers -----------------------------------------------------------------------------------

    def _pending_change_in_b(self):
        """Company B: a bill of November waiting «no rule», then a rule that would route it: a reclassification of
        November in B would write. Built by the configuration user (self.env), not by the actors under test."""
        expense = self.data_b["default_account_expense"]
        self.env["cmc.account.mapping"].sudo().create({
            "company_id": self.company_b.id, "account_id": expense.id, "date_from": JAN, "outcome": "mapped",
            "element_id": self.nature_b.id,
        })
        move = self.env["account.move"].with_company(self.company_b).create({
            "move_type": "in_invoice", "partner_id": self.partner_a.id, "invoice_date": NOV_DAY, "date": NOV_DAY,
            "journal_id": self.data_b["default_journal_purchase"].id,
            "invoice_line_ids": [Command.create({
                "name": "F2B B", "quantity": 1.0, "price_unit": 700.00, "account_id": expense.id, "tax_ids": [Command.clear()],
            })],
        })
        move.action_post()
        self.env["cmc.classification.rule"].sudo().create({
            "name": "R-B rule", "code": "R-B", "sequence": 30, "company_id": self.company_b.id, "rule_type": "account",
            "date_from": JAN, "general_account_id": expense.id, "destination_id": self.center_b.id,
        })
        return move

    def _state_of(self, move):
        items = self.env["cmc.unclassified.item"].sudo().search([("move_id", "=", move.id)])
        suite = move.sudo().line_ids.analytic_line_ids.filtered(lambda line: line.cmc_origin in ("rule", "forced"))
        return sorted((item.reason, item.amount) for item in items), sorted(suite.ids)

    def _no_rule_line(self):
        """66.99 mapped on N.OND.01 without rule, a November bill waiting «no rule»; R-090 created after it."""
        self._map(self.acc_other, self.n_ond)
        bill = self._bill(self.acc_other, 1500.00, day=NOV_DAY)
        self._rule("R-090", self.sg, sequence=90, account=self.acc_other)
        return bill

    # ---- W1: the facade on the account ----------------------------------------------------------------

    def test_w1_facade_field_hidden_without_cdg_group(self):
        # DL-057 W1: groups="cmc_base.group_cmc_user": an accounting administrator without CdG does not see the field
        fields = self.env["account.account"].with_user(self.account_admin).fields_get(["cmc_cost_element_id"])
        self.assertNotIn("cmc_cost_element_id", fields)

    def test_w1_accounting_admin_without_cdg_cannot_map(self):
        # DL-057 W1: the accounting administrator without CdG writing the nature on an account is refused, and no
        # mapping is born
        with self.assertRaises(AccessError):
            self.acc_energy.with_user(self.account_admin).with_company(self.company).write({"cmc_cost_element_id": self.n_ene.id})
        self.assertFalse(self.env["cmc.account.mapping"].sudo().search([("account_id", "=", self.acc_energy.id)]))

    def test_w1_analyst_cannot_touch_an_exclusion_from_the_account(self):
        # DL-057 W1: an exclusion is changed from the mapping, never from the account: the Analyst (with the right to
        # write the account) is refused, the approved exclusion stays as it was and no new mapping is born
        exclusion = self._map(self.acc_interest, reason="financial")
        with self.assertRaises(UserError):  # ValidationError is a UserError
            self.acc_interest.with_user(self.analyst_admin).with_company(self.company).write({"cmc_cost_element_id": self.n_ond.id})
        self.assertRecordValues(exclusion, [{"outcome": "excluded", "exclusion_reason": "financial", "approved": True, "date_to": False}])
        self.assertEqual(self.env["cmc.account.mapping"].sudo().search([("account_id", "=", self.acc_interest.id)]), exclusion)

    def test_w1_analyst_maps_a_plain_account_from_the_facade(self):
        # DL-057 W1 (positive side): the Analyst can still map an account without exclusion from the facade
        self.acc_energy.with_user(self.analyst_admin).with_company(self.company).write({"cmc_cost_element_id": self.n_ene.id})
        mapping = self.env["cmc.account.mapping"].sudo().search([("account_id", "=", self.acc_energy.id), ("company_id", "=", self.company.id)])
        self.assertRecordValues(mapping, [{"outcome": "mapped", "element_id": self.n_ene.id}])

    # ---- W2: the engine contexts are sentinels ----------------------------------------------------------

    def test_w2_client_context_cannot_write_the_origin(self):
        # DL-057 W2: {"cmc_gl_outcomes": {}} from the client is not the engine: the accountant cannot set the origin
        bill = self._bill(self.acc_other, 1000.00, day=NOV_DAY, distribution=[(self.c101, 100)])
        line = self._gl_lines(bill, self.acc_other).analytic_line_ids
        self.assertEqual(line.sudo().cmc_origin, "distribution", "precondition")
        with self.assertRaises(AccessError):
            line.with_user(self.accountant).with_context(cmc_gl_outcomes={}).write({"cmc_origin": "rule"})
        self.assertEqual(line.sudo().cmc_origin, "distribution")

    def test_w2_client_posting_context_does_not_classify_a_draft(self):
        # DL-057 W2: {"cmc_gl_posting": True} from the client does not make a draft line «being posted»: forcing a
        # draft line creates no engine line
        bill = self._bill(self.acc_other, 1000.00, day=NOV_DAY, post=False)
        wizard = self.env["cmc.force.classification.wizard"].with_user(self.analyst).with_context(cmc_gl_posting=True).create({
            "move_line_id": self._gl_lines(bill, self.acc_other).id, "destination_id": self.sg.id, "reason": FORCE_REASON,
        })
        try:
            with self.env.cr.savepoint():
                wizard.action_apply()
        except UserError:
            pass  # refusing the forcing of a draft line is a correct answer too
        self.assertFalse(self._suite(bill), "no engine line on a draft entry")

    # ---- W3: reclassification ---------------------------------------------------------------------

    def test_w3_reclassify_other_company_refused(self):
        # DL-057 W3: a Controller of the company only cannot reclassify company B: refused, nothing written in B
        move = self._pending_change_in_b()
        before = self._state_of(move)
        with self.assertRaises(UserError):  # AccessError is a UserError
            wizard = self.env["cmc.reclassify.wizard"].with_user(self.controller).create({"company_id": self.company_b.id, "date": NOV})
            wizard.action_preview()
            wizard.action_apply()
        self.assertEqual(self._state_of(move), before)

    def test_w3_reclassify_other_company_without_preview_refused(self):
        # DL-057 W3: the same through the shortcut (preview_done given by the client): the company check comes before
        # the sudo, nothing is written in B
        move = self._pending_change_in_b()
        before = self._state_of(move)
        with self.assertRaises(UserError):
            self.env["cmc.reclassify.wizard"].with_user(self.controller).create(
                {"company_id": self.company_b.id, "date": NOV, "preview_done": True}
            ).action_apply()
        self.assertEqual(self._state_of(move), before)

    def test_w3_preview_done_at_create_is_ignored(self):
        # DL-057 W3: preview_done is written by the server only: given at create, Apply asks for the preview
        bill = self._no_rule_line()
        wizard = self.env["cmc.reclassify.wizard"].with_user(self.controller).create({"company_id": self.company.id, "date": NOV, "preview_done": True})
        with self.assertRaisesRegex(UserError, "Run the preview"):
            wizard.action_apply()
        self.assertFalse(self._suite(bill), "nothing reclassified")
        self.assertTrue(self._queue(bill))

    def test_w3_preview_done_by_write_is_ignored(self):
        # DL-057 W3: the same through write()
        bill = self._no_rule_line()
        wizard = self.env["cmc.reclassify.wizard"].with_user(self.controller).create({"company_id": self.company.id, "date": NOV})
        wizard.write({"preview_done": True})
        with self.assertRaisesRegex(UserError, "Run the preview"):
            wizard.action_apply()
        self.assertFalse(self._suite(bill), "nothing reclassified")

    def test_w3_apply_refused_when_the_diff_changed_after_the_preview(self):
        # DL-057 W3: the preview shows R-090 -> SG; a better rule R-089 -> COM is created afterwards: Apply computes
        # the diff again, finds another one and asks for a new preview; nothing is written
        bill = self._no_rule_line()
        wizard = self.env["cmc.reclassify.wizard"].with_user(self.controller).create({"company_id": self.company.id, "date": NOV})
        wizard.action_preview()
        self.assertTrue(wizard.preview_line_ids, "precondition: the preview shows the line")
        self._rule("R-089", self.com, sequence=89, account=self.acc_other)
        with self.assertRaisesRegex(UserError, RUN_PREVIEW):
            wizard.action_apply()
        self.assertFalse(self._suite(bill))

    # ---- W4: dates of an exclusion --------------------------------------------------------------------

    def test_w4_changing_date_to_drops_the_approval(self):
        # DL-057 W4: the Analyst closes an approved exclusion on 30/11: it must be approved again
        exclusion = self._map(self.acc_interest, reason="financial")
        exclusion.with_user(self.analyst).write({"date_to": NOV_END})
        self.assertRecordValues(exclusion, [{"date_to": NOV_END, "approved": False, "approved_by_id": False}])

    def test_w4_changing_date_from_drops_the_approval(self):
        # DL-057 W4: «cambiare le date di un'esclusione ne toglie l'approvazione» - the start too
        exclusion = self._map(self.acc_interest, reason="financial")
        exclusion.with_user(self.analyst).write({"date_from": NOV})
        self.assertRecordValues(exclusion, [{"date_from": NOV, "approved": False}])

    def test_w4_date_to_inside_a_closed_month_refused(self):
        # DL-057 W4: date_to is protected by the closed months: ending the exclusion on 15/10 with October closed would
        # change October -> refused, the exclusion unchanged
        exclusion = self._map(self.acc_interest, reason="financial")
        self._close(OCT, threshold=0)
        with self.assertRaisesRegex(UserError, CLOSED_OCT):
            exclusion.with_user(self.analyst).write({"date_to": OCT_DAY})
        self.assertRecordValues(exclusion, [{"date_to": False, "approved": True}])

    # ---- W5: mappings of the parent company -------------------------------------------------------

    def test_w5_branch_analyst_does_not_read_parent_mappings(self):
        # DL-057 W5: the engine reads the exact company: the Analyst of the branch does not see the parent's mappings
        mapping = self._map(self.acc_energy, self.n_ene)
        Mapping = self.env["cmc.account.mapping"].with_user(self.branch_analyst)
        self.assertFalse(Mapping.search([("id", "=", mapping.id)]))
        with self.assertRaises(AccessError):
            Mapping.browse(mapping.id).read(["outcome"])

    def test_w5_branch_analyst_does_not_write_parent_mappings(self):
        # DL-057 W5: nor writes them
        mapping = self._map(self.acc_energy, self.n_ene)
        with self.assertRaises(AccessError):
            mapping.with_user(self.branch_analyst).write({"date_to": NOV_END})
        self.assertFalse(mapping.date_to)

    def test_w5_branch_controller_cannot_approve_parent_exclusion(self):
        # DL-057 W5: action_approve checks the company before the sudo: the Controller of the branch is refused
        exclusion = self._map(self.acc_interest, reason="financial", approve=False)
        with self.assertRaises(AccessError):
            exclusion.with_user(self.branch_controller).action_approve()
        self.assertFalse(exclusion.approved)

    # ---- I1: statistics and split lines ------------------------------------------------------------

    def test_i1_rule_statistics_hidden_without_cdg_group(self):
        # DL-057 I1: an internal user without CdG does not see how much a rule classified
        fields = self.env["cmc.classification.rule"].with_user(self.internal).fields_get(["classified_count", "classified_amount"])
        self.assertNotIn("classified_count", fields)
        self.assertNotIn("classified_amount", fields)

    def test_i1_rule_statistics_count_only_the_user_companies(self):
        # DL-057 I1: R-030 (company) classifies 2,000.00 in the company; the branch has another 500.00 classified by
        # the same rule. The Analyst of the company only reads 1 line / 2,000.00
        rule = self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        self._bill(self.acc_consulting, 2000.00, day=NOV_DAY, partner=self.partner_gamma)
        # why by hand: a classified line of the branch, as the engine writes it (a branch uses the parent's rules); its
        # only purpose is to be counted or not by the statistics
        self.env["account.analytic.line"].sudo().create({
            "name": "F2B branch line", "account_id": self.amm.id, "amount": -500.00, "date": NOV_DAY,
            "company_id": self.branch.id, "cmc_rule_id": rule.id, "cmc_origin": "rule",
        })
        self.assertRecordValues(rule.with_user(self.analyst), [{"classified_count": 1, "classified_amount": 2000.00}])

    def test_i1_split_lines_not_readable_without_cdg_group(self):
        # DL-057 I1: the split lines of a rule are readable by the CdG users only
        rule = self._rule(
            "R-050", rule_type="split", account=self.acc_energy,
            split_line_ids=[Command.create({"destination_id": self.mon.id, "percentage": 60.0}),
                            Command.create({"destination_id": self.ver.id, "percentage": 40.0})],
        )
        split = rule.sudo().split_line_ids
        self.assertEqual(len(split), 2, "precondition")
        self.assertEqual(len(split.with_user(self.analyst).read(["percentage"])), 2, "the Analyst reads them")
        with self.assertRaises(AccessError):
            split.with_user(self.internal).read(["percentage"])

    # ---- I2: forcing towards another company ---------------------------------------------------------

    def test_i2_forcing_destination_of_another_company_refused(self):
        # DL-057 I2: check_company on the destination: a center of company B for a journal item of the company is refused
        # (today the core analytic line refuses it at the rebuild; the check moves to the forcing itself)
        bill = self._bill(self.acc_other, 1500.00, day=NOV_DAY)
        line = self._gl_lines(bill, self.acc_other)
        with self.assertRaises(UserError):  # ValidationError is a UserError
            self.env["cmc.force.classification.wizard"].with_user(self.analyst_ab).create({
                "move_line_id": line.id, "destination_id": self.center_b.id, "reason": FORCE_REASON,
            }).action_apply()
        self.assertFalse(self.env["cmc.manual.classification"].sudo().search([("move_line_id", "=", line.id)]))
        self.assertFalse(self._suite(bill))

    def test_i2_manual_classification_center_of_another_company_refused(self):
        # DL-057 I2: the same check on the model (the wizard is only one way in)
        bill = self._bill(self.acc_other, 1500.00, day=NOV_DAY)
        with self.assertRaises(UserError):  # ValidationError is a UserError
            self.env["cmc.manual.classification"].with_user(self.analyst_ab).create({
                "move_line_id": self._gl_lines(bill, self.acc_other).id, "center_id": self.center_b.id,
                "reason": FORCE_REASON, "forced_destination": True,
            })

    # ---- I4: the accountant assignee of the queue ------------------------------------------------------

    def test_i4_queue_accountant_is_a_cdg_user(self):
        # DL-057 I4: an item goes to whoever can see it: a user without CdG cannot be the «accountant» assignee, by a
        # constraint or by the domain of the field
        try:
            with self.env.cr.savepoint():
                self.company.sudo().cmc_queue_accountant_id = self.accountant
                self.env.flush_all()
            refused = False
        except (UserError, ValidationError):
            refused = True
        if refused:
            return
        domain = self.env["res.company"].fields_get(["cmc_queue_accountant_id"])["cmc_queue_accountant_id"].get("domain")
        self.assertTrue(domain, "neither a constraint nor a domain keeps a non-CdG user out")
        if isinstance(domain, str):
            domain = safe_eval(domain, {"uid": self.env.uid, "id": self.company.id, "company_id": self.company.id, "context": {}})
        offered = self.env["res.users"].search(list(domain) + [("id", "in", (self.accountant | self.analyst).ids)])
        self.assertEqual(offered, self.analyst)
