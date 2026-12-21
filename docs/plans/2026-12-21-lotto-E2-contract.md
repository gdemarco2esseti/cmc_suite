# Lot E2 contract — FS-0104 drivers, measures, capacity + QC-08 (21/12/2026)

Fixed by the test-writer. Tests: `cmc_base/tests/test_e2_*.py` (fixture `e2_common.py`). All in `cmc_base`, version
**19.0.1.15.0**. Messages are exact (English source, `self.env._`); numbers with `formatLang(env, x, digits=0)`.
## 1. Driver `cmc.cost.driver` (+ `mail.thread`, `mail.activity.mixin`)
- Booleans `use_location` / `use_allocation_base` / `use_resource_driver` / `use_activity_driver` / `use_center_output` /
  `use_volume_driver`; none mandatory (legacy drivers and KPI measures have none).
- `use_activity_driver` without `measure_type` → ValidationError (create and write)
  "Indicate whether the activity driver is a transaction, duration or intensity driver."
- `period_behavior` Selection `flow` (Flow) / `stock` (Stock), required, default `flow`.
- `source` gains `import` ("File import"). `responsible_id` M2o res.users, not required. Data (noupdate, `company_id` False, source manual): `cmc_base.cmc_driver_floor_area` (stock), `cmc_driver_headcount`
  (stock), `cmc_driver_kwh` (flow), `cmc_driver_asset_value` (stock).
## 2. Measure `cmc.measure.quantity`
- `origin` Selection `automatic` / `manual` / `imported` / `carried_forward` (Automatic, Manual, Imported, Carried
  forward), required, default `manual`. `note` Text. `author_id` M2o res.users, `entered_on` Datetime: set at create
  and at every change of `quantity` (or `note`) — the writer's `env.user` (a feeder in sudo keeps the real user).
- `history_ids` O2m `cmc.measure.quantity.history`: `measure_id` (required, cascade), `quantity_before`,
  `quantity_after`, `user_id`, `changed_on`. One row per change of quantity (float compare), by hand, import or feeder.
  Written in sudo; ACL user/manager 1,0,0,0, company rule like the measure.
- `used_by_register_ids` M2m `cmc.run.register` (computed, not stored, sudo): **confirmed** registers of the same
  company and version whose span covers the month and whose snapshot has a row (driver, centre) of the measure.
  `confirmed_run_warning` Char (computed): "The measure is used by the confirmed run %(runs)s: the run does not
  change; to use the new value reset it to draft and compute it again." (`runs` = register names, ", "). Both batched:
  query count independent of the number of measures.
- `_cmc_span_quantities(company, date_from, date_to, drivers, version=False)` → {(driver id, centre id): qty}: flow =
  sum of the months, stock = value of the latest month with a measure. One `_read_group`.
- A user write of `quantity`/`note` on a `carried_forward` or `imported` measure makes it `manual`.
## 3. Hand-entry rules — Actual only (`version_id` empty), not for `env.su` (engines, scripts, version copy)
- `origin == manual` and blank note → ValidationError "Indicate the source of the data (e.g. floor plan, meter reading)."
- quantity < 0 (origin ≠ automatic) → ValidationError "The quantity of a measure cannot be negative."
- One measure per (company, version, driver, month, centre, cost object) → ValidationError
  "A measure of %(driver)s for %(entity)s in %(month)s already exists: change it." (entity = centre code or name, else
  cost object name; month `MMMM y`). Python check, batched; no DB index (legacy duplicates, population not measured).
- `origin == automatic`: a write of quantity/driver/centre/object/date → UserError "The measure is collected
  automatically: correct the source document or convert the measure to manual with a note." Exception: the same write
  sets `origin = manual` (conversion) — then the note rule applies and `feeder_key` is emptied.
## 4. Feeders (AD-209)
`_cmc_refresh_feeders` upserts by (driver, month, centre, object, company, Actual), ignoring `feeder_key` in the
lookup: existing automatic → write if the quantity changed (history), else nothing; existing non-automatic → left
alone, nothing created; missing → create `origin = automatic`; automatic measures of the span whose key vanished →
unlinked (as today). Closed months skipped. Query count independent of source lines.
## 5. Import wizard `cmc.measure.import` (TransientModel; ACL group_cmc_user)
`company_id` (default env.company), `date` (month, required), `version_id`, `file` Binary (required), `filename`,
`imported_count`, `rejected_count`, `log` Text. CSV UTF-8, comma, header `driver_code,center_code,quantity,note`;
data rows numbered from 1. Driver by `code`, centre by `code`, both company or shared. `action_import()`:
rows rejected and logged one per line — "Row %(row)s: center '%(code)s' not found", "Row %(row)s: driver '%(code)s'
not found", "Row %(row)s: the quantity of a measure cannot be negative", "Row %(row)s: the measure of %(driver)s for
%(entity)s in %(month)s is collected automatically". Existing non-automatic measure on the key → updated, origin
`imported`, history. New → created `imported`. Runs as the user (rights apply). Batched: query count independent of rows.
## 6. Missing measures, carry-forward, reminder
- `_cmc_missing_measures(company, month)` → the Actual measures of month−1 with origin ≠ automatic whose key has no
  Actual measure in `month`. Two searches, whatever the number of keys. Menu «Missing measures» uses it.
