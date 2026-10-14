# CMC – Cost Management Suite (cmc_suite)

Modulo **ombrello** della suite CMC per Odoo 19 Community. Non aggiunge modelli propri:
dipende da tutti i moduli della suite e li installa in un unico passaggio.

## Obiettivo

Dare un **unico punto di installazione** per l'intera suite di controllo di gestione,
invece di installare i 19 moduli uno a uno. Utile per un ambiente demo/produzione dove
si vuole avere subito disponibili tutte le metodologie di costing, i bridge dati, il
budget, i KPI e l'analisi di bilancio.

Moduli inclusi (19):

- `cmc_base`: fondamenta: tassonomia costi, centri, ribaltamento, capacità, Cruscotto
- `cmc_abc`: Activity-Based Costing multistadio e Activity-Based Management
- `cmc_tdabc`: Time-Driven ABC (capacity cost rate + time equations)
- `cmc_full_costing`: costo pieno (4 configurazioni) + costi figurativi
- `cmc_direct_costing`: direct costing, CVR/break-even, leva operativa, decisioni
- `cmc_joint_costs`: ripartizione costi congiunti e sottoprodotti
- `cmc_account`: bridge contabilità → controllo di gestione (mapping + classificazione)
- `cmc_fin_analysis`: riclassificazione di bilancio, indici, rendiconto finanziario
- `cmc_hr_timesheet`: bridge costo del lavoro (MOD) da timesheet
- `cmc_mrp`: bridge costo primo (MP+MOD) da produzione
- `cmc_budget`: budget master/flessibile, rolling forecast, scostamenti
- `cmc_job_costing`: costo di commessa, ore × tariffa, overhead, WIP, EVM
- `cmc_standard_cost`: schede di costo standard, scostamenti di produzione
- `cmc_profitability`: redditività cliente/prodotto/canale, whale curve, price waterfall
- `cmc_target_lcc`: target e kaizen costing, LCC con VAN
- `cmc_process_costing`: costo per processo (unità equivalenti, scarti)
- `cmc_abb`: Activity-Based Budgeting
- `cmc_scenario`: scenari, Monte Carlo / Latin Hypercube, tornado
- `cmc_kpi`: libreria KPI, target, semafori, scheda di valutazione bilanciata

Si installano **automaticamente**, pur non essendo elencati nel manifest:

- `cmc_kpi_mrp` (KPI di processo da produzione): quando sono presenti `cmc_kpi` e `cmc_mrp`;
- `cmc_timesheet_grid` (classificazione dei fogli ore validati): solo se è presente
  **Odoo Enterprise** (richiede `timesheet_grid`); in Community non compare.

I bridge portano con sé le rispettive dipendenze Odoo: installando `cmc_suite` verranno
installate anche **Contabilità** (`account`), **Timesheet** (`hr_timesheet`),
**Produzione** (`mrp_account`) e **Magazzino** (`stock`), con le relative app nel menu.

## Configurazione (step-by-step)

1. Verifica che `custom` sia nell'`addons_path` (`config/odoo.conf`).
2. **App → Aggiorna elenco app**.
3. Cerca **"CMC - Cost Management Suite"** e clicca **Installa**.
4. Odoo installa a cascata tutti i moduli in tabella (incluse le app Odoo richieste, se non
   già presenti). L'installazione è lunga.
5. Assegna agli utenti un gruppo della sezione **Controllo di gestione**
   (Impostazioni → Utenti e aziende → Utenti, scheda *Diritti di accesso*):

   - **Utente controllo di gestione**: tutti i menu tranne *Configurazione*;
   - **Responsabile controllo di gestione**: vede solo la scheda *Performance*;
   - **Manager controllo di gestione**: accesso completo, compresa *Configurazione*.

   Senza uno di questi gruppi l'app non compare nel menu principale.

## Utilizzo (step-by-step)

1. Apri l'app **Controllo di gestione** dal menu principale. La prima voce è il
   **Cruscotto** del controller: periodo, indicatori, anomalie e stato delle elaborazioni
   di tutte le metodologie installate.
2. Per i passi di avvio apri **Configurazione › Guida configurazione**, che accompagna
   nell'ordine: centri di costo → registrazioni → servizi inter-centro → ribaltamento
   (in *Chiusure*), poi una metodologia di costing.
3. Per un ciclo completo sullo stesso periodo segui l'ordine: **chiusura centri →
   costing/ABC/TDABC/joint → CVR/direct costing**.
4. Per il dettaglio di ciascuna metodologia, vedi il README del modulo specifico
   (`custom/cmc_*/README.md`).
5. Per popolare rapidamente un ambiente **di prova** con dati coerenti, esegui
   `scripts/cmc_seed_full.py` (vedi intestazione script per i parametri di connessione).
   **Attenzione**: lo script imposta la password dell'utente `admin` a `admin`; non va
   mai lanciato su un database condiviso o di produzione.

## Note

- `cmc_suite` è solo un aggregatore: disinstallarlo **non** rimuove i moduli dipendenti
  già installati (comportamento standard Odoo). Per rimuovere la suite si disinstallano i
  singoli moduli, partendo da quelli più a valle.
- Se non servono produzione o timesheet, installa i moduli singolarmente invece di
  `cmc_suite` (evita di tirare dentro `hr_timesheet`/`mrp_account`/`stock`).
- Le tariffe usate da preventivi e decisioni non si inseriscono a mano: le pubblicano i
  motori di calcolo (es. il Calcolo ABC). Per una demo con target o preventivi occorre
  prima avere un calcolo concluso nel mese interessato.
