# Lot E7 contract — revenue routing and QC-06 (FS-0108 AC-09/10/13, FS-0103 AC-11, FS-0110 QC-06; 21/12/2026)

Fixed by the test-writer. Tests: `cmc_account/tests/test_e7_*.py` (common `e7_common.py`). AD-205, DL-102, DL-107.
Not E7: channel = sales team (needs `sale`, stays a `cmc.attribute`); the «new products over 10 % of revenues» stimulus (E2);
revenue in `_cmc_revenue_by_analytic` (job costing / BvA read the move-line distribution, the routed share is not there).

## 1. Configuration (cmc_account)
| Model | Field | Notes |
|---|---|---|
| `res.company` (+ settings related, readonly=False) | `cmc_revenue_routing` Boolean "Route Revenues", default False | off = today's behaviour, nothing routed |
| idem | `cmc_revenue_center_id` M2o `account.analytic.account`, check_company | another company's account → core `_check_company` UserError |
- Routing on without centre → ValidationError "Indicate the revenue center: the revenues nobody distributed are routed to it."
- The switch writes nothing: existing invoices are routed only by the reclassification (§6).

## 2. Routing at posting (engine, `account.move.line`)
- Lines: posted (or being posted) on `REVENUE_TYPES`, company with routing on **and** `cmc_classify_on_post`; **no mapping
  needed** (the switch is the opt-in, DL-035 does not apply). An approved exclusion of the date (DL-107) → never routed.
- Share = 100 − the distributed percentages of ALL the plans (DL-219, not the destination plans of the costs). Zero share → nothing.
- One analytic line per journal item (accrual dates: spread as `_cmc_spread`), built like `_cmc_suite_line_vals`:
  `_prepare_analytic_distribution_line(100, revenue centre)`, `amount` = −balance × share (revenue positive),
  `unit_amount` = signed quantity × share (credit note negative), `general_account_id`, `move_line_id`,
  `cmc_cost_element_id` = nature of the mapping of the date or False, reference date / competence as DL-083
  (an invoice of a closed month lands on the 1st of the first open month, `cmc_competence_date` = its date; no error).
- `account.analytic.line.cmc_origin` gains `("revenue", "Revenue routing")`; written by the engine only (ENGINE_FIELDS).
- Rebuild paths (`_cmc_rebuild_suite_lines`, reclassify) delete/recreate origin `revenue` like `rule`/`forced`.
- A routed line is never cost: `_cmc_cost_base_domain` already excludes income accounts (E3) — keep it so.

## 3. Dimensions (on every revenue analytic line of an invoice line: routed and distributed)
| Field on `account.analytic.line` | Source |
|---|---|
| `product_id` (core) | invoice line product (empty for a descriptive line; QC-16 warns) |
| `partner_id` (core) | commercial partner (core already: `move_line.partner_id`) |
| `cmc_salesperson_id` M2o `res.users`, index | `move_id.invoice_user_id` (core `user_id` falls back to the poster: not used) |
| `cmc_state_id` M2o `res.country.state`, `cmc_country_id` M2o `res.country` | of the **commercial partner** |
- Credit note (`out_refund`): origin line = first line of `move_id.reversed_entry_id` with the same product on a revenue account;
  found → its salesperson, state, country (and partner); not found / no `reversed_entry_id` → the credit note's own.
- Analyst readers never traverse `move_line_id.move_id` (the Analyst has no accounting rights).

## 4. Readers
- `account.move.line._cmc_revenue_totals(company, date_from, date_to)` → `{"gl_total", "excluded", "analytic", "difference"}`,
  revenue positive, from `_cmc_window_figures` on REVENUE_TYPES (gl_total = window ledger, excluded = approved exclusions,
  analytic = not-excluded analytic lines of the ledger incl. routed); difference = gl_total − excluded − analytic.
  Gate `_cmc_reader_scope`. Constant query count.
- `account.analytic.line._cmc_revenue_by_object(company, date_from, date_to, object_type)` → `{record: (amount, quantity)}`
  over revenue analytic lines (general account in REVENUE_TYPES, not excluded) of the window by date; `object_type` a
  `cmc.cost.object.type` with source `attribute`: partner → `partner_id`, salesperson → `cmc_salesperson_id`, partner_area →
  `cmc_state_id`, product → `product_id`, product_category → product category. One `_read_group`. Gate: `group_cmc_user` and
  company in `env.companies`, else AccessError. Creates no analytic account (AC-11).
- Action `cmc_account.action_cmc_revenue_lines` (`account.analytic.line`, list) + menu `cmc_account.menu_cmc_revenue_lines`
  Controlling → Collection → Revenues and quantities: domain = revenue lines not excluded, readable by the Analyst.

## 5. QC-06 (cmc_account) and the result state (cmc_base)
- Definition `"QC-06": {"name": "Analytic revenues match the general ledger", "severity": "blocking", "locked": False, "sequence": 60}`.
- `cmc.quality.check.result.state` gains `("not_applicable", "Not applicable")`; an outcome `{"applicable": False}` gives it; it
  never blocks the close. Routing off → not applicable, message "Revenue routing is off: the analytic revenues are not compared
  with the general ledger".
- Routing on (DL-220): amount = sum of the gaps of the revenue items that live in the month and that the routing governs (not
  excluded, not held unrouted by a closed month); failed when not nil (tolerance as usual); message "The analytic revenues of
  %(month)s differ from the general ledger by %(amount)s"; `res_model` `account.move.line`, domain = those items. When the
  difference of `_cmc_revenue_totals` is not that sum, the message (also on a passed check) adds "%(amount)s come from closed
  months and are not compared".
- Statement: no new row. Revenue G already reads the analytic lines of the ledger → routed lines enter G, CTRL goes to 0.00.

## 6. Backfill (reclassification, I1)
- `_cmc_reclassify_diff` lists the revenue items of open months whose routed line differs from today's setting (missing,
  other centre, other amount, routing now off); `_cmc_reclassify_apply` rewrites them. Nothing for an item routed at posting.
- Closed months: never written; their photograph holds.

## 7. NFR
- Multi-company: routing and centre per company. Query counts: routing overhead at posting independent of the invoice lines
  (+3 budget 1 → 30 lines); QC-06, totals, analysis, reclassify preview constant (+2/+3) from 2 to 60 lines.
