# Lot F contract — what was left of spec 01 (28/12/2026)

Base: merge commit 37225be, branch `feat/specs-2026-12-fase2-01-lotto-f`. Decisions DL-230 onwards. Source and strings in
English, Italian in `i18n/it.po`. The E7 settings fix (`cmc_account/models/res_company.py`, `account_analytic_account.py`,
`test_e7_settings.py`) is being committed on the Lot E branch: do not touch or rewrite those files here.

Invariants of every piece: a closed month never changes (I1); K = GL stays exact; constant query count; company isolation;
readers go through `_cmc_reader_scope`; every `sudo()` has a `# why`.

## F1. Sales channel and product family on revenues (FS-0108 AC-09/10, FS-0103 AC-11, RF-INT-015) — Must
- New bridge module **`cmc_sale`** (`depends`: `cmc_account`, `sale`; `auto_install: True`; author Giulia De Marco; 19.0.1.0.0).
- `account.analytic.line.cmc_team_id` M2o `crm.team` "Sales Channel", readonly, index btree_not_null.
- `_cmc_revenue_dims()` extended: the team of the invoice (`account.move.team_id`); on a credit note with `reversed_entry_id`, the
  team of the original line; a deferral entry takes the team of the invoices it defers when they agree (as the salesperson).
  What a line already holds wins over the data of today: moving a customer or an invoice to another team later does not change it.
- `cmc.cost.object.type` with `read_rule = sales_team`: `_cmc_revenue_by_object` returns {team: (amount, quantity)}, lines
  without a team under the empty record. Without `cmc_sale` the present UserError stays. Extend with a hook, not a copy.
- `post_init_hook`: fills the team of the revenue lines that already exist, closed months included (descriptive data, as DL-220);
  amounts, dates, quantity and origin do not change; a second run writes nothing.
- Product family: the core field `account.analytic.line.product_category` (related, live), shown and usable in group by. No new field.
- View "Revenues and quantities": column, search field and group by for channel (cmc_sale) and family (cmc_account).
- Out: channel of point of sale sessions (open question of FS-0108 §15), declared.

## F2. Summary by cost configuration (FS-0109 AC-07, §7.1 step 5) — Should
- `cmc.configuration.summary` TransientModel (cmc_account): `company_id`, `date_from`, `date_to` (default the current month),
  `line_ids` rows: `full` "Full cost", `figurative` "Figurative costs", `economic` "Economic-technical cost", from
  `_cmc_configuration_totals`. Computed on opening. "Open lines" on the first two rows.
- Menu Controlling → Analysis, groups Direction and the CdG users; a Responsible or a Project manager is refused (company total).
- AC: 282,000.00 / 10,166.67 / 292,166.67. Natures "to neutralize" are not subtracted: a note on the screen says so when
  one is declared (open question for the accountant).

## F3. Statement: PDF, and the copy kept at the close (FS-0110 §6, §8.4) — Should
- QWeb PDF `cmc_account.action_report_cmc_coge_statement` of `cmc.coge.statement`: the same rows and amounts as the screen,
  company, period, extraction date. Button "Print" beside "Export".
- At the close of an Actual month (after the state is closed, so it reads the photograph) the xlsx of the month is attached to
  the `cmc.control.period`. Reopen and close again: a new file, the previous one stays. A plan-version period: no file.
  One content builder for the export and for the close. No wkhtmltopdf inside the close (slow, and a failure would block it).

## F4. Cost functions declared by every engine; preloaded behaviors (FS-0102 §6, §8.3, AC-09) — Should
- Standard variance: `_cmc_add_assumptions(split["assumptions"])` → register. Budget forecast: the texts become
  `assumption_ids` of the forecast version. CVR: readonly `assumptions` Text (functions used, months out of range), refreshed
  with the derivation. Numbers do not change.
- `action_load_starter_plan` also creates, only for the natures it creates and only when the driver exists: N.MAT.01 variable on
  `MRP_PRODUCED_QTY`, N.GOD.01 fixed, N.SER.02 semi-variable on `MRP_MACHINE_HOURS`; valid from 1 January of the current year.
  No behavior is created on an upgrade, and none for a nature the company already had.

## F5. Smaller pieces
- **xlsx import of measures** (`cmc.measure.import`): .xlsx with the same four columns, first sheet, numbers as numbers; same
  messages and row numbers as the CSV; a broken file → UserError. CSV unchanged.
- **Consumptions by job** (cmc_stock, §6): entry under Recording with the stock lines booked on a job (an account that is not a
  center), grouped by job; consumptions of centers out.
- **Review for new products** (FS-0104 AC-12 second half; cmc_account): at the close, revenue of the month on products whose first
  revenue is after the last review / revenue of the month with a product > `cmc_new_product_threshold` (company, default 10 %,
  in the settings) → activity "Review the model: new products are %s%% of the revenues since the last review". Never blocks. No review date → nothing.
- **Center closed while rules point to it** (FS-0103 §7.2; cmc_account): non-blocking warning on the center form: "%(count)s
  classification rule(s) point to center %(center)s after %(date)s: update them" plus the rule names. Destination and
  split lines count; archived rules and rules that end before the date do not.
- **Rules from and to a file** (RF-INT-022): the standard Odoo export/import of `cmc.classification.rule` round-trips, split
  included, and a bad row is refused with its message. A test proves it; code only if it fails.
