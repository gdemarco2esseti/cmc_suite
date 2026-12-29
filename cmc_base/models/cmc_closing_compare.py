from collections import defaultdict

from odoo import fields, models
from odoo.exceptions import UserError

METHODS = (  # field prefix, (method, step order)
    ("direct", ("direct", "service_share")), ("auto", ("step_down", "service_share")),
    ("manual", ("step_down", "manual")), ("reciprocal", ("reciprocal", "service_share")),
)


class CmcClosingCompare(models.TransientModel):
    _name = "cmc.closing.compare"
    _description = "Compare Closing Methods"

    run_id = fields.Many2one("cmc.closing.run", required=True, ondelete="cascade")
    run_state = fields.Selection(related="run_id.state")
    currency_id = fields.Many2one(related="run_id.currency_id")
    line_ids = fields.One2many("cmc.closing.compare.line", "wizard_id")
    note = fields.Text(readonly=True)
    method = fields.Selection(
        [("direct", "Direct"), ("auto", "Step-down, automatic"), ("manual", "Step-down, manual"), ("reciprocal", "Reciprocal")],
        string="Method to Use", default="reciprocal",
    )

    def _cmc_fill(self):
        """What the final centers receive with each method. Nothing of the run is written."""
        self.ensure_one()
        run, notes = self.run_id, []
        received = defaultdict(dict)
        for name, method in METHODS:
            try:
                solution = run.with_context(cmc_closing_method=method)._cmc_solve()
            except UserError as error:
                # a method the bases do not allow is one of the answers of the comparison, not a failure of it
                notes.append("%s: %s" % (dict(self._fields["method"]._description_selection(self.env))[name], error))
                continue
            if name == "auto":
                notes.append(self.env._("Automatic order: %s", " > ".join(run._cmc_label(center) for center in solution["order"] if solution["flows"].get(center.id))))
            finals = solution["centers"].filtered(lambda center: center.cmc_center_type == "final")
            for center in finals:
                received[center][name] = sum(shares.get(center.id, 0.0) for shares in solution["flows"].values())
                received[center]["initial"] = solution["initial"].get(center.id, 0.0)
        self.write({
            "note": "\n".join(notes),
            "line_ids": [(5, 0, 0)] + [
                (0, 0, {
                    "center_id": center.id, "initial": values["initial"], **{name: values.get(name, 0.0) for name, _method in METHODS},
                    "max_deviation": max(found) - min(found), "max_deviation_percent": (max(found) - min(found)) / min(found) * 100 if min(found) else 0.0,
                })
                for center, values in received.items()
                for found in ([values[name] for name, _method in METHODS if name in values],)
                if any(found)
            ],
        })

    def action_use_method(self):
        self.ensure_one()
        method, step_order = dict(METHODS)[self.method]
        self.run_id.write({"method": method, "step_order": step_order})
        return {"type": "ir.actions.act_window_close"}


class CmcClosingCompareLine(models.TransientModel):
    _name = "cmc.closing.compare.line"
    _description = "Compare Closing Methods: Final Center"

    wizard_id = fields.Many2one("cmc.closing.compare", required=True, ondelete="cascade")
    currency_id = fields.Many2one(related="wizard_id.currency_id")
    center_id = fields.Many2one("account.analytic.account", string="Final Center")
    initial = fields.Monetary(string="First Total")
    direct = fields.Monetary()
    auto = fields.Monetary(string="Step-down, Automatic")
    manual = fields.Monetary(string="Step-down, Manual")
    reciprocal = fields.Monetary()
    max_deviation = fields.Monetary(string="Largest Difference")
    max_deviation_percent = fields.Float(string="Difference %", digits=(16, 2))
