# Release notes — specs 2026-12, phase 0+1 «Numeri giusti» (2026-12-20)

Branch `feat/specs-2026-12-fase1`, commit `deabb2c` on top of `fix/cmc-anomalie-corso` @ 720d3c5. Pushed to `origin/feat/specs-2026-12-fase1`, not merged.

This release fixes the calculation errors E1-E13 of the gap analysis (`docs/specifiche-2026-12/20_gap_analysis.md` §4, §7). Each fix has an acceptance test carrying the figures of the specification or the manual (`tests/test_acc_fs*.py`). The architecture decisions are in `docs/adr/2026-12-fase1-AD-129-140.md`. The plan is in `docs/plans/2026-12-17-fase1-numeri-giusti.md`.

## Modules and versions

| Module | Version | Migration |
|---|---|---|
| `cmc_base` | 19.0.1.7.1 → **19.0.1.9.0** | 19.0.1.8.0 post, 19.0.1.9.0 post |
| `cmc_account` | 19.0.1.6.0 → **19.0.1.6.1** | none |
| `cmc_direct_costing` | 19.0.1.3.1 → **19.0.1.4.0** | 19.0.1.4.0 pre |
| `cmc_fin_analysis` | 19.0.1.2.0 → **19.0.1.3.0** | 19.0.1.3.0 post |
| `cmc_full_costing` | 19.0.1.4.0 → **19.0.1.5.0** | 19.0.1.5.0 post |
| `cmc_hr_timesheet` | 19.0.1.5.0 → **19.0.1.6.0** | 19.0.1.6.0 pre. New dependency: `project_account` (core, auto_install) |
| `cmc_job_costing` | 19.0.1.3.1 → **19.0.1.4.0** | 19.0.1.4.0 post |
| `cmc_kpi` | 19.0.1.2.0 → **19.0.1.3.0** | 19.0.1.3.0 post |
| `cmc_budget` | **19.0.1.3.1, unchanged** | none. Its code changed (dual-rate variable split, AD-129), but the version was not bumped |

`cmc_profitability` and `cmc_standard_cost` also changed code (E13, E7) without a version bump.

## Upgrade

Run `-u` on **all** cmc modules together, as in previous releases, with `--i18n-overwrite`:

```bash
odoo-bin -d <db> -u cmc_abb,cmc_abc,cmc_account,cmc_base,cmc_budget,cmc_direct_costing,cmc_fin_analysis,cmc_full_costing,cmc_hr_timesheet,cmc_job_costing,cmc_joint_costs,cmc_kpi,cmc_kpi_mrp,cmc_mrp,cmc_process_costing,cmc_profitability,cmc_scenario,cmc_standard_cost,cmc_suite,cmc_target_lcc,cmc_tdabc,cmc_timesheet_grid --i18n-overwrite --stop-after-init
```

`cmc_timesheet_grid` needs Enterprise: drop it from the list on a Community database.

| Migration | Effect |
|---|---|
| `cmc_base` 19.0.1.8.0 (post) | E6 / L1 RN-001: links each capacity analysis to its closing run when there is exactly one candidate (ambiguous ones are logged), then recomputes every capacity analysis. |
| `cmc_base` 19.0.1.9.0 (post) | AD-129: flags every done closing as «computed without the F/V split». AD-130: unlinks analyses linked to a closing of another period, re-links on the same period, and recomputes every capacity analysis. |
| `cmc_direct_costing` 19.0.1.4.0 (pre) | E11: decisions of type `special_order` become `quote`. Figures and verdicts stay as they are. |
| `cmc_fin_analysis` 19.0.1.3.0 (post) | E8: rewrites the OIC 10 formulas A.1 and B, only where the customer has not edited the shipped formula. |
| `cmc_full_costing` 19.0.1.5.0 (post) | AD-131: logs every done standard run with stamped direct costs in its period. Done runs are not rewritten. |
| `cmc_hr_timesheet` 19.0.1.6.0 (pre, SQL) | AD-139/140: sets the timesheet usage of each project. Projects on a center or period account, and the company's internal project, become `internal`; all others become `job`. The employee center stays empty. |
| `cmc_kpi_mrp` 19.0.1.2.0 (post) | m87: rewrites the texts of the manufacturing KPI library in every active language, only for library KPIs the customer has not edited. Measured on `cmc_f1_all`: 17 rewritten, 1 kept. Needs the `-u` of `cmc_kpi` too (its `description` becomes translatable). |
| `cmc_job_costing` 19.0.1.4.0 (post) | E12: re-plans **draft** baselines with risks only. Approved baselines and their status reports keep their numbers. |
| `cmc_kpi` 19.0.1.3.0 (post) | E9: no recompute. It logs how many done KPI runs keep the old score. |

