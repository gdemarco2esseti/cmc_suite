"""Lot F7: one screen for every operational consumption, picks and production materials (FS-0108 §8.2: 112,000.00).

Contract: docs/plans/2026-12-28-lotto-F-contract.md, "Addendum after ronin", F7: the entry "Stock Consumptions" lists the same lines as
row H of the statement. The test sits in cmc_stock, that owns the screen, and skips what needs cmc_mrp. Fixed here where the contract
leaves it open:
- the action behind the menu may be a window action or a server action that returns one: it is resolved as the web client does, with
  the rights of the Analyst, the domain, the context and the default filters included;
- the screen follows the active company: with one company active the lines of another one are out, whoever may read both;
- the description is the field ``name``, visible in the list.
Figures of FS-0108 §8.2: picks 3,000.00 + 5,000.00 + 4,000.00, production materials 100 x 1,000.00. The month is the current one.
"""

from lxml import etree

from odoo import Command, fields
from odoo.tests.common import new_test_user, tagged
from odoo.tools.safe_eval import datetime, dateutil, safe_eval, time

from .e4_common import E4Common

MENU = "cmc_stock.menu_cmc_stock_consumption"


@tagged("post_install", "-at_install")
class TestF7ConsumptionScreen(E4Common):
    # ---- fixtures -----------------------------------------------------------------------------------------------------

    def _picks(self):
        """FS-0108 §8.2: MAN 3,000.00, MON 5,000.00, C-101 4,000.00."""
        pickings = (
            self._transfer([(self.r1, 100)], center=self.man)
            | self._transfer([(self.k1, 100)], center=self.mon)
            | self._transfer([(self.mr, 100)], job=self.c101)
        )
        lines = self._lines(pickings.move_ids)
        self.assertEqual(-sum(lines.mapped("amount")), 12000.00, "precondition: the picks")
        return lines

    def _produce(self, quantity=100.0, company=None, center=None, workcenter=None):
        """A done MO that consumes ``quantity`` components of 1,000.00; ``workcenter`` works 12 hours on it."""
        if "mrp.production" not in self.env or "cmc_center_id" not in self.env["mrp.production"]._fields:
            self.skipTest("cmc_mrp is not installed")
        company = company or self.company
        component, finished = self.env["product.product"].sudo().create([
            {"name": "F7 Comp", "is_storable": True, "categ_id": self.categ_raw.id},
            {"name": "F7 Fin", "is_storable": True, "categ_id": self.categ_finished.id},
        ])
        component.with_company(company).standard_price = 1000.0
        self._e4_stock(component, quantity, location=self._e4_warehouse(company).lot_stock_id)
        bom = self.env["mrp.bom"].sudo().create({
            "product_tmpl_id": finished.product_tmpl_id.id, "product_qty": 1.0, "type": "normal", "company_id": company.id,
            "bom_line_ids": [Command.create({"product_id": component.id, "product_qty": quantity})],
            "operation_ids": [Command.create({"name": "F7 op", "workcenter_id": workcenter.id, "time_cycle_manual": 60.0})] if workcenter else [],
        })
        production = self.env["mrp.production"].sudo().with_company(company).create({
            "product_id": finished.id, "product_qty": 1.0, "bom_id": bom.id, "cmc_center_id": (center or self.mon).id, "company_id": company.id,
        })
        production.action_confirm()
        for workorder in production.workorder_ids:
            workorder.duration = 720.0
        production.qty_producing = 1.0
        for move in production.move_raw_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        production.with_context(skip_consumption=True).button_mark_done()
        self.assertEqual(production.state, "done", "precondition")
        lines = production.move_raw_ids.cmc_mrp_analytic_line_ids
        self.assertAlmostEqual(-sum(lines.mapped("amount")), quantity * 1000.0, 2, msg="precondition: the materials")
        return production

    # ---- the screen, as the web client opens it -------------------------------------------------------------------------

    @staticmethod
    def _evaluated(value, scope, default):
        return safe_eval(value, scope) if isinstance(value, str) and value.strip() else value or default

    def _screen(self, user=None, company=None):
        """(lines shown, arch of the list) of the menu entry for ``user`` with ``company`` active."""
        user, company = user or self.analyst, company or self.company
        env = self.env(user=user, su=False, context={"lang": "en_US", "tz": user.tz, "uid": user.id, "allowed_company_ids": company.ids})
        action = self.env.ref(MENU).sudo().action
        self.assertTrue(action, "the menu has an action")
        if action._name == "ir.actions.server":
            # /web/action/run: with the rights of the user, who has to be allowed to run it
            values = env["ir.actions.server"].browse(action.id).run()
        else:
            # /web/action/load
            values = env[action._name].sudo().browse(action.id)._get_action_dict()
        self.assertEqual((values["type"], values["res_model"]), ("ir.actions.act_window", "account.analytic.line"))
        scope = {
            **env.context, "uid": user.id, "datetime": datetime, "time": time, "relativedelta": dateutil.relativedelta.relativedelta,
            "context_today": lambda: fields.Date.context_today(env.user),
        }
        context = self._evaluated(values.get("context"), scope, {})
        domain = list(self._evaluated(values.get("domain"), scope, []))
        list_id = next((view_id for view_id, mode in values.get("views") or [] if mode == "list"), False)
        search_id = values.get("search_view_id") or False
        search_id = search_id[0] if isinstance(search_id, (list, tuple)) else search_id
        Line = env["account.analytic.line"].with_context(**context)
        views = Line.get_views([(list_id, "list"), (search_id, "search")])["views"]
        for node in etree.fromstring(views["search"]["arch"]).iter("filter"):
            if context.get("search_default_%s" % node.get("name")) and node.get("domain"):
                domain += safe_eval(node.get("domain"), {**scope, **context})
        return Line.search(domain), etree.fromstring(views["list"]["arch"])

    def _shown(self, **kwargs):
        return self._screen(**kwargs)[0]

    @staticmethod
    def _total(lines):
        return round(sum(lines.mapped("cmc_cost_amount")), 2)

    def _row_h(self):
        statement = self.env["cmc.coge.statement"].with_user(self.analyst).create(
            {"company_id": self.company.id, "date_from": self.month, "date_to": self.month_end}
        )
        statement._cmc_compute_lines()
        return round(sum(statement.line_ids.filtered(lambda line: line.section == "cost" and line.code == "H").mapped("amount")), 2)

    # ---- tests --------------------------------------------------------------------------------------------------------

    def test_picks_and_production_materials_equal_row_h(self):
        """FS-0108 §8.2: picks 12,000.00 + production materials 100,000.00: the screen totals 112,000.00, as row H, on those lines."""
        materials = self._produce().move_raw_ids.cmc_mrp_analytic_line_ids
        picks = self._picks()
        shown = self._shown()
        self.assertEqual((self._total(shown), self._row_h()), (112000.00, 112000.00))
        self.assertEqual(set(shown.ids), set((picks | materials).ids))

    def test_work_order_hours_are_out(self):
        """Contract F7: 12 hours of the work center on the MO are a transfer and not a consumption: 112,000.00 all the same."""
        if "mrp.workcenter" not in self.env or "cmc_center_id" not in self.env["mrp.workcenter"]._fields:
            self.skipTest("cmc_mrp is not installed")
        workcenter = self.env["mrp.workcenter"].sudo().create({
            "name": "F7 Linea", "costs_hour": 45.0, "company_id": self.company.id, "cmc_center_id": self.man.id,
            "analytic_distribution": {str(self.man.id): 100},
        })
        workorders = self._produce(workcenter=workcenter).workorder_ids
        hours = self.env["account.analytic.line"].sudo().search([
            "|", ("cmc_workorder_id", "in", workorders.ids), ("cmc_wc_workorder_ids", "in", workorders.ids),
        ])
        self.assertTrue(hours, "precondition: the hours are booked")
        self._picks()
        shown = self._shown()
        self.assertFalse(set(shown.ids) & set(hours.ids))
        self.assertEqual(self._total(shown), 112000.00)

    def test_lines_of_another_company_are_out(self):
        """Contract F7: a user of two companies with Alfa active sees neither the picks nor the materials of the other one."""
        beta = self.setup_other_company(name="F7 Beta")["company"]
        beta_center = self.env["account.analytic.account"].create(
            {"name": "F7 Beta MAN", "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": beta.id}
        )
        for categ in (self.categ_raw, self.categ_finished):
            categ.sudo().with_company(beta).write({"property_cost_method": "standard", "property_valuation": "periodic"})
        beta_lines = self._produce(quantity=7.0, company=beta, center=beta_center).move_raw_ids.cmc_mrp_analytic_line_ids
        self._produce()
        beta_lines |= self._beta_pick(beta, beta_center)
        self._picks()
        both = new_test_user(
            self.env, login="f7_both", name="F7 Analista di gruppo", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=self.company.id, company_ids=[Command.set((self.company | beta).ids)],
        )
        shown = self._shown(user=both)
        self.assertFalse(set(shown.ids) & set(beta_lines.ids))
        self.assertEqual(self._total(shown), 112000.00)
        self.assertEqual(set(self._shown(user=both, company=beta).ids), set(beta_lines.ids), "and with the other one active, only its own")

    def _beta_pick(self, beta, center):
        nature = self.env["cmc.cost.element"].create({"name": "F7 Consumi Beta", "code": "N.MAT.03", "company_id": beta.id})
        self.categ_spare.sudo().with_company(beta).write({
            "cmc_consumption_element_id": nature.id, "cmc_consumption_timing": "pick", "property_cost_method": "standard",
            "property_valuation": "periodic",
        })
        self.r1.with_company(beta).standard_price = 33.0
        warehouse = self._e4_warehouse(beta)
        self._e4_stock(self.r1, 100.0, location=warehouse.lot_stock_id)
        picking_type = self.env["stock.picking.type"].sudo().create({
            "name": "F7 Beta prelievo", "code": "internal", "sequence_code": "F7BP", "company_id": beta.id, "warehouse_id": warehouse.id,
            "default_location_src_id": warehouse.lot_stock_id.id, "cmc_center_pick": True,
            "default_location_dest_id": self.env["stock.location"].sudo().create(
                {"name": "F7 Beta consumi", "usage": "production", "company_id": beta.id}
            ).id,
        })
        user = new_test_user(
            self.env, login="f7_beta_warehouse", name="F7 Beta magazziniere", groups="base.group_user,stock.group_stock_user",
            company_id=beta.id, company_ids=[Command.set(beta.ids)],
        )
        lines = self._lines(self._transfer([(self.r1, 10)], picking_type=picking_type, center=center, user=user).move_ids)
        self.assertEqual(-sum(lines.mapped("amount")), 330.00, "precondition: the pick of the other company")
        return lines

    def test_production_lines_are_readable(self):
        """Contract F7: the list shows the description, and the Analyst reads every column of a production line, that has no stock
        source."""
        material = self._produce().move_raw_ids.cmc_mrp_analytic_line_ids[:1]
        shown, arch = self._screen()
        names = [node.get("name") for node in arch.iter("field") if node.get("column_invisible") not in ("True", "1")]
        self.assertIn("name", names, "the description is a column of the list")
        self.assertIn(material.id, shown.ids)
        rows = shown.filtered(lambda line: line.id == material.id).web_read(
            {name: {"fields": {"display_name": {}}} if shown._fields[name].type == "many2one" else {} for name in names}
        )
        self.assertTrue(rows[0]["name"])
        self.assertFalse(rows[0]["cmc_stock_source"])

    def test_without_production_as_today(self):
        """Contract F7: without production lines the screen lists the lines of the picks, 12,000.00 (a guard: it passes before F7 too)."""
        picks = self._picks()
        service = self.env["account.analytic.line"].create({
            "name": "F7 service", "account_id": self.man.id, "amount": -50.0, "date": self.today, "company_id": self.company.id,
        })
        shown = self._shown()
        self.assertEqual(set(shown.ids), set(picks.ids))
        self.assertNotIn(service.id, shown.ids)
        self.assertEqual((self._total(shown), self._row_h()), (12000.00, 12000.00))
