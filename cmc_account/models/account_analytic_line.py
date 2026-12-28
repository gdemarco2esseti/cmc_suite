import logging
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain

from odoo.addons.cmc_base.models.account_analytic_line import CMC_AUTO, CMC_PERIODS_CHECKED
from odoo.addons.cmc_base.models.cmc_run_mixin import CMC_RUN_STATE

from .account_move_line import REVENUE_TYPES, GlOutcomes
from .cmc_account_mapping import EXCLUSION_REASONS
from .cmc_manual_classification import CMC_MANUAL_KEPT

_logger = logging.getLogger(__name__)

# context sentinel (not a boolean, same reason as CMC_AUTO): marks a write made
# by the classification gate, so Enterprise bridges can tell it from a user write
CMC_GATE = object()
CLASSIFICATION_FIELDS = ("cmc_behavior", "cmc_directness", "cmc_cost_element_id")
# the center is NOT here: changing it moves the accounting allocation
CMC_CLASSIFICATION_FIELDS = {*CLASSIFICATION_FIELDS, "cmc_classified_manually"}
# what the classification engine writes: the user fields plus the bridge owner
CMC_ENGINE_FIELDS = {*CMC_CLASSIFICATION_FIELDS, "cmc_bridge_source", "cmc_behavior_from_declaration"}
# value a bridge-filled field goes back to when the bridge withdraws it
# ('indirect' is the fill-only "unset" of the engine)
ENGINE_FIELDS = {"cmc_origin", "cmc_rule_id", "cmc_forcing_id", "cmc_exclusion_reason"}
ENGINE_ORIGINS = ("rule", "forced", "revenue")


class SplitOrigins(dict):
    """{line id: origin before the split} in the context while the core splits lines; never taken from the client."""
BRIDGE_UNSET = {"cmc_behavior": False, "cmc_directness": "indirect", "cmc_cost_element_id": False}


