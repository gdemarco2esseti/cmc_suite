# Close-out — specifiche 2026-12, fase 2 area 01, Lotto B1 «Nature, mappatura dei conti, classificazione CoGe → CoAn»

Ramo `feat/specs-2026-12-fase2-01` (worktree `.worktrees/fase2-01`), sopra il Lotto A (commit locale 9e240b3).
Lavoro interno, senza ticket, in autonomia su mandato di Giulia: le scelte sono in `docs/decisioni.md`, da DL-031 a
DL-075. Piano: `docs/plans/2026-12-21-fase2-01-lotto-B.md`. Nota di rilascio: `docs/RELEASE_NOTES_fase2-01-lotto-B1.md`.

**Stato.** Il lotto B1 copre FS-0101 per intero e FS-0106 RF-INT-001/002/003/004/005/007/022 (DL-041). È sviluppato in
TDD con il roster odoo-delivery:
- nature di costo con piano di partenza tradotto e controllabilità per centro (`cmc_base`);
- mappatura datata conto → voce di costo, con proposta dal piano dei conti italiano e completezza per mese;
- motore di classificazione alla registrazione: regole, ripartizioni, regola «personale» (`cmc_hr_timesheet`);
- coda dei «Non classificati» con assegnatario, forzature manuali e riclassificazione con anteprima e conferma;
- mese di controllo salvato sulla riga contabile (`cmc_month`) e fotografia dei mesi chiusi (DL-058…074).

Versioni: `cmc_base` 19.0.1.12.0, `cmc_account` 19.0.1.10.0 (migrazioni 19.0.1.9.0 e 19.0.1.10.0),
`cmc_hr_timesheet` 19.0.1.7.0.

**Cosa resta.**
- **B2** (Should): competenza mensile (RF-INT-006, AC-14) e ponte cespiti Enterprise (RF-INT-008, AC-05).
- **C, D, E**: FS-0110, FS-0111 completa, il resto dell'area.
- **Ridisegno «fotografia salvata alla chiusura»** (DL-074): lo decide Giulia (domanda 1). I lotti che leggono i mesi
  chiusi conviene farli dopo.

**Catalogo.**
- **(a) QA + lint: OK.**
  - Regressione completa dei 22 moduli su `cmc_f2_01` dopo l'ultima correzione (DL-074), 21/12 alle 03:36: 0 falliti su 3.519 (`qa_b1_run7.log`).
    Giri precedenti: 3.421, 3.439, 3.474, 3.491, 3.505, 3.514 test, sempre 0 falliti.
  - I rossi dei giri intermedi avevano tutti una causa:
    - 2 budget di query rossi a cache fredda: un giro di riscaldamento prima della misura (DL-050);
    - un'asserzione del test-writer contraria a DL-058 (lo storno di dicembre nato al reset): corretta (DL-073);
    - la riregistrazione con il mese chiuso costava 2 query per riga: corretta nel codice, il budget non è stato
      alzato (DL-072).
  - ruff (E, F, W, B, 180 colonne) pulito sui file toccati. Pre-commit e pylint-odoo non girati.
- **(b) i18n: OK.** 199 stringhe nuove tradotte in `cmc_base`, `cmc_account` e `cmc_hr_timesheet`, `msgfmt -c` OK. I nomi
  delle nature del piano di partenza sono tradotti con `_lt` e `update_field_translations` (DL-055).
- **(c) UX: OK con limiti.** Playwright headless con utenti non developer it_IT (Controller, Analista, Contabile).
  I FAIL del primo giro sono corretti in DL-055: il pulsante del piano di partenza dava TypeError, la completezza dava
  0, comparivano titoli tecnici, le nature restavano in inglese, «Proponi» non diceva quanti conti aveva proposto.
  Limiti dichiarati:
  - senza configurazione la coda resta senza assegnatario;
  - le proposte sui piani non italiani sono poco affidabili;
  - selettore di date e voce «Impegno» con difetti estetici;
  - dopo le correzioni gli scenari 1 e 6 non sono stati rigirati a schermo, solo nei test.
- **(d) ronin: sette giri.**
  - Giri 1–4 (OBIEZIONE): RN-007…016, tutte corrette (DL-052…069).
  - Giro 5 (OBIEZIONE): RN-017 corretta (DL-070, 072, 073). RN-018 dichiarata (DL-071).
  - Giro 6 (CONSOLIDA): RN-019 corretta (DL-074). RN-020 dichiarata (DL-074). È l'ottavo intervento sullo stesso
    invariante, quindi per la regola 10 il ridisegno va a Giulia e le toppe si fermano.
  - Giro 7 (OBIEZIONE minore, solo documentale): RN-019 chiuso, misurato su un db pulito, senza regressioni
    (annullamento, righe tardive, aziende senza mesi chiusi). RN-021 dichiarato (DL-075).
