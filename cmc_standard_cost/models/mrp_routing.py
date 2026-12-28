from odoo import api, models
from odoo.fields import Domain


class MrpRoutingWorkcenter(models.Model):
    _inherit = "mrp.routing.workcenter"

    # why: the key changes the work orders read below, so it must be part of the cache key of the duration
    @api.depends_context("cmc_std_company_id")
    def _compute_time_cycle(self):
        return super()._compute_time_cycle()


class MrpWorkorder(models.Model):
    _inherit = "mrp.workorder"

    @api.model
    def _search(self, domain, *args, **kwargs):
        # why: the roll-up reads the operations in sudo and core times the "computed" ones on their past work orders,
        # whatever the company; a standard is timed on the company of its version. The key only narrows a search
        if company_id := self.env.context.get("cmc_std_company_id"):
            domain = Domain(domain) & Domain("company_id", "=", company_id)
        return super()._search(domain, *args, **kwargs)
