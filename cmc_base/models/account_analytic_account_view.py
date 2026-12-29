from lxml import etree

from odoo import api, models

# the figures of an analytic account that are sums of its analytic lines
LINE_TOTALS = ("balance", "debit", "credit")


class AccountAnalyticAccount(models.Model):
    _inherit = "account.analytic.account"

    @api.model
    def get_view(self, view_id=None, view_type="form", **options):
        result = super().get_view(view_id, view_type, **options)
        if view_type not in ("form", "list") or self.env["account.analytic.line"].has_access("read"):
            return result
        # why here and not groups in the view: who reads the lines is decided by the rights of whatever modules are installed
        arch = etree.fromstring(result["arch"])
        for name in LINE_TOTALS:
            for node in arch.xpath("//field[@name='%s']" % name):
                # the stat button goes with its figure: it opens those lines
                target = next(node.iterancestors("button"), node)
                if target.getparent() is not None:
                    target.getparent().remove(target)
        return {**result, "arch": etree.tostring(arch, encoding="unicode")}
