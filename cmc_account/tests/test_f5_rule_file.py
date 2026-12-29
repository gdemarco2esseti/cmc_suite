"""Lot F, piece F5 - RF-INT-022: classification rules out to a file and back with the standard export and import.

CONTRACT: docs/plans/2026-12-28-lotto-F-contract.md, F5: «a test proves it; code only if it fails». The Controller (with the
export right of Odoo) exports two rules, one with its split, to a CSV; the rules are deleted and the file loaded again. The cells
travel as text, as in ``base_import``.
"""

import csv
import io

from odoo import Command
from odoo.tests.common import tagged

from .f2_01b_common import JAN, OCT_END, F201bCommon

COLUMNS = [
    "id", "name", "code", "sequence", "rule_type", "general_account_id/id", "account_code_prefix", "label", "destination_id/id",
    "date_from", "date_to", "cmc_behavior", "split_line_ids/destination_id/id", "split_line_ids/percentage",
]


@tagged("post_install", "-at_install")
class TestF5RuleFile(F201bCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.controller.group_ids = [Command.link(cls.env.ref("base.group_allow_export").id)]

    def _rules(self):
        return self.env["cmc.classification.rule"].with_user(self.controller).with_context(active_test=False).search(
            [("company_id", "=", self.company.id)], order="sequence",
        )

    @staticmethod
    def _through_a_file(rows):
        """The cells written to a CSV and read back: everything is text."""
        output = io.StringIO()
        csv.writer(output).writerows(rows)
        return list(csv.reader(io.StringIO(output.getvalue())))

    def _load(self, columns, rows):
        return self.env["cmc.classification.rule"].with_user(self.controller).load(columns, rows)

    def test_round_trip_with_the_split(self):
        """RF-INT-022: what comes back is what went out, split percentages included."""
        self._rule("R-ENE", self.mon, sequence=10, account=self.acc_energy, date_to=OCT_END, cmc_behavior="variable", label="kWh, day")
        self._rule("R-RENT", sequence=20, account=self.acc_rent, rule_type="split", split_line_ids=[
            Command.create({"destination_id": self.mon.id, "percentage": 62.5}), Command.create({"destination_id": self.ver.id, "percentage": 37.5}),
        ])
        rows = self._through_a_file(self._rules().export_data(COLUMNS)["datas"])
        self.assertEqual(len(rows), 3, "one row for the first rule, two for the split")
        self._rules().unlink()
        self.assertFalse(self._rules())

        result = self._load(COLUMNS, rows)
        self.assertFalse(result["messages"])
        energy, rent = self._rules()
        self.assertRecordValues(energy, [{
            "name": "R-ENE rule", "code": "R-ENE", "sequence": 10, "rule_type": "account", "general_account_id": self.acc_energy.id,
            "label": "kWh, day", "destination_id": self.mon.id, "date_from": JAN, "date_to": OCT_END, "cmc_behavior": "variable",
        }])
        self.assertFalse(energy.split_line_ids)
        self.assertRecordValues(rent, [{
            "name": "R-RENT rule", "code": "R-RENT", "sequence": 20, "rule_type": "split", "general_account_id": self.acc_rent.id,
            "destination_id": False, "date_from": JAN, "date_to": False,
        }])
        self.assertRecordValues(rent.split_line_ids.sorted("percentage", reverse=True), [
            {"destination_id": self.mon.id, "percentage": 62.5}, {"destination_id": self.ver.id, "percentage": 37.5},
        ])

    def test_bad_row_refused_with_its_message(self):
        """RF-INT-022: a split of 90 % and a row without criterion are refused, each with the message of its rule and its row.
        The centers are typed by code, as a person fills the file."""
        columns = ["name", "sequence", "rule_type", "account_code_prefix", "split_line_ids/destination_id", "split_line_ids/percentage"]
        result = self._load(columns, [
            ["F5 good", "50", "split", "64", "MON", "100"],
            ["F5 short split", "51", "split", "65", "MON", "60"],
            ["", "", "", "", "VER", "30"],
            ["F5 no criterion", "52", "account", "", "", ""],
        ])
        self.assertFalse(result["ids"])
        # why not the set of rows: the core repeats on the first row of a file the error of its attempt in batch
        messages = {row: [m["message"] for m in result["messages"] if m["rows"]["from"] == row] for row in (1, 3)}
        self.assertEqual(messages[1], ["The split percentages add up to 90%: they must add up to 100%."])
        self.assertEqual(len(messages[3]), 1)
        self.assertIn("'F5 no criterion' must set at least one match criterion", messages[3][0])
        self.assertFalse(self._rules(), "a file with a bad row imports nothing")

    def test_unknown_center_refused(self):
        """RF-INT-022: a center that does not exist is named in the message."""
        result = self._load(["name", "account_code_prefix", "destination_id"], [["F5 unknown", "64", "F5 NO SUCH CENTER"]])
        self.assertFalse(result["ids"])
        self.assertIn("F5 NO SUCH CENTER", result["messages"][0]["message"])
        self.assertFalse(self._rules())