**Not yet tried:** the upgrade on copies of `cmc_demo` and `cmc_corso`. All results above come from fresh test databases.

## Behaviour changes

### L1 — Cost base (E3, E5, E6; L1 RN-001, RN-003)

- **E3:** a line on a revenue account is never part of the cost base, even with a behaviour. Responsibility centers use the same single definition of the base.
- **E5:** the actual rollup respects the validity dates of the services between centers.
- **E6:** the capacity coefficient = fixed cost / capacity of the level + variable rate, with fixed cost taken **after** the rollup. Unused cost includes the cost received and is never negative. Above practical capacity there is a warning.
- **RN-001:** a capacity analysis links to a closing run of the same company, done, with the **same** period.
  - When only one closing qualifies, it is proposed automatically.
  - A closing read by an analysis cannot be reset until it is unlinked.
- **RN-003:** semi-variable and unclassified lines count as fixed, in both engines.

### L2 — Full costing (E1, E2; AD-129…133; L2 RN-001…RN-004)

- **AD-129:** the closing splits the cost received into fixed and variable, with the ratio of the center it comes from. Dual rate: variable = variable budget rate × actual service.
- **AD-130:** the capacity analysis and full costing read one pool per center.
  - The period of a full costing run must **equal** the period of its closing, in every mode.
  - With a done closing, the frozen closing values are read (L2 RN-002).
- **E1 (AD-131):** stamped direct costs leave the overhead pool in standard mode too. The standard/actual difference is a variance.
  - L2 RN-003: in standard mode, products that are not declared stay out. The M53 check now covers stamped products.
- **E2 (AD-132):** a center with lines on several drivers needs a **Cost Pools** split on the run, otherwise the run is refused. Each driver gets its own coefficient (FS-0206 AC-08: 13,6364 / 27,8031).
- **AD-133:** practical capacity is refused on a center with more than one pool.
- **With a labour transfer (L2 RN-001, rounds 1-2):**
  - full costing spreads the **net** pool and computes the rate and the unused cost on the **gross**;
  - hours used = product hours + hours transferred to the jobs;
  - a negative product pool is refused.
- **L2 declared limit:** see «What changes for users».

### L3 — Labour from timesheets (E4; AD-134…140; L3 RN-001…RN-003)

- **AD-135:** core timesheet lines leave the cost base. Jobs receive labour from a new monthly **labour transfer** (menu Labour Transfers). The transfer relieves the employee's center by the same amount, split F/V pro rata (AD-136).
- **New configuration:**
  - labour rate mode per company: `employee` (default) or `center`;
  - monthly labour rates per center (Proposed → Approved; only a Controller approves, with the button);
  - **Cost Center (labour)** on the employee;
  - **Timesheet Usage** on the project (Job / Internal activity / Excluded).
- **AD-137:** job costing and the core project panel ignore the transfer legs, so the job costing figures are unchanged.
- **L3 RN-001:** the company's «Internal» project (leave, training) is an internal activity, not a job.
- **L3 RN-003:** the transfer warns about hours of employees without a center and about hours at zero cost, with names and hours.

### L4 — Decisions (E10, E11, E13; L4 RN-001…RN-003)

- **E10:** operating leverage at break-even is «not defined» instead of 0, and below break-even it is negative, with a note.
- **E11:** «Special Order» is a differential analysis.
  - It takes into account capacity, committed volume, displaced sales, the minimum price (rounded up) and a target price.
  - The full-cost quote is now its own type, «Quote (full cost)».
  - L4 RN-003: volume and capacity must be greater than zero.
- **E13:** off-invoice discounts go on a separate «Revenue adjustments» line, and Σ lines = profit.
  - L4 RN-001: this also applies per customer, including a customer with a discount and no sales.
  - L4 RN-002: one MC% for the same run, by product and by customer.

### L5 — Verticals (E7, E8, E9, E12; L5 RN-001…RN-003)

- **E7:** mix and yield are computed only within the substitutable group, with quantities in the same unit of measure. Components that cannot be converted stay out, with a warning.
- **E8:** OIC 10 indirect: A.1 removes gains and adds losses on disposals, and B uses the disposal proceeds.
  - L5 RN-003: a warning when disposals look missing:
    - R1: fixed assets fall by more than depreciation;
    - R2: a new optional «Investments» input does not reconcile.
- **E9:** KPI score = value/target × 100 (higher is better) or target/value × 100 (lower is better). The cap is configurable per scorecard (`score_cap`, default 120).
  - L5 RN-001: with a negative target, the score is 100 + gap %.
- **E12:** the contingency is planned into the work packages, inside BAC and PV. The management reserve stays out.
  - L5 RN-002: a risk with an EMV must name a work package that has an estimate, otherwise planning is refused.

## What changes for users

