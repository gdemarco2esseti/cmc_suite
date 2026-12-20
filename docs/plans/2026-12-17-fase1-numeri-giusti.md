# Piano tecnico — Fase 1 «Numeri giusti» (specifiche 2026-12)

> Data 17/12/2026 · Flusso `~/.claude/odoo-delivery.md` Fase 1 · Stato: DA APPROVARE
> Fonte: `docs/specifiche-2026-12/20_gap_analysis.md` §4 e §7 (copia di lavoro nel checkout principale,
> non tracciata), dettagli `gap/gap_0x`, `21_audit_tecnico_trasversale.md`, specifiche 01-08.
> Decisioni dell'utente (17/12): Fase 0+1, ramo da `fix/cmc-anomalie-corso`, nomi `cmc_*`,
> «segui la gap» (E13 inclusa; la gap è il riferimento anche per le scelte di metodo).

## 0. Bootstrap

| Voce | Valore |
|---|---|
| Ticket | nessuno: lavoro interno di prodotto (la catena parte dalla gap analysis) |
| Ramo / worktree | `feat/specs-2026-12-fase1` in `.worktrees/specs-fase1`, da 720d3c5. Niente push senza OK |
| Python | `/Users/2st/.conda/envs/odoo-19/bin/python` |
| Addons path | `odoo/addons,enterprise,custom/cmc_suite01/.worktrees/specs-fase1` |
| DB di test | nuovo, pulito, **con demo**: `cmc_f1_<lotto>` (uno per corsia, porte HTTP distinte); mai `cmc_all`/`cmc_demo` |
| DB per popolazione / prima esecuzione | copie di `cmc_demo` e `cmc_corso` (seed Meccanica / Latteria Valverde): nessun db cliente reale ha la suite |
| OCA scout | N/A: correzione di motori esistenti, scouting già fatto a ottobre (`docs/analysis/gap-manuali-2026-10/11_oca_scout.md`) |

## 1. Pacchetto d'accettazione (prima dei fix)

Per ogni errore `odoo-test-writer` scrive un test **rosso** con i numeri della specifica, in un file
`tests/test_acc_<FS>.py` del modulo, docstring con FS/AC e riga del manuale. I test che oggi **fissano il
comportamento sbagliato** si riscrivono nello stesso giro (non si cancellano in silenzio):

- `cmc_full_costing/tests/test_wp04_actual_prime_cost.py:92` `test_fc04_standard_mode_keeps_direct_lines_in_pool` (+ «ruling 1» in `test_wp04_ronin_regressions.py`)
- `cmc_hr_timesheet/tests/test_timesheet_mod.py:67` `test_no_double_imputation`
- `cmc_base/tests/test_wp01_capacity_levels.py:55` `test_five_level_coefficients`, `test_fix_course_b1.py:418`
- `cmc_kpi/tests/test_kpi_run.py` (docstring 116,67 e `test_score_capped`), `common.py:104`
- `cmc_direct_costing/tests/test_cvr.py:44` `test_leverage_zero_uo`, `test_wp10_quote.py:42-76`
- `cmc_job_costing/tests/test_evm_baseline.py:78`, `test_evm_change.py:41`
- `cmc_fin_analysis/tests/test_fin_engine.py:198` (si integra con il caso Beta, non si cambia)

## 2. Errori, causa, correzione, oracolo

