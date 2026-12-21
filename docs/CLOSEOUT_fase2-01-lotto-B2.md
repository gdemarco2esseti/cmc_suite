# Close-out — Area 01, Lotto B2: competenza mensile e ponte cespiti (21/12/2026)

Branch `feat/specs-2026-12-fase2-01`, sopra 03b85a5 (fotografia completa, pushata). Avviato con la risposta di Giulia
del 21/12, «Sì, parti con B2», sotto il mandato di autonomia. Decisioni DL-094…DL-101.

Requisiti: FS-0106 RF-INT-006 (US-07, AC-14) e RF-INT-008 (US-03, AC-05), entrambi Should.

## Cosa è cambiato

### Competenza mensile (`cmc_account`)
- **Dove si mette.** Due colonne facoltative, «Competenza dal» e «Competenza al», nelle righe della fattura e nelle
  righe della scrittura. Sono nascoste di default: si accendono dal menu delle colonne della lista. Le scrive il
  Contabile (DL-100). Su un documento registrato si cambiano rimettendolo in bozza, come ogni altro dato della riga.
- **Cosa fa.** Le righe analitiche classificate della riga (distribuzione del core, regole, forzature) si dividono in
  quote uguali sui mesi di calendario dell'intervallo. Il resto dell'arrotondamento va sull'ultimo mese.
  - La quota del mese di riferimento è datata alla data della registrazione; le altre al primo giorno del loro mese.
  - Le quote di mesi già passati (chiusi, o precedenti la registrazione) si sommano nel mese di riferimento.
  - Coda ed esclusioni non si spalmano.
  - La contabilità generale non cambia: la competenza della suite è solo analitica (FS-0106 §12).
- **AC-15 ha una quinta componente, «Rinviati per competenza» (DL-097).** Una quota datata in un altro mese vale
  + nel mese di riferimento e − nel mese della quota. È viva nei mesi aperti e fotografata alla chiusura, come le
  altre componenti. Quindi la chiusura dei mesi (RN-033) continua a richiedere differenza 0.
- **Numeri di AC-14** (provati dal test `test_ac14_ac15_deferred_by_window`). Polizza da 6.000,00 con competenza
  01/11/2026-31/10/2027, registrata il 15/11:
  - novembre riceve 500,00 e i rinviati valgono 5.500,00;
  - dicembre riceve 500,00, e sulla finestra novembre-dicembre i rinviati scendono a 5.000,00;
  - la differenza AC-15 è 0 in ogni mese e sull'intera finestra.
- **Controlli.**
  - Le date vanno messe entrambe o nessuna, e «al» non può precedere «dal».
  - Non si possono avere insieme le date della suite e le date di risconto di Enterprise (DL-096).
  - Cambiare le date su una riga il cui mese di riferimento è chiuso si rifiuta, con il messaggio dei mesi chiusi
    (RN-034 bis).

### Ponte cespiti (`cmc_account_asset`, modulo nuovo, OPL-1)
- Si installa da solo quando ci sono `cmc_account` e `account_asset` Enterprise.
- La riga d'ammortamento di un cespite manda in coda, con il motivo «Cespite senza centro» e il nome del cespite,
  tutto il residuo che la sua distribuzione analitica non copre. Le regole per conto non lo prendono mai.
- Decide sulla riga com'è stata registrata, non sul cespite di oggi (RN-035). Dare un centro al cespite dopo vale per
  le quote ancora da registrare; quelle già in coda si chiudono con una forzatura.
- Guida d'installazione: `cmc_account_asset/doc/guida_installazione.md` e `.pdf` (regola 29).

## Catalogo
- **(a) Test.**
  - `cmc_account`: nuovo `test_f2_01g_accrual.py`, 21 test (AC-14, arrotondamento, mesi chiusi, coda, esclusione,
    forzatura, riclassifica, vincoli, fotografia, riregistrazione, Analista, numero di query, RN-034).
  - `cmc_account_asset`: `test_asset_bridge.py`, 5 test (AC-05 e RN-035).
  - I 5 test delle correzioni di ronin sono stati provati anche togliendo le correzioni: 6 rossi, poi di nuovo verdi.
  - Regressione dei 23 moduli: vedi la riga in fondo.
