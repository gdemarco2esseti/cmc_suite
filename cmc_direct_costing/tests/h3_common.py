"""Lot H3 of spec 03 - shared fixture and CONTRACT of FS-0307 (decision document), FS-0306 (constrained mix), FS-0311 (replacement).

Source: specifiche-2026-12/03_direct_costing_cvr_decisioni.md. ``cmc.decision`` is extended in place; the contract of
``wp10_common`` stays valid (types, columns, outputs, lifecycle ``state`` draft / done of ``cmc.run.mixin``). Messages are
the English source; the Italian of the spec goes to ``i18n/it.po``.

1. DOCUMENT (FS-0307), on ``cmc.decision`` for every ``decision_type``
- inherits ``mail.thread`` (notification, log).
- ``number`` Char, assigned at create: DEC-YYYY-NNN, from ``ir.sequence``, one counter per company and per year of ``date``;
  unique per company; not copied; NULL allowed in the column (records older than the migration). ``name`` is the title.
- Inputs: ``center_id`` M2o analytic account / ``cost_object_id`` M2o cmc.cost.object (the object: one of the two),
  ``horizon_periods`` Integer (months), ``horizon_start`` Date, ``assumptions`` Text, ``alternative_ids``, ``entry_ids``,
  ``link_ids``. Editable while the document is a draft, even when the run is computed (the outcome is written after reading
  the figures): ``qualitative_aspects`` Text, ``proposed_alternative_id`` M2o cmc.decision.alternative.
- ``document_state`` Selection draft / evaluation / approved / rejected / archived, separate from ``state``.
- Workflow fields: ``document_state``, ``number``, ``snapshot`` (fields.Json), ``submitted_by_id``, ``submitted_on``,
  ``decided_by_id``, ``decided_on`` (Datetime), ``decided_reason``, ``approval_required`` Integer, ``approval_ids``,
  ``revision_of_id``. Written by the actions only: a write, a create carrying them, a ``default_`` context or a forged
  ``cmc_run_state`` context -> UserError, whoever the caller is (superuser included). They are declared in
  ``_cmc_output_fields`` (test_run_output_contract), but Reset must not clear ``number`` / ``revision_of_id``.
- ``cmc.decision.alternative`` (``alternative_ids``, ordered sequence, id): ``name``, ``sequence``, ``is_current`` readonly.
  «Current situation» is created with the decision (every type), is the only ``is_current`` and cannot be deleted alone.
  Stored figures, live (no Compute needed): ``benefits``, ``costs``, ``differential``, ``total_cost`` (all entries, cost -
  revenue), ``relevant_cost`` (relevant ones only), ``excluded_total`` (sunk + irrelevant).
  For the types whose figures come from the engine (all but generic and replace with flows) the ``differential`` of the
  other alternative is the header ``differential``.
- ``cmc.decision.entry`` (``entry_ids``): ``name``, ``entry_type`` cost (default) / revenue, ``element_id`` M2o
  cmc.cost.element, ``minimum_commitment`` Boolean (covered by a minimum contract), ``amount_ids`` ->
  ``cmc.decision.entry.amount`` (``entry_id``, ``alternative_id``, ``amount`` >= 0; one per pair; a missing one reads 0),
  ``proposed_classification`` readonly, ``classification`` editable (follows the proposal until changed),
  ``classification_reason``, ``is_reclassified``. One classification per entry, as in the table of §7.
  Keys: source_revenue, ceasing_cost, ceasing_revenue, source_cost, opportunity_cost, sunk, irrelevant.
  Proposal: sunk nature -> sunk; minimum commitment -> irrelevant; revenue that grows / falls / is equal -> source_revenue /
  ceasing_revenue / irrelevant; cost that some alternative raises and none lowers -> source_cost; else avoidable nature ->
  ceasing_cost, any other (no indication of avoidability included) -> irrelevant.
  Differential of an alternative = benefits (source revenue, ceasing cost) - costs (ceasing revenue, source cost, opportunity
  cost), each entry counting for its difference from the current situation.
  ValidationError: «Enter the reason for the reclassification.»; «A sunk cost is the same in every alternative: check the
  classification.»; same sentence with «An irrelevant cost ...» (otherwise totals and differential would disagree).
- Compute of a generic decision with entries writes the header ``differential`` / ``verdict`` of the best other alternative;
  without entries it reads ``line_ids`` as today.
- ``_cmc_excluded_items()`` -> [{"name", "classification", "amount"}]: what is shown and left out (amount of the current one).
- ``cmc.decision.link`` (``link_ids``): ``res_model``, ``res_id``. A linked run (cmc.run.mixin) of the same company is
  registered by Compute with ``_cmc_record_usage``: it must be computed and cannot be reopened while the decision stands.
- ``action_submit()`` (Controlling User): checks, computes the run when still draft, freezes ``snapshot``, sets
  ``approval_required`` (2 when the largest absolute differential >= company threshold, else 1), notifies the approvers
  of the company (refused when there is none). UserError: «At least two alternatives are needed.»; «Enter the proposed outcome and the qualitative
  aspects before submitting for evaluation.»; a missing object, horizon (replace: ``horizon_years``) or ``assumptions``
  is refused too, naming the field.
- ``snapshot``: {number, title, type, object, horizon, assumptions, qualitative_aspects, proposed_outcome, alternatives:
  [{name, is_current, benefits, costs, differential, total_cost, excluded_total}], entries: [{name, entry_type,
  classification, classification_reason, is_reclassified, amounts: [one per alternative, same order]}], excluded:
  [``_cmc_excluded_items``], links: [{name, res_model, res_id}]}.
- ``action_approve(reason)`` / ``action_reject(reason)``: group_cmc_decision_approver («Approve decisions»), checked inside (the ACL stays read-only), record
  rules of the company respected. Only in evaluation. «Enter the reason for the approval.» / «Enter the reason for the
  rejection.»; «Who prepared the decision cannot approve it.» (creator or submitter). ``approval_ids`` ->
  ``cmc.decision.approval`` (``user_id``, ``date``, ``reason``), engine rows; ``approval_label`` «1 of 2 approvals»; the second
  approval comes from another person. ``decided_*`` are filled at the last approval or at the rejection.
- ``action_back_to_draft()`` (Controlling User, from evaluation): clears snapshot and approvals, reopens the run.
- Locks: in evaluation «Decision in evaluation: bring it back to draft to change it.»; approved «Decision approved: create a
  revision.» on header, alternatives, entries, amounts, lines, links, flows, on ``action_reset_to_draft`` and (approved) on
  ``action_back_to_draft``.
- ``action_create_revision()`` (Controlling User, from approved or rejected) -> window action with ``res_id``: a new draft, new
  number, ``revision_of_id``; alternatives, entries and amounts copied, amounts and outcome pointing to the NEW alternatives.
  ``copy()`` copies the same way, without the link. ``action_archive_decision()`` (Controlling User): approved / rejected.
- ``cmc.decision.expost`` (``expost_ids``, Controlling Manager, approved decisions only): ``date_from``, ``date_to``,
  ``expected`` readonly (differential of the proposed alternative, prorated by months over ``horizon_periods``), ``actual``,
  ``variance`` = actual - expected, ``is_unfavorable``, ``comment`` (required when unfavorable: «Comment the unfavorable variance.»).
- Print ``cmc_direct_costing.action_report_cmc_decision`` (QWeb) and ``action_export_xlsx()`` (act_url) /
  ``_cmc_xlsx_content()`` (bytes): read the snapshot when there is one. The Direction runs both
  (no write access needed); both check the read access first, so another company gets the AccessError.
- ``res.company.cmc_decision_approval_threshold`` (default 100,000) and ``cmc_discount_rate`` (percent, 0 = none), in Settings.
- ``cmc.decision._cmc_migrate_documents()`` (called by the post-migrate): number, by date and id, and current situation for
  the records that have none; figures and ``state`` unchanged.
- The Responsible reads the decisions of the centers of his perimeter; the Direction reads all of the company, writes none.

2. MIX (FS-0306), ``decision_type`` mix
- ``mix_resource_ids`` -> ``cmc.decision.mix.resource``: ``name``, ``capacity_analysis_id`` M2o cmc.capacity.analysis,
  ``capacity`` (proposed = practical), ``capacity_practical`` never writable (the original), ``capacity_reason``. A capacity other than
  the practical one without reason -> ValidationError «Enter the reason for the capacity change.»; with it, logged in the
  chatter with both values. No analysis: typed freely.
- ``mix_consumption_ids`` -> ``cmc.decision.mix.consumption`` (``mix_line_id``, ``resource_id``, ``quantity`` >= 0, one per pair).
  A missing pair -> UserError «Missing consumption of <resource> for product <product>.»; a typed 0 is a value.
- Mix line: ``min_demand``, ``no_max_demand`` Boolean (default False: a typed ``max_demand`` of 0 still excludes the product).
- Header: ``revenue_cap`` Monetary (0 = none), ``integer_quantities`` Boolean. Without ``mix_resource_ids`` the header
  ``resource_available`` / ``resource_per_unit`` is the resource, as today; it may be 0 when there is a ``revenue_cap``.
- Compute maximises the contribution (throughput with that ``mix_ranking``) under every constraint; integers = true optimum.
  UserError: «The minimum demands require 720 of Machine hours against 600 available: no feasible mix.»; unlimited result.
- ``mix_result_ids``: as today; new ``ranking_value`` (digits 16,4), the ratio of the ranking with one constraint: MC per unit
  of resource, or MC / price with a revenue cap only.
- ``mix_resource_result_ids`` -> ``cmc.decision.mix.resource.result`` (engine rows): ``kind`` resource / revenue,
  ``resource_id``, ``capacity``, ``used_qty``, ``saturation`` (percent, digits 16,2), ``shadow_price`` (digits 16,4), always of the continuous
  optimum.
- Outputs: ``mix_pct_mc`` / ``mix_pct_gain`` (program ranked by MC% and gain of the optimum over it), ``mix_single_mc`` /
  ``mix_single_gain`` (best program ranked on one constraint), ``mix_note`` Text («With several constraints a ranking on one
  ratio does not guarantee the optimum.»; «Product X has a negative contribution margin: made for the minimum demand only.»).

3. REPLACEMENT (FS-0311), ``decision_type`` replace with ``flow_ids`` (without flows it reads ``line_ids`` as today)
- Inputs: ``horizon_years`` Integer, ``flow_timing`` end (default) / mid, ``book_value`` Monetary, ``discount_rate`` (percent;
  not given -> the company rate; 0 = no rate). ``alternative.horizon_years`` Integer (0 = the header one).
- ``flow_ids`` -> ``cmc.decision.flow``: ``alternative_id``, ``year`` (0 = today), ``kind`` investment / operating_cost /
  maintenance / other_cost (outflows), salvage / revenue / residual_value (inflows), ``amount`` >= 0, ``element_id``,
  ``relevant`` readonly: revenue equal in the alternatives year by year is shown and excluded.
- The net book value is never a flow: a sunk nature, or a year-0 cost other than the investment equal to ``book_value`` ->
  ValidationError «The net book value is a sunk cost: it is already recorded as an excluded item.»
  It is in ``_cmc_excluded_items()`` as «Net book value»; ``disposal_loss`` = book value - salvage, information only.
- Compute: header totals keep the profit sign (keep -1,600, replace -1,480), ``differential`` undiscounted; ``has_npv``, ``npv``,
  ``has_irr`` / ``irr`` (percent) = indifference rate, the one with NPV 0 under the same timing, ``irr_note`` «... not defined
  ...» without a change of sign; ``cash_flow_result_ids`` = differential per year. Mid-year: year t >= 1 at t - 0.5.
  ``verdict`` by the NPV when there is a rate, else by the undiscounted result. ``npv_note`` «Enter a rate for the NPV.».
  ``method_statement`` Char «Rate 10% (company default) · end-of-year flows · taxes not considered».
  Warning: «The alternatives cover different horizons: align the lives or add the residual value at the end of the
  horizon.» unless the longer one has a ``residual_value``; a flow after the horizon of its alternative.
  Different horizons are a warning (``horizon_note``), as in §7.2 of the spec: the figures are computed on the flows typed.
- ``cmc_npv_curve(rates)`` -> [{"rate", "npv"}], public and read-only: the Direction reads it.
"""

