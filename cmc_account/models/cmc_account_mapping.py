from collections import defaultdict
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import format_date

from odoo.addons.cmc_base.models.cmc_utils import month_start

from .account_move_line import EXPENSE_TYPES, REVENUE_TYPES

PROFIT_LOSS_TYPES = (*EXPENSE_TYPES, *REVENUE_TYPES)
FAR = date(9999, 12, 31)
EPOCH = date(2000, 1, 1)
# what a closed month freezes on a mapping (AC-10): the meaning of the mapping and its start
GUARDED_FIELDS = {"account_id", "outcome", "element_id", "exclusion_reason", "date_from", "date_to"}
APPROVAL_FIELDS = {"approved", "approved_by_id", "approved_on"}
EXCLUSION_REASONS = [
    ("financial", "Financial management"),
    ("extraordinary", "Extraordinary / neutral"),
    ("tax", "Income taxes"),
    ("replaced", "Replaced by an operational source"),
]
# l10n_it prefix -> ("code", nature code) | ("reason", exclusion reason); the longest prefix wins (DL-043)
PROPOSAL_PREFIXES = (
    ("4920", ("reason", "extraordinary")),
    ("41", ("code", "N.MAT.01")),
    ("42", ("code", "N.SER.05")),
    ("43", ("code", "N.GOD.01")),
    ("44", ("code", "N.PER.02")),
    ("45", ("code", "N.AMM.02")),
    ("46", ("code", "N.AMM.01")),
    ("47", ("code", "N.AMM.01")),
    ("48", ("code", "N.ONE.03")),
    ("49", ("code", "N.ONE.01")),
    ("52", ("reason", "financial")),
    ("81", ("reason", "tax")),
    ("31", ("code", "N.RIC.01")),
    ("32", ("code", "N.RIC.03")),
)
# outside the prefix table (or abroad) the account type decides
PROPOSAL_TYPES = {
    "expense_direct_cost": "N.MAT.01",
    "expense_depreciation": "N.AMM.01",
    "expense": "N.ONE.01",
    "income": "N.RIC.01",
    "income_other": "N.RIC.03",
}


