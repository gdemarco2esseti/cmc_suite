from odoo import api, models
from odoo.fields import Domain

# what decides which lines a behavior reaches; the driver and the note do not
SCOPE_FIELDS = {"company_id", "element_id", "center_id", "behavior", "date_from", "date_to"}


class CmcCostBehavior(models.Model):
    _inherit = "cmc.cost.behavior"

    @api.model_create_multi
    def create(self, vals_list):
        behaviors = super().create(vals_list)
        behaviors._cmc_classify_lines(Domain.FALSE)
        return behaviors

    def write(self, vals):
        if not SCOPE_FIELDS & vals.keys():
            return super().write(vals)
        before = self._cmc_scope_domain()
        res = super().write(vals)
        self._cmc_classify_lines(before)
        return res

    def unlink(self):
        before = self._cmc_scope_domain()
        res = super().unlink()
        self.env["cmc.cost.behavior"]._cmc_classify_lines(before)
        return res

    def _cmc_scope_domain(self):
        """The cost lines these behaviors reach: nature, centre (all when empty) and validity."""
        return Domain.OR(
            Domain("company_id", "=", behavior.company_id.id) & Domain("cmc_cost_element_id", "=", behavior.element_id.id)
            & Domain("date", ">=", behavior.date_from) & (Domain("date", "<=", behavior.date_to) if behavior.date_to else Domain.TRUE)
            & (Domain("cmc_center_id", "=", behavior.center_id.id) if behavior.center_id else Domain.TRUE)
            for behavior in self
        )

    def _cmc_classify_lines(self, before):
        """DL-034 / DL-210: the open-month lines reached by these behaviors, or by `before` (their scope before a change or a
        deletion), meet the engine again: the ones still without behavior, and the ones a declaration filled, which are first
        emptied. Rules, bridges and hand classifications stay. One search, one batch."""
        scope = before | self._cmc_scope_domain()
        if scope.is_false():
            return
        Line = self.env["account.analytic.line"]
        # why sudo: the Controller declares behaviors without access to every cost line (posted by others); the engine only fills
        lines = Line.sudo().search(
            scope & Domain("cmc_classified_manually", "=", False) & Domain("cmc_excluded", "=", False)
            & (Domain("cmc_behavior_from_declaration", "=", True) | (Domain("cmc_behavior", "=", False) & Domain("amount", "<", 0)))
        )._cmc_open_lines()
        stale = lines.filtered("cmc_behavior_from_declaration")
        # the empty value also leaves the line to the engine's own write: it fills the declared one again or the generic one
        stale._cmc_write_batched([(line.id, {"cmc_behavior": False, "cmc_behavior_from_declaration": False}) for line in stale])
        lines._cmc_auto_classify()
