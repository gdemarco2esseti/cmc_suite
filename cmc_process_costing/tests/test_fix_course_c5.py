"""Fix anomalie pre-corso, corsia C5, on ``cmc_process_costing`` (ADR_fix: F03, F21, M92, M93, M94, M97, M98).

CONTRACT
- F03 / K13: a ``cmc_base.group_cmc_user`` cannot delete a process run, not even a draft one (ACL 1,1,1,0);
  the ``group_cmc_manager`` still can (draft only, the mixin refuses a computed run).
- F21: ``action_cmc_prefill()`` writes only the quantities it found. With a source run (previous month or upstream
  department) but NO MRP fact of the month, ``units_completed`` / ``units_spoiled`` typed by hand stay as they are, the
  beginning WIP still comes from the previous month, and the action returns a client notification
  (``{"type": "ir.actions.client", "tag": "display_notification", ...}``) telling the user that no MRP quantity was found.
- M92: the department (``center_id``) is restricted to CMC centers: the domain (field or form view) mentions
  ``cmc_center_type``.
- M93 / AD-124 (K3): the period cost of the department reads the cost base only: a revenue on the department (a positive
  unclassified line without GL account, or a line on a revenue GL account) is NOT part of the conversion cost.
- M94: ``previous_run_id`` must be the run of the month IMMEDIATELY before (FIFO continuity): skipping a month is a
  ValidationError.
- M97: with an upstream department the started units are derived: ``units_started`` is read-only in the form when
  ``previous_dept_run_id`` is set.
- M98: the cost of production report prints computed runs only: rendering it on a draft run raises UserError.
"""

from dateutil.relativedelta import relativedelta
from lxml import etree

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import new_test_user, tagged

from .common import D1_TYPED, N_FROM, N_TO, P_FROM, REPORT_XMLID, ProcessCase

N2_FROM = P_FROM + relativedelta(months=2)
N2_TO = N2_FROM + relativedelta(months=1, days=-1)


