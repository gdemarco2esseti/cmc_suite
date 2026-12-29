"""Lot C1 in cmc_mrp: row H of the statement, consumptions of production (FS-0110 §5.1 row H, AC-01 row H; DL-102, DL-104).

CONTRACT (names proposed by the lot C1 brief)
- ``cmc.coge.statement._cmc_statement_contributions(company, date_from, date_to)`` is extended here with the row H (section
  'cost', code 'H'): the material analytic lines of the manufacturing orders (``cmc_mrp_move_id`` set, no general account) of
  the window, as a positive cost; it opens them. The lines claimed by H never fall in the row OTHER; I = C - H, K = G + H + J.

The MO is done today: the window is the month of its material line (the main company may hold other data in that month, so
H is checked against the lines it opens).
"""

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.models.cmc_utils import month_end


@tagged("post_install", "-at_install")
class TestF201iProductionStatement(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(lambda p: p._column_name() == "account_id")[:1]
        cls.center = cls.env["account.analytic.account"].create(
            {"name": "F2I Reparto MRP", "plan_id": plan.id, "cmc_center_type": "final", "company_id": cls.company.id}
        )
        categ = cls.env["product.category"].create({"name": "F2I MProd", "property_cost_method": "standard", "property_valuation": "periodic"})
        cls.component = cls.env["product.product"].create({"name": "F2I Comp", "is_storable": True, "categ_id": categ.id})
        cls.component.with_company(cls.company).standard_price = 7.0
        cls.finished = cls.env["product.product"].create({"name": "F2I Fin", "is_storable": True, "categ_id": categ.id})
        cls.bom = cls.env["mrp.bom"].create({
            "product_tmpl_id": cls.finished.product_tmpl_id.id, "product_qty": 1.0, "type": "normal",
            "bom_line_ids": [(0, 0, {"product_id": cls.component.id, "product_qty": 3.0})],
        })

    def _produce(self):
        mo = self.env["mrp.production"].create(
            {"product_id": self.finished.id, "product_qty": 1.0, "bom_id": self.bom.id, "cmc_center_id": self.center.id}
        )
        mo.action_confirm()
        mo.qty_producing = 1.0
        for move in mo.move_raw_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        mo.with_context(skip_consumption=True).button_mark_done()
        lines = mo.move_raw_ids.cmc_mrp_analytic_line_ids
        self.assertAlmostEqual(sum(lines.mapped("amount")), -21.0, 2, msg="precondition: 3 x 7.00 consumed")
        return lines

    def _statement(self, month):
        statement = self.env["cmc.coge.statement"].create({"company_id": self.company.id, "date_from": month, "date_to": month_end(month)})
        statement._cmc_compute_lines()
        return statement

    @staticmethod
    def _row(statement, code):
        return round(sum(statement.line_ids.filtered(lambda line: line.section == "cost" and line.code == code).mapped("amount")), 2)

    def _open(self, statement, code):
        records = self.env["account.analytic.line"]
        for line in statement.line_ids.filtered(lambda line: line.section == "cost" and line.code == code):
            action = line.action_open_lines()
            # why sudo: what the domain selects is checked
            records |= self.env[action["res_model"]].sudo().search(action["domain"])
        return records

    def test_ac01_row_h_from_production(self):
        # FS-0110 AC-01 row H (C1: production consumptions only): the MO consumes 21.00: H holds it and opens the line;
        # I = C - H and K = G + H + J follow; OTHER does not hold the line
        lines = self._produce()
        after = self._statement(lines[0].date.replace(day=1))
        h_lines = self._open(after, "H")
        self.assertEqual(self._row(after, "H"), round(-sum(h_lines.mapped("amount")), 2), "H is the cost of the lines it opens")
        self.assertGreaterEqual(self._row(after, "H"), 21.00, "H holds the consumption of 21.00")
        self.assertLessEqual(lines, self._open(after, "H"), "H opens the material lines")
        self.assertFalse(self._open(after, "OTHER") & lines, "the material lines are not in OTHER")
        self.assertEqual(self._row(after, "I"), round(self._row(after, "C") - self._row(after, "H"), 2), "I = C - H")
        self.assertEqual(
            self._row(after, "K"), round(self._row(after, "G") + self._row(after, "H") + self._row(after, "J") + self._row(after, "OTHER"), 2),
            "K = G + H + J (+ OTHER)",
        )
