# Lot E8 contract — FS-0109 figurative costs, statement row J, QC-14 (21/12/2026)

Fixed by the test-writer. Tests: `cmc_account/tests/test_e8_*.py` (common `e8_common.py`), `cmc_suite/tests/test_e8_full_costing.py`.
AD-207. Not E8: Budget version (FS-0109 §7.2 last row, the budget lines live in cmc_budget); what the neutralized natures do in
the economic-technical level (open question §15, commercialista); EVA/WACC (§12).

## 1. Setting `cmc.figurative.setting` (cmc_account, `_check_company_auto`)
`company_id` (req, default env.company, index), `active` (default True), `figurative_type` Selection `interest` "Interest on own
capital" / `rent` "Figurative rent" / `owner_compensation` "Owner compensation" (req), `element_id` M2o `cmc.cost.element` (req,
check_company), `center_id` M2o `account.analytic.account` (req, check_company), `date_from` (req), `date_to`, `currency_id` related.
Interest: `equity_source` Selection `manual` "Manual" / `balance` "Equity balance at the start of the fiscal year" (default manual),
`equity_amount` Monetary, `rate` Float (percent: 4.0 = 4 %), `rate_note` Char. Rent: `property_name`, `monthly_rent` Monetary,
`property_owned` Boolean, `neutralized_element_ids` M2m `cmc.cost.element`, `owned_property_warning` Char (compute, not stored).
Compensation: `partner_id` M2o `res.partner`, `market_compensation` Monetary, `compensation_account_ids` M2m `account.account`.
- ValidationError: element not `cmc_kind = figurative` → "The nature of a figurative cost must be a figurative nature.";
  interest with a rate and no note → "Indicate where the annual rate of the figurative interest comes from." (rate 0 saves: AC-06).
- `owned_property_warning` (AC-11, never blocks): rent + owned + no neutralized nature → exactly "The property belongs to the company:
  its depreciation and costs are already in the general ledger. Indicate the natures/assets to neutralize in the economic-technical
  configuration, or the figurative rent will count them twice"; otherwise False.
- ACL: `group_cmc_user` 1,0,0,0; `group_cmc_manager` 1,1,1,1. **Global** rule `company_id in company_ids`. Menu Controlling →
  Configuration → Figurative Costs.
- Starter plan (cmc_base `STARTER_PLAN`) gains `N.FIG.03` "Figurative owner compensation" (figurative); it_IT terms of §6.

## 2. Generator `cmc.figurative.setting._cmc_generate(company, month)` → `{"lines": analytic lines, "warnings": [str]}`
- Month = the month of `month`. Closed Actual month → `cmc.control.period._cmc_check_open(company, [month], recompute=True)` error
  ("The period of October 2026 is closed for version Actual…"), nothing written (I1).
- Settings: active, of the company, `date_from <= month end` and (`date_to` empty or `>= month start`). Full month, no proration.
- All-or-nothing: interest without rate → UserError "Indicate the annual rate of the figurative interest", no line deleted or created.
- Replaces: deletes the lines of the month of the company with `cmc_figurative_setting_id` (any setting, archived included) and
  creates one line per setting (zero included: the trace QC-14 reads). Batched: query count independent of settings and ledger.
- Line: `account_id`/plan column of `center_id`, `amount` = −cost rounded to the cent, `date` = last day of the month, `company_id`,
  `cmc_cost_element_id`, `cmc_figurative_setting_id`, `general_account_id` False, `cmc_behavior` "fixed", `cmc_directness` "indirect",
  `cmc_is_relocation` **False** (else the responsibility report would count it through the relocation branch).
- One line per setting and date (unique index); the warnings of the run at close are added to `check_summary` (DL-223).
- Interest = equity × rate / 100 / 12. Equity `balance` = −Σ balance of posted items of the company dated before
  `company.compute_fiscalyear_dates(month)["date_from"]` on accounts of type `equity`, `equity_unaffected`, income and
  expense (DL-223: earlier results not yet closed count, as in the balance sheet). Equity < 0 → 0.00 + warning
  "The reference equity is negative: no figurative interest"; equity 0 → 0.00 + "The reference equity is zero: no figurative
  interest" (DL-223). Two interest settings in the month → warning, not a block (DL-223).
- Compensation = max(0, market − registered); registered = posted items on `compensation_account_ids` counted in the control
  month (`cmc_month`; accrued items by their quota of the month), for the exact partner when it is a contact, else for the
  commercial partner; items without partner → warning (DL-223). Registered > market → 0.00 + warning "The registered
  compensation (%(registered)s) exceeds the market value (%(market)s): no figurative compensation"
  (`formatLang(env, x, digits=2)` → "7,000.00").
- Rent = `monthly_rent`.

## 3. Lock, period action, close
- `account.analytic.line.cmc_figurative_setting_id` M2o (index btree_not_null, ondelete restrict, copy False, readonly), in
  `_cmc_relocation_link_fields()`; `_cmc_check_relocation_lock` also refuses write/unlink of any line with the link (no env.su
  bypass): "Lines posted by a run change only by computing or resetting it." The generator writes under `CMC_RUN_STATE`.
- `cmc.control.period.action_cmc_generate_figurative()`: gate `group_cmc_user` and company in `env.companies` else AccessError;
  version → UserError; generates in sudo; returns `display_notification`, `params.message` = total + the warnings.
- cmc_account `_cmc_close_gate` override: generate the month (sudo) **before** `super()` (the checks). A generator error refuses the close.

## 4. AD-207 cost base and readers
- cmc_base `account.analytic.line._cmc_figurative_domain()` = `cmc_cost_element_id.cmc_kind = figurative`. Every
  `_cmc_cost_base_domain` (cmc_base, cmc_account — which does not call super — cmc_hr_timesheet via super) `& ~figurative`;
  `_cmc_revenue_excluded_domain` `| figurative` (never revenue). So `_cmc_cost_groups`, pools, closing, valuation never see them.
- `account.analytic.line._cmc_configuration_totals(company, date_from, date_to)` (cmc_account) → `{"full": Σ cost base, "figurative":
  Σ figurative lines not excluded, "economic": full + figurative}`, cost positive; gate as `_cmc_reader_scope`; one read each.
- Responsibility: `res.company.cmc_figurative_in_responsibility` Boolean default False (cmc_base, + settings related);
  `_cmc_center_figures` adds the figurative lines to `is_cost` only when on.
- Statement: J unchanged (reads by nature); OTHER keeps `~figurative`; K = G + H + J + OTHER.

## 5. Full costing (cmc_full_costing)
- `_figurative_costs` adds to the indirect pool the figurative analytic lines of the run company and window (one sudo `_read_group`).
- `cmc.costing.run.figurative_overlap_warning` Char (compute, not stored): a legacy `cmc.figurative.cost` overlapping the window whose
  nature has figurative lines in the window → "The nature %(nature)s has both a figurative cost and figurative lines in the period:
  it is counted twice" (nature = display name; several joined by newline).

## 6. QC-14 (cmc_account)
`"QC-14": {"name": "Figurative costs active but not computed", "severity": "warning", "locked": False, "sequence": 140}`.
No setting valid in the month → `{"applicable": False}` (E7), message "No figurative cost is active in %(month)s". Else count = valid
settings without a line of theirs dated in the month; failed = bool(count); message "%(count)s active figurative cost(s) not computed
for %(month)s"; `res_model` `cmc.figurative.setting`, domain = their ids. Batched (constant from 3 to 30 settings).
