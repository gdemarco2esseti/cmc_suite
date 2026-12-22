# Lot E5 contract — FS-0108 work orders as zero-sum transfers, row L and QC-05 generic (21/12/2026)

Fixed by the test-writer. Tests: `cmc_mrp/tests/test_e5_*.py` (common `e5_common.py`), `cmc_account/tests/test_e5_qc05_row_l.py`,
`cmc_base/tests/test_e5_transfer_predicate.py`, `cmc_suite/tests/test_e5_all_transfers.py`. FS-0108 AC-02, AC-03, AC-14;
FS-0110 row L, QC-05; AD-202, AD-203, AD-204, AD-206. Not E5: operator valuation (`operator` source), unbuild of processing.

## 1. Configuration
| Model (module) | Field | Notes |
|---|---|---|
| `mrp.workcenter` (cmc_mrp) | `cmc_center_id` M2o `account.analytic.account`, check_company, `groups="cmc_base.group_cmc_manager"` | ACL `group_cmc_manager` 1,1,0,0 on `mrp.workcenter`; a Production manager without CdG → AccessError |
| `res.company` (cmc_account) + settings related | `cmc_labour_source` Selection `timesheet` "Timesheets" / `operator` "Production operators", required, default `timesheet` | one labour source per company (FS-0108 §6) |
- A centre of another company → core `_check_company` (UserError «company inconsistencies»). Missing centre never blocks.

## 2. Pair per work order (cmc_mrp, AD-204)
- `account.analytic.line.cmc_workorder_id` M2o `mrp.workorder` (index btree_not_null, ondelete restrict, copy False, readonly).
  Added to `_cmc_relocation_link_fields()` and to `_cmc_operational_link_fields()` (E4 hook, AD-206).
- Natures (data noupdate, `company_id` False): `cmc_mrp.cmc_element_internal_processing` «Lavorazioni interne (ore macchina)»
  code `LAVINT`; `cmc_mrp.cmc_element_absorbed_processing` «Lavorazioni assorbite» code `LAVABS`.
- `mrp.workorder._cmc_sync_processing_pair()` (batched, sudo, run sentinel `CMC_RUN_STATE`): called after `super()._post_inventory`
  for done MOs and after `super()._create_or_update_analytic_entry()` for the work orders of done MOs.
  amount = `currency.round(wo._cal_cost())` (core: actual time × `wo.costs_hour or workcenter.costs_hour`), hours = `wo.duration / 60`,
  date = `production.date_finished.date()`, `product_uom_id` hour, `company_id` of the MO.

| Leg | account | amount | unit_amount | nature | other |
|---|---|---|---|---|---|
| object | `production.cmc_center_id` | −cost | hours | internal processing | `cmc_cost_object_id` = product object (`_cmc_product_object_ids`), behaviour `variable`, directness `direct` |
| counter | `workcenter.cmc_center_id` | +cost | hours | absorbed processing | behaviour set (fixed/variable free), no object |
- Both legs: `cmc_workorder_id`, `cmc_is_relocation` True (a user write → «Lines posted by a run change only by computing or resetting it.»).
- MO without `cmc_center_id` → nothing (outside CMC product costing, as materials). Cost 0 → no legs.
- Work centre without `cmc_center_id` → no legs, one `cmc.operational.anomaly` per work order, kind `missing_workcenter_center`
  «Work center without cost center», name exactly «The work center %(workcenter)s has no cost center: %(hours)s hours not
  transferred» (hours `formatLang(env, h, digits=2)` → «3.00»), `quantity` hours, `amount` cost, `res_model` `mrp.workorder`,
  `res_id` wo, `date` pair date. On recompute the same anomaly is updated (quantity, amount, name), never duplicated.
- Recompute (duration edited after done): open month → the legs of that month are rewritten in place (still 2 per work order);
  closed month → its legs untouched (I1), a delta pair is created at the pair date and AD-206 moves it to the first open month
  with `cmc_competence_date` = pair date. MO done in a closed month → the pair lands in the first open month the same way.
- Labour source `timesheet` (AC-14): the pair is the work-centre rate only; operator time is never valued (no MOD line from a
  work order); the hours are only a measure.

## 3. Core work-centre lines (`mrp.workorder.wc_analytic_account_line_ids`)
- Out of the cost base by predicate: cmc_mrp extends `_cmc_cost_base_domain()` (so `_cmc_cost_groups`, row OTHER, runs); never
  written by the suite (`cmc_excluded` stays False; classification at create may stay).
- Never a controlling error on the shop floor: core may create/rewrite them in a closed month (operator edits a duration);
  the closed-month guard does not refuse them (they are no figure of the suite). Replaces RN-006 for these lines.

## 4. Transfer predicate (AD-203)
- cmc_base `account.analytic.line._cmc_transfer_leg_domain()` → `Domain.FALSE`; cmc_hr_timesheet ORs `cmc_labour_transfer_id != False`,
  cmc_mrp ORs `cmc_workorder_id != False`. `_cmc_labour_transfer_domain` stays (cmc_job_costing reads it).
- Readers: QC-05, row L, `_cmc_capacity_excluded_domain()` (⊇ predicate), project profitability (`_get_domain_aal_with_no_move_line`).

## 5. QC-05 and row L in cmc_account (AD-202)
- `cmc_account` registers `"QC-05": {"name": "Labour and processing transfers sum to zero", "severity": "blocking",
  "locked": True, "sequence": 50}` and defines `_cmc_qc_05`: domain = company & month & predicate; amount = round(−sum);
  message «The internal transfers of %(month)s do not sum to zero: %(amount)s». cmc_hr_timesheet drops its own QC-05 (keeps QC-09).
- Row L (section cost, code `L`, sequence 120, «Internal transfers (informative)») is built by cmc_account from the predicate,
  exactly one row whatever the bridges; amount = round(−sum of the legs of the window) (0.00 when balanced); opens the legs; the
  legs never fall in OTHER. cmc_hr_timesheet drops its L contribution.

## 6. Machine hours (FS-0104 / AC-02)
- Driver `cmc_mrp.cmc_measure_machine_hours` (`MRP_MACHINE_HOURS`, statistical, `duration`, source feeder, `company_id` False,
  feeder_key `mrp_machine_hours`). Feeder profile `mrp_machine_hours`: model `account.analytic.line`, the counter legs
  (`cmc_workorder_id` set, absorbed-processing nature), `unit_amount`, centre `account_id`, date `date`.

## 7. Verified on the v19 source (odoo/addons/mrp, mrp_account)
- `mrp_account/models/mrp_workorder.py`: `_create_or_update_analytic_entry` (l.42) books `-duration/60 × workcenter.costs_hour`
  only if the work centre has an `analytic_distribution` (or lines already exist), sudo, no `date` (today); called by
  `_compute_duration` and `_set_duration`, so every duration change after done rewrites it. `action_cancel`/`unlink` delete it.
- `mrp/models/mrp_workorder.py`: `costs_hour` stored on the work order at done (`button_finish`/done vals); `_cal_cost()` =
  actual intervals (or `duration_expected` in `cost_mode` estimated) × `costs_hour or workcenter.costs_hour`.
- `mrp_account/models/mrp_production.py`: `_post_labour` (real-time valuation only) books the journal entry; `_post_inventory`
  calls it for done MOs. Community has no employee cost per time (enterprise `mrp_workorder.employee_costs_hour`).
