# Close-out — Area 01, Lotto C1: prospetto di riconciliazione e controlli di qualità (21/12/2026)

Branch `feat/specs-2026-12-fase2-01`, sopra a9ed697 (Lotto B2, pushato). Avviato con la risposta di Giulia del 21/12,
«Sì, parti con C», sotto il mandato di autonomia. Decisioni DL-102…DL-110. Architettura: AD-141…AD-150, riassunte
nelle DL.

Requisito: FS-0110 (prospetto di riconciliazione contabilità generale / analitica e catalogo dei controlli di qualità).
Il lotto è diviso (DL-102): **C1** adesso, il resto con il Lotto E, che porta i dati che oggi nessun modulo produce.

## Cosa è cambiato

### Prospetto di riconciliazione (`cmc_account`, con i ponti `cmc_mrp` e `cmc_hr_timesheet`)
- **Dove si trova.** «Controllo di gestione → Rilevazione costi → Qualità dei dati → Riconciliazione contabilità
  generale / analitica». Prende il posto della voce «Riconciliazione COGE - COAN», che esce dal menu (il modello
  resta per il cruscotto, DL-106).
- **Righe dei costi.**
  - A: contabilità generale;
  - B: esclusi, una riga per motivo;
  - C: sostituiti da fonti operative;
  - D: non classificati (coda);
  - E: rinviati per competenza (Lotto B2);
  - F: registrati dopo la chiusura (F = A − totale del lettore; positivo nel mese chiuso, negativo nel primo mese
    aperto che riceve la differenza);
  - G: classificati;
  - riga di controllo: deve dare 0, la stessa differenza AC-15 della chiusura;
  - H: consumi da fonti operative (in C1 solo i consumi delle produzioni);
  - I: C − H;
  - J: costi figurativi (righe analitiche di natura figurativa);
  - «Altre righe analitiche senza contabilità»: quelle che nessun modulo reclama, visibili e non nascoste;
  - K: totale analitica = G + H + J + Altre (DL-108);
  - L: trasferimenti interni, in C1 solo la manodopera, informativi (danno 0).
- **Ricavi.** Stessa struttura da A a G più la riga di controllo (DL-109).
- **Mese chiuso.** B…G si leggono dalla fotografia: una registrazione tardiva non li sposta e finisce in F.
- **«Vai alle righe»** su ogni riga, per dominio. In un mese chiuso la coda apre anche le voci archiviate.
- **Esporta** in xlsx, con azienda, periodo e data di estrazione in testa (AC-13).
- Il prospetto si ricalcola a ogni apertura (nessun salvataggio): costa un numero di query costante al crescere di
  mesi e righe (test).

### Controlli di qualità (`cmc_base`, con i controlli registrati dai moduli che hanno i dati)
- **Catalogo.** «Controllo di gestione → Configurazione → Controlli di qualità», solo per il Responsabile CdG. Una
  riga per controllo e per azienda, con gravità (bloccante / avviso) e tolleranza. Si crea da solo alla prima
  valutazione di un periodo.
- **11 controlli in C1.** QC-01 (differenza AC-15), QC-02 (coda sopra la soglia dell'azienda), QC-03 (esclusioni da
  approvare), QC-05 (trasferimenti di manodopera che non danno 0), QC-07 (forzature senza natura), QC-09 (ore a costo
  zero), QC-11 (capacità effettiva sopra la pratica), QC-12 (centri senza analisi di capacità del mese), QC-13 (righe
  su centri chiusi o di raggruppamento), QC-15 (documenti in bozza nel periodo), QC-16 (ricavi senza prodotto).
- **Controlli bloccati.** QC-01, QC-05 e QC-13 sono sempre bloccanti, sempre attivi e senza tolleranza: la lista li
  mostra in sola lettura (AC-12, RN-037).
- **Nel periodo.** Pulsante «Esegui controlli» e pagina «Controlli di qualità» con gli esiti, ciascuno con il suo
  «Vai alle righe».
- **Chiusura.** Un solo blocco: «Il periodo non si può chiudere: n controlli bloccanti non superati (elenco)». Sostituisce
  i due blocchi di prima (RN-033 e la soglia della coda DL-063), che diventano QC-01 e QC-02 (DL-105). I controlli si
  valutano prima della fotografia; alla chiusura gli esiti si congelano e il riepilogo del periodo li nomina.

### Correzione DL-107 (ricavi esclusi contati due volte)
- Un ricavo su un conto escluso che porta anche una distribuzione analitica contava sia tra i classificati sia tra gli
  esclusi, anche nella fotografia dei ricavi. Ora la riga analitica del ricavo è marcata esclusa alla registrazione e
  all'approvazione, e torna classificata quando l'esclusione viene tolta e si riclassifica (RN-038). Solo nei mesi
  aperti.
- Migrazione `cmc_account` 19.0.1.12.0: marca le righe già registrate, alla data di riferimento della riga e solo nei
  mesi aperti. Righe interessate: **0** su 5 copie locali (cmc_f2_01, cmc_f2_r12, e le copie di prova di ronin e degli
  aggiornamenti). Copie dei clienti: non misurate.

