# Lot E4 contract — FS-0108 stock consumptions, row H complete, QC-04, QC-10 (21/12/2026)

Fixed by the test-writer. Tests: `cmc_stock/tests/test_e4_*.py` (common `e4_common.py`), `cmc_account/tests/test_e4_qc_statement.py`.
Not E4: work-centre hours and QC-05/L (E5), revenues and QC-06 (E7), MO materials (stay in `cmc_mrp`).

## 0. Module `cmc_stock` (AD-200)
`depends: ["cmc_account", "stock_account"]`, version `19.0.1.0.0`, author/licence as the suite. No dependency on mrp or
project: a picking's job is an analytic account; core lines of `project_stock_account` are adopted when present.

## 1. Configuration
| Model | Field | Type | Notes |
|---|---|---|---|
| `product.category` | `cmc_consumption_element_id` | M2o `cmc.cost.element`, **company_dependent** | empty = the category is off (no line, no anomaly) |
| `product.category` | `cmc_consumption_timing` | Selection `pick` "At picking" / `delivery` "At customer delivery", default `pick` | |
| `res.company` (+ settings related) | `cmc_inventory_center_id`, `cmc_inventory_element_id`, `cmc_goods_center_id` | M2o analytic account / nature / analytic account | inventory nature empty = scrap and inventory off |
| `stock.picking.type` | `cmc_center_pick` | Boolean "Internal pick for center" | |
| `stock.picking` | `cmc_center_id`, `cmc_job_id` | M2o `account.analytic.account`, check_company, **copied** (returns) | warehouse user writes them |
- The two category fields are CdG configuration: written by `group_cmc_manager` (ACL write on `product.category`), refused
  (AccessError) to a Stock manager without CdG groups (field `groups`). The bridge reads them in sudo.
- `button_validate` of a picking whose type has `cmc_center_pick`, without centre and without job → UserError
  "Indicate the destination cost center of the internal pick". Plain internal types are not concerned.

## 2. Consumption lines (`stock.move._cmc_create_consumption_lines()`, called after `super()._action_done`)
- Fields on `account.analytic.line`: `cmc_stock_move_id` M2o `stock.move` (btree_not_null, ondelete set null, copy False);
  `cmc_stock_source` Selection `pick` "Pick" / `delivery` "Delivery" / `scrap` "Scrap" / `inventory` "Inventory adjustment".
  `stock.move.cmc_stock_line_ids` O2m inverse.
- One line per done move, sudo, one batched create; idempotent (one indexed lookup); `general_account_id` False.
  amount = −`move.value` for a valued out move (core v19 value, see §6), +value for an in move; unit_amount = ±valued qty;
  `product_id`, `product_uom_id`, `company_id` of the move; `cmc_behavior` "variable" (the line stays in the cost base).

| Move | Account | Nature | source |
|---|---|---|---|
| picking with `cmc_job_id` | job | category nature | `pick` |
| picking with `cmc_center_id` (type `cmc_center_pick` or not) | centre | category nature | `pick` |
| `scrap_id` set | company inventory centre | company inventory nature | `scrap` |
| `is_inventory` (loss −, gain +) | company inventory centre | company inventory nature | `inventory` |
| customer delivery (dest usage `customer`), category timing `delivery` | company goods centre, `partner_id` = commercial partner, `cmc_cost_object_id` = product object (`_cmc_ensure_objects`) | category nature | `delivery` |
| anything else (finished goods delivered, MO raw moves, plain transfers) | — nothing — | | |
| return (`origin_returned_move_id` with a line) | same account, nature, source, partner as the origin line | | opposite sign |
- Date = context `force_period_date` (core accounting date of an inventory) if any, else `move.date.date()`.
- Core lines already on the move (`move.analytic_account_line_ids`, project_stock_account) are **adopted**: written with
  `cmc_stock_move_id`, nature, source; no new line. Adoption only in open months.
