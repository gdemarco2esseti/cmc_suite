# Close-out — Lotto E8 (FS-0109 costi figurativi, riga J del prospetto, QC-14) — 28/12/2026

## Cosa c'è
- **Tre costi figurativi per azienda** (Controlling → Configurazione → Costi figurativi): interessi sul capitale proprio,
  affitto figurativo, compenso dell'imprenditore. Solo in analitica, nessuna registrazione contabile.
- **Calcolo del mese:** pulsante «Calcola costi figurativi» sul periodo, e da solo alla chiusura, prima dei controlli.
  Se manca il tasso la chiusura si ferma con un messaggio.
- **Fuori dalla base dei costi reali** (AD-207): si leggono nella riga J, nella configurazione economico-tecnica, nel costo
  pieno e, con un parametro spento all'inizio, nei report di responsabilità.
- **QC-14** (avviso): costi figurativi attivi e non calcolati. Senza impostazioni è «Non applicabile».
- **Una natura figurativa non classifica costi reali** (DL-222, DL-223), e una natura usata non si cancella.
- Versioni: cmc_abc 19.0.3.1.5, cmc_base 19.0.1.19.0, cmc_budget 19.0.1.3.4, cmc_full_costing 19.0.1.6.0, cmc_hr_timesheet 19.0.1.10.1, cmc_mrp 19.0.1.7.1, cmc_profitability 19.0.1.0.9, cmc_standard_cost 19.0.1.2.4, cmc_stock 19.0.1.0.1, cmc_suite 19.0.1.2.0; cmc_account ferma a 19.0.1.12.0 (fissata da un test).

## Cosa cambia per chi lavora (regola 22)
- **Chi non imposta costi figurativi:** la chiusura resta com'era; compare QC-14 «Non applicabile».
- **Righe con natura figurativa scritte a mano prima di E8:** escono dai costi e dai report, restano nella riga J.
- **Controller:** non può più dare una natura figurativa a regole, forzature, consumi, ribaltamenti e trasferimenti.
- **Analista:** calcola i costi figurativi ma non ha il menu di configurazione.
- **Mese riaperto e richiuso:** si ricalcola con le impostazioni di oggi. Per fermare un costo si usa la data di fine.

## Verifiche
- Regressione completa su `cmc_f2_e01`, dopo tutte le correzioni di ronin: **4296/4296** (quattro parti parallele su copie
  temporanee).
- Italiano importato, nessun testo mancante nei moduli toccati.
- Viste caricate come Analista e come Controller (shell, non browser).
- Ronin: RN-127…129 accolte (DL-223). Secondo giro: RN-130…133 corrette con i loro test
  (tabella dei casi in DL-223), senza un terzo giro.

## Limiti e punti aperti
- «Nature da neutralizzare» si registra e non cambia ancora i totali: la schermata lo dice (RN-132).
- Compenso fatturato all'azienda della persona: non viene detratto, un avviso lo segnala.
- Il blocco di due calcoli contemporanei è provato con un inserimento doppio, non con due utenti reali.
- **Prima del rilascio a un cliente:** contare sulla sua copia fresca le righe con natura figurativa scritte a mano. Nel db
  di prova sono 0: effetto non misurato.
- **Da confermare col commercialista (§15):** patrimonio netto comprensivo degli utili passati non chiusi, e nature da
  neutralizzare quando l'immobile è dell'azienda.
- `N.FIG.03` arriva alle aziende esistenti premendo di nuovo «Carica piano iniziale».
- Il totale economico-tecnico (AC-07) si calcola ma non ha ancora una schermata.
- Versione Budget dei costi figurativi ed EVA/WACC: fuori da E8, come da contratto.
- Nessuna prova nel browser. `odoo-dev-lead` non girato.
