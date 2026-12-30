from odoo import api, fields, models

from odoo.addons.cmc_base.models.cmc_control_period import CmcOperational
from odoo.addons.cmc_base.models.cmc_utils import company_day


class StockMove(models.Model):
    _inherit = "stock.move"

    cmc_stock_line_ids = fields.One2many("account.analytic.line", "cmc_stock_move_id", string="CMC Consumption Lines", copy=False)

    def _action_done(self, cancel_backorder=False):
        moves = super()._action_done(cancel_backorder=cancel_backorder)
        moves._cmc_create_consumption_lines()
        return moves

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create(vals_list)
        # a move added to a done transfer is born done; its move lines come later and realign it too
        moves._cmc_realign_done()
        return moves

    def _inverse_picked(self):
        super()._inverse_picked()
        # a move added to a done transfer is picked after its lines exist
        self._cmc_realign_done()

    def _create_analytic_move(self):
        # why: what core books, rewrites or deletes for these moves follows the rule of the closed months (FS-0112)
        return super(StockMove, CmcOperational.on(self))._create_analytic_move()

    def _cmc_realign_done(self):
        self.filtered(lambda move: move.state == "done")._cmc_create_consumption_lines()

    def _prepare_analytic_line_values(self, account_field_values, amount, unit_amount):
        vals = super()._prepare_analytic_line_values(account_field_values, amount, unit_amount)
        # why: core gives its line no date, so it would take the day of whoever validates (DL-547)
        vals["date"] = company_day(self.company_id)
        # why the link at creation: a core line (project picking) born in a closed month moves to the first open one
        # instead of being refused, so the warehouse user never meets a controlling error (AD-206)
        # why sudo: the nature is CdG configuration the warehouse user cannot read
        if self.sudo()._cmc_category_element():
            vals["cmc_stock_move_id"] = self.id
        return vals

    def _cmc_category_element(self):
        self.ensure_one()
        return self.product_id.categ_id.with_company(self.company_id).cmc_consumption_element_id

    def _cmc_consumption_target(self, origin_lines):
        """{account, element, source, partner, delivery} where the cost of the done move goes; None: nothing; a
        `kind` key: an anomaly instead of a line."""
        self.ensure_one()
        company, picking = self.company_id, self.picking_id
        # why its own lines first: a booked move keeps its account, nature, source and partner, whatever is configured today
        own = self.cmc_stock_line_ids.filtered("cmc_stock_source").sorted("id")[:1]
        origin = own or origin_lines.get(self.origin_returned_move_id.id)
        account = origin and (origin.account_id or origin._get_analytic_accounts()[:1])
        if account:
            return {
                "account": account, "element": origin.cmc_cost_element_id, "source": origin.cmc_stock_source,
                "partner": origin.partner_id, "delivery": origin.cmc_stock_source == "delivery",
            }
        if self.scrap_id or self.is_inventory:
            element, account, source = company.cmc_inventory_element_id, company.cmc_inventory_center_id, "inventory" if self.is_inventory else "scrap"
            delivery = False
        else:
            element = self._cmc_category_element()
            categ = self.product_id.categ_id.with_company(company)
            if picking.cmc_job_id or picking.cmc_center_id:
                account, source, delivery = picking.cmc_job_id or picking.cmc_center_id, "pick", False
            elif self.location_dest_id.usage == "customer" and categ.cmc_consumption_timing == "delivery":
                account, source, delivery = company.cmc_goods_center_id, "delivery", True
            else:
                return None
        if not element:
            return None
        partner = picking.partner_id.commercial_partner_id if delivery else self.env["res.partner"]
        return {"account": account, "element": element, "source": source, "partner": partner, "delivery": delivery}

    def _cmc_create_consumption_lines(self):
        """Align the lines of each done valued move with its value (FS-0108): batched, idempotent, in sudo, never blocking the
        warehouse. A line is never rewritten: a change of value is a difference line (FS-0112)."""
        # why browse(ids): a lazy x2many prefetch (picking.move_ids) would read the moves one by one once the cache is cleared
        # why sudo: the warehouse user has no rights on analytic lines, anomalies or the CdG configuration
        done = self.sudo().browse(self.ids).filtered(lambda move: move.state == "done")
        moves = done.filtered(lambda move: move.is_in or move.is_out)
        done._cmc_flag_not_valued(done - moves)
        if not moves:
            return
        Line = moves.env["account.analytic.line"]
        origin_lines = {
            line.cmc_stock_move_id.id: line for line in
            Line.search([("cmc_stock_move_id", "in", moves.origin_returned_move_id.ids), ("cmc_stock_source", "!=", False)])
        }
        targets = {move: move._cmc_consumption_target(origin_lines) for move in moves}
        objects = moves._cmc_delivery_objects(moves.browse([move.id for move, target in targets.items() if target and target["delivery"]]))
        open_ids = set((moves.analytic_account_line_ids | moves.cmc_stock_line_ids)._cmc_open_lines().ids)
        forced_date = moves.env.context.get("force_period_date")
        plan, adopted, anomalies = [], [], []
        for move, target in targets.items():
            if not target:
                continue
            company, product = move.company_id, move.product_id
            # the core estimate of a pick and the lines already booked are the same cost: only the difference is new
            lines = move.analytic_account_line_ids | move.cmc_stock_line_ids
            adopted += [(line.id, move._cmc_adopt_vals(line, target)) for line in lines if line.id in open_ids and not line.cmc_stock_source]
            day = forced_date or company_day(company, move.date)
            account = target["account"]
            if not lines and not account:
                anomalies.append(move._cmc_anomaly_vals(
                    "missing_center", day, self.env._(
                        "The consumption of %(product)s in %(reference)s has no cost center: set the center in the Controlling settings",
                        product=product.default_code or product.name, reference=move.reference or move.display_name,
                    ),
                ))
                continue
            if not lines and company.currency_id.is_zero(move.value):
                anomalies.append(move._cmc_anomaly_vals(
                    "zero_cost", day, self.env._(
                        "The product %(product)s was picked with cost 0: check the stock cost", product=product.default_code or product.name,
                    ),
                ))
                continue
            sign = -1 if move.is_out else 1
            # why: core books a return with positive units; only a change of value realigns the booked lines
            if not account or lines and company.currency_id.is_zero(sign * move.value - sum(lines.mapped("amount"))):
                continue
            plan.append((lines, sign * move.value, -sign * move._get_valued_qty(), {
                "name": move.reference or product.display_name, "ref": move.reference, "date": day, "company_id": company.id,
                account.plan_id._column_name(): account.id,
                "product_id": product.id, "product_uom_id": product.uom_id.id, "partner_id": target["partner"].id,
                "cmc_stock_move_id": move.id, "cmc_stock_source": target["source"], "cmc_cost_element_id": target["element"].id,
                "cmc_cost_object_id": objects.get((company.id, product.id), False), "cmc_behavior": "variable",
            }))
        if adopted:
            Line._cmc_write_batched(adopted)
        Line._cmc_settle(plan)
        self._cmc_create_anomalies(anomalies)

    def _cmc_flag_not_valued(self, moves):
        """A pick for a center whose move the stock valuation ignores books nothing: say it instead of staying silent."""
        unvalued = moves.filtered(lambda move: move.picking_type_id.cmc_center_pick)
        self._cmc_create_anomalies([
            move._cmc_anomaly_vals(
                "not_valued", company_day(move.company_id, move.date), self.env._(
                    "The move of %(product)s in %(reference)s is not valued by the stock: nothing is booked on the cost center",
                    product=move.product_id.default_code or move.product_id.name, reference=move.reference or move.display_name,
                ),
            ) for move in unvalued
        ])

    def _cmc_adopt_vals(self, line, target):
        vals = {"cmc_stock_move_id": self.id, "cmc_stock_source": target["source"]}
        if not line.cmc_classified_manually:
            # the nature is forced: the line is a stock consumption whatever the account mapping guessed
            vals.update({"cmc_cost_element_id": target["element"].id, "cmc_bridge_source": False})
            if not line.cmc_behavior:
                vals["cmc_behavior"] = "variable"
        return vals

    def _cmc_delivery_objects(self, delivered):
        """{(company id, product id): cost object id} of the products of the delivered moves."""
        result = {}
        for company, moves in delivered.grouped("company_id").items():
            products = moves.product_id
            objects = self.env["cmc.cost.object"]._cmc_ensure_objects(products, company=company)
            result.update({(company.id, product.id): obj.id for product, obj in zip(products, objects)})
        return result

    def _cmc_anomaly_vals(self, kind, day, message):
        self.ensure_one()
        return {
            "company_id": self.company_id.id, "date": day, "kind": kind, "name": message, "product_id": self.product_id.id,
            # the transfer is the document the warehouse corrects; an inventory adjustment or a scrap has only its move
            "quantity": self.quantity, "amount": self.value,
            "res_model": "stock.picking" if self.picking_id else "stock.move",
            "res_id": self.picking_id.id or self.id,
            "stock_move_id": self.id,
        }

    def _cmc_create_anomalies(self, vals_list):
        if not vals_list:
            return
        Anomaly = self.env["cmc.operational.anomaly"].sudo()
        known = {
            (anomaly.stock_move_id.id, anomaly.kind) for anomaly in
            Anomaly.with_context(active_test=False).search([("stock_move_id", "in", [vals["stock_move_id"] for vals in vals_list])])
        }
        Anomaly.create([vals for vals in vals_list if (vals["stock_move_id"], vals["kind"]) not in known])
