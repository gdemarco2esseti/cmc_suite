from collections import defaultdict

from odoo import api, fields, models
from odoo.fields import Domain
from odoo.tools import format_date


class AccountAnalyticAccount(models.Model):
    _inherit = "account.analytic.account"

    # why groups: the split of a rule is not readable outside the controlling groups
    cmc_rule_warning = fields.Text(string="Classification Rules to Update", compute="_compute_cmc_rule_warning", groups="cmc_base.group_cmc_direction")

    @api.depends("cmc_date_to", "code", "name")
    def _compute_cmc_rule_warning(self):
        """FS-0103 §7.2: the active rules still sending costs to a center after its end date. A warning only."""
        ids = [center._origin.id for center in self if center.cmc_date_to and center._origin.id]
        rules_of = defaultdict(list)
        if ids:
            for rule in self.env["cmc.classification.rule"].search(
                Domain("destination_id", "in", ids) | Domain("split_line_ids.destination_id", "in", ids)
            ):
                for center_id in set((rule.destination_id | rule.split_line_ids.destination_id).ids):
                    rules_of[center_id].append(rule)
        for center in self:
            day = center.cmc_date_to
            rules = [rule for rule in rules_of.get(center._origin.id, ()) if day and (not rule.date_to or rule.date_to > day)]
            center.cmc_rule_warning = "\n".join([
                self.env._(
                    "%(count)s classification rule(s) point to center %(center)s after %(date)s: update them",
                    count=len(rules), center=center.code or center.name, date=format_date(self.env, day),
                ),
                *(rule.name for rule in rules),
            ]) if rules else False
