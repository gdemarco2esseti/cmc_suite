"""Lot H6 of spec 03 - shared fixture and CONTRACT of FS-0308 (drop), FS-0309 (make or buy), FS-0310 (special order, price).

Source: specifiche-2026-12/03_direct_costing_cvr_decisioni.md. ``cmc.decision`` is extended in place: the contracts of ``wp10_common``,
``test_acc_fs0310``, ``h1_common`` (margin run) and ``h3_common`` (document) stay valid. Messages are the English source; the
Italian of the spec goes to ``i18n/it.po`` (one test per FS reads it). Numbers in a message follow the language of the user.

1. PROPOSAL, common to drop_line / make_or_buy / special_order
- ``action_propose_entries()`` (Controlling User, draft only) fills alternatives and entries from the source and the inputs. The
  other alternative is created when there is only «Current situation» («Eliminate», «Buy», «Accept the order»); a single one
  already there is used, whatever its name.
- ``cmc.decision.entry.is_proposed`` Boolean, readonly. Proposed entries are rewritten by the next proposal and by nothing else: the
  inputs are the only source. Once there are proposed entries, a change of one of them, or a typed entry next to them ->
  UserError «The entries come from the inputs of the decision: change the inputs.». A proposal on a decision with typed
  entries -> UserError, nothing deleted. The classification of a proposed entry IS its proposal (``is_reclassified`` False).
  An entry whose amounts are all zero is not created.
- ``action_compute()`` proposes again before computing when the decision was proposed or has ``drop_object_ids`` / ``unit_cost_ids``.
  Any other decision of these types reads ``line_ids`` / the header exactly as today. Entries survive Reset, outputs do not.
- Invariant: for the other alternative ``benefits`` - ``costs`` = ``differential`` = header ``differential`` = difference of the
  ``total_cost`` = difference of the ``relevant_cost``. Sign as today: alternative - current.
- The object of the document (mandatory at the submission) may also be ``product_id`` or ``drop_object_ids``: no center needed.
- New input rows use ``cmc.run.line.mixin``, have ``company_id`` (company rule), the ACL of ``cmc.decision.line`` (Direction reads) and
  the locks of ``h3_common``. ``margin_run_id`` M2o cmc.margin.run: same company; Compute records its usage (a run not computed ->
  UserError «... is not computed», a run read by a computed decision cannot be reopened).
- ``snapshot["results"]``: {name of the output: value} of the outputs of the type; the print shows them, from the snapshot.
- ``source_warning`` Char, output of the proposal: «The source run is not confirmed.», else False.

2. DROP (FS-0308), ``decision_type`` drop_line
- Inputs: ``margin_run_id``, ``drop_dimension`` Selection (object types of cmc.cost.object.type), ``drop_object_ids`` ->
  ``cmc.decision.drop.object`` (``res_model``, ``res_id``; ``name`` readonly, frozen by the proposal; one row per object: ValidationError).
  cmc.cost.object is not used: it has neither families nor channels.
- ``drop_cost_ids`` -> ``cmc.decision.drop.cost``: ``object_id`` (drop object), ``source_key`` Char, ``name``, ``kind`` specific (default) / common,
  ``amount``, ``avoidable_amount`` (default 0), ``avoidable_reason``, ``idle_amount`` = amount - avoidable of a specific row.
  The specific rows are written by the proposal (typing one, or its ``amount`` -> UserError); a new proposal keeps what was
  declared avoidable, by object and ``source_key``. A common row is typed. ValidationError:
  «The avoidable costs (130,000) cannot exceed the specific fixed costs of the object (119,000).» (no decimals when whole),
  «Enter the reason for the avoidable costs.», «An avoidable common cost needs a reason.», a negative avoidable amount.
- ``drop_effect_ids`` -> ``cmc.decision.drop.effect``: ``name``, ``effect_type`` lost / gained, ``amount`` >= 0 (contribution margin).
  An empty or blank name -> ValidationError «Describe the induced effect.».
- Hooks, overridden by cmc_profitability:
  ``_cmc_drop_figures()`` -> {"company": {"cm1", "result"}, "objects": {res_id: {"revenue", "variable", "fixed": [{"key", "name", "amount"}]}}}.
  Here: ``margin_run_id._cmc_object_figures``; one fixed row, key "specific" = specific + specific_2 + specific_3; result of the
  company = ``result`` of the run (common and unclassified costs included), cm1 = revenue_total - variable_total.
  ``_cmc_drop_cautions()`` -> [{"name", "label"}] (label already translated); here [].
- ``caution_warning`` Text, output of the proposal: «Customer marked "new": evaluate the life cycle before dropping it.», one line per
  caution; ``caution_reason`` Text, editable while the document is a draft like the outcome. A caution without it stops the
  submission: UserError «Enter the reason for dropping an object marked with a caution.».
- Entries per object: revenue -> ceasing_revenue; variable -> ceasing_cost; avoidable part -> ceasing_cost; the rest -> irrelevant.
  Effects: a revenue entry, lost -> ceasing_revenue, gained -> source_revenue. Common row: only as the avoidable part and the rest.
- Outputs of Compute: ``lost_margin`` (1st CM), ``induced_total`` (gained - lost), ``idle_capacity_cost`` (sum of ``idle_amount``),
  ``result_with``, ``result_without`` = result_with + differential. ``verdict`` alternative only when the differential > 0;
  ``verdict_label`` starts with «Eliminate» / «Keep».
- ``_cmc_with_without()`` -> [{"key", "with", "without"}], keys cm1, fixed, result (cm1 - fixed = result in both columns; the induced
  effects are in cm1). Read-only, the Direction reads it.
- ``cmc.margin.statement.action_cmc_evaluate_drop(column_keys)`` (Controlling User): list of columns «<dimension>-<id>» -> act_window with
  ``res_id`` of a new decision, already proposed. The group column and id 0 -> UserError.

3. MAKE OR BUY (FS-0309); current = make, alternative = buy, so a negative differential is in favour of make
- Inputs: ``product_id``, ``volume``, ``buy_price_unit``, ``opportunity_cost`` (as today) and ``reference_qty`` Float: the volume the unit
  costs were measured at. Not given (or 0) at create -> ``volume``; it does not follow a later change of the volume.
- ``unit_cost_ids`` -> ``cmc.decision.unit.cost``: ``name``, ``element_id``, ``side`` make (default) / buy, ``cost_behavior`` variable / fixed (default
  variable), ``unit_cost`` >= 0, ``avoidable`` (from the nature, editable; no indication = False). Period amount: variable = unit cost x
  volume, fixed = unit cost x reference_qty. A buy row (transport, incoming inspection) is variable, else ValidationError.
- ``_cmc_component_costs()`` -> [vals of ``unit_cost_ids``], hook of the modules that know the cost of a product (standard, full costing); here
  []. The proposal calls it only when no make row was typed. Still no make row -> UserError «Enter the internal costs of the component.».
- Entries: variable and avoidable fixed -> ceasing_cost, other fixed -> irrelevant, purchase and its extra costs -> source_cost, opportunity
  cost -> opportunity_cost, on the make side.
- Outputs: ``current_total`` / ``alternative_total`` (minus all the costs of each side, irrelevant included); ``make_unit_cost`` /
  ``buy_unit_cost`` = relevant cost / volume; ``indifference_qty`` = (avoidable fixed + opportunity) / (price + extra - variable), rounded UP
  to the unit (the opportunity cost stays in, RN-001: verdict and quantity never disagree); ``indifference_note`` Char:
  «The external price does not exceed the internal variable cost: buying is cheaper at any volume.» (``has_indifference`` False),
  «Making is cheaper at any volume.» (quantity 0), else False.
- ``cmc_cost_lines(quantities)`` -> [{"quantity", "make", "buy"}], public and read-only: the two straight lines of the chart.
- ``capacity_analysis_id`` M2o cmc.capacity.analysis (same company), ``capacity_per_unit`` Float default 1 (driver units per unit of product).
  ``capacity_warning`` Char, output: «The quantity requires 500 h beyond the practical capacity: add the costs of the additional
  capacity.», volume x capacity_per_unit against ``capacity_practical``.
- ``product.product.action_cmc_make_or_buy()`` -> act_window on a new decision, ``context`` a dict with ``default_product_id`` and
  ``default_decision_type``, nothing created; ``action_cmc_decisions()`` -> act_window whose domain gives the approved decisions of the product.

4. SPECIAL ORDER AND PRICE (FS-0310); every input and output of ``test_acc_fs0310`` stays
- New inputs: ``product_id``, ``partner_id``, ``margin_run_id``, ``capacity_analysis_id``, ``capacity_per_unit``, ``period_revenue`` (revenue of the month,
  this order included). The proposal fills what is EMPTY and never replaces a typed value: ``variable_unit`` and ``displaced_mc_unit``
  from the margin run (variable and 1st CM per unit of the product), ``capacity_qty`` / ``committed_qty`` = practical / actual capacity
  divided by ``capacity_per_unit``, ``markup_pct`` from ``product.category.cmc_target_markup_pct`` (company dependent; empty -> parent).
- ``_cmc_full_cost_unit()`` -> float, hook of the full costing (0 = not available); here 0.0. Fills an empty ``full_cost_unit``.
- Entries: order revenue -> source_revenue; variable cost and dedicated fixed costs -> source_cost; displaced sales -> opportunity_cost.
- ``price_advice`` Selection, output: accept (differential > 0 and price > variable cost), reject (price <= variable cost), reprice (the rest:
  «Reject or reprice»). ``verdict`` / ``verdict_label`` unchanged.
- ``price_warning`` wording: «The price covers the relevant costs but not the full cost: acceptable only as an incremental order, not as a list
  price.»; «The offered price (29.00) does not cover the variable cost (30.00): every unit sold reduces the profit.».
- ``_cmc_price_levels()`` -> [{"key", "price", "available"}], keys min, offered, full, target in this order; not available: price False, printed
  «Not available». Read-only, the Direction reads it.
- ``res.company.cmc_below_full_cost_threshold`` Float, percent, default 10, in Settings.
- ``below_cost_share`` (percent, digits 16,2) and ``below_cost_warning`` Char, written by the submission, cleared by the return to draft:
  (accepted below the full cost + this order) / ``period_revenue``. Accepted = special orders of the company, same month of
  ``date``, approved (archived afterwards too) with the other alternative as outcome, full cost available and price below
  it; an order revised by another approved one, or by the one being submitted, does not count twice. This order counts under
  the same conditions. No ``period_revenue`` -> 0 and no warning. Share > threshold (strictly): the Controllers of the company are
  notified «The sales below the full cost reach 12% of the revenue of the period (threshold 10%).»; it does not block.
"""