@tagged("post_install", "-at_install")
class TestFixCourseC5Process(ProcessCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.manager = new_test_user(
            cls.env, login="c5_process_manager", groups="base.group_user,cmc_base.group_cmc_manager",
            company_id=cls.company.id,
        )

    # ---- F03 ---------------------------------------------------------------

    def test_f03_cmc_user_cannot_delete_a_draft_run(self):
        # F03 / K13: the user (ACL 1110) does not delete process runs, draft included
        run = self._run(env=self.env(user=self.user), prefill=False, compute=False)
        with self.assertRaises(AccessError):
            run.with_user(self.user).unlink()
        self.assertTrue(run.exists())

    def test_f03_manager_deletes_a_draft_run(self):
        # F03: deleting stays a manager action (draft run)
        run = self._run(prefill=False, compute=False)
        run.with_user(self.manager).unlink()
        self.assertFalse(run.exists())

    def test_f03_manager_cannot_delete_a_computed_run(self):
        # F03 (B1 mixin): a computed run is reset to draft before deleting it, manager included
        run = self._d1()
        with self.assertRaises(UserError):
            run.with_user(self.manager).unlink()

    # ---- F21 ---------------------------------------------------------------

    def test_f21_prefill_without_mrp_facts_keeps_typed_quantities(self):
        # F21: previous month linked, no MO in the month -> typed completed/spoiled stay, beginning WIP still prefilled
        prev = self._d1()
        run = self._run(
            typed={"ending_units": 0.0, "units_completed": 150.0, "units_spoiled": 10.0},
            previous_run_id=prev.id, date_from=N_FROM, date_to=N_TO, prefill=False, compute=False,
            env=self.env(user=self.user),
        )
        run.with_user(self.user).action_cmc_prefill()
        run.invalidate_recordset()
        self.assertRecordValues(run, [{
            "units_completed": 150.0, "units_spoiled": 10.0,
            "beginning_units": 200.0, "beginning_pct_materials": 100.0, "beginning_pct_conversion": 50.0,
        }])

    def test_f21_prefill_without_mrp_facts_returns_a_message(self):
        # F21: the user is told that no MRP quantity was found (the typed ones were kept)
        prev = self._d1()
        run = self._run(typed={"ending_units": 0.0, "units_completed": 150.0}, previous_run_id=prev.id,
                        date_from=N_FROM, date_to=N_TO, prefill=False, compute=False)
        result = run.with_user(self.user).action_cmc_prefill()
        self.assertIsInstance(result, dict, "F21: the prefill must return a notification, not True")
        self.assertEqual(result.get("type"), "ir.actions.client")
        self.assertEqual(result.get("tag"), "display_notification")

    def test_f21_prefill_with_mrp_facts_still_overwrites(self):
        # F21 (guard): when MRP facts exist the found quantities are written as before
        run = self._run(typed={**D1_TYPED, "units_completed": 1.0, "units_spoiled": 1.0}, compute=False)
        self.assertRecordValues(run, [{"units_completed": 900.0, "units_spoiled": 100.0}])

    # ---- M92 ---------------------------------------------------------------

    def test_m92_department_restricted_to_cmc_centers(self):
        # M92: the department picker offers CMC centers only (field domain or form view domain)
        Run = self.env["cmc.process.run"]
        field_domain = str(Run._fields["center_id"].domain or "")
        arch = etree.fromstring(Run.get_view(self.env.ref("cmc_process_costing.view_cmc_process_run_form").id, "form")["arch"])
        view_domains = " ".join(node.get("domain") or "" for node in arch.xpath("//field[@name='center_id']"))
        self.assertIn("cmc_center_type", field_domain + " " + view_domains)

    # ---- M93 ---------------------------------------------------------------

    def test_m93_revenue_without_account_is_not_conversion(self):
        # M93 / AD-124: a positive unclassified line on the department is revenue, out of the conversion cost
        self.AL.create({"name": "C5 revenue", "account_id": self.d1.id, "amount": 5000.0, "company_id": self.company.id})
        run = self._d1()
        self.assertAlmostEqual(self._line(run, "conversion").period_cost, 58800.0)

    def test_m93_revenue_account_line_is_not_conversion(self):
        # M93 / AD-124 (cmc_account base): a line on a revenue GL account is out of the cost base, whatever its sign
        income = self.env["account.account"].create({"name": "C5 Ricavi", "code": "C5REV1", "account_type": "income"})
        self.AL.create({
            "name": "C5 revenue GL", "account_id": self.d1.id, "amount": 3000.0, "company_id": self.company.id,
            "general_account_id": income.id,
        })
        run = self._d1()
        self.assertAlmostEqual(self._line(run, "conversion").period_cost, 58800.0)

    # ---- M94 ---------------------------------------------------------------

    def test_m94_previous_run_must_be_the_month_immediately_before(self):
        # M94: FIFO continuity - a previous run two months back is refused
        prev = self._d1()
        with self.assertRaises(ValidationError):
            self._run(typed={"ending_units": 0.0}, previous_run_id=prev.id, date_from=N2_FROM, date_to=N2_TO,
                      prefill=False, compute=False)

    def test_m94_immediately_previous_month_accepted(self):
        # M94 (guard): the month right before is the valid source
        prev = self._d1()
        run = self._run(typed={"ending_units": 0.0}, previous_run_id=prev.id, date_from=N_FROM, date_to=N_TO,
                        prefill=False, compute=False)
        self.assertEqual(run.previous_run_id, prev)

    # ---- M97 ---------------------------------------------------------------

    def test_m97_started_units_readonly_with_upstream_department(self):
        # M97: with an upstream department the started units are derived, not typed
        arch = etree.fromstring(self.env["cmc.process.run"].get_view(
            self.env.ref("cmc_process_costing.view_cmc_process_run_form").id, "form")["arch"])
        nodes = arch.xpath("//field[@name='units_started']")
        self.assertTrue(nodes)
        for node in nodes:
            self.assertIn("previous_dept_run_id", node.get("readonly") or "",
                          "units_started must be read-only when an upstream department run is set")

    # ---- M98 ---------------------------------------------------------------

    def test_m98_report_refused_on_draft_run(self):
        # M98: a draft run has no cost of production to print (tables would be zero)
        run = self._run(env=self.env(user=self.user), compute=False)
        with self.assertRaises(UserError):
            self.env["ir.actions.report"].with_user(self.user)._render_qweb_pdf(REPORT_XMLID, run.ids)

    def test_m98_report_still_prints_computed_run(self):
        # M98 (guard): a computed run prints
        run = self._d1(env=self.env(user=self.user))
        content, _report_type = self.env["ir.actions.report"].with_user(self.user)._render_qweb_pdf(REPORT_XMLID, run.ids)
        self.assertTrue(content)
