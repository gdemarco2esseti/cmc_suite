"""Fix pre-course, lane B3 (cmc_account): F04, F05, M29, M30, M31, M32 (K1), M60 (K12), K3 on the center cost report.

CONTRACT (binding for the model-dev / view-dev of B3)
- F04 / K3 / H13: the "Unclassified Cost Lines" menu (``cmc_account.menu_cmc_unclassified``) opens an
  ``ir.actions.server`` whose ``run()`` returns an act_window dict on ``account.analytic.line`` with
  domain = ``_cmc_cost_base_domain()`` + ``[("cmc_behavior", "=", False)]`` built in Python (no XML copy).
  A customer credit note is NOT in the queue, an unclassified vendor refund IS.
- F05: ``account.analytic.line.action_cmc_restore_auto_classification()`` (button "Restore automatic
  classification" on ``cmc_base.view_cmc_cost_entry_form``, next to the now visible ``cmc_classified_manually``):
  ``cmc_classified_manually`` back to False, the stored manual classification of (journal item, center) is
  forgotten and the engine re-fills the line. Usable by the Controlling User on lines of other users
  (classification gate); refused (AccessError) to a user without CMC group.
- M29: server action ``cmc_account.action_cmc_reapply_rules`` renamed (it fills only unclassified values) + help.
- M30: ``cmc.coge.reconciliation.excluded_amount`` (Monetary, output): cost of the company's EXCLUDED analytic
  lines in the span (system twins, their GL entry stays in COGE). unexplained = COGE - (COAN + excluded -
  figurative + neutral).
- M31: ``cmc.classification.rule.product_category_id`` matches with ``child_of``; the first rule by sequence wins.
- M32 / K1: the reconciliation card uses ``_cmc_dashboard_period_run`` (date_from, date_to): the run of the
  period wins over a newer one outside it; the alert is raised only with ``scope == "period"``.
- M60 / K12: ``account.analytic.line._cmc_is_direct_labour()`` (ensure_one) True iff ``cmc_cost_object_id`` is
  set and ``cmc_center_id.cmc_center_type in ("intermediate", "final")``.
- K3 (found in B2): the SQL view ``cmc.center.cost.report`` is compiled with the cost base of cmc_account
  when cmc_account is installed (credit note out, vendor refund in).
"""

from datetime import date

from freezegun import freeze_time as _freeze_time

from odoo import Command
from odoo.exceptions import AccessError
from odoo.fields import Domain
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

DAY = date(2031, 5, 12)
SPAN = {"date_from": date(2031, 5, 1), "date_to": date(2031, 5, 31)}


def _root_plan(env):
    return env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
        lambda p: p._column_name() == "account_id"
    )[:1]


class _B3AccountingCommon(AccountTestInvoicingCommon):
    """Posted documents with a 100% distribution on a CMC center, no classification rule active."""

    @classmethod
    def get_default_groups(cls):
        # why: AccountTestInvoicingCommon runs as `accountman`; CMC models are gated by the CMC groups
        return super().get_default_groups() | cls.env.ref("cmc_base.group_cmc_manager")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.AL = cls.env["account.analytic.line"]
        cls.company = cls.company_data["company"]
        # why: a rule giving a behaviour to the fixture lines would hide the cost-base rule under test
        cls.env["cmc.classification.rule"].sudo().with_context(active_test=False).search([]).write({"active": False})
        cls.center = cls.env["account.analytic.account"].create(
            {"name": "B3 center", "plan_id": _root_plan(cls.env).id, "cmc_center_type": "final", "company_id": cls.company.id}
        )
        cls.revenue = cls.company_data["default_account_revenue"]
        cls.expense = cls.company_data["default_account_expense"]
        cls.sale = cls.company_data["default_journal_sale"]
        cls.purchase = cls.company_data["default_journal_purchase"]
        cls.cmc_user = new_test_user(
            cls.env, login="b3_cmc_user", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )
        cls.outsider = new_test_user(
            cls.env, login="b3_outsider", groups="base.group_user",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )

    @classmethod
    def _post(cls, move_type, price, account, journal, distribution=None, day=DAY):
        line = {"name": "B3 %s" % move_type, "quantity": 1.0, "price_unit": price, "account_id": account.id,
                "tax_ids": [Command.clear()]}
        if distribution is not False:
            line["analytic_distribution"] = distribution or {str(cls.center.id): 100}
        move = cls.env["account.move"].with_company(cls.company).create({
            "move_type": move_type, "partner_id": cls.partner_a.id, "invoice_date": day, "date": day,
            "journal_id": journal.id, "invoice_line_ids": [Command.create(line)],
        })
        move.action_post()
        return move


