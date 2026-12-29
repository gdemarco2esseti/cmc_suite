import logging

from odoo import api, models
from odoo.exceptions import AccessError

_logger = logging.getLogger(__name__)


class IrRule(models.Model):
    _inherit = "ir.rule"

    @api.model
    def _cmc_perimeter_rule_xmlids(self):
        """{xmlid of a perimeter rule: "center" or "job"}; the bridges add theirs."""
        return {
            "cmc_base.cmc_analytic_line_perimeter_rule": "center",
            "cmc_base.cmc_analytic_account_perimeter_rule": "center",
            "cmc_base.cmc_measure_quantity_perimeter_rule": "center",
            "cmc_base.cmc_center_cost_report_responsible_rule": "center",
            "cmc_base.cmc_closing_quota_perimeter_rule": "center",
        }

    def _make_access_error(self, operation, records):
        error = self._cmc_perimeter_error(operation, records)
        return error or super()._make_access_error(operation, records)

    def _cmc_perimeter_error(self, operation, records):
        """The message of the controlling perimeter (FS-0111 section 11), or None when another rule refuses."""
        if not hasattr(records, "_cmc_perimeter_center"):
            return None
        kinds = {}
        for xmlid, kind in self._cmc_perimeter_rule_xmlids().items():
            rule = self.env.ref(xmlid, raise_if_not_found=False)
            if rule:
                kinds[rule.id] = kind
        all_failing = self._get_failing(records, mode=operation)
        failing = set(all_failing.ids) & set(kinds)
        # DL-121: another failing rule (multi-company, global) or a record of a company the user lacks keeps the core message
        if not failing or set(all_failing.ids) - set(kinds):
            return None
        # why sudo: the message names the record the user may not read
        record = records[:1].sudo()
        if record.company_id not in self.env.user.company_ids:
            return None
        _logger.info(
            "Access Denied by record rules for operation: %s on record ids: %r, uid: %s, model: %s",
            operation, records.ids[:6], self.env.uid, records._name,
        )
        failing_kinds = {kinds[rule_id] for rule_id in failing}
        self = self.with_context(self.env.user.context_get())
        center = record._cmc_perimeter_center() if "center" in failing_kinds else None
        if center:
            return AccessError(self.env._("You have no access to the data of center %s", center.code or center.name))
        job = record._cmc_perimeter_job() if "job" in failing_kinds else None
        if job:
            return AccessError(self.env._("You have no access to the data of job %s", job.name))
        return None