- `res.company`: `cmc_measure_carry_forward` Boolean default **False**; `cmc_measure_due_workday` Integer default 5.
- `_cmc_carry_forward_measures(company, month)`: month closed → nothing. If the flag is on, create the missing ones in
  `month` (quantity of month−1, origin `carried_forward`, no note). Always: one `mail.mail_activity_data_todo` activity
  on the driver per (driver, responsible), summary "Confirm or update the measures of %(month)s by %(deadline)s"
  (`MMMM y`, `format_date`), `date_deadline` = due_workday-th Mon–Fri day of month+1 (Oct 2026 → 06/11/2026).
  Responsible: `driver.responsible_id` → centre `cmc_manager_id` only if `"cmc_manager_id" in
  env["account.analytic.account"]._fields` (Lot D, DL-201) → `owner_id` of the responsibility centre assigned to the
  centre in that month → none (no activity). Idempotent (no second measure, no second open activity).
- Cron `cmc_base.ir_cron_cmc_measure_reminders` daily: `model._cmc_cron_measure_reminders()` (previous month, all companies).
## 7. Capacity `cmc.capacity.analysis`
- `practical_method` Selection `percent` / `peak` / `manual` (Percent of theoretical, Peak month, Manual), required,
  default `percent`. `practical_percent` Float compute store readonly=False: 100 − `downtime_rate` if set, else
  `company.cmc_practical_capacity_percent` (default 80.0). `company.cmc_peak_months` Integer default 12.
- `capacity_practical` compute store readonly=False: percent → theoretical × percent / 100; peak → max monthly Actual
  measure of driver × centre in the `cmc_peak_months` months before `date_from` (`practical_peak_month` Date,
  `practical_peak_warning` Char "Peak month %(month)s: confirm it had no overtime nor abnormal delays."); manual →
  untouched. `action_estimate_practical` keeps its result (downtime).
- `reference_level` Selection practical / normal / budget / theoretical, required, default practical. ValidationError (create and write; the SQL CHECKs must not fire first): "The practical capacity (%(value)s) cannot
  exceed the theoretical one (%(theoretical)s)." — same with "normal" and "budget". Only when theoretical > 0.
- `capacity_unused_practical` Float stored = max(practical − actual, 0). `capacity_actual`: on create, if not in vals and `driver_id` set, read from `_cmc_span_quantities`.
  `action_cmc_collect_actual()` rereads it (batched) and returns a `display_notification` whose `params.message` lists
  the warnings. `capacity_warning` Char computed: "%(center)s: the actual capacity (%(actual)s) exceeds the practical
  one (%(practical)s): review the practical capacity estimate." (`center_id.name`). QC-11 unchanged.
## 8. QC-08 (cmc_base registry, DL-103)
`"QC-08": {"name": "Manual measures missing or carried forward", "severity": "warning", "locked": False, "sequence": 80}`.
`_cmc_qc_08(period)`: count = carried-forward Actual measures of the month + missing (§6); `failed = count > 0`; message
"%(count)s manual measure(s) of %(month)s missing or carried forward"; `res_model` cmc.measure.quantity; domain = ids of
the carried ones and of the previous-month measures still missing.
## 9. Model review (AC-12)
`res.company.cmc_model_review_date` Date, `cmc_model_review_threshold` Float default 10.0. In `_cmc_before_close` of an
Actual period: for each centre with a headcount measure (`cmc_driver_headcount`) in the closed month and in the month of
the review date, |Δ| / base × 100 > threshold → activity on the headcount driver to the closing user, summary "Review
the model: the headcount of %(center)s changed by %(percent)s%% since the last review" (code or name; percent rounded,
no decimals). Never blocks the close. New-products trigger: out of E2.
## 10. Migration `cmc_base/migrations/19.0.1.15.0/pre-migrate.py` `migrate(cr, version)`
Add the columns if missing; `origin` NULL → `automatic` where `feeder_key` set, else `manual`; `practical_method` NULL →
`manual`. Idempotent. Population not measured on client copies.
