from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import formatLang

from odoo.addons.cmc_account.models.account_move_line import _reference_date
from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE
from odoo.addons.cmc_base.models.cmc_utils import month_end, month_start

# the balance sheet of Odoo: equity, plus the earnings of the earlier years not yet closed into it (DL-223)
EQUITY_TYPES = ("equity", "equity_unaffected", "income", "income_other", "expense", "expense_depreciation", "expense_direct_cost", "expense_other")

COMPENSATION_TYPES = ("expense", "expense_depreciation", "expense_direct_cost", "expense_other")


class CmcFigurativeSetting(models.Model):
    """FS-0109: one figurative cost of a company; every month it posts one analytic line, in management accounting only."""

    _name = "cmc.figurative.setting"
    _description = "Figurative Cost Setting"
    _order = "company_id, figurative_type, date_from, id"
    _check_company_auto = True

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    active = fields.Boolean(default=True, help="An archived setting is not computed. To stop it from a date, set its end date instead.")
    figurative_type = fields.Selection(
        selection=[("interest", "Interest on own capital"), ("rent", "Figurative rent"), ("owner_compensation", "Owner compensation")],
        string="Type", required=True,
    )
    element_id = fields.Many2one(
        "cmc.cost.element", string="Figurative Nature", required=True, index=True, check_company=True,
        domain="[('cmc_kind', '=', 'figurative')]",
    )
    center_id = fields.Many2one(
        "account.analytic.account", string="Cost Center", required=True, index=True, check_company=True,
        domain="['|', ('cmc_center_type', '!=', False), ('cmc_is_period', '=', True)]",
    )
    date_from = fields.Date(string="Valid From", required=True)
    date_to = fields.Date(string="Valid To", help="Empty = no end.")
    equity_source = fields.Selection(
        selection=[("manual", "Manual"), ("balance", "Equity balance at the start of the fiscal year")], default="manual",
    )
    equity_amount = fields.Monetary(string="Reference Equity")
    rate = fields.Float(string="Annual Rate %")
    rate_note = fields.Char(string="Source of the Rate")
    property_name = fields.Char(string="Property")
    monthly_rent = fields.Monetary(string="Monthly Rental Value")
    property_owned = fields.Boolean(string="Property Owned by the Company")
    neutralized_element_ids = fields.Many2many(
        "cmc.cost.element", string="Natures to Neutralize", check_company=True,
        help="Natures whose real cost the figurative rent stands for. Recorded only: the economic-technical totals do not apply it yet.",
    )
    owned_property_warning = fields.Char(compute="_compute_owned_property_warning")
    partner_id = fields.Many2one("res.partner", string="Person", check_company=True)
    market_compensation = fields.Monetary(string="Monthly Market Compensation")
    compensation_account_ids = fields.Many2many(
        "account.account", string="Registered Compensation Accounts", check_company=True,
        domain=[("account_type", "in", COMPENSATION_TYPES)],
    )

    @api.depends("figurative_type", "center_id")
    def _compute_display_name(self):
        types = dict(self._fields["figurative_type"]._description_selection(self.env))
        for setting in self:
            setting.display_name = "%s - %s" % (types.get(setting.figurative_type, ""), setting.center_id.display_name or "")

    @api.depends("figurative_type", "property_owned", "neutralized_element_ids")
    def _compute_owned_property_warning(self):
        for setting in self:
            setting.owned_property_warning = setting.figurative_type == "rent" and setting.property_owned and not setting.neutralized_element_ids and self.env._(
                "The property belongs to the company: its depreciation and costs are already in the general ledger. Indicate the "
                "natures/assets to neutralize in the economic-technical configuration, or the figurative rent will count them twice"
            )

    @api.constrains("center_id", "active")
    def _check_center_role(self):
        for setting in self:
            if not (setting.center_id.cmc_center_type or setting.center_id.cmc_is_period):
                raise ValidationError(self.env._(
                    "The center of a figurative cost must be a cost center: %s is not one.", setting.center_id.display_name,
                ))

    @api.constrains("element_id")
    def _check_figurative_nature(self):
        if any(setting.element_id.cmc_kind != "figurative" for setting in self):
            raise ValidationError(self.env._("The nature of a figurative cost must be a figurative nature."))

    @api.constrains("compensation_account_ids")
    def _check_compensation_accounts(self):
        # why sudo: the type of the account is read whoever configures
        if any(account.account_type not in COMPENSATION_TYPES for account in self.sudo().compensation_account_ids):
            raise ValidationError(self.env._("The accounts of the registered compensation must be cost accounts."))

    @api.constrains("figurative_type", "rate", "rate_note")
    def _check_rate_note(self):
        if any(setting.figurative_type == "interest" and setting.rate and not setting.rate_note for setting in self):
            raise ValidationError(self.env._("Indicate where the annual rate of the figurative interest comes from."))

    @api.constrains("figurative_type", "partner_id", "company_id", "date_from", "date_to", "active")
    def _check_one_compensation(self):
        """DL-222: two of one person in a month would each take the registered compensation off. The person is the exact
        partner (DL-223: a contact is not its company); months, not days, as the computation."""
        mine = self.filtered(lambda s: s.active and s.figurative_type == "owner_compensation" and s.partner_id)
        if not mine:
            return
        # why sudo: the rule holds whatever the caller sees
        peers = self.sudo().search(
            Domain("figurative_type", "=", "owner_compensation") & Domain("company_id", "in", mine.company_id.ids)
            & Domain("partner_id", "in", mine.partner_id.ids)
        ).grouped(lambda s: (s.company_id.id, s.partner_id.id))
        for setting in mine:
            for peer in peers.get((setting.company_id.id, setting.partner_id.id), ()):
                if (
                    peer.id != setting.id
                    and (not peer.date_to or month_start(setting.date_from) <= month_end(peer.date_to))
                    and (not setting.date_to or month_start(peer.date_from) <= month_end(setting.date_to))
                ):
                    raise ValidationError(self.env._(
                        "%(partner)s already has an owner compensation in the same period.", partner=setting.partner_id.display_name,
                    ))

    def write(self, vals):
        if vals.get("company_id") and self._cmc_with_lines().filtered(lambda setting: setting.company_id.id != vals["company_id"]):
            raise UserError(self.env._("A figurative cost with posted lines keeps its company: create a new one for the other company."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_posted(self):
        if self._cmc_with_lines():
            raise UserError(self.env._("A figurative cost with posted lines cannot be deleted: set its end date or archive it."))

    def _cmc_with_lines(self):
        # why sudo: the guard sees every posted line, whatever the rules show the caller
        return self.browse(setting.id for setting, in self.env["account.analytic.line"].sudo()._read_group(
            Domain("cmc_figurative_setting_id", "in", self.ids), ["cmc_figurative_setting_id"],
        ))

    # ---- generator ---------------------------------------------------------------------------------

    @api.model
    def _cmc_valid_settings(self, company, month):
        """The active settings of `company` valid in the month of `month` (a full month, no proration)."""
        return self.with_context(active_test=True).search(
            Domain("company_id", "=", company.id) & Domain("date_from", "<=", month_end(month))
            & (Domain("date_to", "=", False) | Domain("date_to", ">=", month_start(month)))
        )

    @api.model
    def _cmc_generate(self, company, month):
        """Replace the figurative lines of the month: {"lines": analytic lines, "warnings": [str]}; all or nothing."""
        month, last = month_start(month), month_end(month)
        self.env["cmc.control.period"]._cmc_check_open(company, [month], recompute=True)
        # why sudo: a run of the system over the company's configuration and ledger; the callers gate the access
        settings = self.sudo()._cmc_valid_settings(company, month)
        if any(setting.figurative_type == "interest" and not setting.rate for setting in settings):
            raise UserError(self.env._("Indicate the annual rate of the figurative interest"))
        warnings, vals_list = [], []
        if len(settings.filtered(lambda setting: setting.figurative_type == "interest")) > 1:
            warnings.append(self.env._("Two or more figurative interest settings are valid in the month: check that the equity is not counted twice"))
        equity = settings._cmc_balance_equity(company, month)
        registered = settings._cmc_registered_compensation(company, month, warnings)
        for setting in settings:
            cost = setting._cmc_monthly_cost(equity, registered.get(setting.id, 0.0), warnings)
            cost = company.currency_id.round(cost)
            vals_list.append({
                "name": setting.display_name,
                setting.center_id.plan_id._column_name(): setting.center_id.id,
                "amount": -cost or 0.0,
                "date": last,
                "company_id": company.id,
                # why explicit: a missing user makes the timesheet defaults search the employee line by line
                "user_id": self.env.uid,
                "cmc_cost_element_id": setting.element_id.id,
                "cmc_figurative_setting_id": setting.id,
                "general_account_id": False,
                "cmc_behavior": "fixed",
                "cmc_directness": "indirect",
                "cmc_is_relocation": False,
            })
        # why sudo + sentinel: the lines are results of this run, locked for everybody else
        Line = self.env["account.analytic.line"].sudo().with_context(cmc_run_state=CMC_RUN_STATE)
        Line.search(
            Domain("company_id", "=", company.id) & Domain("cmc_figurative_setting_id", "!=", False)
            & Domain("date", ">=", month) & Domain("date", "<=", last)
        ).unlink()
        return {"lines": Line.create(vals_list).with_context(cmc_run_state=False), "warnings": warnings}

    def _cmc_balance_equity(self, company, month):
        """Equity at the start of the fiscal year of `month`, read once and only if a setting asks for it."""
        if not any(setting.figurative_type == "interest" and setting.equity_source == "balance" for setting in self):
            return 0.0
        start = company.sudo().compute_fiscalyear_dates(month)["date_from"]
        ((balance,),) = self.env["account.move.line"].sudo()._read_group(
            Domain("company_id", "=", company.id) & Domain("parent_state", "=", "posted") & Domain("date", "<", start)
            & Domain("account_id.account_type", "in", EQUITY_TYPES),
            [], ["balance:sum"],
        )
        return -(balance or 0.0)

    def _cmc_registered_compensation(self, company, month, warnings):
        """{setting id: compensation the control month shows as real cost for its person} (DL-223): the entries by
        `cmc_month`, those with accrual dates by their quota of the month, plus the analytic lines left without journal
        item (the reversals of DL-021); two reads whatever their number."""
        settings = self.filtered(lambda s: s.figurative_type == "owner_compensation" and s.partner_id and s.compensation_account_ids)
        if not settings:
            return {}
        items = self.env["account.move.line"].sudo().search(
            Domain("company_id", "=", company.id) & Domain("parent_state", "=", "posted")
            & Domain("account_id", "in", settings.compensation_account_ids.ids) & Domain("cmc_month", "<=", month_end(month))
            & (Domain("cmc_month", ">=", month_start(month)) | Domain("cmc_accrual_date_to", ">=", month_start(month)))
        )
        persons = set(settings.partner_id.ids)
        paid = defaultdict(float)

        def add(partner, account, amount):
            # the contact that has its own setting, else the company it belongs to
            paid[partner.id if partner.id in persons else partner.commercial_partner_id.id, account.id] += amount

        # an entry of a closed month posted again counts in the open one, where its reversal takes it off (DL-080/021)
        for partner, account, amount in self.env["account.analytic.line"].sudo()._read_group(
            Domain("company_id", "=", company.id) & Domain("move_line_id", "=", False) & Domain("cmc_excluded", "=", False)
            & Domain("general_account_id", "in", settings.compensation_account_ids.ids)
            & Domain("date", ">=", month_start(month)) & Domain("date", "<=", month_end(month)),
            ["partner_id", "general_account_id"], ["amount:sum"],
        ):
            add(partner, account, -amount)
        for item in items:
            day = _reference_date(item.date, item.cmc_month)
            amount = sum(
                quota["amount"] for quota in item._cmc_spread({"amount": item.balance}, day)
                if month_start(quota.get("date", day)) == month
            )
            add(item.partner_id, item.account_id, amount)
        result = {}
        for setting in settings:
            accounts = setting.compensation_account_ids.ids
            result[setting.id] = sum(paid.get((setting.partner_id.id, account), 0.0) for account in accounts)
            unnamed = sum(paid.get((False, account), 0.0) for account in accounts)
            if not company.currency_id.is_zero(unnamed):
                warnings.append(self.env._(
                    "Registered compensation without a person on the chosen accounts (%(amount)s): it is not deducted",
                    amount=formatLang(self.env, unnamed, digits=2),
                ))
            # a vendor bill is posted on the commercial partner: for a contact of a company nobody can tell whose it is
            employer = setting.partner_id.commercial_partner_id
            on_company = sum(paid.get((employer.id, account), 0.0) for account in accounts)
            if employer.id not in persons and not company.currency_id.is_zero(on_company):
                warnings.append(self.env._(
                    "Compensation registered on %(company)s and not on %(partner)s (%(amount)s): it is not deducted",
                    company=employer.display_name, partner=setting.partner_id.name, amount=formatLang(self.env, on_company, digits=2),
                ))
        return result

    def _cmc_monthly_cost(self, balance_equity, registered, warnings):
        """Cost of one month, never negative; appends the warning that explains a zero."""
        self.ensure_one()
        if self.figurative_type == "rent":
            return self.monthly_rent
        if self.figurative_type == "interest":
            equity = balance_equity if self.equity_source == "balance" else self.equity_amount
            if equity < 0:
                warnings.append(self.env._("The reference equity is negative: no figurative interest"))
                return 0.0
            if self.company_id.currency_id.is_zero(equity):
                warnings.append(self.env._("The reference equity is zero: no figurative interest"))
                return 0.0
            return equity * self.rate / 100 / 12
        if self.company_id.currency_id.compare_amounts(registered, self.market_compensation) > 0:
            warnings.append(self.env._(
                "The registered compensation (%(registered)s) exceeds the market value (%(market)s): no figurative compensation",
                registered=formatLang(self.env, registered, digits=2), market=formatLang(self.env, self.market_compensation, digits=2),
            ))
        return max(0.0, self.market_compensation - registered)