## Catalogo
- **(a) Test.** 78 nuovi:
  - `cmc_account/tests/test_f2_01h_statement.py`, 23 test (AC-01 per le righe di C1, AC-02, 04, 09, 10, 13, F, I1,
    ricavi, DL-107, query costanti, multi-azienda, diritti, menu);
  - `cmc_account/tests/test_f2_01i_quality_checks.py`, 23 test (QC-01/02/03/07/15/16, chiusura, congelamento,
    AC-07/08/12, diritti);
  - `cmc_base/tests/test_f2_01i_quality_engine.py`, 21 test (motore, catalogo per azienda, QC-11/12/13, AC-11/12);
  - `cmc_hr_timesheet/tests/test_f2_01i_labour_statement.py`, 7 test (riga L, QC-05, QC-09);
  - `cmc_mrp/tests/test_f2_01i_production_statement.py`, 1 test (riga H);
  - `cmc_account/tests/test_f2_01j_ronin14.py`, 9 test (RN-037, RN-038).
  - Aggiornati al messaggio unico di chiusura: 4 test di `cmc_account`; il test dei menu di `cmc_base`.
- **(b) Ronin giro 14: OBIEZIONE, due difetti, corretti qui (DL-110).**
  - RN-037 (provato su una copia del db): un Controller poteva archiviare QC-01 o dargli una tolleranza enorme, e la
    chiusura congelava una differenza AC-15. Prima di C1 non era possibile.
  - RN-038 (dal codice): un ricavo escluso non tornava mai classificato.
  - Ronin non vede segni di toppe che si correggono a vicenda: C1 sostituisce due blocchi sparsi con un solo motore.
    Nessun SIMPLIFY.
- **(c) Traduzioni.** 86 voci nuove in `it.po` di `cmc_base`, `cmc_account`, `cmc_hr_timesheet`, `cmc_mrp`;
  `msgfmt -c` passa.
- **(d) Versioni.** `cmc_base` 19.0.1.13.0, `cmc_account` 19.0.1.12.0 (con migrazione), `cmc_hr_timesheet`
  19.0.1.8.0, `cmc_mrp` 19.0.1.6.0.
- **(e) Non fatto o non misurato.**
  - Prospetto e controlli non provati a schermo come Analista (niente Playwright in questo lotto); il PDF di stampa
    del prospetto (circa 1 ora) e l'xlsx salvato sul periodo alla chiusura (circa ½ ora) non sono in C1.
  - Video della funzione (regola 28): non girato, come per i lotti precedenti.
  - I test di RN-037/038 non sono stati provati anche togliendo le correzioni (prova di mutazione).
  - ruff e pre-commit non lanciati (ruff non installato nell'ambiente): solo `py_compile`.
  - Video-guide e corso CMC, fuori dal repo, nominano ancora la voce «Riconciliazione COGE - COAN»: da controllare
    prima del rilascio.
  - Le ore dei fogli ore senza conto contabile finiscono nella riga «Altre righe analitiche senza contabilità» fino
    al Lotto E.

## Cosa cambia per chi lavora (regola 22)
- **Analista.** Una voce di menu nuova al posto della vecchia riconciliazione; nel periodo, il pulsante «Esegui
  controlli» e la pagina dei controlli.
- **Responsabile CdG.** Chiudendo un mese vede un solo messaggio, che elenca i controlli bloccanti non superati con il
  loro codice, invece dei messaggi «differenza AC-15» e «Non classificati». Nuova voce «Controlli di qualità» in
  Configurazione, dove può cambiare gravità e tolleranza dei controlli non bloccati o spegnere un avviso.
- **Chi ha ricavi su conti esclusi con distribuzione analitica.** I ricavi classificati scendono della parte esclusa:
  prima era contata due volte. Sulle copie misurate non ce n'è.
- **Aggiornamento.** `-u cmc_base,cmc_account,cmc_hr_timesheet,cmc_mrp`: 4 tabelle nuove (catalogo, esiti, prospetto e
  sue righe, le ultime due temporanee), una colonna calcolata sull'analisi di capacità, la migrazione DL-107, il menu
  vecchio tolto e due nuovi.

## Chi deve agire dopo
- **Giulia:** autorizza il push del commit del Lotto C1.
- **Chi rilascia:** conta le righe della migrazione DL-107 sulla copia del cliente prima del `-u` (la query è nella
  migrazione) e avvisa i Responsabili CdG del nuovo messaggio di chiusura.

## Domande aperte
1. **Push** del commit del Lotto C1 su `feat/specs-2026-12-fase2-01`.
2. **QC-06 (ricavi analitici contro ricavi di contabilità) resta fuori da C1** (DL-102): bloccante fermerebbe la chiusura
   di chi non distribuisce i ricavi. Entra con l'instradamento dei ricavi del Lotto E. Va bene?
3. **Tolleranza di QC-04** (Lotto E): percentuale dei consumi o importo fisso? Il campo regge entrambi.
4. **Stampa PDF del prospetto e xlsx salvato sul periodo alla chiusura** (circa 1,5 ore): in un lotto a sé o con il
   Lotto E?
5. Restano aperte le domande 2-4 del Lotto B2, 2-6 del Lotto B1, le 8 del Lotto A e la 2 della fotografia completa.

## Regressione
23 moduli: 21/12 ore 20:52: 0 failed, 0 error(s) of 3673 tests, compresi i 9 test di ronin 14 (log `qa_c1_run2.log` nello scratchpad della sessione).
