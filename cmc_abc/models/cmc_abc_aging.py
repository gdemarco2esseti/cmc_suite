"""FS-0412 US-05: ABC aging = age of the last study of a center and ABM variance of the last six months."""
from collections import defaultdict

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.fields import Command
from odoo.tools import float_compare

from odoo.addons.cmc_base.models.cmc_utils import month_start

VARIANCE_MONTHS = 6
VERDICTS = [("up_to_date", "Up to date"), ("watch", "To watch"), ("restudy", "To study again")]


class CmcAbcModel(models.Model):
    _inherit = "cmc.abc.model"

    study_max_months = fields.Integer(string="Maximum Age of a Study (months)", default=12)
    aging_variance_pct = fields.Float(string="Aging Variance Threshold (%)", default=15.0, aggregator=None)

    def _cmc_copy_content(self, target):
        super()._cmc_copy_content(target)
        target.write({"study_max_months": self.study_max_months, "aging_variance_pct": self.aging_variance_pct})


class CmcAbcActivity(models.Model):
    _inherit = "cmc.abc.activity"

    last_study_date = fields.Date(string="Last Study", help="Last interview, stopwatch or validated measure.")


class CmcAbcResource(models.Model):
    _inherit = "cmc.abc.resource"

    last_study_date = fields.Date(string="Last Study", help="Last interview, stopwatch or validated measure.")


class CmcAbcSurvey(models.Model):
    _inherit = "cmc.abc.survey"

    def action_cmc_approve(self):
        res = super().action_cmc_approve()
        self.resource_id.write({"last_study_date": fields.Date.context_today(self)})
        return res


class CmcAbcAging(models.TransientModel):
    _name = "cmc.abc.aging"
    _description = "ABC Aging"

    model_id = fields.Many2one("cmc.abc.model", string="Model Version", required=True, ondelete="cascade")
    date = fields.Date(required=True, default=fields.Date.context_today)
    line_ids = fields.One2many("cmc.abc.aging.line", "aging_id", string="Centers", readonly=True)

    @api.depends_context("lang")
    def _compute_display_name(self):
        self.display_name = self.env._("ABC Aging")

    def action_compute(self):
        self.ensure_one()
        model = self.model_id
        studied = defaultdict(list)
        for record in (*model.activity_ids.filtered(lambda a: a.node_type == "activity"), *model.resource_ids):
            if record.center_id:
                studied[record.center_id.id].append(record.last_study_date)
        variance = self._cmc_center_variance(list(studied))
        limit = self.date - relativedelta(months=model.study_max_months)
        lines = []
        for center_id, dates in studied.items():
            last = max(filter(None, dates), default=False)
            age = relativedelta(self.date + relativedelta(days=1), last + relativedelta(days=1)) if last else None
            percent = variance.get(center_id, 0.0)
            old = not last or last < limit
            high = float_compare(abs(percent), model.aging_variance_pct, precision_digits=4) > 0
            lines.append(Command.create({
                "center_id": center_id, "last_study_date": last, "study_months": age.years * 12 + age.months if age else 0,
                "variance_percent": percent, "verdict": "restudy" if old and high else "watch" if old or high else "up_to_date",
            }))
        self.line_ids = [Command.clear(), *lines]
        return {
            "type": "ir.actions.act_window", "name": self.display_name, "res_model": self._name, "res_id": self.id, "view_mode": "form",
            "target": "new"}

    def _cmc_center_variance(self, center_ids):
        """{center id: average of its monthly variances of the last six months}; the latest report of a month counts."""
        rows = self.env["cmc.abm.variance.center"].search([
            ("company_id", "=", self.model_id.company_id.id), ("center_id", "in", center_ids), ("date", "<=", self.date),
            ("date", ">", month_start(self.date) - relativedelta(months=VARIANCE_MONTHS)),
        ], order="id")
        monthly = defaultdict(dict)
        for row in rows:
            monthly[row.center_id.id][row.date] = row.variance_percent
        return {center: sum(months.values()) / len(months) for center, months in monthly.items()}


class CmcAbcAgingLine(models.TransientModel):
    _name = "cmc.abc.aging.line"
    _description = "ABC Aging of a Center"
    _order = "aging_id, verdict, id"

    aging_id = fields.Many2one("cmc.abc.aging", required=True, ondelete="cascade")
    center_id = fields.Many2one("account.analytic.account", string="Center")
    last_study_date = fields.Date(string="Last Study")
    study_months = fields.Integer(string="Months since the Study")
    variance_percent = fields.Float(string="Average ABM Variance (%)", aggregator=None)
    verdict = fields.Selection(VERDICTS)
