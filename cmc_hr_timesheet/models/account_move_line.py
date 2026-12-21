from collections import defaultdict

from odoo import models
from odoo.fields import Domain

from odoo.addons.cmc_account.models.account_move_line import GlMemo


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _cmc_employee_weights(self):
        """[(center, wage)] of the active employees of the company, at the date of the journal item."""
        # why sudo: wages are HR data (hr.group_hr_manager); only the shares leave this method, never the figures
        employees = self.env["hr.employee"].sudo().search([("company_id", "=", self.company_id.id)])
        versions = defaultdict(list)
        for version in self.env["hr.version"].sudo().search_fetch(
            Domain("employee_id", "in", employees.ids), ["employee_id", "date_version", "wage"], order="date_version"
        ):
            versions[version.employee_id.id].append(version)
        weights = []
        for employee in employees:
            history = versions.get(employee.id)
            if not history:
                continue
            # the version valid at the date, like hr.employee._get_version(): the first one when none started yet
            valid = [version for version in history if version.date_version <= self.date]
            wage = (valid[-1] if valid else history[0]).wage
            if wage > 0:
                weights.append((employee.cmc_center_id, wage))
        return weights

    def _cmc_rule_shares(self, rule):
        if rule.rule_type != "employee":
            return super()._cmc_rule_shares(rule)
        # one read of the employees per (company, day) for the whole batch of lines (the engine puts the memo in the context)
        memo = self.env.context.get("cmc_gl_memo")
        if not isinstance(memo, GlMemo):
            memo = GlMemo()
        key = (self.company_id.id, self.date)
        if key not in memo:
            memo[key] = self._cmc_employee_weights()
        weights = memo[key]
        total = sum(wage for _center, wage in weights)
        if not total:
            return [(False, 100.0, "no_employee_cost", False)]
        # DL-064: one weighted employee without center and the share of the rule waits whole, in ONE item with only the
        # count (no name, no partial split that would hide an incomplete configuration nor reveal a wage)
        lost = sum(1 for center, _wage in weights if not center)
        if lost:
            return [(False, 100.0, "employee_without_center", "(%d)" % lost)]
        by_center = defaultdict(float)
        for center, wage in weights:
            by_center[center] += wage * 100.0 / total
        return [(center, share, False, False) for center, share in by_center.items()]
