"""FS-0307 - the decision document: alternatives, classified entries, snapshot, approval, revision, ex-post check.

Contract: ``h3_common`` §1. One test per acceptance criterion (AC-01..AC-16), then the rules of §11 and the errors of §7.2
no criterion covers, then the rights of §3, each one acting as the user it names.
"""

import io
from datetime import date

from freezegun import freeze_time
from lxml import html as lxml_html
from openpyxl import load_workbook

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged
from odoo.tools import format_date

from odoo.addons.cmc_base.models.cmc_utils import company_day
from odoo.addons.cmc_base.tests.day_common import SUMMER, WINTER, CompanyDayMixin

from .h3_common import APPROVED_MSG, APPROVER, CURRENT, DAY, EVALUATION_MSG, PREPARER_MSG, YEAR_FROM, YEAR_TO, H3Case

REPORT = "cmc_direct_costing.action_report_cmc_decision"
REASON = "external cost above the saving"


class Fs0307Case(CompanyDayMixin, H3Case):
    def _entry_of(self, decision, name):
        return decision.entry_ids.filtered(lambda entry: entry.name == name)

    def _cell(self, entry, alternative):
        return entry.amount_ids.filtered(lambda cell: cell.alternative_id == alternative)

    def _text(self, decision, user=None):
        report = self._as(user or self.direction, self.env["ir.actions.report"])
        content = report._render_qweb_html(REPORT, decision.ids)[0]
        return " ".join(lxml_html.fromstring(content.decode()).text_content().split())


