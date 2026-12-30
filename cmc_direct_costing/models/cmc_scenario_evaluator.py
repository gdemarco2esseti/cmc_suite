from odoo import models

from odoo.addons.cmc_base.models.cmc_utils import month_range


class CmcPlanVersion(models.Model):
    _inherit = "cmc.plan.version"

    def _cmc_scenario_evaluators(self):
        entry = {
            "key": "cvr", "name": self.env._("Cost-volume-profit"), "versioned": False, "param_model": "cmc.cvr.analysis",
            "prepare": self._cmc_cvr_scenario_prepare,
        }
        return super()._cmc_scenario_evaluators() + [entry]

    def _cmc_cvr_scenario_prepare(self, version, param):
        """Inputs = price, volume, unit variable cost and fixed cost of the CVR analysis `param`; the amount is its operating
        result, spread over the months of the analysis (M42)."""
        cvr = param
        months = month_range(cvr.date_from, cvr.date_to)
        # why: the figures are company-currency; the engine multiplies by currency_rate, so monetary inputs are divided here
        rate = version.currency_rate or 1.0
        inputs, mix = {"fixed_cost": cvr.fixed_cost / rate}, ()
        if cvr.is_multiproduct:
            mix = tuple(cvr.line_ids.ids)
            # a declared mix gives the quantities through its shares
            average = cvr._cmc_mix()
            for line in cvr.line_ids:
                inputs[f"line/{line.id}/price"] = line.price_unit / rate
                inputs[f"line/{line.id}/variable_unit"] = line.variable_unit / rate
                declared = average and average["declared"]
                inputs[f"line/{line.id}/qty"] = average["shares"][line] * average["volume"] if declared else line.qty
        else:
            inputs.update(price=cvr.price_unit / rate, volume=cvr.volume, variable_unit=cvr.variable_unit / rate)
        center_id = cvr.center_id.id or False

        def evaluate(values):
            if mix:
                margin = sum(
                    values[f"line/{i}/qty"] * (values[f"line/{i}/price"] - values[f"line/{i}/variable_unit"]) for i in mix
                )
            else:
                margin = (values["price"] - values["variable_unit"]) * values["volume"]
            result = (margin - values["fixed_cost"]) / len(months)
            return {(center_id, False, month): result for month in months}

        return {"inputs": inputs, "evaluate": evaluate}
