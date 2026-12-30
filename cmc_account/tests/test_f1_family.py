"""Lot F1, the part of cmc_account: the product family on the revenue lines (FS-0108 AC-09, FS-0103 AC-11) and the reader without a
sales module.

Contract: docs/plans/2026-12-28-lotto-F-contract.md, F1. ``account.analytic.line.product_category`` (Many2one
``product.category``) is read live from the product, never stored, and can be grouped by; the view «Revenues and quantities» shows it
as a column, a search field and a group by. The sales channel is tested in ``cmc_sale``.
"""

from lxml import etree

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

from .e7_common import E7Common
from .f2_01b_common import OCT, OCT_END


@tagged("post_install", "-at_install")
class TestF1Family(E7Common):
    def _group(self, lines, user=None):
        rows = self.env["account.analytic.line"].with_user(user or self.analyst)._read_group(
            [("id", "in", lines.ids)], ["product_category"], ["amount:sum", "unit_amount:sum"],
        )
        return {category.id: (round(amount, 2), round(quantity, 2)) for category, amount, quantity in rows}

    def test_ac09_family_of_the_invoice_line(self):
        """FS-0108 AC-09: P1 is of the family Valvole, on the distributed and on the routed share."""
        self._routing()
        lines = self._revenue_lines(self._fv0412(distribution=[(self.com, 60.0)]))
        self.assertEqual(len(lines), 2, "precondition: distributed and routed")
        self.assertEqual([line.product_category for line in lines], [self.valves, self.valves])

    def test_family_is_live_and_not_stored(self):
        """Contract F1: no stored copy: the product passes to another family, the line reads the new one, as the reader by family."""
        self._routing()
        line = self._revenue_lines(self._fv0412())
        field = line._fields.get("product_category")
        self.assertTrue(field, "account.analytic.line.product_category exists")
        self.assertEqual((field.comodel_name, bool(field.store)), ("product.category", False))
        pumps = self.env["product.category"].create({"name": "F1 Pompe"})
        self.p1.categ_id = pumps
        self.assertEqual(line.product_category, pumps)
        # cmc_direct_costing (FS-0301 §6) may have given the company the type already
        Type = self.env["cmc.cost.object.type"].sudo()
        family = Type.search([("company_id", "=", self.company.id), ("object_type", "=", "product_family")]) or Type.create(
            {"company_id": self.company.id, "object_type": "product_family"})
        rows = line.with_user(self.analyst)._cmc_revenue_by_object(self.company, OCT, OCT_END, family)
        self.assertEqual({category.id: value for category, value in rows.items()}, {pumps.id: (12000.00, 100.0)})
        self.assertEqual(self._group(line), {pumps.id: (12000.00, 100.0)})

    def test_group_by_family_conserves_the_total(self):
        """FS-0103 AC-11: Valvole 12,500.00, Pompe 700.00, the line without product under the empty family: 13,500.00 in all."""
        self._routing()
        pumps = self.env["product.category"].create({"name": "F1 Pompe"})
        p3 = self.env["product.product"].create({"name": "F1 P3", "categ_id": pumps.id})
        invoices = self._fv0412() | self._invoice([
            (self.p2, 10.0, 50.0, None, None), (p3, 7.0, 100.0, None, None), (None, 1.0, 300.0, None, None),
        ])
        rows = self._group(self._revenue_lines(invoices))
        self.assertEqual({key: amount for key, (amount, _quantity) in rows.items()}, {self.valves.id: 12500.00, pumps.id: 700.00, False: 300.00})

    def test_view_column_search_and_group_by(self):
        """Contract F1: the Analyst has the family as a column, a search field and a group by."""
        action = self.env.ref("cmc_account.action_cmc_revenue_lines").sudo()
        views = self.env["account.analytic.line"].with_user(self.analyst).get_views(
            [(action.view_id.id, "list"), (action.search_view_id.id, "search")],
        )["views"]
        self.assertTrue(etree.fromstring(views["list"]["arch"]).xpath("//field[@name='product_category']"), "column")
        search = etree.fromstring(views["search"]["arch"])
        self.assertTrue(search.xpath("//field[@name='product_category']"), "search field")
        self.assertTrue([node for node in search.xpath("//filter[@context]") if "product_category" in node.get("context")], "group by")

    def test_query_count_family_of_a_list(self):
        """Cost of access: the family is a column of a list: 40 lines of 40 products read as 4 do."""
        self._routing()
        products = self.env["product.product"].create([{"name": f"F1 V{index}", "categ_id": self.valves.id} for index in range(44)])

        def read(chunk):
            ids = self._revenue_lines(self._invoice([(product, 1.0, 10.0, None, None) for product in chunk])).ids
            # browsed together, as a list does: the lines of a one2many would be read one by one
            lines = self.env["account.analytic.line"].with_user(self.analyst).browse(ids)
            return self._count_queries(lambda: lines.mapped("product_category"))

        small, large = read(products[:4]), read(products[4:])
        self.assertLessEqual(large, small + 1)


@tagged("at_install", "-post_install")
class TestF1ChannelWithoutSales(TransactionCase):
    """At install of cmc_account the bridge ``cmc_sale`` is not loaded yet: the only moment its absence can be tested."""

    def test_channel_refused_without_the_sales_bridge(self):
        """Contract F1: without ``cmc_sale`` the revenues cannot be read by channel, and the user is told so."""
        Line = self.env["account.analytic.line"]
        self.assertNotIn("cmc_team_id", Line._fields, "precondition: cmc_sale not loaded")
        channel = self.env["cmc.cost.object.type"].search([
            ("company_id", "=", self.env.company.id), ("object_type", "=", "channel"),
        ]) or self.env["cmc.cost.object.type"].create({"company_id": self.env.company.id, "object_type": "channel"})
        with self.assertRaisesRegex(UserError, "The revenues cannot be read by Channel"):
            Line.with_context(lang="en_US")._cmc_revenue_by_object(self.env.company, OCT, OCT_END, channel.with_context(lang="en_US"))