@tagged("post_install", "-at_install")
class TestH3Fs0307Criteria(Fs0307Case):
    def test_ac01_differential_result(self):
        # FS-0307 AC-01 / §8.1: 16,000 ceasing - 20,000 source = -4,000, live at the save of the last entry
        decision = self._vans()
        self.assertRecordValues(self._other(decision), [
            {"benefits": 16000.0, "costs": 20000.0, "differential": -4000.0, "excluded_total": 43000.0},
        ])
        self.assertEqual(self._current(decision).differential, 0.0)

    def test_ac02_totals_give_the_same_difference(self):
        # FS-0307 AC-02 / §8.3: 59,000 against 63,000 with the irrelevant entries, the same -4,000
        decision = self._vans()
        current, other = self._current(decision), self._other(decision)
        self.assertEqual((current.total_cost, other.total_cost), (59000.0, 63000.0))
        self.assertEqual(current.total_cost - other.total_cost, other.differential)
        self.assertEqual(current.relevant_cost - other.relevant_cost, other.differential)

    def test_ac03_classification_proposed_from_the_nature(self):
        # FS-0307 AC-03: avoidable wages cease, the supervision that is not avoidable is irrelevant
        decision = self._vans()
        for name, expected in (
            ("Technician wages, 1,600 h", "ceasing_cost"), ("Technician wages, 800 h", "irrelevant"),
            ("Supervisor", "irrelevant"), ("External service", "source_cost"),
        ):
            with self.subTest(name):
                self.assertRecordValues(self._entry_of(decision, name), [
                    {"proposed_classification": expected, "classification": expected, "is_reclassified": False},
                ])

    def test_ac04_reclassification_with_reason(self):
        # FS-0307 AC-04: with the fleet replaced the supervisor goes too: ceasing costs +35,000
        decision = self._vans()
        other, entry = self._other(decision), self._entry_of(decision, "Supervisor")
        before = other.benefits
        entry.write({"classification": "ceasing_cost", "classification_reason": "The whole fleet is replaced"})
        self._cell(entry, other).amount = 0.0
        self.assertRecordValues(entry, [{
            "proposed_classification": "irrelevant", "classification": "ceasing_cost", "is_reclassified": True,
            "classification_reason": "The whole fleet is replaced",
        }])
        self.assertEqual(other.benefits - before, 35000.0)
        self.assertEqual(other.differential, 31000.0)

    def test_ac05_reclassification_without_reason(self):
        # FS-0307 AC-05
        entry = self._entry_of(self._vans(), "Supervisor")
        for reason in (False, "   "):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValidationError, "Enter the reason for the reclassification"):
                entry.write({"classification": "ceasing_cost", "classification_reason": reason})

    def test_ac06_sunk_entry_shown_and_excluded(self):
        # FS-0307 AC-06: the book value of 400,000 is listed among the excluded items and moves nothing
        decision = self._vans()
        self._entry(decision, "Net book value", [400000, 400000], self.el_sunk)
        self.assertEqual(self._other(decision).differential, -4000.0)
        self.assertIn(
            {"name": "Net book value", "classification": "sunk", "amount": 400000.0}, decision._cmc_excluded_items(),
        )
        self.assertEqual(self._other(decision).excluded_total, 443000.0)

    def test_ac07_sunk_entry_differs_between_alternatives(self):
        # FS-0307 AC-07
        decision = self._vans()
        with self.assertRaisesRegex(ValidationError, "A sunk cost is the same in every alternative"):
            self._entry(decision, "Net book value", [400000, 0], self.el_sunk)

    def test_ac07_sunk_amount_changed_later(self):
        # FS-0307 AC-07: the rule holds when only one amount is edited, not only at the creation of the entry
        decision = self._vans()
        entry = self._entry(decision, "Net book value", [400000, 400000], self.el_sunk)
        with self.assertRaisesRegex(ValidationError, "A sunk cost is the same in every alternative"):
            self._cell(entry, self._other(decision)).amount = 0.0

    def test_ac08_submit_freezes_and_notifies(self):
        # FS-0307 AC-08: in evaluation, entries frozen, the Direction of the company (and of no other) is told
        decision = self._submitted()
        self.assertRecordValues(decision, [{"document_state": "evaluation", "submitted_by_id": self.analyst.id, "approval_required": 1}])
        self.assertTrue(decision.submitted_on)
        snapshot = decision.snapshot
        self.assertEqual(snapshot["number"], decision.number)
        self.assertEqual(snapshot["proposed_outcome"], CURRENT)
        self.assertEqual([(row["name"], row["differential"]) for row in snapshot["alternatives"]], [(CURRENT, 0.0), ("Outsource", -4000.0)])
        entries = {row["name"]: row for row in snapshot["entries"]}
        self.assertEqual(len(entries), 4)
        self.assertEqual(entries["External service"]["classification"], "source_cost")
        self.assertEqual(entries["External service"]["amounts"], [0.0, 20000.0])
        messages = self.env["mail.message"].search([("model", "=", "cmc.decision"), ("res_id", "=", decision.id)])
        notified = messages.notified_partner_ids
        self.assertIn(self.direction.partner_id, notified)
        self.assertIn(self.direction_2.partner_id, notified)
        self.assertNotIn(self.direction_b.partner_id, notified)

    def test_ac09_direction_approves(self):
        # FS-0307 AC-09: approver, date and reason; afterwards every change is refused
        decision = self._submitted()
        self._as(self.direction, decision).action_approve(REASON)
        self.assertRecordValues(decision, [{"document_state": "approved", "decided_by_id": self.direction.id, "decided_reason": REASON}])
        self.assertTrue(decision.decided_on)
        entry, other = self._entry_of(decision, "Supervisor"), self._other(decision)
        changes = {
            "title": lambda: decision.write({"name": "Another title"}),
            "assumptions": lambda: decision.write({"assumptions": "Others"}),
            "qualitative": lambda: decision.write({"qualitative_aspects": "Others"}),
            "outcome": lambda: decision.write({"proposed_alternative_id": other.id}),
            "entry": lambda: entry.write({"name": "Another"}),
            "amount": lambda: entry.amount_ids[:1].write({"amount": 1.0}),
            "new entry": lambda: self._entry(decision, "Late", [0, 1]),
            "entry removed": lambda: entry.unlink(),
            "alternative": lambda: other.write({"name": "Another"}),
            "new alternative": lambda: self._alternative(decision, "Late"),
            "reopen": lambda: decision.action_reset_to_draft(),
            "back to draft": lambda: decision.action_back_to_draft(),
            "superuser": lambda: decision.sudo().write({"assumptions": "Others"}),
        }
        for label, change in changes.items():
            with self.subTest(label), self.assertRaisesRegex(UserError, APPROVED_MSG):
                change()

    def test_ac10_rejection_needs_a_reason(self):
        # FS-0307 AC-10
        decision = self._submitted()
        with self.assertRaisesRegex(UserError, "Enter the reason for the rejection"):
            self._as(self.direction, decision).action_reject("  ")
        self.assertEqual(decision.document_state, "evaluation")
        self.assertFalse(decision.decided_by_id)

    def test_ac11_preparer_cannot_approve(self):
        # FS-0307 AC-11: the Controller was also given the right to approve, not on his own decision
        self.controller.group_ids = [Command.link(self.env.ref(APPROVER).id)]
        decision = self._complete(self._gain(1000, user=self.controller))
        decision.action_submit()
        with self.assertRaisesRegex(UserError, PREPARER_MSG):
            decision.action_approve(REASON)
        self.assertEqual(decision.document_state, "evaluation")
        self.assertFalse(decision.approval_ids)

    def test_ac11_submitter_cannot_approve(self):
        # FS-0307 §11: who sends a decision written by another has prepared it as well
        decision = self._complete(self._vans())
        self._as(self.controller, decision).action_submit()
        for user in (self.controller, self.analyst):
            with self.subTest(user.login), self.assertRaisesRegex(UserError, PREPARER_MSG):
                self._as(user, decision).action_approve(REASON)

    def test_ac12_locked_in_evaluation_and_back_to_draft(self):
        # FS-0307 AC-12: no change in evaluation; the return to draft cancels the snapshot
        decision = self._submitted()
        entry = self._entry_of(decision, "External service")
        for label, change in {
            "amount": lambda: entry.amount_ids[:1].write({"amount": 1.0}),
            "entry": lambda: entry.write({"name": "Another"}),
            "new entry": lambda: self._entry(decision, "Late", [0, 1]),
            "assumptions": lambda: decision.write({"assumptions": "Others"}),
            "qualitative": lambda: decision.write({"qualitative_aspects": "Others"}),
            "reopen": lambda: decision.action_reset_to_draft(),
        }.items():
            with self.subTest(label), self.assertRaisesRegex(UserError, EVALUATION_MSG):
                change()
        number = decision.number
        decision.action_back_to_draft()
        self.assertRecordValues(decision, [{"document_state": "draft", "state": "draft", "number": number, "submitted_by_id": False}])
        self.assertFalse(decision.snapshot)
        self._cell(entry, self._other(decision)).amount = 15000.0
        self.assertEqual(self._other(decision).differential, 1000.0)

    def test_ac13_second_level_above_the_threshold(self):
        # FS-0307 AC-13: +120,000 against 100,000: «1 of 2 approvals» until another approver confirms
        decision = self._gain(120000)
        self._submitted(decision, self._other(decision))
        self.assertEqual(decision.approval_required, 2)
        self._as(self.direction, decision).action_approve("Worth it")
        self.assertRecordValues(decision, [{"document_state": "evaluation", "approval_label": "1 of 2 approvals", "decided_by_id": False}])
        with self.assertRaises(UserError):  # the second level is another person
            self._as(self.direction, decision).action_approve("Worth it, again")
        self._as(self.direction_2, decision).action_approve("Confirmed")
        self.assertRecordValues(decision, [{
            "document_state": "approved", "approval_label": "2 of 2 approvals", "decided_by_id": self.direction_2.id,
        }])
        self.assertEqual(decision.approval_ids.user_id, self.direction | self.direction_2)

    def test_ac14_printed_document(self):
        # FS-0307 AC-14: everything the Direction signs is on the document, read from the snapshot
        decision = self._approved()
        # the names change afterwards: the approved document does not
        self.workshop.name = "Renamed center"
        text = self._text(decision)
        for expected in (
            decision.number, "Outsource the alternator overhaul", "2,400 hours a year of alternator work", "H3 Workshop",
            CURRENT, "Outsource", "Technician wages, 1,600 h", "Supervisor", "External service", "Ceasing cost", "Irrelevant",
            "Source cost", "16,000.00", "20,000.00", "4,000.00", "Dependence on a single supplier", "h3_direction",
            format_date(self.env, company_day(self.company, decision.decided_on)),
        ):
            with self.subTest(expected):
                self.assertIn(expected, text)
        self.assertNotIn("Renamed center", text)

    def test_day_of_the_decision_is_that_of_the_company(self):
        # DL-547: approved at 00:30 of 1 February and of 1 July in Italy: the print and the Excel carry that day
        self._set_company_zone(self.company)
        for moment, day in (WINTER, SUMMER):
            with freeze_time(moment):
                decision = self._approved()
            printed, before = format_date(self.env, day), format_date(self.env, moment.date())
            for env in self._callers(self.direction):
                decision = decision.with_env(env)
                text = " ".join(lxml_html.fromstring(env["ir.actions.report"]._render_qweb_html(REPORT, decision.ids)[0].decode()).text_content().split())
                self.assertEqual((text.count(printed) >= 2, before in text), (True, False))
                book = load_workbook(io.BytesIO(decision._cmc_xlsx_content()))
                cells = [cell for sheet in book for row in sheet.iter_rows(values_only=True) for cell in row]
                self.assertEqual((printed in cells, before in cells), (True, False))

    def test_ac15_ex_post_check(self):
        # FS-0307 AC-15: a line dropped for +2,000 a year gave -5,000: -7,000 unfavorable, to be commented
        decision = self._decision("drop_line", alternatives=("Eliminate",), line_ids=[
            (0, 0, {"name": "Revenue", "line_type": "revenue", "amount_current": 100000}),
            (0, 0, {"name": "Variable", "line_type": "cost", "amount_current": 70000, "cost_behavior": "variable"}),
            (0, 0, {"name": "Specific fixed", "line_type": "cost", "amount_current": 32000, "element_id": self.el_technicians.id}),
        ])
        decision.action_compute()
        self._approved(decision, self._other(decision))
        self.assertEqual(self._other(decision).differential, 2000.0)
        Check = self._as(self.controller, self.env["cmc.decision.expost"])
        vals = {"decision_id": decision.id, "date_from": YEAR_FROM, "date_to": YEAR_TO, "actual": -5000.0}
        with self.assertRaisesRegex(ValidationError, "Comment the unfavorable variance"):
            Check.create(vals)
        check = Check.create({**vals, "comment": "The customers left with the line"})
        self.assertRecordValues(check, [{"expected": 2000.0, "actual": -5000.0, "variance": -7000.0, "is_unfavorable": True}])
        self.assertEqual(decision.document_state, "approved")

    def test_ac16_two_alternatives_to_submit(self):
        # FS-0307 AC-16
        decision = self._complete(self._decision(alternatives=()))
        with self.assertRaisesRegex(UserError, "At least two alternatives are needed"):
            decision.action_submit()
        self.assertEqual(decision.document_state, "draft")


