from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestTdabcReclass(TransactionCase):
    def _run(self):
        res = self.env["cmc.tdabc.resource"].create(
            {"name": "R", "cost": 1000, "theoretical_time": 1000, "util_factor": 100})
        act = self.env["cmc.tdabc.activity"].create(
            {"name": "A", "code": "A", "resource_id": res.id, "base_time": 10})
        p1 = self.env["product.product"].create({"name": "P1"})
        run = self.env["cmc.tdabc.run"].create(
            {"name": "TD", "line_ids": [
                (0, 0, {"activity_id": act.id, "cost_object_type": "product",
                        "product_id": p1.id, "volume": 20})]})
        run.action_compute()
        return run, p1

    def test_structure(self):
        run, p1 = self._run()
        d = run._cmc_reclass()
        self.assertTrue(d["columns"])
        labels = [r["label"] for r in d["rows"]]
        self.assertTrue(any("Absorbed cost" in lb for lb in labels))

    def test_has_manual_scenario(self):
        run, p1 = self._run()
        d = run._cmc_reclass()
        key = "p%s" % p1.id
        manual = next(r for r in d["rows"]
                      if r["label"] == "Absorbed cost · estimate")
        self.assertIn(key, manual["values"])
        self.assertGreater(manual["total"], 0)

    # --- F10: no "total absorbed" across scenarios ---------------------------
    def test_f10_no_total_across_scenarios(self):
        # F10: estimate + actual of the same object is a double count: one absorbed row per scenario, no subtotal
        res = self.env["cmc.tdabc.resource"].create(
            {"name": "R", "cost": 1000, "theoretical_time": 1000, "util_factor": 100})
        act = self.env["cmc.tdabc.activity"].create(
            {"name": "A", "code": "F10A", "resource_id": res.id, "base_time": 10})
        plan = self.env["account.analytic.plan"].search(
            [("parent_id", "=", False)]).filtered(lambda p: p._column_name() == "account_id")[:1]
        center = self.env["account.analytic.account"].create(
            {"name": "F10 C", "plan_id": plan.id, "cmc_center_type": "final"})
        self.env["account.analytic.line"].create(
            {"name": "act", "account_id": center.id, "unit_amount": 2.0, "cmc_tdabc_activity_id": act.id})
        p1 = self.env["product.product"].create({"name": "F10 P1"})
        run = self.env["cmc.tdabc.run"].create(
            {"name": "TD F10", "line_ids": [
                (0, 0, {"activity_id": act.id, "cost_object_type": "product",
                        "product_id": p1.id, "volume": 20})]})
        run.action_compute()
        self.assertEqual(set(run.result_ids.mapped("scenario")), {"manual", "timesheet"})
        rows = run._cmc_reclass()["rows"]
        labels = [r["label"] for r in rows]
        self.assertIn("Absorbed cost · estimate", labels)
        self.assertIn("Absorbed cost · actual", labels)
        self.assertNotIn("Total absorbed cost", labels)
        self.assertFalse([r for r in rows if r["kind"] == "subtotal"])

    def test_report_renders_subtract_row_without_values(self):
        # integration B (todo 12): the unused-capacity row has values=None; the PDF template must still render it
        run, _p1 = self._run()
        self.assertTrue([r for r in run._cmc_reclass()["rows"] if r["kind"] == "subtract" and r["values"] is None])
        # the report is referenced by its action: the abc report shares the same template name
        html, _type = self.env["ir.actions.report"]._render_qweb_html("cmc_tdabc.action_report_tdabc_reclass", run.ids)
        self.assertIn(b"Unused capacity", html)
