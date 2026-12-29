from datetime import date

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain


class CmcCenterService(models.Model):
    _name = "cmc.center.service"
    _description = "Inter-Center Service (provider -> receiver)"
    _check_company_auto = True
    _check_company_domain = models.check_company_domain_parent_of

    rule_id = fields.Many2one(
        "cmc.closing.rule", string="Closing Rule", ondelete="cascade", index="btree_not_null", readonly=True,
        help="The provider, the unit and the validity of the service are the ones of its rule.",
    )
    company_id = fields.Many2one(
        "res.company", required=True, index=True, compute="_compute_from_rule", store=True, readonly=False, precompute=True,
    )
    provider_id = fields.Many2one(
        "account.analytic.account",
        string="Provider Center",
        compute="_compute_from_rule", store=True, readonly=False, precompute=True,
        required=True,
        check_company=True,
        index=True,
        domain="[('cmc_center_type', 'in', ('auxiliary', 'intermediate'))]",
    )
    receiver_id = fields.Many2one(
        "account.analytic.account",
        string="Receiver Center",
        required=True,
        check_company=True,
        index=True,
        domain="[('cmc_center_type', '!=', False), ('cmc_is_period', '=', False)]",
    )

    @api.constrains("receiver_id")
    def _check_receiver_not_period(self):
        for svc in self:
            if svc.receiver_id.cmc_is_period:
                raise ValidationError(
                    self.env._(
                        "A period cost center cannot receive a service: the "
                        "reallocated cost would be lost (it is outside the closing)."
                    )
                )

    @api.constrains("receiver_id")
    def _check_receiver_is_a_center(self):
        """The domain is UI-only. An untyped receiver is not part of the closing
        matrix, so cost distributed to it disappears and only surfaces later as
        a cryptic "matrix not conserved" error."""
        for svc in self:
            if not svc.receiver_id.cmc_center_type:
                raise ValidationError(
                    self.env._(
                        "Receiver %(name)s is not a cost center (no center "
                        "type): the cost reallocated to it would be lost.",
                        name=svc.receiver_id.display_name,
                    )
                )

    driver_id = fields.Many2one(
        "cmc.cost.driver", required=True, check_company=True, compute="_compute_from_rule", store=True, readonly=False, precompute=True,
    )
    quantity = fields.Float(string="Units of Service", required=True)
    date_from = fields.Date(
        string="Valid From", help="Empty = valid since ever.", compute="_compute_from_rule", store=True, readonly=False, precompute=True,
    )
    date_to = fields.Date(
        string="Valid To", help="Empty = valid forever.", compute="_compute_from_rule", store=True, readonly=False, precompute=True,
    )

    @api.depends("rule_id.provider_id", "rule_id.driver_id", "rule_id.company_id", "rule_id.date_from", "rule_id.date_to")
    def _compute_from_rule(self):
        for svc in self:
            rule = svc.rule_id
            # a service without rule keeps what the user typed
            source = rule or svc
            svc.company_id = source.company_id or self.env.company
            svc.provider_id = source.provider_id
            svc.driver_id = source.driver_id
            svc.date_from = source.date_from
            svc.date_to = source.date_to

    @api.model_create_multi
    def create(self, vals_list):
        services = super().create(vals_list)
        services.rule_id._cmc_check_unused()
        return services

    def write(self, vals):
        # why: the validity moves with the rule (New Validity); any other value is a figure of the confirmed runs
        if vals.keys() - {"date_to"}:
            self.rule_id._cmc_check_unused()
        return super().write(vals)

    def unlink(self):
        self.rule_id._cmc_check_unused()
        return super().unlink()

    @api.model
    def _cmc_period_domain(self, date_from, date_to):
        """Services valid in at least part of [date_from, date_to]; an empty bound is unbounded."""
        domain = Domain.TRUE
        if date_to:
            domain &= Domain("date_from", "=", False) | Domain("date_from", "<=", date_to)
        if date_from:
            domain &= Domain("date_to", "=", False) | Domain("date_to", ">=", date_from)
        return domain

    @api.constrains("date_from", "date_to")
    def _check_dates_ordered(self):
        if any(svc.date_from and svc.date_to and svc.date_to < svc.date_from for svc in self):
            raise ValidationError(self.env._("The end of the validity cannot precede its start."))

    @api.constrains("provider_id", "receiver_id", "driver_id", "company_id", "date_from", "date_to")
    def _check_no_overlap(self):
        # why: two agreements valid on the same day for the same key would double the service
        candidates = self.search([
            ("provider_id", "in", self.provider_id.ids), ("receiver_id", "in", self.receiver_id.ids),
            ("driver_id", "in", self.driver_id.ids), ("company_id", "in", self.company_id.ids),
        ])
        for svc in self:
            low, high = svc.date_from or date.min, svc.date_to or date.max
            for other in candidates:
                if (
                    other != svc
                    and other.rule_id == svc.rule_id  # the rule of a center comes before the services typed without one
                    and (other.provider_id, other.receiver_id, other.driver_id, other.company_id)
                    == (svc.provider_id, svc.receiver_id, svc.driver_id, svc.company_id)
                    and (other.date_from or date.min) <= high
                    and low <= (other.date_to or date.max)
                ):
                    raise ValidationError(
                        self.env._("%(name)s overlaps another service with the same provider, receiver and unit.", name=svc.display_name)
                    )

    @api.depends("provider_id", "receiver_id", "driver_id")
    def _compute_display_name(self):
        for svc in self:
            svc.display_name = "%s \u2192 %s (%s)" % (
                svc.provider_id.display_name or "?",
                svc.receiver_id.display_name or "?",
                svc.driver_id.display_name or "?",
            )

    _no_self_service = models.Constraint(
        "CHECK(provider_id != receiver_id)",
        "A cost center cannot provide a service to itself.",
    )
    _quantity_non_negative = models.Constraint(
        "CHECK(quantity >= 0)",
        "Units of service cannot be negative: they would invert the closing.",
    )
