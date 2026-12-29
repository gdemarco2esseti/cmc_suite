# Technical plan — spec 02, cost centers and full costing (29/12/2026)

Base `44af08a`, branch `feat/specs-2026-12-fase2-02`. Decisions DL-250 onwards. Source in English, Italian in `i18n/it.po`.

Invariants: a closed month never changes; a company that configures nothing keeps its figures; every cost is counted once
(cost of the period = products + unused capacity + period costs); a confirmed run is reproducible; every `sudo()` has a `# why`.

| Lot | Specs | Where | Shape |
|---|---|---|---|
| G1 | FS-0201, 0202, 0203 | `cmc_base` | `cmc.localization.rule`, `cmc.closing.rule` on `cmc.rule.mixin` (dated, justified, locked by a confirmed closing); the closing engine reads them and freezes the cost analysis matrix (`cmc.cost.analysis.line`, pre and post) and every quota |
| G2 | FS-0204, 0205 | `cmc_budget` | dual rate with reserved capacity (`cmc.capacity.booking`), internal price lists with six criteria |
| G3 | FS-0206, 0207, 0208 | `cmc_full_costing`, bridge `cmc_full_costing_mrp` | `cmc.cost.pool` with a reference capacity, `cmc.cost.configuration` (levels), one solver without side effects, sheet lines on `cmc.costing.result`; hours from work orders and routings |
| G4 | FS-0209, 0210, 0211 | `cmc_full_costing`, bridges `cmc_full_costing_stock`, `cmc_full_costing_sale` | `cmc.inventory.valuation` (run), `cmc.income.statement` (read on demand), `cmc.price.policy`, `cmc.offer.check`; comparison and standard cost proposal; quotation button |

Figures of acceptance: the guide case «Meccanica Esempio S.r.l.», January 2027, written in the spec; one shared fixture
(`cmc_base/tests/meccanica_common.py`, `cmc_full_costing/tests/sheet_common.py`). Tests act as the role the spec names.