from datetime import date

from odoo import Command
from odoo.tests.common import TransactionCase, new_test_user

DAY = date(2027, 1, 10)
YEAR_FROM, YEAR_TO = date(2027, 1, 1), date(2027, 12, 31)
QUERY_TOLERANCE = 10

APPROVER = "cmc_direct_costing.group_cmc_decision_approver"
CURRENT = "Current situation"
APPROVED_MSG = "Decision approved: create a revision"
EVALUATION_MSG = "Decision in evaluation: bring it back to draft to change it"
PREPARER_MSG = "Who prepared the decision cannot approve it"


class H3Case(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        currency = cls.env.ref("base.EUR")
        currency.active = True
        # a fresh company: numbers start from 001 and no setting of the database leaks in
        cls.company, cls.company_b = cls.env["res.company"].create(
            [{"name": "H3 Alfa", "currency_id": currency.id}, {"name": "H3 Beta", "currency_id": currency.id}]
        )
        cls.env.user.company_ids = [Command.link(cls.company.id), Command.link(cls.company_b.id)]
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda plan: plan._column_name() == "account_id"
        )[:1]
        cls.workshop = cls._center("H3 Workshop")
        cls.paint = cls._center("H3 Paint")
        cls.el_technicians = cls._element("Technician wages", "H3TW", cmc_avoidable=True)
        cls.el_supervision = cls._element("Supervision", "H3SV")
        cls.el_sunk = cls._element("Book value", "H3BV", cmc_sunk=True)

        cls.analyst = cls._user("h3_analyst", "cmc_base.group_cmc_user")
        cls.controller = cls._user("h3_controller", "cmc_base.group_cmc_manager")
        cls.direction = cls._user("h3_direction", APPROVER)
        cls.direction_2 = cls._user("h3_direction_2", APPROVER)
        cls.responsible = cls._user("h3_responsible", "cmc_base.group_cmc_responsible")
        cls.outsider = cls._user("h3_outsider")
        cls.direction_b = cls._user("h3_direction_b", APPROVER, company=cls.company_b)
        cls.analyst_b = cls._user("h3_analyst_b", "cmc_base.group_cmc_user", company=cls.company_b)
        cls.workshop.cmc_manager_id = cls.responsible
        cls.env["account.analytic.line"].create({
            "name": "H3 cost", "account_id": cls.workshop.id, "amount": -900, "date": date(2026, 12, 10), "company_id": cls.company.id,
        })

    # ---- records -----------------------------------------------------------------------

    @classmethod
    def _center(cls, name, company=None):
        return cls.env["account.analytic.account"].create(
            {"name": name, "plan_id": cls.plan.id, "cmc_center_type": "final", "company_id": (company or cls.company).id}
        )

    @classmethod
    def _element(cls, name, code, **vals):
        return cls.env["cmc.cost.element"].create({"name": name, "code": code, "company_id": cls.company.id, **vals})

    @classmethod
    def _user(cls, login, *groups, company=None):
        company = company or cls.company
        return new_test_user(
            cls.env, login=login, name=login, groups=",".join(["base.group_user", *groups]),
            company_id=company.id, company_ids=[Command.set(company.ids)],
        )

    def _as(self, user, records):
        """`records` as `user` in his own company, never superuser."""
        context = dict(self.env.context, allowed_company_ids=user.company_id.ids)
        return records.with_env(self.env(user=user.id, context=context, su=False))

    def _run(self, company=None):
        """A run another decision can link: the closing of the month, not computed."""
        company = company or self.company
        return self.env["cmc.closing.run"].with_context(allowed_company_ids=company.ids).create({
            "name": "H3 closing", "company_id": company.id, "date_from": date(2026, 12, 1), "date_to": date(2026, 12, 31), "method": "direct",
        })

    # ---- decisions ---------------------------------------------------------------------

    def _decision(self, decision_type="generic", user=None, alternatives=("Outsource",), **vals):
        """A draft of the Analyst with «Current situation» and the given alternatives."""
        decision = self._as(user or self.analyst, self.env["cmc.decision"]).create({
            "name": "H3 %s" % decision_type, "decision_type": decision_type, "date": DAY, "company_id": self.company.id,
            "center_id": self.workshop.id, "horizon_periods": 12, "horizon_start": YEAR_FROM,
            "assumptions": "2,400 hours a year of alternator work", **vals,
        })
        for name in alternatives:
            self._alternative(decision, name)
        return decision

    def _alternative(self, decision, name, **vals):
        return decision.env["cmc.decision.alternative"].create({"decision_id": decision.id, "name": name, "sequence": 20, **vals})

    def _current(self, decision):
        return decision.alternative_ids.filtered("is_current")

    def _other(self, decision):
        return (decision.alternative_ids - self._current(decision))[:1]

    def _entry(self, decision, name, amounts, element=None, **vals):
        """An entry with one amount per alternative, in the order of the alternatives (current first)."""
        alternatives = self._current(decision) | (decision.alternative_ids - self._current(decision))
        return decision.env["cmc.decision.entry"].create({
            "decision_id": decision.id, "name": name, "element_id": element.id if element else False,
            "amount_ids": [
                Command.create({"alternative_id": alternative.id, "amount": amount})
                for alternative, amount in zip(alternatives, amounts, strict=True)
            ],
            **vals,
        })

    def _vans(self, **vals):
        """§7: overhaul of the alternators in house or outside, differential -4,000."""
        decision = self._decision(name="Outsource the alternator overhaul", **vals)
        self._entry(decision, "Technician wages, 1,600 h", [16000, 0], self.el_technicians)
        self._entry(decision, "Technician wages, 800 h", [8000, 8000], self.el_technicians, minimum_commitment=True)
        self._entry(decision, "Supervisor", [35000, 35000], self.el_supervision)
        self._entry(decision, "External service", [0, 20000])
        return decision

    def _gain(self, amount, **vals):
        """A decision whose alternative is worth `amount` (new revenue, or new cost when negative)."""
        decision = self._decision(**vals)
        self._entry(decision, "Effect", [0, abs(amount)], entry_type="revenue" if amount > 0 else "cost")
        return decision

    def _complete(self, decision, outcome=None):
        decision.write({
            "qualitative_aspects": "Dependence on a single supplier",
            "proposed_alternative_id": (outcome or self._current(decision)).id,
        })
        return decision

    def _submitted(self, decision=None, outcome=None):
        decision = self._complete(decision or self._vans(), outcome)
        decision.action_submit()
        return decision

    def _approved(self, decision=None, outcome=None):
        decision = self._submitted(decision, outcome)
        self._as(self.direction, decision).action_approve("external cost above the saving")
        return decision

    # ---- assertions --------------------------------------------------------------------

    def _queries(self, func):
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        func()
        self.env.flush_all()
        return self.cr.sql_log_count - start

    def _assert_flat(self, small, big):
        """`big` costs the queries of `small` (a constant tolerance apart): nothing is read or written per line."""
        budget = self._queries(small) + QUERY_TOLERANCE
        self.assertLessEqual(self._queries(big), budget)