- **(e) popolazione: OK su `cmc_demo`.** `-u all` di una copia di `cmc_demo` (`cmc_account` 19.0.1.5.1 → 19.0.1.10.0 in
  un salto): 0 errori, e 78 righe registrate di costo e ricavo su 78 con il mese salvato. Installazione da zero su un db
  nuovo: il mese è riempito dal `post_init_hook`. `cmc_corso` e gli altri db `cmc_*` non sono misurati.
- **(f) fedeltà: N/A.**
- **(g) rilascio: commit locale sul ramo, nessun push, nessuna PR, non su stage, non in produzione.** Il push e la PR
  aspettano l'OK di Giulia.
- **(h) prima esecuzione: OK.** Vedi (e).
- **(i) modello: CONSOLIDA.**
  - `cmc_account/models/account_move_line.py` è il punto caldo: circa 740 righe, con sei sentinelle (`CMC_POSTING`,
    `GlOutcomes`, `GlMemo`, `CMC_PREVIEW`, `CMC_HOME_MONTH`, `CMC_AUTO`).
  - L'invariante «un mese chiuso è una fotografia» è letto dal saldo vivo filtrato per `cmc_month`. È la causa delle
    obiezioni RN-014…020, e il motivo della domanda 1.
- **(j) security: OK.** È girata una revisione dedicata: W1–W6, I1, I2 e I4 corretti (DL-057), I5 accettato. Le
  sentinelle si controllano per identità, quindi non si possono forzare da JSON. Ogni `sudo()` ha il suo `# why`. I test
  agiscono con utenti reali: Contabile, Analista, Controller.

**Cosa cambia per chi lavora (regola 22).**
- **Contabile.**
  - Alla registrazione le righe di costo e ricavo vengono classificate. Quelle senza mappatura finiscono nella coda dei
    «Non classificati»: la registrazione non è mai bloccata.
  - Una fattura di un mese di controllo già chiuso si può rimettere in bozza e riregistrare solo con gli stessi numeri
    (saldo, conto, azienda), anche con la data spostata. Con numeri diversi il messaggio è «The period of … is closed
    for version Actual: ask a Controlling Manager to reopen it».
  - Annullare una fattura di un mese chiuso, o cancellarne una riga e ricrearla in bozza, non è bloccato. Lo stesso vale per una fattura con righe di un mese chiuso che resta in bozza
    mentre si chiude il mese successivo (RN-021). Il primo mese
    aperto però resta con una differenza senza una riga da classificare (RN-020). Il Controller la vede nella
    completezza e, finché non arriva il ridisegno, la sistema riaprendo il mese.
- **Analista.** Ha la coda, le forzature e la riclassificazione (con anteprima). Arriva alla mappatura dalla coda.
- **Controller.** Il mese si chiude solo se la coda netta del mese è sotto soglia (DL-063).
- **Installazione su un db dove `cmc_base` ha già chiuso dei mesi senza `cmc_account`** (DL-071). Prima del `-i` si
  contano le righe analitiche staccate (`cmc_reversal_id` valorizzato). Se ce ne sono, si riapre il mese prima di
  installare.

**Domande aperte.** L'elenco unico è in fondo alla nota di fine lavoro dell'area 01. Quelle nate in questo lotto sono:

1. **Ridisegno «fotografia salvata alla chiusura»** (DL-074, ronin giri 5-6).
   - **(a) raccomandata:** farlo come lotto a parte prima di B2/C/D/E, stima 1,5-2,5 giorni. Alla chiusura si salvano
     saldo, classificato, esclusi e coda per azienda, mese e conto. Spariscono la guardia DL-070, il riempimento di
     DL-067 e RN-018/020/021.
     Prima va scelto come classificare una differenza senza riga: per esempio una fattura di novembre chiuso da 1.000
     annullata lascia −1.000 a novembre e +1.000 a dicembre.
   - **(b)** tenere le guardie di oggi e dichiarare RN-020.
2. **Natura dei gruppi, validazione del piano di partenza, IRAP** (FS-0101 §15): da chiedere al commercialista del
   cliente.
3. **Rinvio di dicembre per la competenza** (FS-0106 §15): da chiedere al commercialista, serve a B2.
4. **Proposte di mappatura su piani dei conti non italiani**: oggi la proposta è solo per `account_type`.
   - **(a) raccomandata:** resta così, e l'Analista corregge.
5. **Assegnatario della coda**: oggi è il primo Analista dell'azienda, oppure nessuno.
   - **(a) raccomandata:** una configurazione per azienda, nel lotto E.
6. **Difetti estetici** del selettore di date e della voce «Impegno».
   - **(a) raccomandata:** nel lotto E.
