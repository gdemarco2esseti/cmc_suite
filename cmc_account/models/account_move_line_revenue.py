from collections import defaultdict

from odoo import api, fields, models
from odoo.fields import Domain
from odoo.tools import float_compare, split_every

from odoo.addons.cmc_base.models.account_analytic_line import CMC_AUTO
from odoo.addons.cmc_base.models.cmc_utils import month_start

from .account_move_line import CMC_HOME_MONTH, REVENUE_TYPES


class AccountMoveLine(models.Model):
    """AD-205: the share of a revenue nobody distributed is routed to the revenue center of the company."""

    _inherit = "account.move.line"

    cmc_route_center_id = fields.Many2one(
        "account.analytic.account", string="Routed to Revenue Center", copy=False, readonly=True,
        help="Revenue center the undistributed share of this revenue is routed to, decided while its month was open.",
    )
    cmc_route_frozen = fields.Boolean(
        string="Routing Frozen", copy=False, readonly=True,
        help="The entry was reset to draft after its month was closed: while its date stays in a closed month it keeps the routing it had.",
    )

    def _cmc_revenue_items(self):
        # why sudo: the account type is read for an accountant with no right on the chart
        return self.sudo().filtered(lambda ml: ml.account_id.account_type in REVENUE_TYPES)

    def _cmc_route_state(self):
        """(ids whose routing is the stored one, reference months). DL-220: stored while the item lives in a closed month, also
        a reposted one (frozen) whose date stays there; moved to an open month it is decided again."""
        months = self._cmc_reference_months()
        closed = self.env["cmc.control.period"]._cmc_closed_keys([
            (ml.company_id.id, False, day) for ml in self for day in (months[ml.id][0], month_start(ml.date))
        ])
        stored = {
            ml.id for ml in self
            if (ml.company_id.id, False, months[ml.id][0]) in closed
            or ml.cmc_route_frozen and (ml.company_id.id, False, month_start(ml.date)) in closed
        }
        return stored, months

    def _cmc_route_targets(self, explicit=False):
        """{line id: revenue center or empty}: THE place that says where the revenue of a journal item is routed; nothing is written.

        Where the routing is the stored one no setting of today decides what a past month holds (I1). Else the setting of today;
        `explicit` (reclassification) routes also where the classification on posting is off."""
        stored, _months = self._cmc_route_state()
        targets = {}
        for ml in self:
            company = ml.company_id
            if ml.id in stored:
                targets[ml.id] = ml.cmc_route_center_id
            elif company.cmc_revenue_routing and (explicit or company.cmc_classify_on_post or ml.cmc_route_center_id):
                targets[ml.id] = company.cmc_revenue_center_id
            else:
                targets[ml.id] = company.cmc_revenue_center_id.browse()
        return targets

    def _cmc_store_route(self, targets):
        changed = self.filtered(lambda ml: ml.cmc_route_center_id != targets[ml.id])
        for center, group in changed.grouped(lambda ml: targets[ml.id].id).items():
            group.with_context(cmc_home_month=CMC_HOME_MONTH).write({"cmc_route_center_id": center})

    def _cmc_revenue_routes(self, targets):
        """{line id: [outcome]} of the routed share of these revenue items, in the shape of `_cmc_classify_gl`. Pure."""
        lines = self.filtered(lambda ml: targets[ml.id])
        if not lines:
            return {}
        months = lines._cmc_reference_months()
        # why sudo: the mappings are CdG configuration, read in the posting of an accountant
        Mapping = self.env["cmc.account.mapping"].sudo()
        routes = {}
        human = lines._cmc_human_lines()
        for company, company_lines in lines.grouped("company_id").items():
            mappings = Mapping._cmc_mappings_for(company, company_lines.account_id)
            for ml in company_lines:
                day = months[ml.id][1]
                mapping = Mapping._cmc_pick(mappings.get(ml.account_id.id, ()), day)
                excluded = mapping.outcome == "excluded" and mapping.approved  # DL-107
                # DL-219: distributed on ANY plan is distributed. Each percentage is an analytic line that already carries the
                # revenue: counting the destination plans only (as costs do, DL-032) would bring the tagged part in twice
                share = sum((ml.analytic_distribution or {}).values())
                if ml in human:
                    share = ml._cmc_human_share(human[ml], share)
                share = 100.0 - share
                if excluded or float_compare(share, 0.0, precision_digits=4) <= 0:
                    continue
                currency = ml.company_currency_id
                # total minus the distributed part, so the two always add up to the ledger to the cent
                amount = currency.round(ml.balance) - currency.round(ml.balance * (100.0 - share) / 100.0)
                if currency.is_zero(amount):
                    continue
                routes[ml.id] = [{
                    "kind": "revenue", "share": share, "amount": amount, "destination_id": targets[ml.id].id,
                    "element_id": mapping.element_id.id if mapping.outcome == "mapped" else False, "date": day,
                }]
        return routes

    def _cmc_revenue_sources(self):
        """{line id: item its dimensions are read from}: a credit note reads the line of the reversed invoice with the same
        product."""
        # why sudo: the invoice data is read for an accountant and for the Controller alike
        lines = self.sudo()
        sources = {ml.id: ml for ml in lines}
        refunds = lines.filtered(lambda ml: ml.move_id.move_type == "out_refund" and ml.move_id.reversed_entry_id)
        if refunds:
            origins = {}
            for origin in refunds.move_id.reversed_entry_id.line_ids._cmc_revenue_items().sorted(lambda ml: (ml.sequence, ml.id)):
                origins.setdefault((origin.move_id.id, origin.product_id.id), origin)
            for ml in refunds:
                sources[ml.id] = origins.get((ml.move_id.reversed_entry_id.id, ml.product_id.id), ml)
        return sources

    @api.model
    def _cmc_revenue_dim_readers(self):
        """{dimension field of the analytic line: read of it from (source item, its commercial partner)}; a bridge adds its own."""
        return {
            "cmc_salesperson_id": lambda item, partner: item.move_id._cmc_revenue_salesperson(),
            "cmc_state_id": lambda item, partner: partner.state_id,
            "cmc_country_id": lambda item, partner: partner.country_id,
        }

    def _cmc_revenue_dims(self, fnames=None):
        """{line id: analytic dimensions} of these revenue items (FS-0103 AC-11): what an analytic line of the source item
        already holds wins over the data of today (FS-0108 AC-10). `fnames` limits the dimensions read."""
        if not self:
            return {}
        sources = self._cmc_revenue_sources()
        readers = self._cmc_revenue_dim_readers()
        if fnames:
            readers = {fname: readers[fname] for fname in fnames}
        kept = {}
        # why sudo: the analytic lines are read for an accountant and for the Controller alike
        for line in self.env["account.analytic.line"].sudo().search(
            Domain("move_line_id", "in", [source.id for source in sources.values()])
            & Domain.OR(Domain(fname, "!=", False) for fname in readers),
            order="id",
        ):
            kept.setdefault(line.move_line_id.id, line)
        dims = {}
        for line_id, source in sources.items():
            line = kept.get(source.id)
            partner = line.partner_id if line else source.partner_id.commercial_partner_id
            dims[line_id] = {"partner_id": partner.id} | {
                fname: (line[fname] if line else read(source, partner)).id for fname, read in readers.items()
            }
        return dims

    def _cmc_dimension_vals(self, vals, dims):
        """Dimensions and share of the quantity on the values of a revenue analytic line of this item."""
        self.ensure_one()
        vals.update(dims)
        vals["unit_amount"] = self._cmc_revenue_quantity(vals["amount"])

    def _cmc_revenue_quantity(self, amount):
        """The quantity of an analytic line of `amount` of this item; a bridge whose entries carry real quantities overrides it."""
        self.ensure_one()
        move = self.move_id
        # DL-220: on an entry that is no invoice the core puts 1 on every line with a product
        if not move.is_invoice(include_receipts=True) or not self.balance:
            return 0.0
        # the core repeats the whole quantity on every line of a distribution: split it, negative on a credit note
        sign = -1 if move.move_type in ("out_refund", "in_refund") else 1
        return sign * self.quantity * amount / -self.balance

    def _cmc_routed_vals(self, center):
        """The values `_prepare_analytic_distribution_line` gives for 100 % on `center`, without its query per line."""
        self.ensure_one()
        move = self.move_id
        return {
            "name": self.name or self.ref or move.name or "/",
            "date": self.date,
            center.plan_id._column_name(): center.id,
            "partner_id": self.partner_id.id,
            "unit_amount": self.quantity,
            "product_id": self.product_id.id,
            "product_uom_id": self.product_uom_id.id,
            "general_account_id": self.account_id.id,
            "ref": self.ref,
            "move_line_id": self.id,
            "user_id": move.invoice_user_id.id or self.env.uid,
            "company_id": self.company_id.id,
            "category": "invoice" if move.is_sale_document() else "vendor_bill" if move.is_purchase_document() else "other",
        }

    def _cmc_rebuild_revenue_lines(self):
        """Delete and create again the routed lines of the open months (forcing, approval, reclassification)."""
        lines = self._cmc_revenue_items().filtered(lambda ml: ml.parent_state == "posted")._cmc_open_lines()
        if not lines:
            return
        targets = lines._cmc_route_targets(explicit=True)
        routes = lines._cmc_revenue_routes(targets)
        # before the unlink: the dimensions of the lines being replaced are kept
        dims = lines.filtered(lambda ml: ml.id in routes)._cmc_revenue_dims()
        lines._cmc_store_route(targets)
        # why sudo: whoever applies acts on analytic lines of other users
        Analytic = self.env["account.analytic.line"].sudo().with_context(skip_analytic_sync=True, cmc_auto_classify=CMC_AUTO)
        Analytic.search([("move_line_id", "in", lines.ids), ("cmc_origin", "=", "revenue")]).unlink()
        Analytic.create([vals for ml in lines if ml.id in routes for vals in ml._cmc_suite_line_vals(routes[ml.id], dims[ml.id])])

    @api.model
    def _cmc_fill_revenue_dims(self, batch=1000):
        """DL-220: salesperson, state, country and split quantity on the revenue lines distributed before the revenue routing.
        Amounts, dates and origin do not change, closed months included; a second run writes nothing."""
        # why sudo + CMC_AUTO: system fill of descriptive data, also on closed months, without opening them
        Analytic = self.env["account.analytic.line"].sudo().with_context(cmc_auto_classify=CMC_AUTO, skip_analytic_sync=True)
        ids = Analytic.search(
            Domain("move_line_id", "!=", False) & Domain("general_account_id.account_type", "in", REVENUE_TYPES)
            & Domain("cmc_salesperson_id", "=", False) & Domain("cmc_state_id", "=", False) & Domain("cmc_country_id", "=", False),
            order="move_line_id, id",
        ).ids
        fnames = ("cmc_salesperson_id", "cmc_state_id", "cmc_country_id")
        for lines in split_every(batch, ids, Analytic.browse):
            # why fnames: a line holding only what a bridge adds does not hold these
            dims = lines.move_line_id._cmc_revenue_dims(fnames)
            writes = defaultdict(list)
            for line in lines:
                item = line.move_line_id
                vals = {fname: dims[item.id][fname] for fname in fnames}
                # RN-124: the quantities of the entries that are no invoice (point of sale) are real and could not be recovered
                if item.sudo().move_id.is_invoice(include_receipts=True):
                    vals["unit_amount"] = item.sudo()._cmc_revenue_quantity(line.amount)
                if any((line[fname].id if fname != "unit_amount" else line[fname]) != value for fname, value in vals.items()):
                    writes[tuple(vals.items())].append(line.id)
            for vals, line_ids in writes.items():
                Analytic.browse(line_ids).write(dict(vals))
            # the cache of a batch is not carried into the next one
            self.env.flush_all()
            self.env.invalidate_all()

    @api.model
    def _cmc_revenue_totals(self, company, date_from, date_to):
        """FS-0108 AC-13: {"gl_total", "excluded", "analytic", "difference"}, revenue positive, from the figures of the statement
        (a closed month reads its photograph). `analytic` includes what the accrual moves to other months."""
        figures = self.env["cmc.gl.month.balance"]._cmc_window_figures(
            company, date_from, date_to, Domain("account_id.account_type", "in", REVENUE_TYPES),
        )
        gl_total, excluded, classified, deferred = (-sum(figures[comp].values()) for comp in ("photo", "excluded", "classified", "deferred"))
        analytic = classified + deferred
        return {"gl_total": gl_total, "excluded": excluded, "analytic": analytic, "difference": gl_total - excluded - analytic}

    @api.model
    def _cmc_revenue_gaps(self, company, date_from, date_to):
        """{journal item: missing revenue} of the items that live in the window and that the routing governs: not excluded, not held
        unrouted by a closed month (unless covered twice), and whose analytic lines do not match them (less, or more: negative)."""
        lines = self._cmc_window_lines(company, date_from, date_to, Domain("account_id.account_type", "in", REVENUE_TYPES))
        excluding = self.env["cmc.gl.month.balance"]._cmc_exclusions(company)
        stored, months = lines._cmc_route_state()
        # RN-123: a line covers its item only in the month the item lives in, or as an accrual quota
        covered = defaultdict(float)
        # why sudo: aggregates of the analytic lines, inside the gate of `_cmc_window_lines`
        for item, month, reference, amount in self.env["account.analytic.line"].sudo()._read_group(
            [("move_line_id", "in", lines.ids)], ["move_line_id", "date:month", "cmc_reference_date:month"], ["amount:sum"],
        ):
            if reference or month == months[item.id][0]:
                covered[item.id] += amount
        gaps = {}
        for ml in lines:
            day = months[ml.id][1]
            if any(mapping.date_from <= day <= (mapping.date_to or day) for mapping in excluding.get(ml.account_id, ())):
                continue
            gap = -ml.balance - covered[ml.id]
            # held unrouted by a closed month: only what covers it beyond its amount is an error (RN-123)
            if ml.id in stored and not ml.cmc_route_center_id and gap * ml.balance <= 0:
                continue
            if not company.currency_id.is_zero(gap):
                gaps[ml] = gap
        return gaps
