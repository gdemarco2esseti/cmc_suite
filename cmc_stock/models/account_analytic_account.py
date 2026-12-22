from odoo import models
from odoo.tools import float_is_zero


class AccountAnalyticAccount(models.Model):
    _inherit = "account.analytic.account"

    def _perform_analytic_distribution(self, distribution, amount, unit_amount, lines, obj, additive=False):
        """The core re-distribution of a stock move never rewrites a line of a closed month (AD-206): the difference goes
        to an open line of the same account or to a new one, which the line creation dates in the first open month."""
        frozen = obj._cmc_frozen_lines(lines) if obj._name == "stock.move" and not additive else None
        if not frozen:
            return super()._perform_analytic_distribution(distribution, amount, unit_amount, lines, obj, additive=additive)
        Line = lines.env["account.analytic.line"]
        columns = Line._get_plan_fnames()

        def key(record_or_vals):
            if isinstance(record_or_vals, dict):
                return tuple(record_or_vals.get(column) or 0 for column in columns)
            return tuple(record_or_vals[column].id for column in columns)

        frozen_keys = {key(line) for line in frozen}
        untouched = (lines - frozen).filtered(lambda line: key(line) not in frozen_keys)
        vals_list = [
            vals for vals in super()._perform_analytic_distribution(distribution, amount, unit_amount, untouched, obj, additive=additive)
            if key(vals) not in frozen_keys
        ]
        # why a pass on no lines: it returns what each account should hold in total, which the frozen accounts need
        wanted = {
            key(vals): vals for vals in super()._perform_analytic_distribution(distribution, amount, unit_amount, Line.browse(), obj)
        }
        currency, rounding = obj.company_id.currency_id, obj.product_id.uom_id.rounding
        for frozen_key in frozen_keys:
            group = lines.filtered(lambda line, frozen_key=frozen_key: key(line) == frozen_key)
            target = wanted.get(frozen_key, {})
            delta = currency.round(target.get("amount", 0.0) - sum(group.mapped("amount")))
            delta_unit = target.get("unit_amount", 0.0) - sum(group.mapped("unit_amount"))
            if currency.is_zero(delta) and float_is_zero(delta_unit, precision_rounding=rounding):
                continue
            open_line = (group - frozen)[:1]
            if open_line and not (currency.is_zero(open_line.amount + delta) and float_is_zero(open_line.unit_amount + delta_unit, precision_rounding=rounding)):
                open_line.write({"amount": open_line.amount + delta, "unit_amount": open_line.unit_amount + delta_unit})
            elif open_line:
                open_line.unlink()
            else:
                new_vals = obj._prepare_analytic_line_values(
                    {column: account for column, account in zip(columns, frozen_key, strict=True) if account}, delta, delta_unit,
                )
                vals_list.append({**new_vals, "cmc_stock_move_id": obj.id})
        return vals_list
