# cmc_suite

Odoo 19 management control (controllo di gestione) suite: cost taxonomy and centers, closing
(ribaltamento), full costing, direct costing / CVR, ABC, joint costs, TDABC, plus bridges to
accounting, timesheets and manufacturing.

| Module | Role |
|---|---|
| `cmc_base` | cost taxonomy, cost centers, Cost Entries, closing runs, capacity, cockpit, run lifecycle (`cmc.run.mixin`) |
| `cmc_full_costing` | full cost per product (single/multiple base), figurative costs |
| `cmc_direct_costing` | contribution margin, CVR / break-even, decisions |
| `cmc_account` | classification rules, manual overrides, Unclassified queue, bridge profiles hook |
| `cmc_hr_timesheet` | timesheet hours as direct labour (MOD) |
| `cmc_mrp` | manufacturing materials (MP) and labour; labour twin exclusion |
| `cmc_abc` / `cmc_tdabc` | activity-based and time-driven activity-based costing |
| `cmc_joint_costs` | joint and by-product cost allocation |
| `cmc_timesheet_grid` | Enterprise bridge: classify validated timesheets |
| `cmc_suite` | installs the whole suite |

## Conventions

- **Sign:** a cost is a negative analytic amount (Odoo's sign). `cmc_cost_amount` shows it positive.
- **Runs:** compute from draft; a computed run and its results are locked; *Reset to Draft* deletes
  the results. A closing cannot be reset while a computed costing reads it.
- **Bridges:** declare a profile in `_cmc_bridge_profiles()`; never override `_cmc_auto_classify`.
- System writes use `object()` context sentinels (`CMC_AUTO`, `CMC_GATE`, `CMC_RUN_STATE`), never booleans.

## Tests

```bash
createdb X
odoo-bin -d X --addons-path=odoo/addons,enterprise,<this repo> -i cmc_suite --without-demo=False --stop-after-init
odoo-bin -d X --addons-path=... -u <all 10 modules> --test-enable \
  --test-tags=/cmc_base,/cmc_full_costing,/cmc_direct_costing,/cmc_account,/cmc_hr_timesheet,/cmc_mrp,/cmc_abc,/cmc_joint_costs,/cmc_tdabc,/cmc_suite \
  --stop-after-init
```

`-u` must list every module, otherwise only a couple of tests run.

To upgrade an existing database, run `-u` on **all** cmc modules with `--i18n-overwrite`: without it,
Odoo keeps the Italian terms already in the database.

### Upgrade to the release of 2026-12-30, in this order

Try it on a copy of the database first.

1. **Before the update**, check the timezone on the working calendar of each company. Dates now follow it. Correcting it
   afterwards recomputes the on-time flag of every past transfer, closed months included.
2. Before the update, list the documents that change month (read-only):
   `psql -d <database> -f scripts/count_company_day_shift.sql`
3. Run `-u` on all cmc modules with `--i18n-overwrite`. The new modules `cmc_abc_comparison`, `cmc_direct_costing_budget`
   and `cmc_full_costing_margin` install by themselves when the modules they depend on are installed.
4. Fill `MONTHS` in `scripts/refresh_company_day_months.py` with the months listed at step 2 and run it in the Odoo shell.
   It saves nothing until `APPLY` is `True`. Without it, a document across two older open months counts in both.

Closed months, confirmed runs, posted cost lines and the data of the previous Time-Driven ABC are not rewritten.

**Manufacturing orders without work orders** (`cmc_mrp` 19.0.1.9.3): the materials cost on the day the order is closed, no longer
on its planned end. Close the orders within the month. Lines already booked keep their date: after the update,
`psql -d <database> -f scripts/count_mrp_cost_days.sql` counts them (read-only). It also
lists the orders whose last work order ended before the closing: those lines are correct, do not move them.

Known limit, not new: when the last work order is cancelled, or the work orders end out of sequence, the costs may still take
the planned end or the end of the wrong work order.