@tagged("post_install", "-at_install")
class TestH3Fs0307Rules(Fs0307Case):
    # ---- number and alternatives -------------------------------------------------------

    def test_number_per_company_and_year(self):
        # FS-0307 §5.1: DEC-2027-001 ..., restarting with the year and with the company
        numbers = [self._decision().number, self._decision().number, self._decision(date=date(2026, 5, 1)).number, self._decision().number]
        self.assertEqual(numbers, ["DEC-2027-001", "DEC-2027-002", "DEC-2026-001", "DEC-2027-003"])
        other = self._as(self.analyst_b, self.env["cmc.decision"]).create({"name": "B", "date": DAY, "company_id": self.company_b.id})
        self.assertEqual(other.number, "DEC-2027-001")

    def test_current_situation_is_created_and_stays(self):
        # FS-0307 §7.1 step 1: «Current situation» is there from the start, one only, and cannot be removed
        decision = self._decision(alternatives=())
        self.assertRecordValues(decision.alternative_ids, [{"name": CURRENT, "is_current": True}])
        self.assertEqual(decision.document_state, "draft")
        with self.assertRaises(UserError):
            self._alternative(decision, "Second current", is_current=True)
        with self.assertRaises(UserError):
            decision.alternative_ids.unlink()

    def test_migration_numbers_existing_decisions(self):
        # DL lot H3: the decisions made before the document get a number and keep figures and state
        decision = self._decision(alternatives=(), line_ids=[
            (0, 0, {"name": "Cost", "line_type": "cost", "amount_current": 100, "amount_alternative": 60}),
        ])
        decision.action_compute()
        self.env.flush_all()
        self.env.cr.execute("DELETE FROM cmc_decision_alternative WHERE decision_id = %s", [decision.id])
        self.env.cr.execute("UPDATE cmc_decision SET number = NULL WHERE id = %s", [decision.id])
        self.env.invalidate_all()
        self.env["cmc.decision"]._cmc_migrate_documents()
        self.assertRegex(decision.number, r"^DEC-2027-\d{3}$")
        self.assertRecordValues(decision, [{"state": "done", "differential": 40.0, "document_state": "draft"}])
        self.assertRecordValues(decision.alternative_ids, [{"name": CURRENT, "is_current": True}])

    # ---- classification ----------------------------------------------------------------

    def test_revenue_and_opportunity_cost(self):
        # FS-0307 §5.2: 50,000 source revenue - 12,000 ceasing revenue - 8,000 opportunity cost = +30,000
        decision = self._decision()
        new = self._entry(decision, "New service", [0, 50000], entry_type="revenue")
        lost = self._entry(decision, "Lost sales", [12000, 0], entry_type="revenue")
        self._entry(
            decision, "Rent given up", [0, 8000], classification="opportunity_cost", classification_reason="The area could be let",
        )
        self.assertEqual((new.classification, lost.classification), ("source_revenue", "ceasing_revenue"))
        self.assertRecordValues(self._other(decision), [{"benefits": 50000.0, "costs": 20000.0, "differential": 30000.0}])

    def test_irrelevant_entry_differs_between_alternatives(self):
        # FS-0307 §5.2 / §8.3: an «irrelevant» cost that disappears would make totals and differential disagree
        with self.assertRaisesRegex(ValidationError, "An irrelevant cost is the same in every alternative"):
            self._entry(self._decision(), "Supervisor", [35000, 0], self.el_supervision)

    def test_nature_without_indication_is_not_avoidable(self):
        # FS-0307 §11: a specific fixed cost with no indication of avoidability is not avoidable
        entry = self._entry(self._decision(), "Fixed cost, no nature", [500, 500])
        self.assertEqual(entry.proposed_classification, "irrelevant")

    def test_three_alternatives(self):
        # FS-0307 §7: outsourcing the alternators is worth -4,000, replacing the fleet 16,000 + 35,000 - 45,000 = +6,000
        decision = self._decision(alternatives=("Outsource", "Replace the fleet"))
        self._entry(decision, "Wages", [16000, 0, 0], self.el_technicians)
        self._entry(decision, "Supervisor", [35000, 35000, 0], self.el_technicians)
        self._entry(decision, "Service", [0, 20000, 45000])
        by_name = {alternative.name: alternative.differential for alternative in decision.alternative_ids}
        self.assertEqual(by_name, {CURRENT: 0.0, "Outsource": -4000.0, "Replace the fleet": 6000.0})
        decision.action_compute()
        self.assertRecordValues(decision, [{"differential": 6000.0, "verdict": "alternative"}])

    def test_generic_compute_reads_the_entries(self):
        # FS-0307 §8.1: the verdict of the engine agrees with the document
        decision = self._vans()
        decision.action_compute()
        self.assertRecordValues(decision, [{"state": "done", "differential": -4000.0, "verdict": "current"}])

    # ---- submission --------------------------------------------------------------------

    def test_submit_needs_outcome_and_qualitative_aspects(self):
        # FS-0307 §7.2: one without the other is not enough
        decision = self._vans()
        for vals in (
            {"qualitative_aspects": False, "proposed_alternative_id": self._current(decision).id},
            {"qualitative_aspects": "Single supplier", "proposed_alternative_id": False},
        ):
            decision.write(vals)
            with self.subTest(vals=vals), self.assertRaisesRegex(UserError, "Enter the proposed outcome and the qualitative aspects"):
                decision.action_submit()

    def test_submit_needs_the_mandatory_data(self):
        # FS-0307 §5.1: object, horizon and assumptions are mandatory in the document the Direction signs
        for fname, empty in (("center_id", False), ("horizon_periods", 0), ("horizon_start", False), ("assumptions", False)):
            decision = self._complete(self._vans(**{fname: empty}))
            with self.subTest(fname), self.assertRaises(UserError):
                decision.action_submit()
            self.assertEqual(decision.document_state, "draft")

    def test_outcome_written_after_the_compute(self):
        # the Analyst reads the verdict first and writes the outcome after: the computed run must not lock it
        decision = self._vans()
        decision.action_compute()
        self._submitted(decision)
        self.assertRecordValues(decision, [{"state": "done", "document_state": "evaluation"}])

    def test_submit_twice(self):
        decision = self._submitted()
        with self.assertRaises(UserError):
            decision.action_submit()

    def test_linked_run_is_frozen_with_the_decision(self):
        # FS-0307 §8.2: the runs attached to a decision cannot be reopened while it stands
        run, decision = self._run(), self._vans()
        run.action_compute()
        decision.env["cmc.decision.link"].create({"decision_id": decision.id, "res_model": run._name, "res_id": run.id})
        self._submitted(decision)
        self.assertEqual([(link["res_model"], link["res_id"]) for link in decision.snapshot["links"]], [(run._name, run.id)])
        with self.assertRaises(UserError):
            run.action_reset_to_draft()
        decision.action_back_to_draft()
        run.action_reset_to_draft()
        self.assertEqual(run.state, "draft")

    def test_linked_run_must_be_computed(self):
        run, decision = self._run(), self._complete(self._vans())
        decision.env["cmc.decision.link"].create({"decision_id": decision.id, "res_model": run._name, "res_id": run.id})
        with self.assertRaisesRegex(UserError, "not computed"):
            decision.action_submit()

    def test_linked_run_of_another_company(self):
        run, decision = self._run(company=self.company_b), self._vans()
        with self.assertRaises(UserError):
            decision.env["cmc.decision.link"].create({"decision_id": decision.id, "res_model": run._name, "res_id": run.id})

    # ---- approval ----------------------------------------------------------------------

    def test_approval_needs_a_reason(self):
        # FS-0307 §11
        decision = self._submitted()
        with self.assertRaisesRegex(UserError, "Enter the reason for the approval"):
            self._as(self.direction, decision).action_approve("")
        self.assertEqual(decision.document_state, "evaluation")

    def test_only_a_decision_in_evaluation_is_approved_or_rejected(self):
        # FS-0307 §5.1: neither a draft nor a decision already taken
        for decision in (self._vans(), self._approved()):
            state = decision.document_state
            for action in ("action_approve", "action_reject"):
                with self.subTest(state=state, action=action), self.assertRaises(UserError):
                    getattr(self._as(self.direction_2, decision), action)(REASON)
            self.assertEqual(decision.document_state, state)

    def test_threshold_boundaries(self):
        # FS-0307 §6: absolute differential >= 100,000
        for amount, required in ((99999.99, 1), (100000, 2), (-120000, 2)):
            with self.subTest(amount):
                self.assertEqual(self._submitted(self._gain(amount)).approval_required, required)

    def test_threshold_of_the_company(self):
        # FS-0307 §6: the Controller lowers it; what is already in evaluation keeps its level
        self.assertEqual(self.company.cmc_decision_approval_threshold, 100000.0)
        before = self._submitted(self._gain(5000))
        self.company.cmc_decision_approval_threshold = 5000.0
        self.assertEqual(before.approval_required, 1)
        self.assertEqual(self._submitted(self._gain(5000)).approval_required, 2)

    def test_back_to_draft_cancels_the_first_approval(self):
        # FS-0307 AC-12 + AC-13: the numbers may change, the first signature does not survive them
        decision = self._submitted(self._gain(120000))
        self._as(self.direction, decision).action_approve(REASON)
        decision.action_back_to_draft()
        self.assertFalse(decision.approval_ids)
        decision.action_submit()
        self.assertEqual(decision.approval_label, "0 of 2 approvals")

    def test_rejected_decision_is_revised(self):
        # FS-0307 §7.2: rejected with its reason, then taken up again in a new revision
        decision = self._submitted()
        self._as(self.direction, decision).action_reject("Ask for a second quotation")
        self.assertRecordValues(decision, [{
            "document_state": "rejected", "decided_by_id": self.direction.id, "decided_reason": "Ask for a second quotation",
        }])
        revision = self.env["cmc.decision"].browse(decision.action_create_revision()["res_id"])
        self.assertRecordValues(revision, [{"document_state": "draft", "revision_of_id": decision.id}])

    def test_revision_of_an_approved_decision(self):
        # FS-0307 §11: a new draft, on its own alternatives; the approved one stays as it was signed
        decision = self._approved()
        frozen = dict(decision.snapshot)
        revision = self._as(self.analyst, self.env["cmc.decision"]).browse(decision.action_create_revision()["res_id"])
        self.assertRecordValues(revision, [{"document_state": "draft", "state": "draft", "revision_of_id": decision.id, "decided_by_id": False}])
        self.assertNotEqual(revision.number, decision.number)
        self.assertFalse(revision.snapshot)
        self.assertEqual(revision.entry_ids.amount_ids.alternative_id, revision.alternative_ids)
        self.assertIn(revision.proposed_alternative_id, revision.alternative_ids)
        self.assertEqual(self._other(revision).differential, -4000.0)
        self._cell(self._entry_of(revision, "External service"), self._other(revision)).amount = 10000.0
        self.assertEqual(self._other(revision).differential, 6000.0)
        self.assertEqual(self._other(decision).differential, -4000.0)
        self.assertEqual(decision.snapshot, frozen)

    def test_draft_has_no_revision(self):
        with self.assertRaises(UserError):
            self._vans().action_create_revision()

    def test_copy_is_a_plain_draft(self):
        decision = self._approved()
        duplicate = decision.copy()
        self.assertRecordValues(duplicate, [{"document_state": "draft", "revision_of_id": False}])
        self.assertNotEqual(duplicate.number, decision.number)
        self.assertEqual(duplicate.entry_ids.amount_ids.alternative_id, duplicate.alternative_ids)
        self.assertEqual(len(duplicate.alternative_ids), 2)

    def test_archive(self):
        # FS-0307 §5.1: Archived closes a decision already taken, not a draft
        with self.assertRaises(UserError):
            self._vans().action_archive_decision()
        decision = self._approved()
        decision.action_archive_decision()
        self.assertEqual(decision.document_state, "archived")
        with self.assertRaises(UserError):
            decision.write({"assumptions": "Others"})
        self.assertTrue(decision.snapshot)

    def test_approved_decision_is_not_deleted(self):
        decision = self._approved()
        with self.assertRaises(UserError):
            self._as(self.controller, decision).unlink()

    # ---- ex-post check and export ------------------------------------------------------

    def test_ex_post_expected_zero_when_nothing_changes(self):
        # FS-0307 §7.1 step 6: the outcome was the current situation, the expected result is 0
        decision = self._approved()
        check = self._as(self.controller, self.env["cmc.decision.expost"]).create(
            {"decision_id": decision.id, "date_from": YEAR_FROM, "date_to": YEAR_TO, "actual": 500.0}
        )
        self.assertRecordValues(check, [{"expected": 0.0, "variance": 500.0, "is_unfavorable": False}])

    def test_ex_post_of_half_the_horizon(self):
        # FS-0307 §5.1: one row per period: six months of the twelve expect half of the result
        decision = self._gain(2000)
        self._approved(decision, self._other(decision))
        check = self._as(self.controller, self.env["cmc.decision.expost"]).create(
            {"decision_id": decision.id, "date_from": YEAR_FROM, "date_to": date(2027, 6, 30), "actual": 1200.0}
        )
        self.assertRecordValues(check, [{"expected": 1000.0, "variance": 200.0}])

    def test_ex_post_is_recorded_on_screen(self):
        # the row not saved yet knows neither its decision nor its currency: it could not be added at all
        decision = self._gain(2000)
        self._approved(decision, self._other(decision))
        action = self.env["ir.actions.act_window"]._for_xml_id("cmc_direct_costing.action_cmc_decision_expost")
        self.assertIn("default_decision_id", action["context"])
        Check = self._as(self.controller, self.env["cmc.decision.expost"])
        with Form(Check.with_context(default_decision_id=decision.id), "cmc_direct_costing.view_cmc_decision_expost_list") as row:
            row.date_from, row.date_to = YEAR_FROM, date(2027, 6, 30)
            self.assertEqual(row.expected, 1000.0)
            row.actual = 900.0
            self.assertTrue(row.is_unfavorable)
            row.comment = "Late start"
        self.assertRecordValues(decision.expost_ids, [{"expected": 1000.0, "actual": 900.0, "variance": -100.0}])

    def test_ex_post_only_on_approved_decisions(self):
        with self.assertRaises(UserError):
            self._as(self.controller, self.env["cmc.decision.expost"]).create(
                {"decision_id": self._submitted().id, "date_from": YEAR_FROM, "date_to": YEAR_TO, "actual": 1.0}
            )

    def test_excel_reads_the_snapshot(self):
        # FS-0307 US-05: same figures as the document, for the Direction, whatever is renamed later
        decision = self._approved()
        self.workshop.name = "Renamed center"
        content = self._as(self.direction, decision)._cmc_xlsx_content()
        values = [cell for sheet in load_workbook(io.BytesIO(content)) for row in sheet.iter_rows(values_only=True) for cell in row]
        texts = " ".join(str(value) for value in values if isinstance(value, str))
        for expected in (decision.number, "External service", "Ceasing cost", "H3 Workshop"):
            self.assertIn(expected, texts)
        self.assertNotIn("Renamed center", texts)
        self.assertTrue({16000, 20000, -4000} <= {value for value in values if isinstance(value, (int, float))})

    def test_direction_downloads_the_excel(self):
        # the Direction has no write access on the decision: the export must not need it
        action = self._as(self.direction, self._approved()).action_export_xlsx()
        self.assertEqual(action["type"], "ir.actions.act_url")

    # ---- cost of access ----------------------------------------------------------------

    def _wide(self, entries):
        decision = self._decision(alternatives=("Outsource", "Replace"))
        for index in range(entries):
            self._entry(decision, "Entry %s" % index, [0, 10 + index, 20 + index])
        return self._complete(decision)

    def test_submit_does_not_grow_with_the_entries(self):
        # 60 entries x 3 alternatives are submitted with the queries of 6
        small, big = self._wide(6), self._wide(60)
        self._assert_flat(small.action_submit, big.action_submit)

    def test_register_list_does_not_grow_with_the_rows(self):
        # the register is a list: no read per decision
        fnames = ["number", "name", "document_state", "differential", "approval_label", "proposed_alternative_id", "decided_by_id"]
        decisions = self.env["cmc.decision"].union(*(self._submitted(self._gain(1000 + index)) for index in range(20)))
        reader = self._as(self.direction, decisions)
        reader[:2].read(fnames)  # warm the caches of the user, not of the records
        self._assert_flat(lambda: reader[:2].read(fnames), lambda: reader.read(fnames))