| # | Modulo · riga | Correzione (dalla spec) | Oracolo (AC) | Taglia | Dati salvati |
|---|---|---|---|---|---|
| E3 | `cmc_account/models/account_analytic_line.py:45-54`, `cmc_base/models/cmc_responsibility.py:97` | Riga su conto di ricavo sempre fuori dalla base di costo; **una** definizione della base, usata anche dai centri di responsabilità | caso costruito: QAC Meccanica, primo 162.000 invariato con una fattura cliente classificata su TAG (FS-0202) | S | ricalcolo |
| E5 | `cmc_base/models/cmc_closing.py:83-95` | `_proportion_maps` filtra con `_cmc_period_domain` | FS-0203 AC-05/06/07 + servizio scaduto che non cambia i numeri | S | ricalcolo |
| E1 | `cmc_full_costing/models/cmc_costing.py:48-59, 312-370` | In modalità standard i diretti consuntivi escono dal pool (indiretti = pool − diretti); la differenza standard/consuntivo va come scostamento, non nel costo pieno | FS-0208 AC-01/02/03 (Cinquini r.6329: 93,10 / 123,10 / 143,10 / 165,50) | M | ricalcolo + nota |
| E2 | `cmc_costing.py:504-507` | Pool omogeneo per base: un centro con più driver si divide in pool per driver con quota esplicita; coefficienti = pool_k / base_k; base mista senza ripartizione → errore bloccante | FS-0206 AC-06 (Cinquini r.4351: 172.656,21 / 268.224,19) e AC-08 (13,6364 · 27,8031) | M | nuovo dato (quota pool per driver) + migrazione |
| E6 | `cmc_base/models/cmc_capacity.py:115-157` | Coefficiente = CF/capacità_livello + v, con CF dopo il ribaltamento; inutilizzato include il ricevuto, mai negativo (sopra la pratica: avviso) | FS-0207 AC-06/07 (2,5000…3,0000; Z 1.800 Y 600 inut. 800), AC-01/02/04 Meccanica (11.323,07) | M | campi stored → migrazione + ricompute |
| E4 | `cmc_hr_timesheet/models/account_analytic_line.py:55-73` | Riga di rilocazione: MOD sulla commessa e −stesso importo sul centro del dipendente, tariffa per azienda (costo orario / tariffa centro) | FS-0107 AC-01/02/04 (C-101 15.000, C-102 7.500, MON −22.500; totale 48.000 invariato) | L | nuove righe; solo periodi aperti |
| E7 | `cmc_standard_cost/models/cmc_standard_variance.py:181-187` | Mix/rendimento solo nel gruppo sostituibile, quantità convertite nella stessa UoM; UoM incompatibili → mix 0 + avviso | FS-0508 AC-03 (prezzo 45,00 F, mix 400,00 S, rendimento 300,00 S, tot. 655,00 S) | S-M | ricalcolo |
| E10 | `cmc_direct_costing/models/cmc_cvr.py:272-274, 337` | Leva «non definita» al pareggio (vuota + indicatore), negativa sotto il pareggio con nota | FS-0303 AC-05/06 (4,00; −5,00; n.d.; 7,00; 2,50; 2,00) | S | campo nuovo, piccola migrazione |
| E11 | `cmc_direct_costing/models/cmc_decision.py:214-226` | «Ordine speciale» a margine differenziale con capacità e vendite spiazzate; il preventivo a costo pieno diventa un tipo di decisione a sé | FS-0310 AC-01/02/03/04/06 (+6.000 min 32,00; −5.000 min 37,67; 48,30; rifiutare a 29) | M | campi nuovi + migrazione del tipo |
| E13 | `cmc_profitability/models/cmc_profit_engine.py:538-541` vs `cmc_direct_costing.py:114-117` | Sconto fuori fattura su una riga propria «rettifiche ricavi» (il vincolo resta), quadratura Σ = utile | FS-0301 (1.220.000 / 76.000), FS-0312 AC-03 (80.000) + caso costruito con sconto fuori fattura | S | nessuna |
| E12 | `cmc_job_costing/models/cmc_evm_run.py:100-122` | Contingenza assegnata ai WP dentro BAC e PV; riserva di gestione fuori | FS-0605/0606 C-27-014 (BAC 200.000; CPI 0,882; SPI 0,828; EAC 226.666,67; TCPI 1,250) | S-M | BAC salvati → rielaborazione |
| E8 | `cmc_fin_analysis/data/cmc_fin_scheme_data.xml:791, 827` | A.1 − plusvalenze + minusvalenze; B = −investimenti + prezzo di realizzo (fonte nuova in mappatura) | FS-0810 AC-04 Beta (A 216.000, B −240.000, C +50.000, Δ +26.000) | M | record di schema `noupdate` → migrazione |
| E9 | `cmc_kpi/models/cmc_kpi_run.py:18, 44-54` | Alto = v/t×100, basso = t/v×100, tetto configurabile (default 120) | FS-0803 AC-04/05/06 (91,67; 120,00; 66,67; totale 90,97) | S-M | campo nuovo, punteggi ricalcolati |