- **(b) Ronin giro 13: OBIEZIONE, tre difetti provati su una copia del db, tutti corretti qui (DL-101).**
  - RN-034: lo storno di una quota perdeva la data di riferimento. Con dicembre chiuso e novembre riaperto,
    novembre restava a −500 e non si richiudeva.
  - RN-035: il ponte guardava il cespite di oggi, e la riclassificazione spostava sulla regola la quota passata.
  - RN-036: DL-095/100 descrivevano una scheda che non c'è; mancavano le traduzioni.
  - Segnale longitudinale di ronin: è la seconda volta (dopo RN-005) che un attributo della riga analitica si perde
    nello storno. Alla terza si apre la corsia refactor: un elenco dichiarato dei campi che ogni motore deve copiare.
- **(c) Traduzioni.** 15 voci nuove in `cmc_account/i18n/it.po`; `msgfmt -c` passa. `cmc_account_asset` non ha
  stringhe proprie.
- **(d) Non fatto o non misurato.**
  - Schermate della guida: 3 segnaposto, da prendere sul codice consegnato. Il PDF non ha i numeri di pagina
    (`pypdf` non installato).
  - Video della funzione (regola 28): non girato, come per i lotti precedenti.
  - Colonne nella fattura non provate a schermo come utente Contabile (niente Playwright in questo lotto).
  - Costo di `_prepare_analytic_lines` su volumi veri: non misurato. I totali restano a query costanti (test).
  - pre-commit e pylint-odoo non lanciati; ruff solo `--isolated`, senza la configurazione del repo.
  - Un'esclusione tolta dopo la registrazione lascia la riga del core intera: AC-15 torna, la spalmatura arriva alla
    prossima riregistrazione (DL-101, dichiarato).

## Cosa cambia per chi lavora (regola 22)
- **Contabile.** Nelle righe di fattura e di scrittura ci sono due colonne nuove, nascoste di default. Chi non le usa
  non vede differenze.
- **Analista / Controller.**
  - Nei mesi con costi spalmati, la riconciliazione AC-15 ha la riga «Rinviati per competenza». Il prospetto a schermo
    arriva con il Lotto C (DL-046); oggi la cifra è nei lettori.
  - Con `account_asset` installato, le quote dei cespiti senza centro (o con distribuzione parziale) arrivano in coda
    invece che a una regola per conto. Chi oggi si appoggia a una regola per gli ammortamenti vedrà la coda
    crescere, una voce per cespite e per mese.
- **Aggiornamento.** `-u cmc_account` aggiunge 6 colonne (2 sulla riga contabile, 1 sulla riga analitica, 3 sulla
  fotografia mensile), tutte vuote o a 0: nessuna migrazione, il modulo resta a 19.0.1.11.0, mai rilasciata (DL-097).
  `cmc_account_asset` si installa da solo dove c'è `account_asset`.

## Chi deve agire dopo
- **Giulia:** autorizza il push del commit di B2.
- **Studio del cliente:** risponde alla domanda 2 prima di usare la competenza su costi che chiudono a cavallo d'anno.
- **Chi rilascia:** con `account_asset` installato, avvisa l'Analista che le quote dei cespiti senza centro andranno
  in coda (guida §3).

## Domande aperte
1. **Push** del commit di B2 su `feat/specs-2026-12-fase2-01`.
2. **Risconti di fine anno (DL-099, per lo studio del cliente).** Con la polizza di AC-14, se lo studio registra il
   risconto al 31/12 sullo stesso conto di costo (5.000 in avere) e lo storna all'01/01, il costo conta due volte:
   dicembre +500 −5.000, gennaio +5.000 +500.
   - **(a, raccomandata)** lo studio registra il risconto su un conto di rettifica dedicato, mappato come escluso con
     motivo «Straordinario / neutrale». Si fa con la configurazione di oggi.
   - **(b)** si usano i risconti di Enterprise al posto della competenza della suite: la contabilità generale stessa
     diventa mensile, e la suite non spalma (DL-096).
3. **Ponte per i cespiti OCA** (`account_asset_management`, Community), circa mezza giornata con il suo db di prova
   (DL-094). Serve solo se un cliente usa i cespiti OCA.
4. **Distribuzione parziale del cespite** (DL-101): il residuo va in coda «Cespite senza centro». Va bene come motivo,
   o serve un motivo a parte «Cespite con centro parziale»?
5. Restano aperte le domande 2-6 del Lotto B1, le 8 del Lotto A e la 2 del close-out della fotografia completa
   (RN-033 blocca la chiusura invece di avvisare).

## Regressione
23 moduli (i 22 più `cmc_account_asset`): 21/12 ore 19:30: 0 failed, 0 error(s) of 3595 tests (log `qa_b2_run2.log` nello scratchpad della sessione).