@tagged("post_install", "-at_install")
class TestFixCourseB3CostBase(_B3AccountingCommon):
    """F04 + K3: the queue and the center cost report read the cost base of cmc_account."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.inv_line = cls._post("out_invoice", 1000.0, cls.revenue, cls.sale).line_ids.analytic_line_ids
        cls.out_refund_line = cls._post("out_refund", 300.0, cls.revenue, cls.sale).line_ids.analytic_line_ids
        cls.bill_line = cls._post("in_invoice", 500.0, cls.expense, cls.purchase).line_ids.analytic_line_ids
        cls.in_refund_line = cls._post("in_refund", 80.0, cls.expense, cls.purchase).line_ids.analytic_line_ids
        cls.fixture = cls.inv_line | cls.out_refund_line | cls.bill_line | cls.in_refund_line

    def _queue(self, user):
        menu = self.env.ref("cmc_account.menu_cmc_unclassified")
        action = menu.action
        self.assertEqual(action._name, "ir.actions.server", "F04: the queue is built in Python from the cost base (K3/H13)")
        result = action.with_user(user).with_context(allowed_company_ids=self.company.ids).run()
        self.assertEqual(result.get("res_model"), "account.analytic.line")
        domain = result.get("domain") or []
        if isinstance(domain, str):
            domain = safe_eval(domain, {"uid": user.id, "context": {}, "allowed_company_ids": self.company.ids})
        return self.AL.search(Domain(domain) & Domain("id", "in", self.fixture.ids))

    def test_f04_fixture_guard(self):
        # guard: one analytic line per document, none classified, signs as in the contract
        self.assertRecordValues(self.fixture, [
            {"amount": 1000.0, "cmc_behavior": False},
            {"amount": -300.0, "cmc_behavior": False},
            {"amount": -500.0, "cmc_behavior": False},
            {"amount": 80.0, "cmc_behavior": False},
        ])

    def test_f04_customer_credit_note_not_in_queue(self):
        # F04 / AD-124: a customer credit note (income account, amount < 0) is revenue, not an unclassified cost
        self.assertNotIn(self.out_refund_line, self._queue(self.cmc_user))

    def test_f04_vendor_refund_in_queue(self):
        # F04 / AD-124: an unclassified vendor refund (expense account, amount > 0) is a cost to classify
        self.assertIn(self.in_refund_line, self._queue(self.cmc_user))

    def test_f04_queue_exact_set(self):
        # F04: the controller's queue = unclassified lines of the cost base (bill + vendor refund)
        self.assertEqual(self._queue(self.cmc_user), self.bill_line | self.in_refund_line)

    def test_f04_classified_and_excluded_lines_leave_the_queue(self):
        # F04: behaviour set or excluded -> out of the queue
        self.bill_line.write({"cmc_behavior": "fixed"})
        # why sudo: cmc_excluded is superuser-only; its real producer (cmc_mrp twin) is not a dependency here
        self.in_refund_line.sudo().cmc_excluded = True
        self.assertFalse(self._queue(self.cmc_user))

    def test_f04_queue_refused_to_non_cmc_user(self):
        # F04: the queue is a controller tool; a plain internal user cannot run it
        with self.assertRaises(AccessError):
            self._queue(self.outsider)

    def _report_cost(self, user=None):
        self.env.flush_all()
        Report = self.env["cmc.center.cost.report"]
        if user:
            Report = Report.with_user(user).with_company(self.company)
        rows = Report.search([("center_id", "=", self.center.id), ("depth", "=", 0)])
        return sum(rows.mapped("cost"))

    def test_k3_center_cost_report_uses_cmc_account_cost_base(self):
        # K3 / AD-124 (found in B2): the SQL view is compiled with the override of cmc_account: 500 - 80, credit note out
        self.assertAlmostEqual(self._report_cost(), 420.0)

    def test_k3_center_cost_report_rebuilt_when_cmc_account_loads(self):
        # K3 (found in B2): the view is compiled in init(), which the loader runs only for the models of the module
        # being loaded. Compiled while loading cmc_base it carries the cmc_base cost base; cmc_account must take
        # part in the model so init() runs again after its override is in the registry, at every install/update.
        # why structural: on the 22-module DB a later module rebuilds the view by chance, so the figure test above
        # is green there and red on a cmc_base + cmc_account database
        modules = self.env["ir.model"]._get("cmc.center.cost.report").modules or ""
        self.assertIn("cmc_account", modules.replace(" ", "").split(","))

    def test_k3_center_cost_report_read_by_cmc_user(self):
        # K3: the Controlling User reads the same figure
        self.assertAlmostEqual(self._report_cost(self.cmc_user), 420.0)


@tagged("post_install", "-at_install")
class TestFixCourseB3Restore(_B3AccountingCommon):
    """F05: the manual classification can be withdrawn; the engine classifies the line again."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.rule = cls.env["cmc.classification.rule"].create({
            "name": "B3 F05 expense", "general_account_id": cls.expense.id, "company_id": cls.company.id,
            "cmc_behavior": "fixed", "cmc_directness": "indirect",
        })
        cls.bill = cls._post("in_invoice", 500.0, cls.expense, cls.purchase)

    def _line(self):
        return self.bill.line_ids.analytic_line_ids

    def _classify_by_hand(self):
        line = self._line()
        line.with_user(self.cmc_user).write({"cmc_behavior": "variable", "cmc_directness": "direct"})
        return line

    def _stored(self, line):
        return self.env["cmc.manual.classification"].sudo().search([("move_line_id", "=", line.move_line_id.id)])

    def test_f05_fixture_guard(self):
        # guard: the rule classifies the line, the hand classification overrides it and is stored
        self.assertEqual(self._line().cmc_behavior, "fixed")
        line = self._classify_by_hand()
        self.assertRecordValues(line, [{"cmc_classified_manually": True, "cmc_behavior": "variable"}])
        self.assertTrue(self._stored(line))

    def test_f05_restore_by_controller(self):
        # F05: the Controlling User restores the automatic classification on a line posted by someone else
        line = self._classify_by_hand()
        line.with_user(self.cmc_user).action_cmc_restore_auto_classification()
        self.assertRecordValues(line, [{
            "cmc_classified_manually": False, "cmc_behavior": "fixed", "cmc_directness": "indirect",
        }])

    def test_f05_restore_forgets_stored_override(self):
        # F05: the stored manual classification is forgotten, so a draft + re-post does not bring it back
        line = self._classify_by_hand()
        line.with_user(self.cmc_user).action_cmc_restore_auto_classification()
        self.assertFalse(self._stored(line))
        self.bill.button_draft()
        self.bill.action_post()
        self.assertRecordValues(self._line(), [{"cmc_classified_manually": False, "cmc_behavior": "fixed"}])

    def test_f05_restore_refused_to_non_cmc_user(self):
        # F05: a user without CMC group cannot withdraw a controller's classification
        line = self._classify_by_hand()
        with self.assertRaises(AccessError):
            line.with_user(self.outsider).action_cmc_restore_auto_classification()
        self.assertTrue(line.cmc_classified_manually)

    def test_f05_form_shows_flag_and_button(self):
        # F05: the flag is visible and the button exists on the Cost Entry form opened by the queue
        view = self.env.ref("cmc_base.view_cmc_cost_entry_form")
        arch = self.env["account.analytic.line"].with_user(self.cmc_user).get_view(view.id, "form")["arch"]
        self.assertIn('name="cmc_classified_manually"', arch)
        self.assertIn('name="action_cmc_restore_auto_classification"', arch)


