"""Security audit of the spec 03 delivery: every test acts as the role (with_user, su=False)."""

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, TransactionCase, tagged

from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .h2_common import CvrMixin
from .h3_common import APPROVER, PREPARER_MSG, H3Case
from .h6_common import H6Case

COMPANY_FIELDS = ("company_cm1", "result_with", "result_without", "cmc_with_without_json", "snapshot", "below_cost_share", "below_cost_warning")
FIGURES_MSG = "written by the engine only"


@tagged("post_install", "-at_install")
class TestAuditCompanyFigures(H6Case):
    """C1 / I4: the Responsible of the center opens the decision and never reads the figures of the company."""

    def _decided(self, submit=True):
        decision = self._drop(self._cinquini(), self.products["B"])
        decision.center_id = self.workshop
        decision.action_compute()
        if submit:
            self._complete(decision).action_submit()
        return decision

    def _assert_hidden(self, decision):
        mine = self._as(self.responsible, decision)
        self.env.invalidate_all()
        for fname in COMPANY_FIELDS:
            with self.subTest(field=fname):
                self.assertNotIn(fname, mine.fields_get())
                with self.assertRaises(AccessError):
                    mine.read([fname])
        document = mine._cmc_document()
        self.assertNotIn("with_without", document)
        self.assertFalse({"result_with", "result_without", "below_cost_share", "below_cost_warning"} & set(document["results"]))
        self.assertEqual(document["results"]["lost_margin"], 98000.0)
        self.assertEqual(mine._cmc_with_without(), [])
        for text in (self._text(decision, self.responsible), str(mine.statement_html or "")):
            for figure in ("508,000", "108,000", "10,000.00", "Result with the object"):
                self.assertNotIn(figure, text)
        with Form(mine) as form:
            self.assertEqual(form.decision_type, "drop_line")
        self.assertTrue(mine.read())
        self.assertTrue(self._as(self.responsible, decision)._cmc_xlsx_content())

    def test_submitted_decision(self):
        self._assert_hidden(self._decided())

    def test_draft_decision(self):
        self._assert_hidden(self._decided(submit=False))

    def test_direction_still_reads_them(self):
        decision = self._decided()
        theirs = self._as(self.direction, decision)
        self.env.invalidate_all()
        self.assertEqual((theirs.result_with, theirs.result_without), (108000.0, 10000.0))
        self.assertIn("result_with", theirs._cmc_document()["results"])
        self.assertIn("with_without", theirs._cmc_document())
        self.assertIn("108,000", self._text(decision))
        self.assertTrue(theirs.statement_html)


@tagged("post_install", "-at_install")
class TestAuditEngineFigures(H3Case):
    """W1: what the approver reads is what the engine computed."""

    def test_entry_figures_are_refused(self):
        decision = self._vans()
        entry = decision.entry_ids[0]
        for vals in ({"proposed_classification": "sunk"}, {"is_reclassified": True}):
            with self.subTest(vals=vals), self.assertRaisesRegex(UserError, FIGURES_MSG):
                entry.write(vals)
        for name, value in (("proposed_classification", "sunk"), ("is_reclassified", True)):
            with self.subTest(create=name), self.assertRaisesRegex(UserError, FIGURES_MSG):
                self._entry(decision, "Forged", [1, 1], **{name: value})
            with self.subTest(default=name), self.assertRaisesRegex(UserError, FIGURES_MSG):
                self._entry(decision.with_context(**{"default_%s" % name: value}), "Forged", [1, 1])

    def test_alternative_figures_are_refused(self):
        decision = self._vans()
        other = self._other(decision)
        for name in ("benefits", "costs", "differential", "total_cost", "relevant_cost", "excluded_total"):
            with self.subTest(write=name), self.assertRaisesRegex(UserError, FIGURES_MSG):
                other.write({name: 999999.0})
            with self.subTest(create=name), self.assertRaisesRegex(UserError, FIGURES_MSG):
                self._alternative(decision, "Forged", **{name: 999999.0})
            with self.subTest(default=name), self.assertRaisesRegex(UserError, FIGURES_MSG):
                self._alternative(decision.with_context(**{"default_%s" % name: 999999.0}), "Forged")

    def test_line_relevance_and_expected_result_are_refused(self):
        decision = self._decision(alternatives=())
        line = decision.env["cmc.decision.line"].create({"decision_id": decision.id, "name": "L", "amount_current": 10.0})
        with self.assertRaisesRegex(UserError, FIGURES_MSG):
            line.write({"relevant": False})
        approved = self._approved()
        check = self._as(self.controller, approved).env["cmc.decision.expost"]
        vals = {"decision_id": approved.id, "date_from": approved.horizon_start, "date_to": approved.horizon_start, "comment": "why"}
        with self.assertRaisesRegex(UserError, FIGURES_MSG):
            check.create({**vals, "expected": 999999.0})
        with self.assertRaisesRegex(UserError, FIGURES_MSG):
            check.create(vals).write({"variance": 0.0})

    def test_compute_reads_the_inputs_again(self):
        # a value forged before the guard existed: Compute does not certify it
        decision = self._vans()
        other = self._other(decision)
        forged = decision.with_context(cmc_run_state=CMC_RUN_STATE)
        forged.entry_ids[0].write({"proposed_classification": "sunk", "is_reclassified": True})
        other.with_context(cmc_run_state=CMC_RUN_STATE).write({"total_cost": 1.0, "excluded_total": 1.0})
        self.env.flush_all()
        decision.action_compute()
        self.assertEqual(decision.entry_ids[0].proposed_classification, "ceasing_cost")
        self.assertFalse(decision.entry_ids[0].is_reclassified)
        self.assertRecordValues(other, [{"total_cost": 63000.0, "excluded_total": 43000.0, "differential": -4000.0}])


