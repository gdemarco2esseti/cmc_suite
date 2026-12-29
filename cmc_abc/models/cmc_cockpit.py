from odoo import api, models
from odoo.tools import float_is_zero

MODEL = "cmc.abc.run"
ACTION = "cmc_abc.action_cmc_abc_run"
CARD = "abc.run"
FIELDS = ["name", "date_from", "date_to", "total_object_cost", "sustaining_cost", "unused_capacity_cost", "unassigned_cost"]


class CmcCockpit(models.TransientModel):
    _inherit = "cmc.cockpit"

    @api.model
    def _cmc_dashboard_abc_readable(self):
        # DL-499: the Responsible reads the runs, not their totals
        return self._cmc_dashboard_readable(MODEL) and self.env.user.has_group("cmc_base.group_cmc_direction")

    @api.model
    def _cmc_dashboard_abc(self, period):
        """The run of the period (AD-123): the latest done one intersecting it, else the latest overall."""
        return self._cmc_dashboard_period_run(period, self.env[MODEL], FIELDS)

    @api.model
    def _cmc_dashboard_kpis(self, period):
        kpis = super()._cmc_dashboard_kpis(period)
        run = self._cmc_dashboard_abc_readable() and self._cmc_dashboard_abc(period)
        if run:  # never any run: the tile is omitted, not a dash
            in_period = run["scope"] == "period"
            kpis.append(self._cmc_dashboard_kpi(
                "capacity", 20, "abc.capacity", self.env._("Unused capacity"), max(run["unused_capacity_cost"], 0.0) if in_period else None,
                "monetary", self.env._("from ABC"), sub=None if in_period else self.env._("No data in this period")))
        return kpis

    @api.model
    def _cmc_dashboard_cards(self, period):
        cards = super()._cmc_dashboard_cards(period)
        if self._cmc_dashboard_abc_readable():
            run = self._cmc_dashboard_abc(period)
            figures = run and [
                self._cmc_dashboard_figure("abc.object_cost", self.env._("Cost on objects"), run["total_object_cost"], "monetary"),
                self._cmc_dashboard_figure("abc.sustaining", self.env._("Sustaining cost"), run["sustaining_cost"], "monetary"),
            ]
            cards.append(self._cmc_dashboard_card(
                CARD, "costing", 20, self.env._("Activity-based costing"), run, period, figures or [], ACTION, scope=run and run["scope"]))
        return cards

    @api.model
    def _cmc_dashboard_alerts(self, period):
        alerts = super()._cmc_dashboard_alerts(period)
        run = self._cmc_dashboard_abc_readable() and self._cmc_dashboard_abc(period)
        if run and run["scope"] == "period" and run["unassigned_cost"] > 0 and not float_is_zero(
                run["unassigned_cost"], precision_rounding=self.env.company.currency_id.rounding):
            alerts.append(self._cmc_dashboard_alert(
                "abc.unassigned", "warning",
                self.env._("ABC cost not assigned: %s", self._cmc_dashboard_money(run["unassigned_cost"])),
                1, ACTION, [("id", "=", run["id"])], card=CARD, amount=run["unassigned_cost"], scope="run"))
        return alerts
