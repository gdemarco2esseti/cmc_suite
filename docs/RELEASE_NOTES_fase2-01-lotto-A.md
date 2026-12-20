# Release notes — specs 2026-12, phase 2 area 01, lot A «Fondamenta» (2026-12-21)

Branch `feat/specs-2026-12-fase2-01` on top of `fix/review-2026-09-17` @ 0bf532f. Local commit only: not pushed, not merged.

Spec: `docs/specifiche-2026-12/01_fondamenta_integrazione.md` FS-0105 (RF-BAS-025…029, AC-01…14) and FS-0111
RF-BAS-031 (multi-company). Decisions: `docs/decisioni.md` DL-001…030. Plan: `docs/plans/2026-12-20-fase2-01-lotto-A.md`.

## What changes for the users

- **Controller** (`group_cmc_manager`)
  - New menu *Analysis → Control Periods*. Generate the months, close one, reopen it with a reason. Every
    close and reopen is kept in the history.
  - While a month of the Actual is closed:
    - it refuses new or changed costs, measures, manual classifications and run recomputations;
    - accounting can still correct a bill of that month. The month keeps its line, and the reversal appears in the
      first open month with the original competence date (DL-021).
  - The *Unclassified* costs block the close above the threshold set in *Settings*.
- **Analyst** (`group_cmc_user`)
  - Reads the control periods (read-only) and the new *Analysis → Run Register*. The register has one row per
    computed run: number `EL-YYYY-MM-NNN`, method, period, author, input snapshot, «inputs changed».
  - Cannot confirm a run.
  - Blocked by a closed month, the analyst reads «ask a Controlling Manager to reopen it».
- **Controller on the register**
  - Confirms a computed run.
  - A confirmed run cannot be reset while the runs it uses are unconfirmed, or while a confirmed run uses it.
- **Plan versions**
  - Copying an approved version makes «<name> rev.N». Approving it supersedes the previous revision of the same
    lineage and makes it the reference.
- **Everybody with several companies active**
  - Cost data (runs, lines, versions, measures, periods, register) now follows the companies active in the switcher
    (`company_id in company_ids`), no longer the parent/child tree.
  - Configuration (elements, drivers, rules, cost objects…) still follows the tree (DL-003/014).
- **Production and warehouse users**
  - A work order or a stock move that rewrites the analytic line of a closed month is refused, with «ask a
    Controlling Manager to reopen it» (DL-028/030, see the limits).

## Modules and versions

| Module | Version | Migration |
|---|---|---|
| `cmc_base` | 19.0.1.9.2 → **19.0.1.11.0** | none (new models; periods generated on update) |
| `cmc_account` | 19.0.1.6.1 → **19.0.1.8.0** | none |
| `cmc_job_costing` | 19.0.1.4.1 → **19.0.1.5.0** | 19.0.1.5.0 pre: `cmc_superseded` moves onto `superseded` |
| 14 modules with record rules only | patch +1 | none (rules reloaded) |

The 14 modules are `cmc_abb`, `cmc_abc`, `cmc_budget`, `cmc_direct_costing`, `cmc_fin_analysis`, `cmc_full_costing`,
`cmc_joint_costs`, `cmc_kpi`, `cmc_process_costing`, `cmc_profitability`, `cmc_scenario`, `cmc_standard_cost`,
`cmc_target_lcc` and `cmc_tdabc`. Translations were updated in 21 modules: the run fields now carry Italian labels
everywhere.

## Upgrade

Run `-u` on all cmc modules together, with `--i18n-overwrite`, as in previous releases. Tested on a copy of
`cmc_demo` (21 modules, from 19.0.1.6.1 of `cmc_base`): no error. It created 96 periods and no register rows, and 34
`parent_of` rules remain, all on configuration models.

## Limits (declared, not defects)

- **Runs computed before the release** have no register row and no snapshot until they are reset and computed again.
- **The snapshot holds costs (center × element) and measures (driver × center).** Capacities, rates and cost functions
  stay out until lot C. Runs without a date span (ABB, cash budget, EVM, financial analysis, LCC, scenarios) take no
  snapshot (DL-010/022).
- **Production and warehouse lines of a closed month.** The core rewrites them by itself (`mrp_account` work-centre
  hours, `stock_account` moves), and the close refuses the rewrite. The user is sent to the Controller. The full remedy
  (the difference in the first open month) is a separate lot (DL-028, open question).
- **Existing approved versions** get `is_reference` only when a new revision of their lineage is approved.
