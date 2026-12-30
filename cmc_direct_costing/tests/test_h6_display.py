"""Attaching a run from the interface and the display payloads of the decision."""

from odoo import Command
from odoo.tests.common import tagged

from .h6_common import H6Case


@tagged("post_install", "-at_install")
class TestDecisionDisplay(H6Case):
    def test_a_run_is_attached_by_reference(self):
        run = self._cinquini()
        decision = self._decision("generic", link_ids=[Command.create({"run_ref": "cmc.margin.run,%s" % run.id})])
        link = decision.link_ids
        self.assertRecordValues(link, [{"res_model": "cmc.margin.run", "res_id": run.id}])
        self.assertEqual((link.run_ref, link.name), (run, run.display_name))
        other = self._margin_run([], month=10)
        link.write({"run_ref": "cmc.margin.run,%s" % other.id})
        self.assertEqual((link.res_id, link.run_ref), (other.id, other))

    def test_the_references_are_the_runs_installed(self):
        models = [model for model, _label in self.env["cmc.decision.link"]._cmc_run_models()]
        self.assertIn("cmc.margin.run", models)
        self.assertTrue(all(model in self.env for model in models))
        with self.assertRaises(ValueError):
            self._decision("generic", link_ids=[Command.create({"run_ref": "res.partner,%s" % self.env.user.partner_id.id})])

    def test_with_and_without_payload(self):
        decision = self._drop(self._cinquini(), self.products["B"], avoidable=59000)
        self.assertFalse(decision.cmc_with_without_json)
        self._computed(decision)
        rows = self._as(self.direction, decision).cmc_with_without_json
        self.assertEqual([(row["key"], row["label"], row["with"], row["without"]) for row in rows], [
            ("cm1", "1st Margin", 508000.0, 410000.0), ("fixed", "Fixed costs", 400000.0, 341000.0),
            ("result", "Result", 108000.0, 69000.0),
        ])
        self.assertFalse(decision.cmc_price_levels_json)

    def test_price_levels_payload(self):
        decision = self._decision("special_order", quote_price=50)
        rows = self._as(self.direction, decision).cmc_price_levels_json
        self.assertEqual([(row["key"], row["label"], row["price"], row["available"]) for row in rows], [
            ("min", "Minimum price", False, False), ("offered", "Offered price", 50.0, True),
            ("full", "Full cost", False, False), ("target", "Target price", False, False),
        ])
        self.assertFalse(decision.cmc_with_without_json)