from datetime import date

from odoo import Command

from .h3_common import H3Case

REPORT = "cmc_direct_costing.action_report_cmc_decision"
LOCKED_MSG = "The entries come from the inputs of the decision"

# product: (quantity, revenue, variable, specific fixed) - FS-0308 §7, profit 108,000
CINQUINI = {"A": (1000, 500000, 270000, 156000), "B": (1000, 300000, 202000, 119000), "C": (1000, 400000, 220000, 125000)}


class H6Case(H3Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        approver = cls.env.ref("cmc_direct_costing.group_cmc_decision_approver")
        (cls.direction | cls.direction_2).group_ids |= approver
        cls.reader = cls._user("h6_reader", "cmc_base.group_cmc_direction")
        cls.controller_b = cls._user("h6_controller_b", "cmc_base.group_cmc_manager", company=cls.company_b)
        cls.el_variable = cls._element("Variable costs", "H6VC", cmc_variable_destination="industrial")
        cls.el_specific = cls._element("Specific fixed costs", "H6SF", cmc_specificity="object")
        cls.el_family = cls._element("Line manager", "H6LM", cmc_specificity="level_2")
        cls.el_common = cls._element("Head office", "H6HO", cmc_specificity="common")
        cls.family_1, cls.family_2 = cls.env["product.category"].create([{"name": "H6 F1"}, {"name": "H6 F2"}])
        cls.products = {
            code: cls.env["product.product"].create({"name": "H6 %s" % code, "categ_id": family.id, "company_id": cls.company.id})
            for code, family in (("A", cls.family_1), ("B", cls.family_1), ("C", cls.family_2), ("P1", cls.family_2), ("X", cls.family_2))
        }

    # ---- source: a real margin run -----------------------------------------------------

    def _line(self, day, amount, **vals):
        """Sign of the analytic accounting: a cost is negative."""
        return {
            "name": "H6 line", "company_id": self.company.id, "account_id": self.workshop.id, "date": day, "amount": amount, **vals,
        }

    def _cost_line(self, day, amount, element, behavior="fixed", **vals):
        return self._line(day, -amount, cmc_cost_element_id=element.id, cmc_behavior=behavior, **vals)

    def _object_lines(self, day, key, record, figures):
        quantity, revenue, variable, specific = figures
        keys = {key: record.id}
        return [
            self._line(day, revenue, unit_amount=quantity, **keys),
            self._cost_line(day, variable, self.el_variable, "variable", **keys),
            self._cost_line(day, specific, self.el_specific, **keys),
        ]

    def _scheme(self, company=None):
        return self.env["cmc.margin.scheme"].search(
            [("company_id", "=", (company or self.company).id), ("scheme_type", "=", "evolved")], limit=1,
        )

    def _margin_run(self, vals_list, month=11, scheme=None, compute=True):
        """The run of a month of 2026 (not December: the fixture of H3 has a cost there) over the given lines."""
        self.env["account.analytic.line"].create(vals_list)
        run = self._as(self.analyst, self.env["cmc.margin.run"]).create({
            "name": "H6 2026-%02d" % month, "company_id": self.company.id, "scheme_id": (scheme or self._scheme()).id,
            "date_from": date(2026, month, 1), "date_to": date(2026, month, 28),
        })
        if compute:
            run.action_compute()
        return run

    def _cinquini(self, month=11, fixed_b=119000, extra=(), **kwargs):
        """FS-0308 §7: A, B, C; `extra` = lines built by `_cost_line`."""
        day = date(2026, month, 10)
        lines = list(extra)
        for code, (quantity, revenue, variable, specific) in CINQUINI.items():
            figures = (quantity, revenue, variable, fixed_b if code == "B" else specific)
            lines += self._object_lines(day, "product_id", self.products[code], figures)
        return self._margin_run(lines, month=month, **kwargs)

    # ---- decisions ---------------------------------------------------------------------

    def _drop(self, run, records, dimension="product", avoidable=None, propose=True, **vals):
        """Drop of `records`; `avoidable` = amount declared on every specific row."""
        decision = self._decision(
            "drop_line", alternatives=(), center_id=False, margin_run_id=run.id if run else False, drop_dimension=dimension,
            drop_object_ids=[Command.create({"res_model": record._name, "res_id": record.id}) for record in records], **vals,
        )
        if propose:
            decision.action_propose_entries()
        if avoidable is not None:
            self._declare(decision, avoidable)
        return decision

    def _declare(self, decision, amount, user=None, reason="Contracts that can be ended"):
        rows = decision.drop_cost_ids.filtered(lambda row: row.kind == "specific")
        self._as(user or self.controller, rows).write({"avoidable_amount": amount, "avoidable_reason": reason})

    def _computed(self, decision):
        """Compute, reopening the run first when needed: what a user does after changing an input."""
        if decision.state == "done":
            decision.action_reset_to_draft()
        decision.action_compute()
        return decision

    def _capacity(self, practical, actual, company=None, center=None):
        company = company or self.company
        return self.env["cmc.capacity.analysis"].with_context(allowed_company_ids=company.ids).create({
            "center_id": (center or self.workshop).id, "company_id": company.id, "date_from": date(2027, 1, 1), "date_to": date(2027, 1, 31),
            "capacity_theoretical": practical * 2, "practical_method": "manual", "capacity_practical": practical, "capacity_actual": actual,
        })

    # ---- reading -----------------------------------------------------------------------

    def _rows(self, decision):
        """[(classification, current, other)] of the entries, sorted."""
        current, other = self._current(decision), self._other(decision)
        rows = []
        for entry in decision.entry_ids:
            amounts = {cell.alternative_id: cell.amount for cell in entry.amount_ids}
            rows.append((entry.classification, amounts.get(current, 0.0), amounts.get(other, 0.0)))
        return sorted(rows)

    def _text(self, decision, user=None):
        content = self._as(user or self.direction, self.env["ir.actions.report"])._render_qweb_html(REPORT, decision.ids)[0]
        return " ".join(content.decode().split())

    def _italian(self, records):
        self.env["res.lang"]._activate_lang("it_IT")
        return records.with_context(lang="it_IT")

    def _hook(self, name, value):
        """What another module of the suite returns through a hook of the decision."""
        self.patch(self.registry["cmc.decision"], name, lambda decision: value)

    # ---- assertions --------------------------------------------------------------------

    def _assert_document(self, decision):
        """The invariant of §1 of the contract: entries, totals and header tell the same difference."""
        current, other = self._current(decision), self._other(decision)
        self.assertEqual(len(decision.alternative_ids), 2)
        self.assertTrue(decision.entry_ids)
        self.assertTrue(all(decision.entry_ids.mapped("is_proposed")))
        self.assertFalse(any(decision.entry_ids.mapped("is_reclassified")))
        for label, figure in {
            "alternative": other.differential,
            "classified entries": other.benefits - other.costs,
            "totals": current.total_cost - other.total_cost,
            "relevant": current.relevant_cost - other.relevant_cost,
        }.items():
            with self.subTest(label):
                self.assertAlmostEqual(figure, decision.differential, places=2)

    def _assert_refused(self, exception, text, call):
        with self.assertRaises(exception) as caught:
            call()
        self.assertIn(text, str(caught.exception))
