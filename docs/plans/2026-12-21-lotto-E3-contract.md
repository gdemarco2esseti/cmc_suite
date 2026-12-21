# Lot E3 contract — FS-0102 cost behaviour and cost function from history (21/12/2026)

Fixed by the test-writer (AD-208). Tests: `cmc_base/tests/test_e3_*.py` (fixture `e3_common.py`),
`cmc_account/tests/test_e3_behavior_engine.py`, `cmc_abc/tests/test_e3_run_assumptions.py`. cmc_base **19.0.1.16.0**;
cmc_account and cmc_abc: no schema change, no migration. Messages exact (English source, `self.env._`). Numbers:
`formatLang(env, x, digits=0)` for quantities/ranges, `digits=2` for amounts and the negative rate, `digits=4` for v.
## 1. Behaviour `cmc.cost.behavior` (new, cmc_base; `_check_company_auto`, company rule `parent_of`)
`company_id` (required, default env.company), `element_id` "Nature" (required, check_company), `center_id` (optional =
every centre, check_company), `behavior` Selection `fixed`/`variable`/`semi_variable`/`step` (Fixed, Variable,
Semi-variable, Step; required), `driver_id`, `date_from` (required), `date_to`, `step_width` Float, `step_cost`
Monetary, `currency_id` related, `note` Text, `function_id` computed not stored = the approved function of (nature,
centre) valid today. ACL user 1,0,0,0 · manager 1,1,1,1.
- ValidationError (create and write): behavior ≠ fixed and no driver → "Indicate the volume driver with respect to which
  the cost varies." · step and (width ≤ 0 or cost < 0 or cost unset) → "For a step cost indicate the step width and the cost per step." ·
  `date_to < date_from` → "The end date of the cost behavior cannot be before its start date." · overlap on (company,
  nature, centre-or-empty), bounds inclusive, empty end = open → "%(nature)s already has a cost behavior for %(center)s
  in this period." (nature name; centre code or name, "all centers" when empty).
- `_cmc_behaviors_for(company, keys)` @api.model, keys = iterable of (element id, centre id, date) → {key: behaviour or
  empty}: centre-specific first, then generic, valid at the date. ONE search whatever the number of keys.
- `_cmc_line_behavior()` → value for `account.analytic.line.cmc_behavior`: step → `fixed`, the others unchanged.
- `_cmc_step_cost(quantity)` → ceil(quantity / step_width) × step_cost (AC-10: 40 → 6,000; 41 and 45 → 9,000).
## 2. Engine (cmc_account `_cmc_auto_classify`, DL-034 closed)
After rules and bridges, fill-only: `cmc_behavior` from the behaviour of (nature of the line, `cmc_center_id`) at the
reference date (journal item: `_cmc_reference_months`; no journal item: line date). A rule, bridge or manual behaviour
wins. Open months only (I1). Create / write / unlink of a behaviour re-runs the engine on the open-month cost lines of
that company and nature (non-manual, behaviour empty): batched, query count independent of the number of lines.
## 3. Cost function `cmc.cost.function` (existing; ACL user 1,1,1,0 · manager 1,1,1,1, same for step and observation)
New fields: `number` Char readonly copy=False (sequence `cmc.cost.function`, prefix `FC-%(year)s-`, padding 3, set at
create, per company); `state` Selection `draft`/`approved`/`superseded` (Proposed, Approved, Superseded), required,
default `draft`, readonly, copy=False; `valid_from`, `valid_to` Date; `approved_by_id`, `approved_on` readonly;
`origin` Selection `manual`/`estimated` (Entered by hand, Estimated) compute store from `method`; `observation_ids`;
`point_count` Integer; `data_range_min`/`data_range_max` Float readonly (observed bounds); `alt_fixed_amount`
Monetary, `alt_variable_rate` Float (other method); `r2_warning` Char computed. `variable_rate` and
`alt_variable_rate` `digits=(16, 6)`. `method` keeps default `manual` (the estimate menu passes `default_method: ols`).
- `cmc.cost.function.observation`: `function_id` (required, cascade), `company_id` related stored, `currency_id`,
  `month` Date (1st), `quantity` Float, `cost` Monetary, `included` Boolean default True, `note` Char. Not included and
  blank note → ValidationError "Indicate why the month is excluded."