- **QC-05**: when passed, its message says that the transfers sum to zero (today it says "do not sum to zero: 0.00").

## Addendum after ronin (RN-144..146, 28/12) — F6 to F9
### F6. Missing standard drivers and their collection (FS-0104 §6, §7.1 step 1; RF-BAS-020) — Must
Same mechanism as `INVOICE_LINES`: a shared `cmc.cost.driver` (noupdate data, source feeder, statistical, transaction unless
said) plus a profile in `_cmc_feeder_profiles()`. No change to the engine.
- **cmc_stock** `STOCK_MOVES` "Stock moves" (`cmc_stock.cmc_measure_stock_moves`, key `stock_moves`): number of `stock.move` in state
  done, by `date`, one figure per company and month (no center, no object). Every done move counts once, returns included.
- **cmc_sale** `SALE_ORDERS` "Sales orders" (`cmc_sale.cmc_measure_sale_orders`, key `sale_orders`): number of `sale.order` in state
  sale, by `date_order`, per customer (object type customer, `partner_id`). A quotation or a cancelled order does not count.
- **cmc_account** `SOLD_QTY` "Sold quantity" (`cmc_account.cmc_measure_sold_qty`, key `account_sold_qty`, measure_type intensity left
  empty as `MRP_PRODUCED_QTY`): quantity of the posted customer invoice lines with a product, in the unit of the product, per
  product; credit notes (`out_refund`) subtract. From the invoices, as the revenues of FS-0108. Lines without a product are out.
- `date_order` and `stock.move.date` are datetimes: the month is the one the existing datetime feeders use. A closed month is never collected again (existing rule).
### F7. One screen for every operational consumption (FS-0108 §8.2: 112,000.00) — Must
"Stock Consumptions" also lists the materials of production orders: the same lines as row H of the statement, so the total of the
screen equals row H. One source for the domain: `account.analytic.line._cmc_consumption_domain(company, date_from=None, date_to=None)`,
or the row H contribution reused; `cmc_stock` must not depend on `cmc_mrp`. Without cmc_mrp nothing changes. The list shows the
description, so that a production line is readable (it has no stock source). "Consumptions by Job" stays as it is.
### F8. Bridges installed by an update (RN-144) — Must
Odoo installs an `auto_install` module only when one of its dependencies is being installed: on a database that already has CMC and
Sales `-u cmc_account` leaves `cmc_sale` uninstalled, and its hook never runs (seen on cmc_f2_f02; same for `cmc_account_asset`, on
cmc_f2_fui). A post-migrate of cmc_account, in `migrations/19.0.1.17.0/`, calls `button_install()` on the bridges `cmc_sale` and
`cmc_account_asset` that are uninstalled and whose other dependency (`sale`, `account_asset`) is installed. The loop of
`load_modules` then installs them in the same run. A bridge without its dependency stays uninstalled; a second run does nothing.
### F9. The kept statement can be reached (RN-145) — Should
`cmc.control.period.cmc_statement_attachment_ids` (cmc_account, computed, readonly): the xlsx kept on the period, newest first.
On the period form a page "Statements kept at the close" lists name, date and download, hidden when empty, for the profiles that
open the form. Reopened and closed again: two rows.

## Addendum after the browser check (28/12) — F10
1. **Drill-down ("Open lines")** of the statement, of the configuration summary and of the quality checks: analytic lines open in the
   suite's own cost list (`cmc_base`, the one of Cost Entries), never in the timesheet list: amount visible, no "New". One helper in
   `cmc_base`: `account.analytic.line._cmc_open_lines_action(name, domain)`, used by all three.
   On a model the user cannot read (the Controller has no accounting rights on journal items) the click raises a UserError:
   "The journal items behind this row need the accounting rights: ask whoever keeps the accounts." No rights are widened, no sudo.
2. **Summary by configuration**: with changed dates not yet saved, a button on a row only says "save first". The buttons move to
   the form: `action_open_full` "Full cost lines", `action_open_figurative` "Figurative cost lines" on `cmc.configuration.summary`
   (a form button saves first). The row method stays, its button goes.
3. **Statement**: changing the period on screen empties the rows until Compute (or Print/Export, which save and recompute): never the
   header of one period over the rows of another. `write()` recomputes when the statement had rows BEFORE the write.
4. **File names**: export `<company> <YYYY-MM>[_<YYYY-MM>].xlsx`; kept copy `<company> <YYYY-MM> (<close date and time, user time zone, YYYY-MM-DD HH.MM>).xlsx`.
   The company name is kept as it is ("Alfa Meccanica S.r.l. 2026-10.xlsx"). Two closes of a month give two different names.
5. **xlsx content**: headers translated, period and dates in the user's language format.
6. **Starter plan button**: the list refreshes after the load. **Import measures**: the result dialog has the title "Import Measures";
   labels "Rows imported" / "Rows rejected"; Italian button "Importa".
7. **Behavior** display name: nature and start date, not `cmc.cost.behavior,4`.
8. **Older defect, separate commit**: an accountant or an internal user who may read an analytic account gets an access error on its form
   (`cmc_attribute_value_ids`, analytic lines). The form opens without the parts he cannot read.
Not here, declared: number format of the CVR what-if tables; raw codes OTHER / CTRL.
