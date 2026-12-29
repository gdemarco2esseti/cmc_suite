from odoo import api, models


class CmcCostingRun(models.Model):
    _inherit = "cmc.costing.run"

    @api.model
    def default_get(self, fields):
        values = super().default_get(fields)
        if values.get("base") == "pools" and "produced_measure_id" in fields and not values.get("produced_measure_id"):
            values["produced_measure_id"] = self.env.ref("cmc_mrp.cmc_measure_produced_qty").id
        return values
