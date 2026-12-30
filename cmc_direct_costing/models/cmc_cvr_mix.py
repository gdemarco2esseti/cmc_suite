"""FS-0305: multi-product analysis with a declared sales mix."""

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, formatLang

MIX_BASES = [("revenue", "By revenue"), ("quantity", "By quantity")]


class CmcCvrAnalysis(models.Model):
    _inherit = "cmc.cvr.analysis"

    # why no field default: it would read a company column that may not exist yet while upgrading (see default_get)
    mix_basis = fields.Selection(MIX_BASES, string="Mix Basis")
    planned_revenue = fields.Monetary()
    mix_warning = fields.Text(compute="_compute_mix_warning")

    @api.depends("is_multiproduct", "line_ids.mc_unit", "line_ids.product_id")
    def _compute_mix_warning(self):
        for rec in self:
            negative = rec.line_ids.filtered(lambda line: line.mc_unit < 0) if rec.is_multiproduct else rec.line_ids.browse()
            rec.mix_warning = "\n".join(
                self.env._("Product %s has a negative contribution margin: it lowers the average margin", line.product_id.display_name)
                for line in negative
            ) or False

    def _cmc_wrong_total(self):
        """The total of the shares, declared or alternative, that do not add up to 100 %; None when they do."""
        for fname in ("mix_pct", "alt_mix_pct"):
            shares = self.line_ids.mapped(fname)
            if any(shares) and float_compare(abs(sum(shares) - 100), 0.01, precision_digits=6) > 0:
                return sum(shares)
        return None

    def _cmc_mix(self):
        """The average unit of the products: {declared, shares {line: share in quantity}, price, mc, volume, alternative (price, mc)}.
        None while a declared mix cannot be read."""
        self.ensure_one()
        lines = self.line_ids
        declared = any(lines.mapped("mix_pct"))
        if (declared and not self.mix_basis and len(lines) > 1) or self._cmc_wrong_total() is not None:
            return None
        by_revenue = self.mix_basis != "quantity"

        def in_quantity(fname):
            if not by_revenue:
                return {line: line[fname] for line in lines}
            return {line: line[fname] / line.price_unit if line.price_unit else 0.0 for line in lines}

        def average(weights):
            total = sum(weights.values())
            shares = {line: weight / total if total else 0.0 for line, weight in weights.items()}
            price = sum(share * line.price_unit for line, share in shares.items())
            return shares, price, sum(share * (line.price_unit - line.variable_unit) for line, share in shares.items())

        shares, price, mc = average(in_quantity("mix_pct") if declared else {line: line.qty for line in lines})
        if not declared:
            volume = sum(lines.mapped("qty"))
        elif by_revenue:
            volume = self.planned_revenue / price if price else 0.0
        else:
            volume = self.volume
        alternative = average(in_quantity("alt_mix_pct"))[1:] if self.mix_basis and any(lines.mapped("alt_mix_pct")) else None
        return {"declared": declared, "shares": shares, "price": price, "mc": mc, "volume": volume, "alternative": alternative}

    def _cmc_check_mix(self):
        self.ensure_one()
        if len(self.line_ids) > 1 and not self.mix_basis:
            raise UserError(self.env._("State whether the mix is by revenue or by quantity: the two break-evens are different"))
        total = self._cmc_wrong_total()
        if total is not None:
            # the decimals needed, so that 99.98 does not read 100.0
            digits = max(len(("%.6f" % total).rstrip("0").split(".")[1]), 1)
            raise UserError(self.env._("The mix shares add up to %s%%: they must add up to 100%%", formatLang(self.env, total, digits=digits)))
        if not self.has_breakeven:
            raise UserError(self.env._("The weighted average margin is null or negative: no break-even possible with this mix"))


class CmcCvrLine(models.Model):
    _inherit = "cmc.cvr.line"

    mix_pct = fields.Float(string="Mix %", digits=(16, 6), help="Declared share, in the basis of the analysis.")
    alt_mix_pct = fields.Float(string="Alternative Mix %", digits=(16, 6))
    pv_ratio = fields.Float(string="P/V", compute="_compute_pv_ratio", store=True, digits=(16, 6))

    @api.depends("price_unit", "variable_unit")
    def _compute_pv_ratio(self):
        for line in self:
            line.pv_ratio = (line.price_unit - line.variable_unit) / line.price_unit if line.price_unit else 0.0