class AccountAnalyticLine(models.Model):
    _inherit = "account.analytic.line"

    cmc_classified_manually = fields.Boolean(
        string="Manually Classified",
        copy=False,
        index="btree_not_null",
        help="Set when a user classifies the line by hand; rules never overwrite it.",
    )
    cmc_bridge_source = fields.Char(
        string="Classified by Bridge",
        copy=False,
        readonly=True,
        help="Operational-bridge profile that classified the line and the "
        "fields it filled ('key:field,field'). When the line stops matching "
        "it, those fields are withdrawn.",
    )

    cmc_behavior_from_declaration = fields.Boolean(
        string="Behavior from Declaration", copy=False, readonly=True, index="btree_not_null",
        help="The behavior was filled by the cost behavior declared for the nature (not by a rule, a bridge or a hand): "
        "correcting or deleting the declaration refreshes it while the month is open.",
    )

    cmc_origin = fields.Selection(
        selection=[("distribution", "Line distribution"), ("rule", "Rule"), ("forced", "Forcing"), ("excluded", "Exclusion"), ("revenue", "Revenue routing")],
        string="Origin", copy=False, readonly=True, index="btree_not_null",
        help="Who decided the destination of the line: the distribution of the journal item, a rule, a forcing, or an exclusion.",
    )
    cmc_rule_id = fields.Many2one("cmc.classification.rule", string="Rule", copy=False, readonly=True, ondelete="set null")
    cmc_forcing_id = fields.Many2one("cmc.manual.classification", string="Forcing", copy=False, readonly=True, ondelete="set null")
    cmc_exclusion_reason = fields.Selection(selection=EXCLUSION_REASONS, string="Exclusion Reason", copy=False, readonly=True)
    cmc_salesperson_id = fields.Many2one("res.users", string="Salesperson", index="btree_not_null", readonly=True)
    cmc_state_id = fields.Many2one("res.country.state", string="Customer State", readonly=True)
    cmc_country_id = fields.Many2one("res.country", string="Customer Country", readonly=True)
    cmc_reference_date = fields.Date(
        string="Reference Date", copy=False, readonly=True, index="btree_not_null",
        help="Reference date of the journal item, written on the monthly quotas of a line with accrual dates (DL-097): a quota dated in "
        "another month is what the general ledger of the reference month defers.",
    )
    cmc_figurative_setting_id = fields.Many2one(
        "cmc.figurative.setting", string="Figurative Cost", index="btree_not_null", ondelete="restrict", copy=False, readonly=True,
    )

    # one line per setting and month: the second of two computations running together is refused
    _cmc_figurative_month_uniq = models.UniqueIndex(
        "(cmc_figurative_setting_id, date) WHERE cmc_figurative_setting_id IS NOT NULL",
        "The figurative costs of this month have just been computed by someone else: reload the page and check them.",
    )

    # ---- consumptions from operational sources (row H and their screen) ----

    @api.model
    def _cmc_consumption_source_domain(self):
        """Lines booked by an operational source of consumptions; each bridge adds its own."""
        return Domain.FALSE

    @api.model
    def _cmc_consumption_domain(self, company, date_from=None, date_to=None, source=None):
        """The consumption lines of `company`; `source` narrows to one bridge."""
        domain = (
            Domain("company_id", "=", company.id)
            & (self._cmc_consumption_source_domain() if source is None else source)
            # why: a line with a general account is in the ledger, not replaced by a source
            & Domain("general_account_id", "=", False)
        )
        if date_from:
            domain &= Domain("date", ">=", date_from)
        if date_to:
            domain &= Domain("date", "<=", date_to)
        return domain

    @api.model
    def _cmc_relocation_link_fields(self):
        return (*super()._cmc_relocation_link_fields(), "cmc_figurative_setting_id")

    def _cmc_check_relocation_lock(self, vals_list=()):
        super()._cmc_check_relocation_lock(vals_list)
        # why no env.su bypass: as a relocation, a figurative line is a result of a run (it is not flagged as one, or the
        # responsibility report would count it through the relocation branch)
        if self.env.context.get("cmc_run_state") is not CMC_RUN_STATE and self.filtered("cmc_figurative_setting_id"):
            raise UserError(self.env._("Lines posted by a run change only by computing or resetting it."))

    @api.model
    def _cmc_configuration_totals(self, company, date_from, date_to):
        """FS-0109 AC-07: {"full", "figurative", "economic"} cost of the span, positive."""
        self.env["account.move.line"]._cmc_reader_scope(company)
        # why sudo: company aggregates, inside the gate above
        Line = self.sudo()
        domains = Line._cmc_configuration_domains(company, date_from, date_to)
        full, figurative = (Line._cmc_cost_read_group(domains[code])[0][0] for code in ("full", "figurative"))
        return {"full": full, "figurative": figurative, "economic": full + figurative}

    @api.model
    def _cmc_configuration_domains(self, company, date_from, date_to):
        """{"full", "figurative"}: the analytic lines behind those totals."""
        window = Domain("company_id", "=", company.id) & Domain("date", ">=", date_from) & Domain("date", "<=", date_to)
        return {
            "full": window & Domain(self._cmc_cost_base_domain()),
            "figurative": window & Domain("cmc_excluded", "=", False) & self._cmc_figurative_domain(),
        }

    cmc_intragroup = fields.Boolean(
        string="Intragroup", compute="_compute_cmc_intragroup", store=True,
        help="The partner of the line is another company of the database: the line is eliminated in the consolidated reports.",
    )
    cmc_counterpart_company_id = fields.Many2one(
        "res.company", string="Counterpart Company", compute="_compute_cmc_intragroup", store=True, index="btree_not_null",
        ondelete="set null",
    )

    def _cmc_intragroup_lines(self):
        """The lines that can be intragroup: a bridge takes out the ones whose partner is not who the cost was paid to."""
        return self

    @api.depends("partner_id.commercial_partner_id", "company_id")
    def _compute_cmc_intragroup(self):
        # why sudo: the poster may have no access to the counterpart company; one read for the whole recordset
        companies = {}
        if self.partner_id:
            companies = {
                company["partner_id"][0]: company["id"]
                for company in self.env["res.company"].sudo().with_context(active_test=False).search_read([], ["partner_id"])
            }
        eligible = set(self._cmc_intragroup_lines()._ids)
        for line in self:
            counterpart = companies.get(line.partner_id.commercial_partner_id.id) if line.id in eligible else False
            line.cmc_counterpart_company_id = counterpart if counterpart != line.company_id.id else False
            line.cmc_intragroup = bool(line.cmc_counterpart_company_id)

    @api.model
    def _cmc_cost_base_domain(self):
        # an income-account line is never cost, whatever behavior a rule or a user gave it (E3); for the others
        # the account type decides (a vendor refund stays a cost); the analytic sign only decides without a GL account
        return [
            ("cmc_excluded", "=", False),
            "|", ("general_account_id", "=", False), ("general_account_id.account_type", "not in", list(REVENUE_TYPES)),
            "|", "|",
            ("cmc_behavior", "!=", False),
            ("general_account_id", "!=", False),
            "&", ("general_account_id", "=", False), ("amount", "<", 0),
        ] + list(~self._cmc_figurative_domain())

    @api.model
    def _cmc_revenue_read_fields(self):
        """{read rule of the cost object type: field of the revenue line it groups by}; a bridge adds its own."""
        return {
            "partner": "partner_id", "salesperson": "cmc_salesperson_id", "partner_area": "cmc_state_id",
            "product": "product_id", "product_category": "product_id",
        }

    @api.model
    def _cmc_revenue_by_object(self, company, date_from, date_to, object_type):
        """FS-0103 AC-11: {record: (amount, quantity)} of the revenue analytic lines of the window, grouped by the attribute of
        the line that `object_type` reads; no analytic account per customer. The lines without that attribute are under the
        empty record, so the total stays the one of the revenues."""
        self.env["account.move.line"]._cmc_reader_scope(company)
        fnames = self._cmc_revenue_read_fields()
        rule = object_type.read_rule
        if object_type.source != "attribute" or rule not in fnames:
            raise UserError(self.env._("The revenues cannot be read by %s.", object_type.display_name))
        domain = (
            Domain("company_id", "=", company.id) & Domain("date", ">=", date_from) & Domain("date", "<=", date_to)
            & Domain("general_account_id.account_type", "in", REVENUE_TYPES) & Domain("cmc_excluded", "=", False)
        )
        # why sudo: aggregates of the CdG lines, inside the gate above
        rows = self.sudo()._read_group(domain, [fnames[rule]], ["amount:sum", "unit_amount:sum"])
        totals = {}
        for record, amount, quantity in rows:
            if rule == "product_category":
                record = record.categ_id
            key = self.env[record._name].browse(record.id)
            previous = totals.get(key, (0.0, 0.0))
            totals[key] = (previous[0] + amount, previous[1] + quantity)
        return totals

    @api.model
    def _cmc_unclassified_action(self):
        # the queue = cost base + no behavior; built here so the base is never copied into XML (AD-124)
        if not self.env.user.has_group("cmc_base.group_cmc_user") and not self.env.user.has_group("cmc_account.group_cmc_accountant"):
            raise AccessError(self.env._("The unclassified cost queue is reserved to the Controlling users."))
        action = self.env["ir.actions.act_window"]._for_xml_id("cmc_account.action_cmc_unclassified_lines")
        action["domain"] = self._cmc_cost_base_domain() + [("cmc_behavior", "=", False)]
        return action

    @api.model
    def _cmc_queue_action(self):
        if not self.env.user.has_group("cmc_base.group_cmc_user") and not self.env.user.has_group("cmc_account.group_cmc_accountant"):
            raise AccessError(self.env._("The unclassified cost queue is reserved to the Controlling users."))
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Unclassified Journal Items"),
            "res_model": "cmc.unclassified.item",
            "view_mode": "list,form",
        }

    @api.model
    def _cmc_check_engine_vals(self, vals_list):
        """Origin, rule, forcing and exclusion of a line are written by the engine only (it runs in the posting of an
        accountant, hence the context sentinel, or in sudo)."""
        if (
            not self.env.su
            and not isinstance(self.env.context.get("cmc_gl_outcomes"), GlOutcomes)
            and not isinstance(self.env.context.get("cmc_split"), SplitOrigins)
            and any(ENGINE_FIELDS & vals.keys() for vals in vals_list)
        ):
            raise AccessError(self.env._("The origin of a cost line is recorded by the system only."))

    def _cmc_is_direct_labour(self):
        """Direct labour: a resolved cost object on a productive center."""
        self.ensure_one()
        return bool(self.cmc_cost_object_id) and self.cmc_center_id.cmc_center_type in ("intermediate", "final")

    def action_cmc_restore_auto_classification(self):
        if not self.env.user.has_group("cmc_base.group_cmc_user"):
            raise AccessError(self.env._("Only the Controlling users can restore the automatic classification."))
        # the write is the "remove manual" reset: it forgets the stored override and re-runs the engine
        self.write({"cmc_classified_manually": False})
        return True

    # ------------------------------------------------------------------
    # helpers shared with the operational bridges
    # ------------------------------------------------------------------

    @api.model
    def _cmc_element_ref(self, xmlid):
        """Resolve a cost-element xmlid.

        The taxonomy records are ``noupdate="1"``: once deleted a module
        reinstall does NOT bring them back. Degrading silently would leave the
        bridges posting cost lines with no cost element forever, so log loudly
        and name the xmlid.
        """
        element = self.env.ref(xmlid, raise_if_not_found=False)
        if not element:
            _logger.warning(
                "CMC: cost element %s is missing (deleted?). Cost lines will be "
                "posted without a cost element until it is restored.", xmlid,
            )
        return element

    @api.model
    def _cmc_classify_trigger_fields(self):
        """Fields whose modification must re-run the classification engine on a
        non-manual line.

        Classification cannot fire from ``create`` only: the timesheet grid, the
        portal and most import paths create the row first and write the
        discriminating fields afterwards. The operational bridges extend this
        set with their own discriminators.
        """
        return {
            "general_account_id",
            "move_line_id",
            "partner_id",
            "product_id",
        } | set(self._get_plan_fnames())

    def _cmc_reversal_vals(self, first_open):
        # the reversal of a hand-classified line is hand-classified too: the rules must not rewrite it
        # RN-034: cmc_reference_date is copy=False, so the reversal of a quota would lose the date the deferred reading needs
        return {
            **super()._cmc_reversal_vals(first_open),
            "cmc_classified_manually": self.cmc_classified_manually, "cmc_reference_date": self.cmc_reference_date,
        }

    def _cmc_write_batched(self, vals_by_line):
        """Issue ONE write per distinct vals set instead of one per record.

        cmc_base overrides write() on analytic lines to resync capacity rows, so
        a per-record write on a 1000-line vendor bill costs thousands of extra
        queries -- multiplied by the number of installed bridges.
        """
        batches = defaultdict(list)
        for line_id, vals in vals_by_line:
            batches[tuple(sorted(vals.items()))].append(line_id)
        for key, ids in batches.items():
            self.browse(ids).with_context(cmc_auto_classify=CMC_AUTO).write(dict(key))

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        auto = self.env.context.get("cmc_auto_classify") is CMC_AUTO
        for vals in vals_list:
            self.browse()._cmc_check_figurative_gl(vals)
        self._cmc_check_engine_vals(vals_list)
        if not (auto or self.env.su) and any({"cmc_bridge_source", "cmc_behavior_from_declaration"} & vals.keys() for vals in vals_list):
            raise AccessError(self.env._("The bridge that classified a line is recorded by the system only."))
        lines = super().create(vals_list)
        # a classification provided explicitly at create time = manual
        if not auto:
            manual_ids = [
                line.id
                for line, vals in zip(lines, vals_list, strict=True)
                if not line.cmc_is_relocation and any(vals.get(fname) for fname in CLASSIFICATION_FIELDS)
            ]
            if manual_ids:
                self.browse(manual_ids).write({"cmc_classified_manually": True})
        # why: the lines of a closed month were moved to an open one (or refused) by the base create
        lines.with_context(cmc_periods_checked=CMC_PERIODS_CHECKED)._cmc_auto_classify()
        return lines

    def _cmc_classification_gate(self, vals):
        """Let a CMC controller write ONLY classification fields on lines they can
        read, whoever owns the line. Returns True when it did the write.

        why sudo: the Unclassified queue sends the controller to lines of other
        users (bills, timesheets); record rules and the timesheet checks refuse
        a foreign write. The sudo skips the write ACL as well, on purpose
        (AD-007): the fields are CMC metadata, never accounting figures. It
        re-enters write(), so the manual marking still runs. Never for an
        excluded twin: sudo would defeat the superuser-only guard of cmc_base,
        which must refuse the write as the user.
        """
        # the engine also records the bridge owner; a user never writes it
        allowed = CMC_ENGINE_FIELDS if self.env.context.get("cmc_auto_classify") is CMC_AUTO else CMC_CLASSIFICATION_FIELDS
        if (
            self.env.su
            or not vals
            or not set(vals) <= allowed
            or not self.env.user.has_group("cmc_base.group_cmc_user")
        ):
            return False
        self.check_access("read")
        # relocation lines keep the classification of their run (posted under its sentinel only)
        if any(self.mapped("cmc_excluded")) or any(self.mapped("cmc_is_relocation")):
            return False
        # why sudo: see the docstring (AD-007)
        self.sudo().with_context(cmc_classification_gate=CMC_GATE).write(vals)
        return True

    def _cmc_check_figurative_gl(self, vals):
        """DL-222/223: a person gives a figurative nature to a ledger cost or to a line of an operational source
        (`self` = the lines written, empty = a new line)."""
        element = vals.get("cmc_cost_element_id")
        if not element or self.env.context.get("cmc_auto_classify") is CMC_AUTO or isinstance(self.env.context.get("cmc_split"), SplitOrigins):
            return
        sources = self._cmc_source_fields()
        ledger = vals.get("general_account_id") or vals.get("move_line_id")
        source = any(vals.get(fname) for fname in sources)
        if self:
            # why sudo: the links of the line are read whoever writes it; the same nature written again changes nothing
            changed = self.sudo().filtered(lambda line: line.cmc_cost_element_id.id != element)
            ledger = changed and (ledger or any(line.general_account_id or line.move_line_id for line in changed))
            source = changed and (source or any(line[fname] for line in changed for fname in sources))
        # why sudo: the kind of the nature is read whoever writes it
        nature = self.env["cmc.cost.element"].sudo().browse(element)
        if (ledger or source) and nature.cmc_kind == "figurative":
            if ledger:
                raise self.env["cmc.cost.element"]._cmc_figurative_gl_error()
            nature._cmc_check_not_figurative()

    def write(self, vals):
        self._cmc_check_figurative_gl(vals)
        self._cmc_check_engine_vals([vals])
        if self._cmc_classification_gate(vals):
            return True
        self._cmc_adopt_hand_edit(vals)
        auto = self.env.context.get("cmc_auto_classify") is CMC_AUTO
        if {"cmc_bridge_source", "cmc_behavior_from_declaration"} & vals.keys() and not (auto or self.env.su):
            raise AccessError(self.env._("The bridge that classified a line is recorded by the system only."))
        # "remove manual" is a true reset to what the rules say
        reset = not auto and "cmc_classified_manually" in vals and not vals["cmc_classified_manually"]
        # a user write of a TRUTHY classification value marks the line as manual
        manual = not (auto or reset) and any(vals.get(fname) for fname in CLASSIFICATION_FIELDS)
        # never mutate the caller's dict: core reuses one vals dict across
        # several write() calls in a loop.
        if reset:
            # 'indirect' is the fill-only sentinel of the engine
            vals = dict(vals, cmc_cost_element_id=False, cmc_behavior=False, cmc_directness="indirect", cmc_bridge_source=False, cmc_behavior_from_declaration=False)
        elif manual:
            # a hand classification is no longer the bridge's to withdraw
            vals = dict(
                vals, cmc_classified_manually=vals.get("cmc_classified_manually", True), cmc_bridge_source=False, cmc_behavior_from_declaration=False,
            )
        res = super().write(vals)
        if not auto:
            if vals.keys() & CMC_CLASSIFICATION_FIELDS:
                self._cmc_store_manual_classification()
            if reset:
                self._cmc_auto_classify()
            elif vals.keys() & self._cmc_classify_trigger_fields():
                self.filtered(
                    lambda line: not line.cmc_classified_manually
                )._cmc_auto_classify()
        return res

    def _cmc_adopt_hand_edit(self, vals):
        """DL-221: an engine line whose amount or destination a person writes is theirs from now on, that line only. Before the
        write: the core rebuilds the distribution of the journal item inside it."""
        context = self.env.context
        if context.get("skip_analytic_sync") or context.get("cmc_auto_classify") is CMC_AUTO or not vals.keys() & {"amount", *self._get_plan_fnames()}:
            return
        # why sudo: the origin is written by the system only, whoever edits the line
        engine = self.sudo().filtered(lambda line: line.move_line_id and line.cmc_origin in ENGINE_ORIGINS)
        # RN-126: a cost left on no center and no job stays of the engine, the reclassification puts it back; a revenue is
        # distributed on any plan (DL-219)
        engine = engine.filtered(lambda line: line.cmc_origin == "revenue" or line._cmc_holds_destination(vals))
        if engine:
            engine.with_context(skip_analytic_sync=True, cmc_manual_entry=False).write(
                {"cmc_origin": "distribution", "cmc_rule_id": False, "cmc_forcing_id": False},
            )

    def _cmc_holds_destination(self, vals):
        """Whether the line, with `vals` written on it, is on an account of a destination plan (DL-032)."""
        self.ensure_one()
        ids = [account_id for fname in self._get_plan_fnames() if (account_id := vals.get(fname, self[fname].id))]
        # why sudo: see `_cmc_destination_plans`
        plans = {account.root_plan_id.id for account in self.env["account.analytic.account"].sudo().browse(ids)}
        return bool(plans & self.env["account.move.line"]._cmc_destination_plans(plans))

    def _inverse_analytic_distribution(self):
        # RN-125: the split of a line in Analytic Items copies it; only there the pieces take over what `copy` leaves out
        # why sudo: the origin is read for whoever splits the line
        origins = SplitOrigins((line.id, line.cmc_origin) for line in self.sudo())
        return super(AccountAnalyticLine, self.with_context(cmc_split=origins))._inverse_analytic_distribution()

    def copy_data(self, default=None):
        vals_list = super().copy_data(default)
        origins = self.env.context.get("cmc_split")
        if isinstance(origins, SplitOrigins):
            for line, vals in zip(self, vals_list, strict=True):
                vals["cmc_reference_date"] = line.cmc_reference_date
                if line.move_line_id:
                    # DL-221: the new piece is hand decided, unless it is a cost left without destination (RN-126)
                    origin = origins.get(line.id)
                    stays = origin in ENGINE_ORIGINS and origin != "revenue" and not line._cmc_holds_destination(vals)
                    vals["cmc_origin"] = origin if stays else "distribution"
        return vals_list

    # ------------------------------------------------------------------
    # manual override persistence (survives draft / re-post)
    # ------------------------------------------------------------------

    def _cmc_store_manual_classification(self):
        """Persist the manual classification per (journal item, cost center).

        Known edges, fixed on purpose: the override belongs to the journal item,
        so an item recreated in draft loses it (cascade); changing the center of
        a line leaves the record of the old center orphaned. Lines sharing the
        key (multi-plan distributions) share one classification: the last wins.
        """
        lines = self.filtered(lambda line: line.move_line_id and line.cmc_center_id)
        if not lines:
            return
        # why sudo: the controller classifying a cost line may have no access to
        # journal items; the stored fields are CMC-only metadata, never
        # accounting figures.
        Manual = self.env["cmc.manual.classification"].sudo().with_context(cmc_manual_kept=CMC_MANUAL_KEPT)
        existing = {
            (rec.move_line_id.id, rec.center_id.id): rec
            for rec in Manual.search([("move_line_id", "in", lines.move_line_id.ids)])
        }
        wanted = {}  # key -> vals, or None when the key must be forgotten
        for line in lines:
            wanted[(line.move_line_id.id, line.cmc_center_id.id)] = {
                "cmc_behavior": line.cmc_behavior or False,
                "cmc_directness": line.cmc_directness or False,
                "cmc_cost_element_id": line.cmc_cost_element_id.id,
            } if line.cmc_classified_manually else None
        stale = Manual
        updates = defaultdict(list)
        to_create = []
        for key, vals in wanted.items():
            record = existing.get(key)
            if vals is None:
                stale |= record or Manual
            elif record:
                updates[tuple(sorted(vals.items()))].append(record.id)
            else:
                to_create.append(dict(vals, move_line_id=key[0], center_id=key[1]))
        stale.unlink()
        for vals, ids in updates.items():
            Manual.browse(ids).write(dict(vals))
        if to_create:
            Manual.create(to_create)

    # ------------------------------------------------------------------
    # classification engine
    # ------------------------------------------------------------------

    @api.model
    def _cmc_bridge_profiles(self):
        """Declarative hook of the operational bridges (timesheet, MRP...).

        Each bridge appends one dict per kind of line it recognises:

        - ``key``: stable identifier, stored on the line it classifies;
        - ``match``: name of a line method returning True on a matching line;
        - ``element``: xmlid of the cost element to set, or False;
        - ``behavior`` / ``directness``: values to set, or False.

        The first matching profile wins. The engine owns everything else: it
        skips excluded and manually classified lines, fills only empty values,
        remembers the profile in ``cmc_bridge_source`` and withdraws that
        profile's values when the line no longer matches it.
        """
        return []

    def _cmc_auto_classify(self):
        """Fill-only auto-classification: restore any manual override persisted
        for its (journal item, center), apply the bridge profiles, derive the
        element from the financial account mapping and apply the first
        matching rule. Never touches manually classified or excluded lines;
        never creates new lines. One batched write for the whole set."""
        lines = self.filtered(lambda line: not (line.cmc_excluded or line.cmc_is_relocation))
        # a closed month is frozen (DL-007): its lines are skipped, without error
        lines = lines._cmc_open_lines()
        if not lines:
            return True
        Rule = self.env["cmc.classification.rule"]
        profiles = self._cmc_bridge_profiles()
        profile_by_key = {profile["key"]: profile for profile in profiles}
        # resolved once: _cmc_element_ref logs a missing element on every call
        element_by_profile = {}
        for profile in profiles:
            element = self._cmc_element_ref(profile["element"]) if profile["element"] else None
            element_by_profile[profile["key"]] = element.id if element else False
        # why sudo: read-only lookup of the stored CMC override; a warehouse or
        # shop-floor user posting a cost line has no read access to the
        # journal items it hangs from.
        manual_by_key = {
            (rec.move_line_id.id, rec.center_id.id): rec
            # why sudo: see above, the override is CMC metadata
            for rec in self.env["cmc.manual.classification"].sudo().search(
                [("move_line_id", "in", lines.move_line_id.ids)]
            )
        }
        # why sudo: read-only read of the dated account mapping, which any user posting a cost line must be able to
        # trigger. One search per company for the whole batch (never per line: the ORM prefetch would be lost)
        Mapping = self.env["cmc.account.mapping"].sudo()
        by_company = lines.sudo().grouped(lambda line: line.company_id or self.env.company)
        mappings_by_company = {
            company.id: Mapping._cmc_mappings_for(company, company_lines.general_account_id)
            for company, company_lines in by_company.items()
        }
        rules_by_company = {company.id: Rule._rules_for_company(company) for company in by_company}
        mapped_element_ids = {
            mapping.element_id.id for per_account in mappings_by_company.values() for items in per_account.values() for mapping in items
        }
        # the default imputation of the nature fills what the rules left (FS-0101 RF-BAS-005)
        # why sudo: natures are CdG configuration read by whoever posts a cost line
        natures = self.env["cmc.cost.element"].sudo().browse(list(
            mapped_element_ids | set(lines.cmc_cost_element_id.ids) | {rule.cmc_cost_element_id.id for rules in rules_by_company.values() for rule in rules}
            | {manual.cmc_cost_element_id.id for manual in manual_by_key.values()}
        ))
        directness_of = {element.id: element.cmc_default_directness for element in natures}
        # DL-222: an old rule or forcing may still hold one: the engine leaves it out, the rest applies, the posting goes on
        figurative = {element.id for element in natures if element.cmc_kind == "figurative"}
        # DL-054: the mapping of the reference date of the journal item (a late line: its effective month)
        reference = lines.move_line_id._cmc_reference_months()
        vals_by_line = []
        pending = []
        for line in lines:
            center = line.cmc_center_id  # non-stored compute: read once per line
            source = manual_by_key.get((line.move_line_id.id, center.id))
            if source is not None:
                if not line.cmc_classified_manually:
                    vals_by_line.append((line.id, {
                        "cmc_behavior": source.cmc_behavior or False,
                        "cmc_directness": source.cmc_directness or False,
                        "cmc_cost_element_id": source.cmc_cost_element_id.id,
                        "cmc_classified_manually": True,
                        "cmc_bridge_source": False,
                        "cmc_behavior_from_declaration": False,
                    }))
                    if source.cmc_cost_element_id.id in figurative:
                        # the nature of the account mapping instead, as if the forcing had none
                        mapping = Mapping._cmc_pick(
                            mappings_by_company[(line.company_id or self.env.company).id].get(line.general_account_id.id, ()),
                            reference[line.move_line_id.id][1],
                        )
                        vals_by_line[-1][1]["cmc_cost_element_id"] = mapping.element_id.id if mapping.outcome == "mapped" else False
                continue
            if line.cmc_classified_manually:
                continue
            current = {
                "cmc_behavior": line.cmc_behavior or False,
                "cmc_directness": line.cmc_directness or False,
                "cmc_cost_element_id": line.cmc_cost_element_id.id,
                "cmc_bridge_source": line.cmc_bridge_source or False,
                "cmc_behavior_from_declaration": line.cmc_behavior_from_declaration,
            }
            new = dict(current)
            profile = next((p for p in profiles if getattr(line, p["match"])()), None)
            owner, owned = self._cmc_parse_bridge_source(new["cmc_bridge_source"])
            if owner and (not profile or profile["key"] != owner):
                # withdraw only the fields the previous profile filled, and only
                # while they still hold its value
                previous = profile_by_key.get(owner)
                if previous:
                    profile_values = self._cmc_profile_values(previous, element_by_profile)
                    for fname in owned:
                        if new[fname] == profile_values[fname]:
                            new[fname] = BRIDGE_UNSET[fname]
                owner, owned = False, set()
            if profile:
                before = dict(new)
                self._cmc_fill(new, profile["behavior"], profile["directness"], element_by_profile[profile["key"]])
                owned |= {fname for fname in BRIDGE_UNSET if new[fname] != before[fname]}
                owner = profile["key"] if owned else False
            new["cmc_bridge_source"] = "%s:%s" % (owner, ",".join(sorted(owned))) if owner else False
            company = line.company_id or self.env.company
            # the nature is the mapping valid at the date of the journal item, and it prevails on the lines born from
            # one; the lines without a journal item keep what they have (fill-only)
            day = reference[line.move_line_id.id][1] if line.move_line_id else line.date
            mapping = Mapping._cmc_pick(mappings_by_company[company.id].get(line.general_account_id.id, ()), day)
            mapped_element = mapping.element_id.id if mapping.outcome == "mapped" else False
            if mapped_element and (line.move_line_id or not new["cmc_cost_element_id"]):
                new["cmc_cost_element_id"] = mapped_element
            rule = next(
                (r for r in rules_by_company[company.id] if r._matches(line, center=center)),
                False,
            )
            if rule:
                element_id = rule.cmc_cost_element_id.id
                if element_id in figurative and (line.general_account_id or line.move_line_id):
                    element_id = False
                self._cmc_fill(new, rule.cmc_behavior, rule.cmc_directness, element_id)
            self._cmc_fill(new, False, directness_of.get(new["cmc_cost_element_id"]), False)
            pending.append((line, company, center, day, current, new))
        # the behavior of the nature fills what nobody decided (FS-0102, AD-208): ONE lookup per company for the whole batch
        wanted = defaultdict(set)
        for _line, company, center, day, _current, new in pending:
            if new["cmc_cost_element_id"] and not new["cmc_behavior"]:
                wanted[company].add((new["cmc_cost_element_id"], center.id, day))
        # why sudo: the behaviors are CdG configuration read by whoever posts a cost line
        found = {key: behavior for company, keys in wanted.items() for key, behavior in self.env["cmc.cost.behavior"].sudo()._cmc_behaviors_for(company, keys).items()}
        for line, _company, center, day, current, new in pending:
            behavior = found.get((new["cmc_cost_element_id"], center.id, day)) if not new["cmc_behavior"] else None
            if behavior:
                new["cmc_behavior"] = behavior._cmc_line_behavior()
                new["cmc_behavior_from_declaration"] = True
            vals = {fname: value for fname, value in new.items() if value != current[fname]}
            if vals:
                vals_by_line.append((line.id, vals))
        lines._cmc_write_batched(vals_by_line)
        return True

    @api.model
    def _cmc_parse_bridge_source(self, source):
        """'key:field,field' -> (key, {fields}); (False, set()) when empty."""
        if not source:
            return False, set()
        key, _sep, fnames = source.partition(":")
        return key, {fname for fname in fnames.split(",") if fname in BRIDGE_UNSET}

    @api.model
    def _cmc_profile_values(self, profile, element_by_profile):
        return {
            "cmc_behavior": profile["behavior"],
            "cmc_directness": profile["directness"],
            "cmc_cost_element_id": element_by_profile[profile["key"]],
        }

    @api.model
    def _cmc_fill(self, values, behavior, directness, element_id):
        """Fill-only merge into ``values``. The bare 'indirect' default counts
        as unset, so a bridge or a rule can still set 'direct'."""
        if behavior and not values["cmc_behavior"]:
            values["cmc_behavior"] = behavior
        if directness and values["cmc_directness"] in (False, "indirect"):
            values["cmc_directness"] = directness
        if element_id and not values["cmc_cost_element_id"]:
            values["cmc_cost_element_id"] = element_id
