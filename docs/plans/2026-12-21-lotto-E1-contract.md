# Lot E1 contract — FS-0103 centres, responsibility centres, cost object types (21/12/2026)

Fixed by the test-writer. Tests: `cmc_base/tests/test_e1_*.py`, `cmc_account/tests/test_e1_closed_center.py`. Not E1: centre manager (Lot D, DL-201).

## 1. Centre = `account.analytic.account` (cmc_base)
| Field | Type | Notes |
|---|---|---|
| `cmc_center_typology` | Selection `productive` / `auxiliary` / `common` / `functional` / `mixed` / `virtual` | labels Productive, Auxiliary, Common, Functional, Mixed, Virtual |
| `cmc_center_level` | Selection `intermediate` / `final` | |
| `cmc_cost_destination` | Selection `product` / `period` | labels Product cost, Period cost |
| `cmc_output_driver_id` | M2o `cmc.cost.driver`, check_company | output unit |
| `cmc_date_from`, `cmc_date_to` | Date | empty = no bound; not required (commesse share the model) |
| `cmc_is_grouping` | Boolean | summary only: receives no cost, sums its children |

- `cmc_center_type` / `cmc_is_period` become `compute` + `store=True` + `readonly=False` from typology/level/
  destination, so every existing reader keeps working. Map (also the inverse of the migration, round trip):
  typology `auxiliary` → `auxiliary`; else level `intermediate` → `intermediate`; level `final` + `product` →
  `final`; level `final` + `period` → type False and `cmc_is_period` True. No typology and no level → unchanged
  (old records and writers that set `cmc_center_type` directly stay valid).
- ValidationError, exact text:
  - level `final` without destination → "Indicate whether the costs of the final center are product costs or period costs."
  - typology `productive`/`auxiliary` without driver → "Indicate the output unit of the center (e.g. direct labour hours, machine hours)."
  - `cmc_date_to < cmc_date_from` → "The end date of the center cannot be before its start date."
  - same `code` on two centres **with a typology** of the same company → "The code %(code)s is already used by another center."
- `unlink()` of a centre with analytic lines (any plan column, archived lines included) → UserError
  "The center %(code)s has movements: set an end date instead of deleting it." (`code` or, if empty, `name`).
  Without lines the delete goes through.
- Grouping = `cmc_is_grouping` **or** has `cmc_child_ids`: refused as rule / split / forcing destination with the
  existing message "Center %(center)s only sums its children and receives no cost: choose a child center."; QC-13
  counts its lines.
- QC-13 also counts the lines dated **after** the `cmc_date_to` of their centre (per line, in batch; query count
  independent of the number of lines). Lines up to the end date are fine.
## 2. Responsibility (cmc_base)
- `cmc.responsibility.center`: `responsibility_type` gains `discretionary` ("Discretionary expense");
  `parent_id` M2o self (check_company, index), `child_ids` O2m; cycle → ValidationError
  "The parent responsibility center creates a cycle in the hierarchy."; `assignment_ids` O2m.
- New `cmc.responsibility.assignment` (`_check_company_auto`): `responsibility_id` (required, cascade),
  `center_id` M2o account.analytic.account (required, check_company, ondelete restrict), `date_from` (required),
  `date_to`, `company_id` related stored. `date_to < date_from` → ValidationError
  "The end date of the assignment cannot be before its start date."
  Non-overlap per centre (bounds inclusive, empty = open) → ValidationError
  "The center %(center)s already belongs to %(responsibility)s in this period." (center = code or name,
  responsibility = its name).
- `center_ids` keeps the relation table `cmc_responsibility_center_account_rel` (record rules and
  `account.analytic.account.cmc_responsibility_ids` unchanged) but becomes computed stored = centres with an
  assignment valid at `context_today`, with inverse: an added centre → undated link = assignment from 1900-01-01, open (as the migration);
  a removed one → assignment closed yesterday (deleted if it starts today or later). Daily cron
  `cmc.responsibility.center._cmc_refresh_current_centers()` recomputes the stored set.
- `_cmc_responsibility_summary(date_from, date_to)` reads the **dated** assignments: a centre (with its
  descendants) counts only for the lines dated inside assignment ∩ period. Query count independent of lines.
- ACL: `group_cmc_user` 1,0,0,0 (DL-202), `group_cmc_manager` 1,1,1,1, `group_cmc_responsible` 1,0,0,0. Company rule
  `parent_of` (configuration, DL-003).
## 3. Cost object type `cmc.cost.object.type` (cmc_base)
- `company_id` (required, default env.company), `object_type` Selection `product` / `product_family` / `job` /
  `project` / `customer` / `channel` / `area` / `agent` / `production_order` / `business_line` / `service`,
  `active` (default True), `source` Selection `plan` / `attribute`, `plan_id` M2o account.analytic.plan,
  `read_rule` Selection `product` / `product_category` / `partner` / `sales_team` / `partner_area` / `salesperson`
  / `production_document`.
- `source`, `plan_id`, `read_rule`: compute store readonly=False from `object_type` (defaults FS-0103 §5.3):
  job, project → plan + `analytic.analytic_plan_projects`; product → product; product_family → product_category;
  customer → partner; channel → sales_team; area → partner_area; agent → salesperson; production_order →
  production_document; business_line, service → plan, no plan proposed.
- ValidationError: source `plan` without plan → "Indicate the analytic plan of the cost object type.";
  source `attribute` without rule → "Indicate the read rule of the cost object type.".
  Unique (company, object_type) → "The cost object type is already configured for this company."
- ACL and company rule as the assignment.

## 4. Classification (cmc_account)
- A rule (or split) destination whose `cmc_date_to` is before the line's reference date (DL-054) sends that share
  to the queue: reason `closed_center`, detail "Center %(code)s closed since %(date)s" (date = end date + 1 day,
  `format_date`). Open months only: closed months keep their photograph (I1, DL-090).

## 5. Migration `cmc_base` 19.0.1.14.0 `post-migrate.py` (`migrate(cr, version)`)
- `cmc_center_type` `auxiliary` → auxiliary/intermediate; `intermediate` → productive/intermediate; `final` →
  productive/final/product; `cmc_is_period` → functional/final/period. Only where typology is empty; no driver set
  (constraints are not re-run on old data).
- Each row of `cmc_responsibility_center_account_rel` without an assignment → assignment from **1900-01-01**, open.
  A centre linked to several responsibilities keeps all its links (logged warning, no choice by code).