- Value zero → no line, one anomaly `zero_cost`, name "The product %(product)s was picked with cost 0: check the stock
  cost" (product = `default_code` or name). Goods delivery without goods centre (and nature set) → no line, anomaly
  `missing_center`, name "The consumption of %(product)s in %(reference)s has no cost center: set the center in the
  Controlling settings". One anomaly per (move, kind).

## 3. AD-206 (cmc_base)
`_cmc_shift_late_lines`: a line of a closed month **with an operational link** moves to the first open month with
`cmc_competence_date` = its date, instead of the DL-007 refusal. Hook `account.analytic.line._cmc_operational_link_fields()`
(cmc_base `()`, cmc_stock adds `cmc_stock_move_id`). Core stock lines created in a closed month (project pickings) must not
raise either: the warehouse user never gets a controlling error. Closed-month lines are never rewritten (I1).

## 4. Anomalies `cmc.operational.anomaly` (cmc_account, shared store of the bridges)
`company_id` (req, index), `date` (req), `kind` Selection `zero_cost` "Zero cost" / `missing_center` "Missing cost center"
(E5 adds its kind), `name` (req, the message), `product_id`, `quantity`, `amount`, `res_model`, `res_id`
(Many2oneReference), `active` default True. cmc_stock adds `stock_move_id` M2o `stock.move` (index).
ACL: `group_cmc_user` 1,1,0,0 (archives = solved), `group_cmc_manager` 1,1,1,1; created by the bridges in sudo. Company rule
`company_id in company_ids`. Menu: Controlling → Collection → Anomalies of the operational sources.

## 5. Statement and checks (cmc_account, AD-201 / AD-202)
- `_cmc_compute_lines` merges the contributions of the same code (H): one row, amounts summed, domains OR-ed, sequence of
  the first. cmc_stock contributes H = lines with `cmc_stock_move_id` of the window (no general account), positive cost.
- Shared reader `cmc.coge.statement._cmc_consumption_gap(company, date_from, date_to)` → `{"C", "H", "I"}` from the same
  figures as the statement; QC-04 uses it (so it sees every bridge's H through `_cmc_statement_contributions`).
- QC-04 "Difference between purchases + inventory change and consumptions": warning, not locked, sequence 40,
  **tolerance 1.0 `percent`**, base = H, amount = I (signed). I = 0 → no message. I < 0 → "Stock consumptions higher than
  purchases + inventory change by %(amount)s"; I > 0 → "Difference of %(amount)s between purchases + inventory change and
  consumptions: is the inventory change of the month posted?" (amount = `money(abs(I))`). The message is kept also when
  the difference is within the tolerance (state `passed`). Made blocking, over tolerance → the close is refused.
- QC-10 "Anomalies of the operational sources": warning, not locked, sequence 100, `failed = bool(count)`, count and
  amount (sum) of the active anomalies of the company in the month; message "%(count)s anomaly(ies) of the operational
  sources in %(month)s for %(amount)s"; opens `cmc.operational.anomaly` with that domain.
- Definitions carry `tolerance` / `tolerance_type` keys (`_cmc_ensure_catalog` creates with `**definition`).

## 6. Verified on the v19 source (stock_account/models/stock_move.py)
- No `stock.valuation.layer`: `stock.move.value` (Monetary, positive) is set in `_action_done` — out moves before
  `super()` (`_set_value`: standard/average = `standard_price × valued qty`, fifo `_run_fifo`), in moves after (returns:
  `_get_value_from_returns` = origin value × qty / origin qty). Out = from a valued (`internal`/`transit` with company) to
  a non-valued location: the pick location must be non-internal (`production`; an `inventory` location is not returnable).
- Core analytic lines: `_create_analytic_move` only when `_get_analytic_distribution()` is non-empty — base `{}`; only
  `project_stock_account` (picking project + type `analytic_costs`) and `project_mrp_account` fill it. An estimate line is
  created already when `picked` is set (`_inverse_picked`), rewritten at done.
- Inventory: `stock.quant.accounting_date` → context `force_period_date`; `_apply_inventory(date)` rewrites `move.date`
  after `_action_done`.
