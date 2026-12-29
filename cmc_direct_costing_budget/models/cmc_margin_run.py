from odoo import models
from odoo.fields import Domain

from odoo.addons.cmc_base.models.cmc_utils import month_start


class CmcMarginRun(models.Model):
    """A run of a budget or forecast version reads its budget lines, with the classification of the analytic ones."""

    _inherit = "cmc.margin.run"

    def _cmc_budget_domain(self):
        self.ensure_one()
        return (
            Domain("version_id", "=", self.version_id.id)
            & Domain("date", ">=", month_start(self.date_from)) & Domain("date", "<=", self.date_to)
        )

    def _cmc_budget_total(self, kind):
        # why sudo: a certified figure must not depend on who presses Compute
        ((amount,),) = self.env["cmc.budget.line"].sudo()._read_group(
            self._cmc_budget_domain() & Domain("kind", "=", kind), [], ["amount_company:sum"])
        return amount or 0.0

    def _cmc_input_total(self):
        return -self._cmc_budget_total("cost") if self.version_id else super()._cmc_input_total()

    def _cmc_revenue_total(self):
        return self._cmc_budget_total("revenue") if self.version_id else super()._cmc_revenue_total()

    def _cmc_compute(self):
        if self.version_id:
            # refuses a version that is not approved
            self._cmc_record_usage(self.version_id)
        return super()._cmc_compute()

    def _cmc_source_rows(self, as_user=False):
        if not self.version_id:
            return super()._cmc_source_rows(as_user=as_user)
        Line = self.env["cmc.budget.line"]
        if not as_user:
            # why sudo: a certified figure must not depend on who presses Compute; one version
            Line = Line.sudo()
        groupby = ["kind", "behavior", "element_id", "cmc_specificity", "product_id", "cmc_categ_id", "center_id", "business_line_id"]
        rows = []
        for kind, behavior, element, specificity, product, categ, center, business_line, amount, quantity, ids in Line._read_group(
            self._cmc_budget_domain(), groupby, ["amount_company:sum", "quantity:sum", "id:array_agg"],
        ):
            revenue = kind == "revenue"
            column = business_line.sudo().plan_id._column_name() if business_line else False
            rows.append({
                "revenue": revenue, "behavior": behavior, "element_id": element.id, "specificity": specificity, "product_id": product.id,
                "categ_id": categ.id, "partner_id": False, "center_id": center.id, "keys": {column: business_line.id} if column else {},
                "quantity": quantity if revenue else 0.0, "amount": amount if revenue else -amount, "ids": ids,
            })
        return rows

    def _cmc_source_action(self, name, ids, figure):
        if not self.version_id:
            return super()._cmc_source_action(name, ids, figure)
        view = self.env.ref("cmc_direct_costing_budget.view_cmc_margin_budget_line_list")
        return {
            "type": "ir.actions.act_window", "name": name, "res_model": "cmc.budget.line", "view_mode": "list,form",
            "views": [(view.id, "list"), (False, "form")], "domain": [("id", "in", ids)],
            "context": {"create": False, "cmc_margin_figure": figure},
        }
