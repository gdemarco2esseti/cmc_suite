import logging

from odoo import models

_logger = logging.getLogger(__name__)


class AccountAnalyticPlan(models.Model):
    _inherit = "account.analytic.plan"

    def write(self, vals):
        if not {"sequence", "parent_id"} & vals.keys():
            return super().write(vals)
        Line = self.env["account.analytic.line"]
        before = Line._get_plan_fnames()
        res = super().write(vals)
        # RN-006: the core caches the order of the plans (ormcache of `_get_all_plans`) and `write()` does
        # not clear it, so each worker kept the old order until a restart
        self.env.registry.clear_cache("stable")
        if Line._get_plan_fnames() != before:
            # why the check: a drag-and-drop resequence writes the plans one by one, and most writes keep the
            # order; only a real change rewrites the lines with two centers, whose center is the first in order
            count = Line._cmc_recompute_center(Line._cmc_multi_center_sql())
            _logger.info("CONSOLIDA: plan order changed by uid %s, cost center rewritten on %s analytic lines", self.env.uid, count)
        return res
