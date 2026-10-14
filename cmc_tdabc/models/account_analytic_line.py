from collections import defaultdict

from odoo import fields, models

MINUTES_PER_HOUR = 60.0


class AccountAnalyticLine(models.Model):
    _inherit = "account.analytic.line"

    cmc_tdabc_activity_id = fields.Many2one(
        "cmc.tdabc.activity", string="TDABC Activity", index=True,
        help="Activity this actual-hours line contributes to (timesheet scenario).",
    )

    def _cmc_tdabc_domain(self, date_from, date_to, company):
        domain = [("cmc_tdabc_activity_id", "!=", False)]
        if company:
            domain.append(("company_id", "in", [False] + company.ids))
        if date_from:
            domain.append(("date", ">=", date_from))
        if date_to:
            domain.append(("date", "<=", date_to))
        return domain

    def _cmc_tdabc_hours(self, date_from=False, date_to=False, company=False, objects=None):
        """({activity_id: actual minutes}, {activity ids with lines not in a time unit}, {activity_id: minutes booked
        on cost objects outside the run}) from the tagged analytic lines, in one grouped read.

        Only lines in a time unit count (converted to minutes); a line without unit keeps the timesheet convention
        (hours). `objects` = {activity_id: {("product" | "customer", id)}}: a line with a partner or product counts
        only when that object is one of the run for the activity; None = no filter."""
        # why sudo: actual hours must not depend on who presses Compute
        # (timesheet rules hide other users' lines); the company domain is the scope
        lines = self.sudo() if company else self
        has_product = "product_id" in self._fields
        groups = lines._read_group(
            self._cmc_tdabc_domain(date_from, date_to, company),
            groupby=["cmc_tdabc_activity_id", "product_uom_id", "partner_id"] + (["product_id"] if has_product else []),
            aggregates=["unit_amount:sum"],
        )
        hour = self.env.ref("uom.product_uom_hour", raise_if_not_found=False)
        minutes, not_time, outside = defaultdict(float), set(), defaultdict(float)
        for activity, uom, partner, *rest, amount in groups:
            product = rest[0] if has_product else None
            if uom and hour and not uom._has_common_reference(hour):
                not_time.add(activity.id)
                continue
            actual = (amount or 0.0) * (uom.factor / hour.factor if uom and hour else 1.0) * MINUTES_PER_HOUR
            if objects is not None and (partner or product) and not (
                ("customer", partner.id) in objects.get(activity.id, ()) or (product and ("product", product.id) in objects.get(activity.id, ()))
            ):
                outside[activity.id] += actual
            else:
                minutes[activity.id] += actual
        return dict(minutes), not_time, dict(outside)
