# Technical plan — spec 03, direct costing, CVP and decisions (29/12/2026)

Base `7ba74c4`, branch `feat/specs-2026-12-fase2-03`. Decisions DL-285 onwards. Source in English, Italian in `i18n/it.po`.
Spec: `docs/specifiche-2026-12/03_direct_costing_cvr_decisioni.md` (main checkout, untracked). FS-03xx section 10 = acceptance criteria.

Invariants: every cost of the period is counted once (input = variable + specific fixed + common fixed + unclassified); a common
fixed cost is never spread on an object; a confirmed run is reproducible; an approved decision and its snapshot never change;
a company that configures nothing keeps its figures; every `sudo()` has a `# why`.

| Lot | Specs | Where | Shape |
|---|---|---|---|
| H1 | FS-0301 | `cmc_direct_costing`; bridge `cmc_direct_costing_budget` | `cmc.margin.scheme` (levels = cost object types), `cmc.margin.run` (run mixin) freezing `cmc.margin.fact` at the finest grain, `cmc.margin.statement` (read on demand, any dimension) |
| H3 | FS-0307, 0306, 0311 | `cmc_direct_costing` | document layer on `cmc.decision` (number, workflow, alternatives, classification, snapshot, revision, print, ex-post); constrained mix with several resources; replacement with discounting |
| H4 | FS-0312 | `cmc_profitability` | layered statement per customer / channel / area / agent, channel costs kept at channel level, reconciliation, service cost source, caution label |
| H2 | FS-0303, 0304, 0305 | `cmc_direct_costing` | `cmc.cvr.analysis` kept and extended: sources, change log, assumptions, leverage table, scenarios, sensitivity, goal seek, steps, declared mix |
| H5 | FS-0302 | new bridge `cmc_full_costing_margin` | `cmc.costing.reconciliation` (run): direct result, full result, fixed costs suspended and released |
| H6 | FS-0308, 0309, 0310 | `cmc_direct_costing` | the three decision types on the document layer, figures proposed from a margin run |

Order: H1, H3, H4 in parallel (own worktree and database), merge, then H2, H5, H6. H1 fixes the contract the others read:

- `cmc.margin.run`: `scheme_id`, `date_from`, `date_to`, `version_id`, totals `revenue_total`, `variable_total`, `specific_total`,
  `common_total`, `unclassified_total`, `input_total`, `result`; `fact_ids`.
- `cmc.margin.fact`: `bucket` in `revenue`, `variable_industrial`, `variable_commercial`, `variable_indirect`, `specific`, `common`,
  `unclassified`; `level` (1..3 for `specific`); dimension keys; `quantity`; `amount` (always positive for costs and revenue).
- `run._cmc_object_figures(dimension, record_ids)` -> `{record id: {quantity, revenue, variable, specific, cm1, cm2}}`:
  the only reader CVP, decisions and profitability use.

Tests first, one file per FS (`test_h_fs03xx.py`), figures of the spec, acting as the role the spec names.