@tagged("post_install", "-at_install")
class TestH3Fs0307Security(Fs0307Case):
    WORKFLOW = ("document_state", "number", "snapshot", "submitted_by_id", "decided_by_id", "decided_reason", "approval_required", "revision_of_id")

    def _workflow_vals(self, decision):
        return {
            "document_state": "approved", "number": "DEC-2027-999", "snapshot": {"number": "forged"},
            "submitted_by_id": self.controller.id, "decided_by_id": self.direction.id, "decided_reason": "forged",
            "approval_required": 0, "revision_of_id": decision.id,
        }

    def test_workflow_fields_are_not_written(self):
        # neither the Analyst nor the Controller nor a superuser call writes them, in any state of the document
        for decision in (self._vans(), self._submitted()):
            values = self._workflow_vals(self._decision())
            for fname in self.WORKFLOW:
                for writer in (self._as(self.analyst, decision), self._as(self.controller, decision), decision.sudo()):
                    with self.subTest(fname, state=decision.document_state, su=writer.env.su), self.assertRaises(UserError):
                        writer.write({fname: values[fname]})

    def test_workflow_fields_are_not_created(self):
        # a decision is not born approved, through the values or through a default of the context
        Decision = self._as(self.controller, self.env["cmc.decision"])
        base = {"name": "Forged", "date": DAY, "company_id": self.company.id}
        values = self._workflow_vals(self._decision())
        for fname in ("document_state", "snapshot", "decided_by_id", "revision_of_id"):
            with self.subTest(fname), self.assertRaises(UserError):
                Decision.create({**base, fname: values[fname]})
        with self.assertRaises(UserError):
            Decision.with_context(default_document_state="approved").create(base)

    def test_forged_context_opens_nothing(self):
        # what a client can send over RPC is not the sentinel of the engine
        decision = self._submitted()
        forged = self._as(self.controller, decision).with_context(cmc_run_state=True, cmc_decision_workflow=True)
        with self.assertRaises(UserError):
            forged.write({"document_state": "approved"})

    def test_approvals_are_not_typed(self):
        decision = self._submitted(self._gain(120000))
        for user in (self.analyst, self.controller, self.direction):
            with self.subTest(user.login), self.assertRaises(UserError):  # AccessError is a UserError
                self._as(user, self.env["cmc.decision.approval"]).create(
                    {"decision_id": decision.id, "user_id": self.direction.id, "reason": "forged"}
                )
        self._as(self.direction, decision).action_approve(REASON)
        with self.assertRaises(UserError):
            self._as(self.controller, decision.approval_ids).write({"user_id": self.direction_2.id})

    def test_direction_reads_and_does_not_write(self):
        # FS-0307 §3: the right to approve is not a right to edit
        decision = self._vans()
        seen = self._as(self.direction, decision)
        self.assertEqual(seen.name, "Outsource the alternator overhaul")
        self.assertEqual(self._other(seen).differential, -4000.0)
        for label, change in {
            "create": lambda: self._decision(user=self.direction),
            "header": lambda: seen.write({"assumptions": "Others"}),
            "entry": lambda: seen.entry_ids[:1].write({"name": "Another"}),
            "amount": lambda: seen.entry_ids.amount_ids[:1].write({"amount": 1.0}),
            "alternative": lambda: self._other(seen).write({"name": "Another"}),
            "submit": lambda: seen.action_submit(),
        }.items():
            with self.subTest(label), self.assertRaises(AccessError):
                change()

    def test_direction_does_not_drive_the_document(self):
        # FS-0307 §3: back to draft, revision, archive and ex-post check are not commands of the Direction
        evaluated, approved = self._submitted(), self._approved()
        for label, change in {
            "back": lambda: self._as(self.direction, evaluated).action_back_to_draft(),
            "revision": lambda: self._as(self.direction, approved).action_create_revision(),
            "archive": lambda: self._as(self.direction, approved).action_archive_decision(),
        }.items():
            with self.subTest(label), self.assertRaises(AccessError):
                change()

    def test_who_is_not_direction_does_not_approve(self):
        # FS-0307 §3: the Responsible and a plain user neither approve nor reject
        decision = self._submitted()
        for user in (self.responsible, self.outsider):
            for action in ("action_approve", "action_reject"):
                with self.subTest(user.login, action=action), self.assertRaises(AccessError):
                    getattr(self._as(user, decision), action)(REASON)
        self.assertEqual(decision.document_state, "evaluation")

    def test_analyst_without_the_right_does_not_approve(self):
        # the Analyst implies the Direction profile but not the right to approve
        decision = self._submitted()
        other = self._user("h3_analyst_2", "cmc_base.group_cmc_user")
        for user in (other, self.controller):
            for action in ("action_approve", "action_reject"):
                with self.subTest(user.login, action=action), self.assertRaises(AccessError):
                    getattr(self._as(user, decision), action)(REASON)
        with self.assertRaises(AccessError):
            self._as(other, decision).sudo().action_approve(REASON)
        self.assertEqual(decision.document_state, "evaluation")

    def test_submission_needs_an_approver(self):
        (self.direction | self.direction_2).group_ids = [Command.unlink(self.env.ref(APPROVER).id)]
        decision = self._complete(self._vans())
        with self.assertRaisesRegex(UserError, "can approve this decision"):
            decision.action_submit()
        self.assertEqual((decision.document_state, decision.state), ("draft", "draft"))

    def test_plain_user_sees_nothing(self):
        decision = self._vans()
        with self.assertRaises(AccessError):
            self._as(self.outsider, decision).read(["number"])
        with self.assertRaises(AccessError):
            self._decision(user=self.outsider)

    def test_responsible_reads_the_decisions_of_his_centers(self):
        # FS-0307 §3: the perimeter of the Responsible is the Workshop
        own, other = self._vans(), self._decision(center_id=self.paint.id)
        seen = self._as(self.responsible, self.env["cmc.decision"]).search([("id", "in", (own | other).ids)])
        self.assertEqual(seen.ids, own.ids)
        with self.assertRaises(AccessError):
            seen.write({"assumptions": "Others"})

    def test_ex_post_is_of_the_controller(self):
        # FS-0307 §5.1 «filled by: Controller»
        decision = self._approved()
        vals = {"decision_id": decision.id, "date_from": YEAR_FROM, "date_to": YEAR_TO, "actual": 1.0}
        for user in (self.analyst, self.direction):
            with self.subTest(user.login), self.assertRaises(AccessError):
                self._as(user, self.env["cmc.decision.expost"]).create(vals)
        self.assertTrue(self._as(self.controller, self.env["cmc.decision.expost"]).create(vals))

    def test_another_company_neither_sees_nor_approves(self):
        # company rule on the decision and on every row of the document
        run, decision = self._run(), self._vans()
        run.action_compute()
        decision.env["cmc.decision.link"].create({"decision_id": decision.id, "res_model": run._name, "res_id": run.id})
        self._approved(decision)
        self._as(self.controller, self.env["cmc.decision.expost"]).create(
            {"decision_id": decision.id, "date_from": YEAR_FROM, "date_to": YEAR_TO, "actual": 1.0}
        )
        for records in (decision, decision.alternative_ids, decision.entry_ids, decision.entry_ids.amount_ids,
                        decision.link_ids, decision.approval_ids, decision.expost_ids):
            with self.subTest(records._name):
                self.assertTrue(records)
                self.assertEqual(self._as(self.direction, records.browse()).search_count([("id", "in", records.ids)]), len(records))
                self.assertFalse(self._as(self.analyst_b, records.browse()).search([("id", "in", records.ids)]))
        waiting = self._submitted()
        with self.assertRaises(AccessError):
            self._as(self.direction_b, waiting).action_approve(REASON)
        self.assertEqual(waiting.document_state, "evaluation")

    def test_print_and_export_respect_the_company(self):
        decision = self._approved()
        with self.assertRaises(AccessError):
            self._text(decision, user=self.direction_b)
        with self.assertRaises(AccessError):
            self._as(self.direction_b, decision).action_export_xlsx()

    def test_form_opens_for_analyst_and_direction(self):
        # the form creates the document as the Analyst does, and opens read-only for the Direction
        with Form(self._as(self.analyst, self.env["cmc.decision"])) as form:
            form.name = "From the form"
            form.date = DAY
            form.center_id = self.workshop
            form.assumptions = "Typed by hand"
        decision = form.record
        self.assertRecordValues(decision, [{"document_state": "draft", "assumptions": "Typed by hand"}])
        self.assertEqual(decision.alternative_ids.name, CURRENT)
        arch = self._as(self.direction, self.env["cmc.decision"]).get_views([(False, "form")])["views"]["form"]["arch"]
        for button in ("action_submit", "action_create_revision", "action_back_to_draft"):
            self.assertNotIn('name="%s"' % button, arch)