class CmcAccountMapping(models.Model):
    _name = "cmc.account.mapping"
    _description = "Account Mapping"
    _order = "account_id, date_from desc"
    _check_company_auto = True
    _check_company_domain = models.check_company_domain_parent_of

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    account_id = fields.Many2one(
        "account.account", required=True, ondelete="restrict", index=True, check_company=True,
        domain=[("account_type", "in", PROFIT_LOSS_TYPES)],
    )
    outcome = fields.Selection(
        selection=[("mapped", "Mapped to a nature"), ("excluded", "Excluded")], required=True, default="mapped",
    )
    element_id = fields.Many2one("cmc.cost.element", string="Nature", check_company=True, ondelete="restrict")
    exclusion_reason = fields.Selection(selection=EXCLUSION_REASONS)
    date_from = fields.Date(string="Valid From", required=True, index=True)
    date_to = fields.Date(string="Valid To")
    state = fields.Selection(selection=[("proposed", "Proposed"), ("confirmed", "Confirmed")], required=True, default="confirmed", index=True)
    approved = fields.Boolean(readonly=True, copy=False)
    approved_by_id = fields.Many2one("res.users", readonly=True, copy=False)
    approved_on = fields.Datetime(readonly=True, copy=False)
    active = fields.Boolean(default=True)

    # ---- constraints ------------------------------------------------------------------------------

    @api.constrains("outcome", "element_id", "exclusion_reason")
    def _check_outcome(self):
        for mapping in self:
            if mapping.outcome == "mapped" and not mapping.element_id:
                raise ValidationError(self.env._("Choose the nature of a mapped account."))
            if mapping.outcome == "excluded" and not mapping.exclusion_reason:
                raise ValidationError(self.env._("Choose the reason of the exclusion."))

    @api.constrains("account_id", "element_id")
    def _check_account_and_nature(self):
        # why sudo: the Analyst maps accounts without any accounting right
        for mapping in self.sudo():
            if mapping.account_id.account_type not in PROFIT_LOSS_TYPES:
                raise ValidationError(self.env._("Only profit and loss accounts (costs and revenues) can be mapped."))
            if mapping.element_id.cmc_kind == "figurative":
                raise ValidationError(self.env._(
                    "A figurative nature does not accept general ledger accounts: figurative costs are computed in "
                    "management accounting (Figurative costs)."
                ))

    @api.constrains("company_id", "account_id", "date_from", "date_to", "active")
    def _check_overlap(self):
        active = self.filtered("active")
        if not active:
            return
        # why sudo: the overlap is judged on every mapping of the company, whoever the user can see
        others = self.sudo().search(
            Domain("active", "=", True) & Domain("company_id", "in", active.company_id.ids) & Domain("account_id", "in", active.account_id.ids)
        ).grouped(lambda m: (m.company_id.id, m.account_id.id))
        for mapping in active.sudo():
            for other in others.get((mapping.company_id.id, mapping.account_id.id), ()):
                if other == mapping or other.date_from > (mapping.date_to or FAR) or mapping.date_from > (other.date_to or FAR):
                    continue
                account = mapping.account_id.with_company(mapping.company_id)
                raise ValidationError(self.env._(
                    "The account %(account)s already has a mapping valid from %(date)s: close it before creating a new one.",
                    account="%s %s" % (account.code, account.name), date=format_date(self.env, other.date_from),
                ))

    # ---- periods and counters ---------------------------------------------------------------------

    @api.model
    def _cmc_open_from(self, company):
        """First day after the last closed month of the Actual; False when nothing is closed (DL-049)."""
        # why sudo: the counter is read by every user who posts
        if not company.sudo().cmc_closed_period_count:
            return False
        closed = self.env["cmc.control.period"]._cmc_closed_months(company, EPOCH, FAR)
        return month_start(max(closed.mapped("date")) + relativedelta(months=1))

    def _cmc_check_closed(self, company_ids_and_dates):
        """AC-10: a mapping cannot start in a closed month; it «can apply from» the first open one."""
        Period = self.env["cmc.control.period"]
        closed = Period._cmc_closed_keys([(company.id, False, day) for company, day in company_ids_and_dates])
        if not closed:
            return
        company_id, _version, month = min(closed, key=lambda key: key[2])
        company = self.env["res.company"].browse(company_id)
        raise UserError(self.env._(
            "The period of %(month)s is closed for version %(version)s: the new mapping can apply from %(date)s.",
            month=format_date(self.env, month, date_format="MMMM y"), version=self.env._("Actual"),
            date=format_date(self.env, Period._cmc_first_open_date(company, month)),
        ))

    @staticmethod
    def _cmc_regresses(vals):
        """RN-031: archiving, setting back to «proposed» or removing the approval takes the exclusion away from its closed months."""
        return vals.get("active") is False or vals.get("state") == "proposed" or vals.get("approved") is False

    def _cmc_check_open_interval(self, vals=None):
        """The data of a closed month does not change (DL-007): the interval a mapping covers must be open; when only
        the end date moves, the months between the old and the new end."""
        Period = self.env["cmc.control.period"]
        only_end = vals is not None and not ((GUARDED_FIELDS - {"date_to"}) & vals.keys() or self._cmc_regresses(vals))
        new_end = fields.Date.to_date(vals.get("date_to")) or FAR if only_end else None
        # why sudo: the guard judges the mapping whoever the user can see
        for mapping in self.sudo().filtered(lambda m: m.company_id.cmc_closed_period_count):
            start, end = mapping.date_from, mapping.date_to or FAR
            if only_end:
                if end == new_end:
                    continue
                start, end = min(end, new_end) + timedelta(days=1), max(end, new_end)
            closed = Period._cmc_closed_months(mapping.company_id, start, end)
            if closed:
                Period._cmc_check_open_many([(mapping.company_id.id, False, min(closed.mapped("date")))])

    def _cmc_check_approval(self, vals):
        if APPROVAL_FIELDS & vals.keys() and not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only a Controller can approve an exclusion."))

    @api.model
    def _cmc_sync_count(self, companies):
        counts = {
            # why sudo: the counter counts the mappings of every user's companies
            company.id: count for company, count in self.sudo()._read_group(
                Domain("active", "=", True) & Domain("state", "=", "confirmed") & Domain("company_id", "in", companies.ids),
                ["company_id"], ["__count"],
            )
        }
        # why sudo: the counter lives on the company, written by the system
        for company in companies.sudo():
            if company.cmc_mapping_count != counts.get(company.id, 0):
                company.cmc_mapping_count = counts.get(company.id, 0)

    # ---- CRUD -------------------------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._cmc_check_approval(vals)
        company_ids = [vals.get("company_id") or self.env.company.id for vals in vals_list]
        self._cmc_check_closed([
            (self.env["res.company"].browse(company), fields.Date.to_date(vals["date_from"]))
            for company, vals in zip(company_ids, vals_list, strict=True) if vals.get("date_from")
        ])
        mappings = super().create(vals_list)
        self._cmc_sync_count(mappings.company_id)
        return mappings

    def write(self, vals):
        self._cmc_check_approval(vals)
        reset, keep = {}, self.browse()
        if GUARDED_FIELDS & vals.keys() or self._cmc_regresses(vals):
            self._cmc_check_open_interval(vals)
            if vals.get("date_from"):
                self._cmc_check_closed([(mapping.company_id, fields.Date.to_date(vals["date_from"])) for mapping in self])
            if not APPROVAL_FIELDS & vals.keys() and (vals.keys() & {"account_id", "outcome", "exclusion_reason", "date_from", "date_to"}):
                # an approval is of this exclusion: a changed exclusion must be approved again
                reset = {"approved": False, "approved_by_id": False, "approved_on": False}
                if not vals.keys() & {"account_id", "outcome", "exclusion_reason", "date_from"}:
                    # RN-030: moving only the end of an exclusion that covers a closed month keeps its approval: losing it would
                    # change the outcome of that month (a closed month is never changed, DL-028)
                    keep = self.filtered(lambda mapping: mapping.approved and mapping._cmc_covers_closed_month())
        companies = self.company_id
        res = True
        for records, values in ((self - keep, {**vals, **reset}), (keep, vals)):
            if records:
                res = super(CmcAccountMapping, records).write(values)
        if vals.keys() & {"company_id", "state", "active"}:
            companies |= self.company_id
            self._cmc_sync_count(companies)
        return res

    def _cmc_covers_closed_month(self):
        self.ensure_one()
        # why sudo: the closed periods are CdG data, read for whoever edits the mapping
        return bool(self.env["cmc.control.period"].sudo()._cmc_closed_months(self.company_id, self.date_from, self.date_to or FAR))

    def unlink(self):
        self._cmc_check_open_interval()
        companies = self.company_id
        res = super().unlink()
        self._cmc_sync_count(companies)
        return res

    # ---- lookup (one search per batch, never per line) -----------------------------------------------

    @api.model
    def _cmc_mappings_for(self, company, accounts):
        """{account id: [confirmed mappings, oldest first]} of the company."""
        # why sudo: the counter is read by every user who posts
        if not company.sudo().cmc_mapping_count:
            return {}  # DL-035: no mapping, no query
        found = self.search(
            Domain("company_id", "=", company.id) & Domain("account_id", "in", accounts.ids) & Domain("state", "=", "confirmed"),
            order="date_from",
        )
        by_account = defaultdict(list)
        for mapping in found:
            by_account[mapping.account_id.id].append(mapping)
        return by_account

    @api.model
    def _cmc_pick(self, mappings, day):
        """The mapping valid at `day`, or an empty recordset."""
        for mapping in mappings:
            if mapping.date_from <= day <= (mapping.date_to or FAR):
                return mapping
        return self.browse()

    # ---- actions ----------------------------------------------------------------------------------

    def action_confirm(self):
        self.write({"state": "confirmed"})
        return True

    def action_approve(self):
        if not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only a Controller can approve an exclusion."))
        if not self.company_id <= self.env.companies:
            raise AccessError(self.env._("You cannot approve an exclusion of another company."))
        self.write({"approved": True, "approved_by_id": self.env.uid, "approved_on": fields.Datetime.now()})
        # why sudo: the Controller approves without accounting rights; the lines are only re-classified
        MoveLine = self.env["account.move.line"].sudo()
        for mapping in self.filtered(lambda m: m.outcome == "excluded"):
            # DL-058/062: the lines of the window by the month they live in (`cmc_month`)
            # why sudo: the Controller approves without accounting rights; the lines are only re-classified
            lines = MoveLine._cmc_window_lines(
                mapping.company_id, mapping.date_from, mapping.date_to or FAR, Domain("account_id", "=", mapping.account_id.id)
            )
            MoveLine._cmc_reclassify_apply(mapping.company_id, mapping.date_from, mapping.date_to or FAR, move_lines=lines)
        return True

    @api.depends("account_id.code", "outcome", "element_id", "exclusion_reason")
    def _compute_display_name(self):
        reasons = dict(self._fields["exclusion_reason"]._description_selection(self.env))
        for mapping in self:
            target = mapping.element_id.display_name if mapping.outcome == "mapped" else reasons.get(mapping.exclusion_reason, "")
            mapping.display_name = "%s → %s" % (mapping.account_id.code or "", target or "")

    @api.model
    def action_propose(self, company=None):
        # why: the list header button passes the selected ids as first argument
        company = company if isinstance(company, models.BaseModel) else self.env.company
        Element = self.env["cmc.cost.element"]
        if not Element.search_count([("company_id", "=", company.id), ("cmc_economic_class", "!=", False)], limit=1):
            raise UserError(self.env._("Load the starter nature plan first."))
        # why sudo: the Analyst proposes a mapping without any accounting right
        accounts = self.env["account.account"].sudo().search(
            [("company_ids", "in", company.id), ("account_type", "in", PROFIT_LOSS_TYPES)]
        ).with_company(company)
        mapped = self.with_context(active_test=False).sudo().search([("company_id", "=", company.id), ("account_id", "in", accounts.ids)]).account_id
        natures = {
            nature.code: nature for nature in Element.search(
                [("company_id", "in", [company.id, False]), ("code", "!=", False)], order="company_id desc"
            )
        }
        start = self._cmc_open_from(company) or EPOCH
        to_create = []
        for account in accounts - mapped:
            kind, value = self._cmc_proposal_for(account)
            vals = {"company_id": company.id, "account_id": account.id, "date_from": start, "state": "proposed"}
            if kind == "reason":
                vals.update(outcome="excluded", exclusion_reason=value)
            elif value in natures:
                vals.update(outcome="mapped", element_id=natures[value].id)
            else:
                continue
            to_create.append(vals)
        self.create(to_create)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Account mapping"),
                "message": self.env._("%(count)s proposals created.", count=len(to_create)),
                "type": "success",
            },
        }

    @api.model
    def _cmc_proposal_for(self, account):
        code = account.code or ""
        for prefix, proposal in sorted(PROPOSAL_PREFIXES, key=lambda row: -len(row[0])):
            if code.startswith(prefix):
                return proposal
        return "code", PROPOSAL_TYPES[account.account_type]
