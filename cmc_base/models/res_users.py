from collections import defaultdict

from odoo import api, fields, models


class ResUsers(models.Model):
    _inherit = "res.users"

    cmc_perimeter_center_ids = fields.Many2many(
        "account.analytic.account", string="Controlling Perimeter", compute="_compute_cmc_perimeter_center_ids",
        compute_sudo=True, help="Cost centers the user sees as Controlling Responsible: the ones he manages, the ones of the "
        "responsibility centers he owns, and their sub-centers when the company says so.",
    )

    # why no depends: the value is a function of other records, not of this user's fields; the writers of those
    # records call _cmc_perimeter_reset() instead
    @api.depends()
    def _compute_cmc_perimeter_center_ids(self):
        Center = self.env["account.analytic.account"].with_context(active_test=False)
        own = defaultdict(set)
        for center in Center.search([("cmc_manager_id", "in", self.ids)]):
            own[center.cmc_manager_id.id].add(center.id)
        responsibilities = self.env["cmc.responsibility.center"].with_context(active_test=False).search(
            [("owner_id", "in", self.ids)]
        )
        for responsibility in responsibilities:
            own[responsibility.owner_id.id].update(responsibility.center_ids.ids)
        roots = Center.browse(set().union(*own.values()))
        # one search per tree level for every user together
        subtrees = roots._cmc_center_subtrees() if roots else {}
        for user in self:
            ids = set()
            for center in Center.browse(own[user.id]):
                ids |= subtrees[center.id] if not center.company_id or center.company_id.cmc_perimeter_subcenters else {center.id}
            user.cmc_perimeter_center_ids = Center.browse(ids)

    @api.model
    def _cmc_perimeter_reset(self):
        """An input of a perimeter changed: the rules are cached per user, the perimeters per record."""
        self.env.registry.clear_cache()
        self.env["res.users"].invalidate_model([name for name in self._fields if name.startswith("cmc_perimeter_")])
