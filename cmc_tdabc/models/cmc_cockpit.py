from odoo import api, models

MODEL = "cmc.tdabc.run"
RESULT = "cmc.tdabc.capacity.result"
ACTION = "cmc_tdabc.action_cmc_tdabc_run"
CARD = "tdabc.run"


class CmcCockpit(models.TransientModel):
    _inherit = "cmc.cockpit"

    @api.model
    def _cmc_dashboard_tdabc(self, period):
        """The run of the period (AD-123) + capacity totals of its chosen scenario (timesheet when present, else manual)."""
        def compute():
            Result = self.env[RESULT]
            run = self._cmc_dashboard_period_run(period, self.env[MODEL], ["name", "date_from", "date_to"])
            if not (run and Result.has_access("read")):
                return {"run": run, "capacity": None}
            rows = Result._read_group(
                [("run_id", "=", run["id"])], ["scenario", "over_capacity"],
                ["__count", "unused_cost:sum", "required_time:sum", "unused_time:sum", "capacity_use_pct:avg"])
            by_scenario = {}
            for scenario, over, count, unused, required, unused_time, use_pct in rows:
                total = by_scenario.setdefault(scenario, {"unused": 0.0, "required": 0.0, "capacity": 0.0, "plain": 0.0, "count": 0, "over": 0})
                # why: over-capacity rows have a negative unused cost; they are the separate alert
                total["unused"] += 0.0 if over else (unused or 0.0)
                total["required"] += required or 0.0
                total["capacity"] += (required or 0.0) + (unused_time or 0.0)
                total["plain"] += (use_pct or 0.0) * count
                total["count"] += count
                total["over"] += count if over else 0
            chosen = by_scenario.get("timesheet") or by_scenario.get("manual")
            # use = average weighted on the practical capacity of the resources; rows without times keep the plain average
            capacity = chosen and {
                "unused": chosen["unused"],
                "use_pct": chosen["required"] / chosen["capacity"] * 100.0 if chosen["capacity"] else chosen["plain"] / chosen["count"],
                "over": chosen["over"]}
            return {"run": run, "capacity": capacity or {"unused": None, "use_pct": None, "over": 0}}
        return self._cmc_dashboard_memo(period, CARD, compute)

    @api.model
    def _cmc_dashboard_tdabc_readable(self):
        return self._cmc_dashboard_readable(MODEL)

    @api.model
    def _cmc_dashboard_kpis(self, period):
        kpis = super()._cmc_dashboard_kpis(period)
        data = self._cmc_dashboard_tdabc_readable() and self._cmc_dashboard_tdabc(period)
        if data and data["run"] and data["capacity"]:  # results unreadable or no run: tile omitted
            raw = data["capacity"]["unused"] if data["run"]["scope"] == "period" else None
            # why: an ABC run that holds time groups is the hybrid model, its unused capacity comes before the stand-alone TDABC
            abc = self._cmc_dashboard_abc_readable() and self._cmc_dashboard_abc(period)
            hybrid = abc and abc["scope"] == "period" and self.env["cmc.abc.time.capacity"].search_count([("run_id", "=", abc["id"])], limit=1)
            kpis.append(self._cmc_dashboard_kpi(
                "capacity", 25 if hybrid else 10, "tdabc.capacity", self.env._("Unused capacity"), raw, "monetary", self.env._("from TDABC"),
                sub=None if raw is not None else self.env._("No data in this period")))
        return kpis

    @api.model
    def _cmc_dashboard_cards(self, period):
        cards = super()._cmc_dashboard_cards(period)
        if self._cmc_dashboard_tdabc_readable():
            data = self._cmc_dashboard_tdabc(period)
            capacity = data["capacity"]
            figures = capacity and [
                self._cmc_dashboard_figure("tdabc.use_pct", self.env._("Capacity use"), capacity["use_pct"], "percent")]
            cards.append(self._cmc_dashboard_card(
                CARD, "costing", 40, self.env._("Time-driven ABC"), data["run"], period, figures or [], ACTION,
                scope=data["run"] and data["run"]["scope"]))
        return cards

    @api.model
    def _cmc_dashboard_alerts(self, period):
        alerts = super()._cmc_dashboard_alerts(period)
        data = self._cmc_dashboard_tdabc_readable() and self._cmc_dashboard_tdabc(period)
        over = data and data["run"] and data["run"]["scope"] == "period" and data["capacity"] and data["capacity"]["over"]
        if over:
            alerts.append(self._cmc_dashboard_alert(
                "tdabc.over_capacity", "warning", self.env._("%s resources over capacity", over) if over > 1 else self.env._("1 resource over capacity"), over, ACTION,
                [("id", "=", data["run"]["id"])], card=CARD, scope="run"))
        return alerts