## 3. Lotti e ordine

Corsie su perimetri disgiunti (chiusura delle `depends`); una corsia = test rossi → fix → QA → ronin.

1. **L1 Base di costo** (`cmc_base`, `cmc_account`): E3 → E5 → E6. Prima di tutto, perché tutti i motori leggono `_cmc_cost_groups`.
2. **L2 Full costing** (`cmc_full_costing`): E1 → E2. Dopo L1.
3. **L3 Personale** (`cmc_hr_timesheet`): E4. Dopo L1.
4. **L4 Decisioni** (`cmc_direct_costing`, `cmc_profitability`): E10, E11, E13. In parallelo a L2/L3.
5. **L5 Verticali** (`cmc_standard_cost` E7 · `cmc_job_costing` E12 · `cmc_fin_analysis` E8 · `cmc_kpi` E9): in parallelo, ognuno la sua corsia.

Ruoli: `software-architect` solo per E2 e E4 (nuovo dato, AD-NNN con contratto d'invarianti: conservazione dei totali);
`odoo-dev-lead` per E2, E4, E11 (modello + vista); gli altri mono-layer → `odoo-model-dev` diretto.
`odoo-security-reviewer` dove nasce un model o una regola nuova (E2, E4). `ronin` a fine di ogni lotto, subagent vero.
Chiusura: **corsa d'unione** su un db pulito con tutti i 22 moduli (regressione completa, oggi 2.883 test).

## 4. Migrazioni e rilascio

- Ogni modulo che cambia dati salvati porta `migrations/19.0.x.y.z/` e bump di versione con la skill `release-notes` (frammento + `release_check.py`).
- Regola 1 del doc 00: un periodo/elaborazione **confermata** non si riscrive. La migrazione marca le elaborazioni toccate come «da ricalcolare» e lascia i numeri vecchi; il ricalcolo è un'azione esplicita.
- Prova di upgrade su copie di `cmc_demo` e `cmc_corso` (lezione di ottobre: le migrazioni sistemavano solo i dati futuri).
- Niente push, niente merge su `fix/review-2026-09-17` o `19.0-main` senza OK.

## 5. Rischi

1. **I numeri cambiano davanti a chi li ha visti**: demo commerciale (`cmc_demo`), corso Latteria Valverde e 17 video-guida mostrano risultati calcolati con le formule vecchie. Gate popolazione: per ogni lotto, quante elaborazioni e quanti euro cambiano su `cmc_demo` e `cmc_corso`.
2. **Test che certificano l'errore**: almeno 9 file; riscriverli è parte del lavoro, non un effetto collaterale.
3. **E4 è il più grande** (rilocazione): tocca job costing (AC dell'EVM), TDABC, chiusura. Rischio di doppio storno con paghe già distribuite: invariante «totale azienda prima = dopo».
4. **E3 ed E13 senza esempio nei manuali**: oracolo costruito, dichiarato come tale nel test.
5. **Specifiche in bozza v0.1** con domande aperte: se una AC cambia dopo la revisione, cambia il test.

## 6. Stima

Somma delle taglie: 3 S + 3 S-M + 5 M + 1 L + E13 S. La gap dice 25-35 gg-uomo (con il pacchetto d'accettazione).
In esecuzione AI-assistita: L1+L4+L5 in 2-3 sessioni, L2+L3 in 2 sessioni, più corsa d'unione e prove di upgrade.
