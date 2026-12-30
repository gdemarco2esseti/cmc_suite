"""Decision form as the web client drives it: what is typed is what is shown and saved (UX F01, F02, F03)."""

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .h3_common import YEAR_FROM, H3Case


@tagged("post_install", "-at_install")
class TestUxDecisionForm(H3Case):
    def _saved_with_alternative(self):
        with Form(self._as(self.analyst, self.env["cmc.decision"])) as form:
            form.name = "Outsource the alternator overhaul"
            form.center_id = self.workshop
            with form.alternative_ids.new() as alternative:
                alternative.name = "Outsource"
        return form.record

    def _type_entry(self, form, name, amounts, alternatives, **vals):
        with form.entry_ids.new() as entry:
            entry.name = name
            for fname, value in vals.items():
                setattr(entry, fname, value)
            for alternative, amount in zip(alternatives, amounts, strict=True):
                with entry.amount_ids.new() as cell:
                    cell.alternative_id = alternative
                    cell.amount = amount

    def test_entries_typed_in_the_form(self):
        decision = self._saved_with_alternative()
        alternatives = self._current(decision) | self._other(decision)
        with Form(decision) as form:
            self._type_entry(form, "Wages 1,600 h", [16000, 0], alternatives, element_id=self.el_technicians)
            self._type_entry(form, "External service", [0, 20000], alternatives)
            self._type_entry(form, "Supervisor", [35000, 35000], alternatives, element_id=self.el_supervision)
            for index, expected in enumerate(("ceasing_cost", "source_cost", "irrelevant")):
                with form.entry_ids.edit(index) as entry:
                    self.assertEqual(entry.proposed_classification, expected)
                    self.assertEqual(entry.classification, expected)
        self.assertEqual(decision.entry_ids.mapped("classification"), ["ceasing_cost", "source_cost", "irrelevant"])
        self.assertEqual(self._other(decision).differential, -4000)

    def test_chosen_classification_saved_with_the_entry(self):
        decision = self._saved_with_alternative()
        alternatives = self._current(decision) | self._other(decision)
        with Form(decision) as form:
            self._type_entry(form, "Wages 1,600 h", [16000, 0], alternatives, element_id=self.el_supervision)
            with form.entry_ids.edit(0) as entry:
                entry.classification = "ceasing_cost"
                entry.classification_reason = "The contract ends"
        self.assertRecordValues(decision.entry_ids, [{
            "proposed_classification": "irrelevant", "classification": "ceasing_cost", "chosen_classification": "ceasing_cost",
        }])

    def test_a_cost_that_ends_without_a_nature(self):
        decision = self._saved_with_alternative()
        alternatives = self._current(decision) | self._other(decision)
        with Form(decision) as form:
            self._type_entry(form, "Wages 1,600 h", [16000, 0], alternatives)
        self.assertRecordValues(decision.entry_ids, [{"classification": "ceasing_cost", "is_reclassified": False}])
        self.assertEqual(self._other(decision).differential, 16000)

    def test_choice_survives_the_amounts_typed_after_it(self):
        decision = self._saved_with_alternative()
        alternatives = self._current(decision) | self._other(decision)
        with Form(decision) as form:
            self._type_entry(form, "Wages 1,600 h", [16000, 0], alternatives, element_id=self.el_supervision)
            with form.entry_ids.edit(0) as entry:
                entry.classification = "ceasing_cost"
                entry.classification_reason = "The contract ends"
                with entry.amount_ids.edit(0) as cell:
                    cell.amount = 17000
                self.assertEqual(entry.classification, "ceasing_cost")
        self.assertEqual(self._other(decision).differential, 17000)

    def test_saved_entry_edited_and_third_alternative(self):
        decision = self._saved_with_alternative()
        alternatives = self._current(decision) | self._other(decision)
        with Form(decision) as form:
            self._type_entry(form, "Supervisor", [35000, 35000], alternatives)
        # both amounts of an irrelevant cost change in one save: only the final values count
        with Form(decision) as form:
            with form.entry_ids.edit(0) as entry:
                for index in range(2):
                    with entry.amount_ids.edit(index) as cell:
                        cell.amount = 40000
        with Form(decision) as form:
            with form.alternative_ids.new() as alternative:
                alternative.name = "Share"
        entry = decision.entry_ids
        self.assertEqual((entry.classification, entry.amount_ids.mapped("amount")), ("irrelevant", [40000.0] * 3))

    def test_row_shows_the_typed_amounts_before_saving(self):
        decision = self._saved_with_alternative()
        current, other = self._current(decision), self._other(decision)
        result = self._as(self.analyst, self.env["cmc.decision.entry"]).onchange(
            {"decision_id": {"id": decision.id}, "name": "External service", "entry_type": "cost", "amount_ids": [
                Command.create({"alternative_id": current.id, "amount": 0.0}),
                Command.create({"alternative_id": other.id, "amount": 20000.0}),
            ]},
            ["amount_ids"],
            {"amounts_label": {}, "proposed_classification": {}, "decision_id": {}, "entry_type": {}, "element_id": {},
             "amount_ids": {"fields": {"alternative_id": {}, "amount": {}}}},
        )["value"]
        self.assertEqual(result["proposed_classification"], "source_cost")
        self.assertIn("20,000.00", result["amounts_label"])

    def test_text_and_horizon_of_a_computed_draft(self):
        decision = self._computed_without_texts()
        differential = self._other(decision).differential
        self._as(self.analyst, decision).write(
            {"assumptions": "2,400 hours a year", "horizon_periods": 12, "horizon_start": YEAR_FROM, "center_id": self.workshop.id})
        self.assertEqual((decision.state, decision.differential), ("done", differential))

    def test_submit_names_everything_missing_at_once(self):
        decision = self._computed_without_texts()
        with self.assertRaises(UserError) as caught:
            self._as(self.analyst, decision).action_submit()
        for expected in (
            "Enter the proposed outcome and the qualitative aspects", "Cost Center", "Horizon (Months)", "Horizon Start", "Assumptions",
        ):
            self.assertIn(expected, str(caught.exception))

    def _computed_without_texts(self):
        decision = self._gain(-4000, assumptions=False, horizon_periods=0, horizon_start=False, center_id=False)
        self._as(self.analyst, decision).action_compute()
        return decision

    def test_every_type_typed_by_hand_from_an_empty_form(self):
        product = self.env["product.product"].create({"name": "UX component", "company_id": self.company.id})
        typed = {
            "generic": ({}, None, {}),
            "drop_line": ({}, None, {}),
            "make_or_buy": ({"product_id": product, "volume": 1000, "buy_price_unit": 10}, "unit_cost_ids", {"name": "M", "unit_cost": 8}),
            "special_order": ({
                "product_id": product, "volume": 100, "quote_price": 35, "variable_unit": 30, "capacity_qty": 1000,
            }, None, {}),
            "quote": ({"quote_price": 100}, "line_ids", {"name": "Material", "amount_alternative": 60}),
            "replace": ({"horizon_years": 2}, None, {}),
            "mix": ({"resource_available": 600}, "mix_line_ids", {"name": "A", "price_unit": 8, "variable_unit": 6}),
            "investment": ({}, "cash_flow_ids", {"amount": -100}),
        }
        for decision_type, (values, rows, row) in typed.items():
            with self.subTest(decision_type):
                with Form(self._as(self.analyst, self.env["cmc.decision"])) as form:
                    form.name = "By hand %s" % decision_type
                    form.decision_type = decision_type
                    for fname, value in values.items():
                        setattr(form, fname, value)
                    if rows:
                        with getattr(form, rows).new() as line:
                            for fname, value in row.items():
                                setattr(line, fname, value)
                self.assertTrue(form.record.number)

    def test_types_without_typed_alternatives_reach_the_approval(self):
        cases = {
            "mix": ({"resource_available": 600}, "mix_line_ids", {"name": "A", "price_unit": 8, "variable_unit": 6, "resource_per_unit": 1}),
            "quote": ({"quote_price": 100}, "line_ids", {"name": "Material", "amount_alternative": 60}),
            "investment": ({}, "cash_flow_ids", {"amount": -100}),
        }
        for decision_type, (values, rows, row) in cases.items():
            with self.subTest(decision_type):
                with Form(self._as(self.analyst, self.env["cmc.decision"])) as form:
                    form.name = "By hand %s" % decision_type
                    form.decision_type = decision_type
                    form.center_id = self.workshop
                    for fname, value in values.items():
                        setattr(form, fname, value)
                    with getattr(form, rows).new() as line:
                        for fname, value in row.items():
                            setattr(line, fname, value)
                decision = form.record
                decision.action_compute()
                self.assertEqual(len(decision.alternative_ids), 2)
                self._as(self.analyst, decision).write({"assumptions": "typed", "horizon_periods": 12, "horizon_start": YEAR_FROM})
                self._approved(decision, self._other(decision))
                self.assertEqual(decision.document_state, "approved")

    def test_excel_carries_the_result_of_a_mix(self):
        decision = self._as(self.analyst, self.env["cmc.decision"]).create({
            "name": "Mix", "decision_type": "mix", "resource_available": 600, "mix_line_ids": [
                Command.create({"name": "Product A", "price_unit": 8, "variable_unit": 6, "resource_per_unit": 1, "no_max_demand": True})],
        })
        decision.action_compute()
        rows = decision._cmc_xlsx_type_rows()
        self.assertIn(["Product A", 2.0, 600.0, 1200.0], rows)
        self.assertIn(["Total contribution of the mix", 1200.0], rows)