@tagged("post_install", "-at_install")
class TestAuditPreparers(H3Case):
    """W2: who changed the decision does not approve it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.both = cls._user("sec_both", "cmc_base.group_cmc_manager", APPROVER)

    def _assert_cannot_approve(self, decision):
        with self.assertRaisesRegex(UserError, PREPARER_MSG):
            self._as(self.both, decision).action_approve("mine")
        self.assertNotIn(self.both, self._as(self.analyst, decision)._cmc_approvers())

    def test_header_input(self):
        decision = self._vans()
        self._as(self.both, decision).write({"assumptions": "changed"})
        self._assert_cannot_approve(self._submitted(decision))

    def test_qualitative_aspects_of_a_computed_decision(self):
        decision = self._complete(self._vans())
        decision.action_compute()
        self._as(self.both, decision).write({"qualitative_aspects": "changed"})
        decision.action_submit()
        self._assert_cannot_approve(decision)

    def test_rows(self):
        for label, change in (
            ("write", lambda d: d.entry_ids[0].amount_ids[0].write({"amount": 17000.0})),
            ("create", lambda d: self._entry(d, "More", [0, 1])),
            ("unlink", lambda d: d.entry_ids[-1].unlink()),
        ):
            with self.subTest(label):
                decision = self._vans()
                change(self._as(self.both, decision))
                self._assert_cannot_approve(self._submitted(decision))

    def test_revision_and_copy_start_from_the_author(self):
        decision = self._decision(user=self.both)
        self._entry(decision, "External service", [0, 100])
        self._approved(decision)
        mine = self._as(self.analyst, decision)
        revision = mine.browse(mine.action_create_revision()["res_id"])
        self._assert_cannot_approve(self._submitted(revision))
        self._assert_cannot_approve(self._submitted(mine.copy()))

    def test_revision_and_copy_start_from_who_changed_the_original(self):
        decision = self._vans()
        self._as(self.both, decision).write({"assumptions": "changed"})
        self._approved(decision)
        mine = self._as(self.analyst, decision)
        self._assert_cannot_approve(self._submitted(mine.browse(mine.action_create_revision()["res_id"])))
        self._assert_cannot_approve(self._submitted(mine.copy()))

    def test_chatter_and_checks_are_not_preparation(self):
        decision = self._submitted()
        self._as(self.both, decision).message_post(body="note", subtype_xmlid="mail.mt_note")
        self._as(self.both, decision).action_approve("fine")
        self.assertEqual(decision.document_state, "approved")

    def test_the_set_is_not_written_by_hand(self):
        decision = self._decision()
        with self.assertRaises(UserError):
            decision.write({"preparer_ids": [Command.clear()]})
        with self.assertRaises(UserError):
            self._decision(preparer_ids=[Command.set(self.direction.ids)])
        mine = self._as(self.analyst, self.env["cmc.decision"]).with_context(default_preparer_ids=self.direction.ids)
        with self.assertRaises(UserError):
            mine.create({"name": "Forged", "company_id": self.company.id})


@tagged("post_install", "-at_install")
class TestAuditTransientsAndExport(H6Case):
    def _statement(self, run, user):
        return self._as(user, self.env["cmc.margin.statement"]).create({"run_id": run.id, "dimension": "product"})

    def test_i1_statement_and_wizard_of_another_user(self):
        statement = self._statement(self._cinquini(), self.analyst)
        with self.assertRaises(AccessError):
            self._as(self.direction, statement).read(["dimension"])
        decision = self._submitted()
        wizard = self._as(self.direction, self.env["cmc.decision.decide"]).create({"decision_id": decision.id, "reason": "secret"})
        with self.assertRaises(AccessError):
            self._as(self.direction_2, wizard).read(["reason"])
        analysis = self.env["cmc.cvr.analysis"].create({"name": "I1", "company_id": self.company.id, "mode": "simulazione"})
        simulator = self._as(self.direction, self.env["cmc.cvr.simulator"]).create({"analysis_id": analysis.id})
        with self.assertRaises(AccessError):
            self._as(self.direction_2, simulator).read(["target"])

    def test_i2_run_of_another_company(self):
        run = self._cinquini()
        for fname in ("name", "date_from", "date_to"):
            with self.subTest(field=fname), self.assertRaises(AccessError):
                statement = self._statement(run, self.controller_b)
                self.env.invalidate_all()
                statement.read([fname])

    def test_i3_export_deletes_its_own_file_only(self):
        decision = self._vans()
        name = "%s.xlsx" % decision.number
        theirs = self.env["ir.attachment"].create({"name": name, "res_model": decision._name, "res_id": decision.id, "raw": b"signed offer"})
        self._as(self.direction, decision).action_export_xlsx()
        self._as(self.direction, decision).action_export_xlsx()
        self.assertTrue(theirs.exists())
        files = self.env["ir.attachment"].search([("res_model", "=", decision._name), ("res_id", "=", decision.id), ("name", "=", name)])
        self.assertEqual(len(files), 2)


@tagged("post_install", "-at_install")
class TestAuditCvr(CvrMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._cvr_setup()

    def _mine(self, user, records):
        return records.with_user(self.users[user])

    def _analysis(self):
        return self._sourced(self._delta_run())

    def test_w3_context_key_does_not_skip_the_log_at_create(self):
        run = self._delta_run()
        forged = self.env["cmc.cvr.analysis"].with_user(self.users["analyst"]).with_context(cmc_cvr_copy=True)
        with self.assertRaisesRegex(UserError, "Enter the reason"):
            forged.create({
                "name": "Forged", "company_id": self.alfa.id, "source_type": "margin_run", "margin_run_id": run.id,
                "object_type": "product", "product_id": self.products["Delta"].id, "price_unit": 99.0})

    def test_w3_line_change_is_logged(self):
        run = self._delta_run()
        analysis = self._cvr(
            name="Mix", is_multiproduct=True, source_type="margin_run", margin_run_id=run.id,
            line_ids=[Command.create({"product_id": self.products["Delta"].id})])
        line = analysis.line_ids
        with self.subTest("forged context"), self.assertRaisesRegex(UserError, "Enter the reason"):
            line.with_context(cmc_reload=True).write({"price_unit": 99.0})
        with self.subTest("same source written again"), self.assertRaisesRegex(UserError, "Enter the reason"):
            analysis.write({"margin_run_id": run.id, "line_ids": [Command.update(line.id, {"price_unit": 98.0})]})

    def test_w3_values_read_are_not_written_by_hand(self):
        analysis = self._analysis()
        forged = {"price_unit": {"value": 99.0, "source": "x"}}
        with self.assertRaisesRegex(UserError, "written by the system only"):
            analysis.write({"source_json": forged})
        with self.assertRaisesRegex(UserError, "written by the system only"):
            self._cvr(source_json=forged)
        with self.assertRaisesRegex(UserError, "written by the system only"):
            self._cvr().with_context(default_source_json=forged).create({"name": "D", "company_id": self.alfa.id, "mode": "simulazione"})
        mix = self._mix()
        with self.assertRaisesRegex(UserError, "written by the system only"):
            mix.line_ids[0].write({"source_json": forged})

    def test_w3_copy_with_another_value_is_a_change(self):
        analysis = self._analysis()
        with self.assertRaisesRegex(UserError, "Enter the reason"):
            analysis.copy({"price_unit": 99.0})
        with self.assertRaisesRegex(UserError, "written by the system only"):
            analysis.copy({"source_json": {}})
        self.assertEqual(analysis.copy().source_json, analysis.source_json)
        changed = analysis.copy({"price_unit": 99.0, "change_reason": "new list"})
        self.assertEqual(changed.change_ids.mapped("new_value"), [99.0])

    def test_w6_company_analysis_hidden_from_the_responsible(self):
        center = self.centers["F2"].id
        company = self._cvr(name="Company", object_type="company", center_id=center, price_unit=20.0, variable_unit=5.0, fixed_cost=100.0, volume=10.0)
        untyped = self._cvr(name="Untyped", center_id=center, price_unit=20.0, variable_unit=5.0, fixed_cost=100.0, volume=10.0)
        for analysis in (company, untyped):
            self._scenario(analysis, price=("percent", 10))
        responsible = self.env(user=self.users["responsible"], su=False)
        domain = [("id", "in", (company | untyped).ids)]
        self.assertEqual(responsible["cmc.cvr.analysis"].search(domain).ids, untyped.ids)
        for model in ("cmc.cvr.line", "cmc.cvr.curve", "cmc.cvr.step", "cmc.cvr.scenario", "cmc.cvr.change"):
            with self.subTest(model=model):
                self.assertFalse(responsible[model].search([("analysis_id", "=", company.id)]))
        self.assertTrue(responsible["cmc.cvr.scenario"].search([("analysis_id", "=", untyped.id)]))
        self.assertEqual(self.env(user=self.users["direction"], su=False)["cmc.cvr.analysis"].search_count(domain), 2)
