# Lot E6 contract — FS-0107 completion (timesheet hours as direct labour) and the rest of QC-09 (21/12/2026)

Fixed by the test-writer. Tests: `cmc_hr_timesheet/tests/test_e6_*.py` (fixture `e6_common.py`),
`cmc_timesheet_grid/tests/test_e6_validated_only.py`, `cmc_suite/tests/test_e6_rate_budget.py`. FS-0107 AC-03, AC-07..AC-10,
§5.2, §5.4, §6, §7.2, §11; FS-0110 QC-09; ADR invariant «timesheet». Out: §5.3 internal hours → ABC activity (doc 04), AC-12
perimeter (Lot D), «ore su commessa chiusa», straordinari. Messages: English source, `self.env._`, Italian in `it.po` as the
spec words them. Hours: `formatLang(env, h, digits=2)` without trailing zeros («24», «7.5», «1,150»); month `MMMM y`; centre =
`code` or name.

## 1. Settings (`res.company` + `res.config.settings` related, readonly=False)
| Field | Module | Values / default |
|---|---|---|
| `cmc_labour_rate_base` | cmc_hr_timesheet | `budget` "Budget" (default) / `actual` "Actual of the month" |
| `cmc_labour_project_scope` | cmc_hr_timesheet | `marked` "Projects marked as jobs" (default = today: usage `job`) / `job_plan` "Projects on the jobs plan" |
| `cmc_hours_tolerance` | cmc_hr_timesheet | Float, percent, default 0.0 |
| `cmc_labour_validated_only` | cmc_timesheet_grid | Boolean, default False |
- `job_plan`: job = project whose `account_id.root_plan_id` is the plan of the company's `cmc.cost.object.type` `job` (E1);
  `excluded` still excludes; no such plan → nothing transferred + warning "Set the analytic plan of the cost object type Job:
  no project generates direct labour". Others are not transferred (treated as internal).
- One hook for the job hours: `account.analytic.line._cmc_labour_timesheet_domain(company)` (Domain); cmc_timesheet_grid ANDs
  `validated = True` when the flag is on and adds the warning "%(hours)s hours of %(month)s not yet validated" (job hours only).

## 2. Available hours (`hr.employee`)
- `cmc_monthly_hours` Float "Monthly available hours", `groups="cmc_base.group_cmc_user"` (HR officer without CdG → AccessError).
- `_cmc_available_hours(month)` → {employee id: hours}: override when > 0; else the calendar (`resource_calendar_id`) work hours
  of the month minus **public holidays only** (`calendar._work_intervals_batch(start, end)[False]`, localized in the calendar
  tz): personal time off is not deducted (it is logged as timesheet hours). No calendar and no override → absent. Batched per
  calendar: query count independent of employees.

## 3. Transfer anomalies (`cmc.labour.transfer.compute_warning`, one line each)
- AC-07 (employee method, line amount 0), per employee × job: "The employee %(employee)s has no hourly cost: %(hours)s hours
  on %(job)s not valued" (job = project name). Centre method: never.
- AC-10, per employee: "The employee %(employee)s has no cost center: their hours cannot be taken off any center".
- AC-09, per employee, logged hours = all non-excluded hours of the month > available × (1 + tolerance/100):
  "%(employee)s: %(hours)s hours logged in %(month)s against %(available)s available (+%(excess)s)" (excess vs available);
  the job hours are transferred anyway.
- AC-08 UserError: "The approved labour rate of %(center)s for %(month)s is missing".
- Query count independent of employees and lines (aggregates).

## 4. Rate proposal (`cmc.labour.rate`)
- New `version_id` M2o `cmc.plan.version` (base version; empty = actual), readonly.
- `_cmc_propose_rates(company, month)` (@api.model, runs as the user: no CdG → AccessError) → `(rates, warnings)`.
  Centres = employees' `cmc_center_id` of the company ∪ centres with a capacity covering the month. Practical hours = Σ
  `capacity_practical` / whole months of the analysis span, of the analyses covering the month (E2). None →
  "%(center)s has no practical capacity for %(month)s: no labour rate proposed.".
- Personnel cost: `actual` = `_cmc_cost_groups` of the month restricted to natures `cmc_economic_class = personnel`, transfer
  legs out (AD-136); `budget` = the approved reference Budget version (`version_type` budget, `state` done, `is_reference`)
  covering the month (latest `date_from`, then id): −Σ `amount_company` of its cost lines of the month on the centre with
  personnel nature. None → "No approved Budget version covers %(month)s: no labour rate proposed.".
- Proposed rate of the key → rewritten in place; approved → untouched. Query count independent of centres.
- Where the Budget reader lives (needs `cmc.budget.line`): recommended `cmc_hr_timesheet` depends on `cmc_budget` (DL to
  confirm); the test sits in `cmc_suite` so it does not force the choice.

## 5. QC-09 (cmc_hr_timesheet registry)
`"QC-09": {"name": "Timesheet hours anomalies", "severity": "warning", "locked": False, "sequence": 90}`. Aggregates only,
projects not `excluded`, company, month. Categories (amount = sum of their hours; count = distinct employees; failed when
amount > 0): no centre; zero cost (employee method only); excess over available (§2/§3 rule); late hours whose
`cmc_after_close_month` = the period. Message: "Timesheet anomalies of %(month)s: " + "; ".join of the non-empty parts in this
order: "%(hours)s hours of employees without a cost center", "%(hours)s hours at zero cost", "%(hours)s hours over the
available ones", "%(hours)s hours of %(month)s logged, changed or validated after its close, not transferred" (one per original month; text and
late-hours rule as changed by DL-217 and DL-218, which prevail over this section and §6). Domain =
the timesheet lines concerned (OR of the categories).

## 6. Late hours (AD-206 for timesheets; ADR invariant «timesheet»)
- Core timesheet lines (`project_id` set, no run link) are not refused by the closed-month guard (create and write), keep
  their date, and get `account.analytic.line.cmc_after_close_month` (Date, stored, readonly, copy False; excluded from
  `_cmc_period_guarded_fields`) = `_cmc_first_open_date` at the moment the line is created or its hours/date/project/employee
  change while its month is closed. Lines of open months: empty.
- The closed month's transfer is not recomputable (existing run guard); the next month's transfer does not read them.

## 7. Row OTHER (verification)
Core timesheet amounts are not in OTHER nor in K, before and after the transfer (cost base `project_id = False`): green today.

## 8. Verified on the v19 source
`resource_calendar.py` `_work_intervals_batch(start, end, resources=None, domain=None, tz=None, compute_leaves=True)` (l.556):
key `False` = attendances minus global leaves; `resource_mixin._get_work_days_data_batch` (l.83) also subtracts personal
leaves. `hr.employee.resource_calendar_id` related to `version_id` (l.87), may be empty. `timesheet_grid`
`account.analytic.line.validated` (Boolean, stored, readonly, l.25); `action_validate_timesheet` (l.192) needs
`hr_timesheet.group_timesheet_manager` or approver, lines dated ≤ today.