- **Old and new runs side by side.** Done runs, closings and KPI runs are not rewritten: they keep the old figures until a user resets and recomputes them. A list can therefore mix runs computed with the old formulas and runs computed with the new ones.
- **Numbers change.**
  - The demo, the course and the video guides show figures from the old formulas.
  - Measured on cmc_demo:
    - Delta Servizi (company 6): the 2026 cost base goes from 2.575.567 to 2.179.248 (−396.319, −15,4 %) at `-u`. This is the timesheet double count leaving the base.
    - Company 1: −23.030 of timesheets.
  - Full costing with a net transfer, on the MON test case: products P1+P2 go from 43.125 to 20.625.
- **Closings computed before the F/V split** show a non-blocking warning on the capacity analysis and on the full costing run: «computed before the fixed/variable split: reset and recompute». Until then, the received cost reads as all fixed. Dual-rate closings (`cmc_budget`) get their variable share only after reset and recompute.
- **Analyses linked to frozen closings.** A cost posted after the closing (a late invoice dated in the period) enters the capacity analysis and full costing only if the closing is reopened and recomputed.
- **Standard costing.** Stamped products that are not declared in the run stay out, and their direct costs become variance. Check M53: it can now stop a run because of stamped products.
- **Order of operations: labour transfer → closing → full costing.** The labour transfer must be computed **before** the closing of the month. While a done closing covers the period, the transfer can be neither computed nor reset: reopen the closing first.
- **Transfers computed before this version carry no hours.** Practical-capacity runs on such a center are refused until the transfer is recomputed, which requires reopening the closing.
- **L2 declared limit.**
  - **Covered:** final centers, all fixed, on the timesheet-hours driver (practical basis only). «All fixed» means the gross variable pool is zero, including variable cost received from the closing. Stamped direct variable cost on products is excluded from that test.
  - **Refused:** any other transfer is refused by `_check_transfer_limit`, on both bases.
  - **Consequences:**
    - a production center that has variable costs (for example energy rolled over from a service center) and cedes hours is refused in full costing;
    - a non-final center whose employees cede hours is refused;
    - capacity analyses must use the «Ore dei fogli ore» driver (`feeder_key = timesheet_hours`). This is a name criterion, not a unit check. In cmc_demo, all 13 capacity analyses use other drivers.
    - On cmc_demo the variable cost (1,86 M) outweighs the fixed cost (0,63 M), so the limit hits almost every production center. No transfer exists there today.
  - The net/gross redesign is a separate future lot.
- **Variable cost received from the closing.** When the variable cost of a center that cedes hours comes from the closing rollup, the refusal says to move its variable costs to another center *or change the service allocation that brings them in*.
- **Employee center.** «Cost Center (labour)» on the employee is tracked in the chatter. A recompute of a past month uses the employee's **current** center. Example: an employee moves from MON to VER on 1/12, and October is recomputed in January: the 5.120 relief goes on VER. A per-month historical center is a future lot.
- **Access.** Timesheet Usage and the employee's labour center are reserved to CMC users. A project manager without CMC rights can no longer import projects from a CSV that contains the Timesheet Usage column.
- **cmc_budget** has no version bump: its code changes still load with the `-u` of all modules.

## Tests

- Full regression of the 22 modules after the last fixes (20/12): 0 failed of 3.121 tests.
- The four reds of the first run are closed:
  - `cmc_base` `test_t08_product_template_label`: fragile test, it now reads the English source label.
  - `cmc_mrp` `test_ac42_*` (×2): stale test, the queue domain lives in code since AD-124; the test now runs the action as a CMC user.
  - `cmc_kpi_mrp` `test_m87_fpy_states_its_rework_assumption`: real defect, `str(_lt())` stored in a non-translatable field. Fixed: `cmc_kpi.description` is translatable, `cmc_kpi_mrp` 19.0.1.2.0 writes the library texts per language, and its migration rewrites the untouched library KPIs.
- Unclassified cost lines queue (ronin RN-001): the server action has the path `cmc-unclassified-lines`, so a reload, a copied link or a bookmark reruns the filter. Checked on screen as a non-admin CMC user.
- Ronin: L1, L4 and L5 objections accepted and fixed. L2/L3: six rounds; round 6 found no sustainable objection.

## Still open

- Upgrade trials on copies of `cmc_demo` and `cmc_corso`, with before/after measures of capacity analyses and amounts.
- UX check of the new views (pools, labour rates, labour transfers, settings).
- Video guide and installation guide for the labour transfer.
- Release-notes fragments and `HISTORY.md` for the 8 bumped modules: skipped by user decision on 20/12, so the «Rilasci EsseTech» board will show these releases without entries.
- The net/gross redesign of the L2 declared limit, and the per-month historical employee center.