@tagged("post_install", "-at_install")
class TestFixCourseB3Reconciliation(_B3AccountingCommon):
    """M30: excluded lines are an explained difference of the GL-CA reconciliation."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._post("in_invoice", 1000.0, cls.expense, cls.purchase)
        twin = cls._post("in_invoice", 400.0, cls.expense, cls.purchase).line_ids.analytic_line_ids
        # why sudo: cmc_excluded is superuser-only; its real producer (the cmc_mrp labour twin) is not a dependency
        twin.sudo().cmc_excluded = True

    def _compute(self, user=None):
        Rec = self.env["cmc.coge.reconciliation"]
        if user:
            Rec = Rec.with_user(user).with_company(self.company)
        rec = Rec.create({**SPAN, "name": "B3 M30", "company_id": self.company.id})
        rec.action_compute()
        return rec

    def test_m30_excluded_is_explained(self):
        # M30: COGE 1400 = COAN 1000 + excluded 400 -> unexplained 0
        rec = self._compute()
        self.assertRecordValues(rec, [{
            "coge_amount": 1400.0, "coan_amount": 1000.0, "excluded_amount": 400.0,
            "figurative_amount": 0.0, "neutral_amount": 0.0, "unexplained_amount": 0.0,
        }])

    def test_m30_controller_computes_excluded(self):
        # M30: the Controlling User gets the same explained figure
        rec = self._compute(self.cmc_user)
        self.assertAlmostEqual(rec.excluded_amount, 400.0)
        self.assertAlmostEqual(rec.unexplained_amount, 0.0)

    def test_m30_partial_distribution_still_unexplained(self):
        # M30: only the excluded twin is explained, a 50% distribution still is not
        self._post("in_invoice", 200.0, self.expense, self.purchase, {str(self.center.id): 50})
        rec = self._compute()
        self.assertAlmostEqual(rec.excluded_amount, 400.0)
        self.assertAlmostEqual(rec.unexplained_amount, 100.0)

    def test_m30_reset_clears_excluded(self):
        # M30 / K2: excluded_amount is an output, cleared by reset to draft
        rec = self._compute()
        rec.action_reset_to_draft()
        self.assertFalse(rec.excluded_amount)


@tagged("post_install", "-at_install")
class TestFixCourseB3Rules(TransactionCase):
    """M29 + M31: rule action wording; category rules cover the sub-categories."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.AL = cls.env["account.analytic.line"]
        cls.Rule = cls.env["cmc.classification.rule"]
        cls.Rule.with_context(active_test=False).search([]).write({"active": False})
        cls.center = cls.env["account.analytic.account"].create(
            {"name": "B3 M31 center", "plan_id": _root_plan(cls.env).id, "cmc_center_type": "final"}
        )
        cls.account = cls.env["account.account"].create({"name": "B3 M31", "code": "609931", "account_type": "expense"})
        Categ = cls.env["product.category"]
        cls.parent = Categ.create({"name": "B3 Materials"})
        cls.child = Categ.create({"name": "B3 Steel", "parent_id": cls.parent.id})
        cls.grandchild = Categ.create({"name": "B3 Steel sheets", "parent_id": cls.child.id})
        cls.product = cls.env["product.product"].create({"name": "B3 sheet", "categ_id": cls.grandchild.id})
        cls.cmc_user = new_test_user(cls.env, login="b3_rules_user", groups="base.group_user,cmc_base.group_cmc_user")

    def _line(self, product=None):
        return self.AL.create({
            "name": "B3 M31", "account_id": self.center.id, "general_account_id": self.account.id,
            "amount": -100.0, "product_id": (product or self.product).id,
        })

    def test_m29_reapply_action_renamed_with_help(self):
        # M29: the action fills only empty values: its name says "unclassified" and it explains itself
        action = self.env.ref("cmc_account.action_cmc_reapply_rules").with_context(lang="en_US")
        self.assertNotEqual(action.name, "Re-apply Classification Rules")
        self.assertIn("unclassified", action.name.lower())
        self.assertTrue(action.help)

    def test_m31_parent_category_rule_covers_descendants(self):
        # M31: a rule on "Materials" classifies a product of "Materials / Steel / Steel sheets"
        self.Rule.create({"name": "B3 parent", "product_category_id": self.parent.id, "cmc_behavior": "variable"})
        self.assertEqual(self._line().cmc_behavior, "variable")

    def test_m31_specific_rule_first_by_sequence_wins(self):
        # M31: the more specific rule placed first by sequence wins over the parent one
        self.Rule.create({"name": "B3 parent", "sequence": 20, "product_category_id": self.parent.id, "cmc_behavior": "fixed"})
        self.Rule.create({"name": "B3 child", "sequence": 10, "product_category_id": self.child.id, "cmc_behavior": "variable"})
        self.assertEqual(self._line().cmc_behavior, "variable")

    def test_m31_sibling_category_not_matched(self):
        # M31: child_of goes down only: a rule on "Steel" does not take a product of the parent or of a sibling
        sibling = self.env["product.category"].create({"name": "B3 Plastics", "parent_id": self.parent.id})
        other = self.env["product.product"].create({"name": "B3 granule", "categ_id": sibling.id})
        self.Rule.create({"name": "B3 child", "product_category_id": self.child.id, "cmc_behavior": "variable"})
        self.assertFalse(self._line(other).cmc_behavior)

    def test_m31_reapply_by_controller(self):
        # M31 / M29: the Controlling User re-applies a new parent-category rule to the unclassified lines
        line = self._line()
        self.assertFalse(line.cmc_behavior)
        self.Rule.create({"name": "B3 parent", "product_category_id": self.parent.id, "cmc_behavior": "fixed"})
        self.env.ref("cmc_account.action_cmc_reapply_rules").with_user(self.cmc_user).with_context(
            active_model="account.analytic.line", active_ids=line.ids).run()
        self.assertEqual(line.cmc_behavior, "fixed")

    def test_m31_query_count_does_not_grow_with_lines(self):
        # M31 / AD-114: the category ancestry is resolved without one query per line (bill with many lines)
        def measure(count):
            products = self.env["product.product"].create([
                {"name": "B3 vol %s" % i, "categ_id": self.env["product.category"].create(
                    {"name": "B3 vol %s" % i, "parent_id": self.child.id}).id}
                for i in range(count)
            ])
            lines = self.AL.create([
                {"name": "B3 vol", "account_id": self.center.id, "general_account_id": self.account.id,
                 "amount": -10.0, "product_id": product.id}
                for product in products
            ])
            rule.active = True
            self.env.flush_all()
            self.env.invalidate_all()
            before = self.cr.sql_log_count
            lines._cmc_auto_classify()
            spent = self.cr.sql_log_count - before
            self.assertEqual(set(lines.mapped("cmc_behavior")), {"fixed"}, "guard: the parent rule classified every line")
            rule.active = False
            return spent

        rule = self.Rule.create({"name": "B3 vol", "product_category_id": self.parent.id, "cmc_behavior": "fixed", "active": False})
        small = measure(3)
        large = measure(40)
        self.assertLessEqual(large, small + 3, f"query count grows with the lines: {small} -> {large}")