- `res.company`: `cmc_cost_function_min_months` Integer default 6; `cmc_cost_function_r2_threshold` Float default 0.70.
- `action_load_observations()`: one row per month of [date_from, date_to] with both cost and Actual measure (the
  `_cmc_history` reads, returning the month); an existing month keeps `included` and `note`. Analyst allowed.
- `action_estimate()` (Analyst or Controller; `check_access("write")`): loads the rows when there are none; included
  rows only. Fewer than the minimum → UserError "At least %(minimum)s months with cost and measure are needed to estimate
  a cost function (available: %(count)s)." · all quantities equal → UserError "The driver measure does not vary in the
  chosen months: cost and volume cannot be separated." Writes K, v of `method`, `alt_*` of the other estimator, `r2`
  (OLS, always), `point_count`, `data_range_*` and `range_*` = min / max of the included quantities.
- `r2_warning`: estimated and r2 < threshold → "The driver explains only %(percent)s of the cost variation: check the
  driver or the abnormal months before approving." (`percent` = "%d%%" % round(r2 × 100)). Never blocks.
- Range narrowing only: with data bounds, `range_min < data_range_min` or `range_max > data_range_max` → ValidationError
  "The relevant range cannot exceed the observed volumes (%(low)s-%(high)s)."
- `action_approve()`: not `env.su` and not `group_cmc_manager` → AccessError "Only the Controller can approve a cost
  function." · state ≠ draft → UserError "Only a proposed cost function can be approved." · v < 0 → UserError "The
  estimate gives a negative variable cost (%(rate)s per unit): the driver is not plausible for this cost." (`-2.10`).
  The approved function of the same (company, centre, nature-or-empty) still open: new `valid_from` (empty = since ever)
  must be after its `valid_from`, else UserError "%(number)s must start after %(previous)s, valid from %(date)s."
  (`format_date`); the previous becomes `superseded` with `valid_to` = new `valid_from` − 1 day. Sets approved_by/on.
- Approved or superseded: a write of K, v, range, behaviour, driver, centre, nature, method, `valid_from`, steps →
  UserError "%(number)s is approved: propose a new cost function instead of changing it." (the approval writes in sudo).
- Selection: a function feeds only if state ≠ draft and valid at the date (`valid_from` ≤ day ≤ `valid_to`, empty =
  open). `_cmc_split_semi_variable` uses the 1st of the row month; it also returns `functions` (recordset used) and
  `assumptions` (list): per function "Cost function %(number)s (%(nature)s — %(center)s): K %(fixed)s, v %(rate)s,
  range %(low)s-%(high)s" (nature name or "all natures", centre code or name), then one out-of-range line per row
  whose measure is outside the range: "%(nature)s — %(center)s: %(quantity)s %(unit)s are outside the relevant range
  %(low)s-%(high)s of the cost function %(number)s: the result is not reliable." (unit = driver UoM name, else driver
  name). `warning` unchanged (functionless centres).
- `_cmc_cost_at(company, element, center, quantity, day)` @api.model → {"amount", "function", "warning"} (warning =
  the out-of-range text or False). No function → UserError "No approved cost function of %(nature)s for %(center)s on
  %(date)s."
## 4. Runs (cmc_base run mixin)
`_cmc_add_assumptions(lines)` inside `_cmc_compute`: the lines (deduplicated, order kept) are appended to
`_cmc_declared_assumptions()` of that Compute, hence to the register `assumptions`. Each consumer of the split
forwards `split["assumptions"]`; E3 wires and tests `cmc.abc.run`.
## 5. Migration `cmc_base/migrations/19.0.1.16.0/post-migrate.py` `migrate(cr, version)`
Rows with `number` NULL: number from the sequence; `state = approved`, `valid_from = 1900-01-01` (keeps today's
behaviour: every function applies to every month). Several on one (company, centre, nature-or-empty): the first by
(name, id) approved, the others `draft` (logged): today's split picks that first one. Idempotent.
