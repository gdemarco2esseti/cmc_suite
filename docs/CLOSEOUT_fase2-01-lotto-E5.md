# Close-out — Lotto E5 (FS-0108 parte produzione, riga L, QC-05) — 22/12/2026

## Cosa c'è
- Ordini di lavoro: la lavorazione (ore × costo orario) passa dal centro dell'ordine di produzione al centro del centro di
  lavoro con una coppia di righe di sistema (`cmc_workorder_id`), AD-204.
- La riga del core del centro di lavoro esce dalla base di costo solo quando la coppia la sostituisce (DL-213); se una
  coppia c'è si decide una volta, alla registrazione (DL-215, RN-110/RN-111).
- Centro di lavoro senza centro di costo: anomalia «Centro di lavoro senza centro di costo» nella coda E4, aggiornata e non
  duplicata; l'Analista apre l'ordine di lavoro (DL-214, lettura su ordini di lavoro, di produzione e centri di lavoro).
- QC-05 e riga L spostati in `cmc_account`, su un predicato unico delle gambe di trasferimento (AD-203) esteso da
  `cmc_hr_timesheet` e `cmc_mrp`. Fonte delle ore di lavoro: impostazione dell'azienda.
- Versioni: cmc_base 19.0.1.17.0, cmc_mrp 19.0.1.7.0, cmc_hr_timesheet 19.0.1.9.0; cmc_account resta 19.0.1.12.0 (DL-203).

## Verifiche
- Regressione completa su `cmc_f2_e01`: **4009/4009** (`e5_reg4.log`), dopo le correzioni di ronin.
- Italiano importato e controllato nel db: «Fonte delle ore di lavoro», «Centro di costo CMC», «Centro di lavoro senza
  centro di costo».
- Ronin: RN-110, RN-111 accolte (DL-215); punti 2-5 non reggono (sentinella non raggiungibile da RPC, idempotenza, regole
  multi-azienda globali, test come utenti reali).

## Limiti e punti aperti
- Nessuna prova a schermo delle nuove viste (centro di lavoro, impostazioni): solo caricamento viste e test.
- Righe del core già in mesi chiusi sui db dei clienti: 0 su `cmc_f2_e01`, popolazione dei clienti non misurata. Con
  DL-215 restano nella base di costo (nessun ordine storico ha la coppia), quindi i mesi chiusi non si muovono.
- Test fragili trovati: `cmc_base` test_cost_analysis e `cmc_full_costing` leggono il mese corrente dell'azienda
  principale e cadono con consumi veri di oggi (DL-213). Da isolare, lavoro a parte.
- Proposta DL-212 rafforzata: regola unica in `cmc_base` per le righe di sistema nei mesi chiusi (E5 aggiunge una seconda
  eccezione per ponte). Fuori dal lotto.
- `odoo-dev-lead` non girato: contratto fissato dal test-writer.
