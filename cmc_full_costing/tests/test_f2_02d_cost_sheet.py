"""Acceptance FS-0208: cost configuration profile and product cost sheet (spec 02, lot G3)."""

from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import tagged

from .sheet_common import SheetCommon

LEVELS = ("prime", "conversion", "industrial", "commercial", "full", "economic", "variable")
FEB27 = {"date_from": date(2027, 2, 1), "date_to": date(2027, 2, 28)}


@tagged("post_install", "-at_install")
class TestCostSheet(SheetCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._functional()

    def _check_levels(self, sheet, expected):
        # the closing rounds each center to the cent: a level may differ from the paper case by 0.0001 (58.04405 for 58.0440)
        for level, value in zip(LEVELS, expected, strict=True):
            self.assertAlmostEqual(sheet["unit_%s" % level], value, delta=0.0001, msg=level)

    def test_sheets(self):
        run = self._costing()
        p1, p2 = (self._sheet(run, product).with_user(self.users["direction"]) for product in (self.p1, self.p2))
        self._check_levels(p1, [24.5, 40.9664, 52.9664, 58.0440, 63.5552, 65.3413, 28.7183])
        self._check_levels(p2, [60.0, 81.0241, 111.0241, 123.1323, 134.6843, 138.4694, 67.4433])
        self.assertEqual((p1.sale_price, p2.sale_price), (65.0, 155.0))
        lines = run.result_ids.sheet_line_ids
        for center, amount, rate in ((self.com, 21248, 7.8118), (self.amm, 21472, 10.4049)):
            rows = lines.filtered(lambda line, center=center: line.center_id == center)
            self.assertAlmostEqual(sum(rows.mapped("amount")), amount, 2)
            self.assertEqual({round(row.rate * 100, 4) for row in rows}, {rate})
        figurative = lines.filtered(lambda line: line.kind == "functional" and line.level == "economic")
        self.assertAlmostEqual(sum(figurative.mapped("amount")), 7000, 2)
        self.assertEqual([round(row.unit_amount, 4) for row in figurative.sorted("product_id")], [1.7861, 3.7850])
        self.assertIn("2000 produced / 1800 sold", p1.volume_note)
        self.assertIn("practical capacity", p1.volume_note)

    def test_center_row_and_print(self):
        run = self._costing()
        line = self._sheet(run, self.p2).sheet_line_ids.filtered(lambda line: line.center_id == self.mon)
        self.assertEqual((line.base_quantity, round(line.rate, 4), round(line.unit_amount, 4), line.pool_id), (1.2, 18.4989, 22.1987, self.pools["MON"]))
        action = line.with_user(self.users["analyst"]).action_open_origin()
        cells = self.env[action["res_model"]].with_user(self.users["analyst"]).search(action["domain"])
        self.assertEqual(cells.center_id, self.mon)
        html = self.env["ir.actions.report"]._render_qweb_html("cmc_full_costing.report_costing_sheet", self._sheet(run, self.p1).ids)[0].decode()
        self.assertIn("2000 produced / 1800 sold", html)
        self.assertIn("52.9664", html)

    def test_responsible_sees_the_own_center(self):
        self._costing()
        lines = self.env["cmc.costing.sheet.line"].with_user(self.users["tag"]).search([])
        self.assertEqual(lines.center_id, self.tag)
        self.assertEqual(len(lines), 2)
        self.assertIn("produced", lines[0].volume_note)
        with self.assertRaises(AccessError):
            self.env["cmc.costing.result"].with_user(self.users["tag"]).search([])

    def test_figurative_only_in_the_last_level(self):
        with self.assertRaisesRegex(ValidationError, "Figurative costs may enter the economic-technical cost only"):
            self.level["industrial"].with_user(self.users["controller"]).element_ids = self.figurative_element

    def test_period_nature_needs_confirmation(self):
        interest = self.env["cmc.cost.element"].create({"name": "Interest", "code": "SHINT", "company_id": self.company.id, "cmc_cost_timing": "period"})
        line = self.level["industrial"].with_user(self.users["controller"])
        with self.assertRaisesRegex(ValidationError, "is a period cost and normally enters the full cost only"), self.env.cr.savepoint():
            line.element_ids = interest
        line.write({"element_ids": [(6, 0, interest.ids)], "period_natures_confirmed": True})
        message = self.profile.message_ids[0]
        self.assertEqual(message.author_id, self.users["controller"].partner_id)
        self.assertIn("confirmed", message.body)

    def test_center_without_base(self):
        self.level["commercial"].center_ids = False
        with self.assertRaisesRegex(UserError, "Indicate the allocation base of .*COM.* or declare it a period cost"), self.env.cr.savepoint():
            self._costing()
        self.profile.period_center_ids = self.com
        run = self._costing()
        sheet = self._sheet(run, self.p1)
        self.assertEqual(sheet.unit_commercial, sheet.unit_industrial)

    def test_zero_revenue_stays_period_cost(self):
        self.env["account.analytic.line"].search([("account_id", "=", self.com.id), ("amount", ">", 0)]).unlink()
        run = self._costing()
        self.assertIn("stays a cost of the period", run.warning_text)
        self.assertEqual(self._sheet(run, self.p1).unit_commercial, self._sheet(run, self.p1).unit_industrial)

    def test_sold_but_not_produced(self):
        self._costing()
        self._mec_cost(self.tag, 1000, "fixed", date=date(2027, 2, 10))
        self._measure("MACHINE", 100, self.tag, self.p2, day=date(2027, 2, 1))
        self._measure("PRODUCED", 100, None, self.p2, day=date(2027, 2, 1))
        self._measure("SOLD", 10, None, self.p1, day=date(2027, 2, 1))
        closing = self.env["cmc.closing.run"].create({"name": "Feb", **FEB27, "company_id": self.company.id, "method": "direct"})
        closing.action_compute()
        run = self._costing(closing=closing, capacity_reference="actual", **FEB27)
        sheet = self._sheet(run, self.p1)
        self.assertEqual(round(sheet.unit_industrial, 4), 52.9664)
        self.assertEqual(sheet.sheet_note, "Industrial cost of January 2027 (no production in February 2027).")

    def test_default_profile(self):
        self.assertEqual(self.profile.line_ids.mapped("level"), ["prime", "conversion", "industrial", "commercial", "full", "economic"])
        self.assertTrue(all(self.profile.line_ids.mapped("use_note")))
        self.assertEqual(self.env["cmc.cost.configuration"]._cmc_default_for(self.company), self.profile)

    def test_manual_alpha(self):
        """Prime 93.10, industrial 30 per labour-hour unit, commission 10% of 200, administrative 2.8 per euro of materials."""
        run = self._costing(compute=False)
        run.write({"capacity_reference": "actual"})
        product = self.p1
        profile = self.profile
        sheets = {product.id: {
            "product": product, "produced": 1.0, "sold": 1.0, "revenue": 200.0, "above": {}, "lines": [], "origin": "actual",
            "unit": {"prime": 93.10, "conversion": 0, "industrial": 123.10, "commercial": 0, "full": 0, "economic": 0, "variable": 0},
        }}
        prime = {product.id: {"materials": 8.0, "labour": 84.0, "other": 1.1, "variable": 0.0, "above": {}, "origin": "actual"}}
        self.level["full"].base = "materials"
        self.env["account.analytic.line"].search([("account_id", "in", (self.com | self.amm).ids), ("amount", "<", 0)]).unlink()
        self._mec_cost(self.com, 20.0, "fixed")
        self._mec_cost(self.amm, 22.4, "fixed")
        run.closing_run_id = self._mec_closing(self.company)
        run.with_context(cmc_run_state=None)._cmc_functional_costs(profile, sheets, prime, [])
        unit = sheets[product.id]["unit"]
        self.assertEqual([round(unit[level], 2) for level in ("commercial", "full")], [143.10, 165.50])