@tagged("post_install", "-at_install")
class TestFixCourseB3DirectLabour(TransactionCase):
    """M60 / K12: direct labour = cost object resolved AND productive center (intermediate or final)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        AA = cls.env["account.analytic.account"]
        plan = _root_plan(cls.env)
        cls.aux = AA.create({"name": "B3 M60 aux", "plan_id": plan.id, "cmc_center_type": "auxiliary"})
        cls.inter = AA.create({"name": "B3 M60 inter", "plan_id": plan.id, "cmc_center_type": "intermediate"})
        cls.final = AA.create({"name": "B3 M60 final", "plan_id": plan.id, "cmc_center_type": "final"})
        product = cls.env["product.product"].create({"name": "B3 M60 product"})
        cls.obj = cls.env["cmc.cost.object"]._cmc_ensure_objects(product)

    def _line(self, center, with_object):
        return self.env["account.analytic.line"].create({
            "name": "B3 M60", "account_id": center.id, "amount": -50.0,
            "cmc_cost_object_id": self.obj.id if with_object else False,
        })

    def test_m60_fixture_guard(self):
        # guard: the cost object exists and the line resolves its center
        self.assertTrue(self.obj)
        self.assertEqual(self._line(self.inter, True).cmc_center_id, self.inter)

    def test_m60_object_on_intermediate_is_direct(self):
        # M60: object + productive (intermediate) center -> direct labour
        self.assertTrue(self._line(self.inter, True)._cmc_is_direct_labour())

    def test_m60_object_on_final_is_direct(self):
        # M60 / K12: "final" is productive too
        self.assertTrue(self._line(self.final, True)._cmc_is_direct_labour())

    def test_m60_object_on_auxiliary_is_indirect(self):
        # M60: an auxiliary center never takes direct labour, even with an object
        self.assertFalse(self._line(self.aux, True)._cmc_is_direct_labour())

    def test_m60_no_object_on_intermediate_is_indirect(self):
        # M60 / M90: without a cost object the labour is indirect
        self.assertFalse(self._line(self.inter, False)._cmc_is_direct_labour())

    def test_m60_no_object_on_auxiliary_is_indirect(self):
        # M60: neither condition holds
        self.assertFalse(self._line(self.aux, False)._cmc_is_direct_labour())

    def test_m60_requires_one_line(self):
        # K12: the predicate is per line (ensure_one)
        lines = self._line(self.inter, True) | self._line(self.aux, True)
        with self.assertRaises(ValueError):
            lines._cmc_is_direct_labour()


@tagged("post_install", "-at_install")
class TestFixCourseB3Dashboard(TransactionCase):
    """M32 / K1: the reconciliation card follows the period rule; alerts only on the run of the period."""

    freeze_time = _freeze_time("2026-12-31 12:00:00")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "B3 Dash Account"})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        cls.user = new_test_user(
            cls.env, login="b3_dash_user", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )

    def _run(self, date_from, date_to, **outputs):
        rec = self.env["cmc.coge.reconciliation"].create(
            {"name": "B3 DASH %s" % date_to, "company_id": self.company.id, "date_from": date_from, "date_to": date_to}
        )
        rec.with_context(cmc_run_state=CMC_RUN_STATE).write({**outputs, "state": "done"})
        return rec

    def _data(self, period):
        return self.env["cmc.cockpit"].with_user(self.user).with_context(
            allowed_company_ids=[self.company.id]).get_dashboard_data(period)

    @staticmethod
    def _item(items, key):
        return next((item for item in items if item["key"] == key), None)

    @staticmethod
    def _raws(card):
        return [f["raw"] for f in card["figures"]]

    def test_m32_run_of_period_wins_over_newer(self):
        # M32 / K1: Q1 shows the Q1 run, not the newer Q2 one, and no alert from Q2
        self._run(date(2026, 1, 1), date(2026, 3, 31), coge_amount=111.0, coan_amount=111.0, unexplained_amount=0.0)
        self._run(date(2026, 4, 1), date(2026, 6, 30), coge_amount=999.0, coan_amount=949.0, unexplained_amount=50.0)
        data = self._data({"kind": "quarter", "ref": "2026-02-10"})
        card = self._item(data["cards"], "account.reconciliation")
        self.assertEqual(card["scope"], "period")
        self.assertIn(111.0, self._raws(card))
        self.assertNotIn(999.0, self._raws(card))
        self.assertIsNone(self._item(data["alerts"], "account.unexplained"))

    def test_m32_alert_on_run_of_period_despite_newer(self):
        # M32 / K1: the unexplained difference of the Q1 run is alerted on Q1 even if a newer run is clean
        q1 = self._run(date(2026, 1, 1), date(2026, 3, 31), unexplained_amount=40.0)
        self._run(date(2026, 4, 1), date(2026, 6, 30), unexplained_amount=0.0)
        alert = self._item(self._data({"kind": "quarter", "ref": "2026-02-10"})["alerts"], "account.unexplained")
        self.assertIsNotNone(alert)
        self.assertEqual([list(leaf) for leaf in alert["domain"]], [["id", "=", q1.id]])

    def test_m32_out_of_period_run_is_muted_without_alert(self):
        # M32 / K1: no run in June -> the latest one is shown "out of period", its difference is not alerted
        self._run(date(2026, 1, 1), date(2026, 3, 31), coge_amount=100.0, unexplained_amount=25.0)
        data = self._data({"kind": "month", "ref": "2026-06-10"})
        card = self._item(data["cards"], "account.reconciliation")
        self.assertEqual(card["scope"], "out_of_period")
        self.assertFalse(card["in_period"])
        self.assertIsNone(self._item(data["alerts"], "account.unexplained"))


@tagged("post_install", "-at_install")
class TestFixCourseB3QueueReload(TransactionCase):
    """Ronin RN-001 (on ac42): reloading the queue (F5, a copied link, a bookmark) must run the server action again.

    The web client puts ``action.path`` of the server action in the URL; without a path it falls back to the id of the
    act_window it returned, which has no domain since AD-124, and a reload showed every analytic line as "unclassified".
    """

    def test_rn001_queue_url_reruns_the_server_action(self):
        server = self.env.ref("cmc_account.action_cmc_unclassified_queue")
        window = self.env.ref("cmc_account.action_cmc_unclassified_lines")
        self.assertEqual(server.path, "cmc-unclassified-lines")
        self.assertFalse(window.path, "the act_window must not claim the URL: its domain is built only by the server action")
        self.assertEqual(self.env["ir.actions.actions"].search([("path", "=", "cmc-unclassified-lines")]).id, server.id)
