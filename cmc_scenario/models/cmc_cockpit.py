from odoo import api, models


class CmcCockpit(models.TransientModel):
    _inherit = "cmc.cockpit"

    @api.model
    def _cmc_dashboard_cards(self, period):
        return super()._cmc_dashboard_cards(period) + self._cmc_dashboard_scenario_card(period)

    @api.model
    def _cmc_dashboard_scenario_card(self, period):
        Comparison, Simulation = self.env["cmc.scenario.comparison"], self.env["cmc.scenario.simulation"]
        if not Comparison.has_access("read"):
            return []
        # M113: a run is dated by the version it reads
        comparison = self._cmc_dashboard_period_run(
            period, Comparison, ["name", "delta_profit"], date_fields=("scenario_id.date_from", "scenario_id.date_to"))
        simulation = Simulation.has_access("read") and self._cmc_dashboard_period_run(
            period, Simulation, ["name", "p50_output"], date_fields=("version_id.date_from", "version_id.date_to"))
        primary = next((run for run in (comparison, simulation) if run and run["scope"] == "period"), comparison or simulation or None)
        figures = []
        if comparison:
            figures.append(self._cmc_dashboard_figure(
                "scenario.delta_profit", self.env._("Profit delta"), comparison["delta_profit"], "monetary"))
        if simulation:
            figures.append(self._cmc_dashboard_figure("scenario.p50", self.env._("Simulated P50"), simulation["p50_output"], "monetary"))
        return [self._cmc_dashboard_card(
            "scenario.scenarios", "planning", 30, self.env._("Scenarios"), primary, period, figures,
            "cmc_scenario.action_cmc_scenario_comparison", scope=primary and primary["scope"])]
