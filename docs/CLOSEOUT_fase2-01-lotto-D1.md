# Close-out — Area 01, Lotto D1: profili, perimetro e blocchi fra aziende (21/12/2026)

Branch `feat/specs-2026-12-fase2-01`, sopra 8693be6 (Lotto C1, pushato). Avviato con la risposta di Giulia del 21/12,
«Parti con D», sotto il mandato di autonomia. Decisioni DL-111…DL-123. Il Lotto E gira in parallelo in un'altra
sessione, su un suo branch e un suo db, e si unirà a questo quando sarà verde.

Requisito: FS-0111 (profili, perimetro dei responsabili, blocchi fra aziende). Il lotto è diviso (DL-111): **D1**
adesso, **D2** (intragruppo AC-13, nature di gruppo AC-11) dopo, circa 5 ore.

## Cosa è cambiato per chi lavora (regola 22)

| Profilo | Prima | Dopo D1 |
|---|---|---|
| Responsabile di centro | vede i report del centro di responsabilità che possiede | vede **solo le righe analitiche, i centri e le misure del suo perimetro**: i centri di cui è responsabile (campo nuovo «Responsabile del centro»), quelli del centro di responsabilità che possiede e, se l'azienda lo vuole, i sottocentri |
| Direzione (nuovo) | — | legge tutto il CdG dell'azienda, solo le elaborazioni **confermate**, nessun pulsante Calcola / Conferma / Riporta in bozza; apre e calcola il prospetto di riconciliazione |
| Analista CdG | come oggi | come oggi, più tutto ciò che legge la Direzione; **vede tutte le righe analitiche dell'azienda, ore dei fogli ore di tutti comprese** (DL-120) |
| Contabile CdG (nuovo) | — | legge come la Direzione; mappa i conti, lavora la coda dei non classificati, fa le forzature; non approva le esclusioni |
| Project manager (nuovo) | — | vede le righe analitiche delle sue commesse (progetti di cui è responsabile) e quelle senza centro e senza commessa |
| Controller | come oggi | come oggi |

- **Aggiornamento.** Gli Analisti esistenti diventano anche Direzione in automatico (migrazione `cmc_base`
  19.0.1.14.0). Le 8 regole «tutto» di centri di responsabilità, eccezioni, capitale, report dei centri, KPI e
  budget passano dall'Analista alla Direzione: l'Analista le eredita, quindi per lui non cambia niente (migrazioni
  anche in `cmc_kpi` e `cmc_budget` 1.4.0, DL-120).
- **Messaggi.** Chi apre un dato fuori perimetro legge «Non hai accesso ai dati del centro VER» (o della commessa).
  Se il dato è di un'altra azienda il messaggio resta quello di Odoo, che non nomina il record (RN-039).
- **Blocco fra aziende (AC-10).** Una regola di classificazione o una ripartizione verso un centro di un'altra azienda
  si rifiuta con «Il centro appartiene a un'altra azienda», prima della scrittura.
- **Scheda del centro (DL-123).** I contatori «Fatture clienti» e «Fatture fornitori» di Odoo si vedono solo a chi
  ha accesso alla contabilità. Prima un profilo CdG senza contabilità riceveva un errore d'accesso aprendo qualsiasi
  centro: difetto preesistente, trovato dalla prova a schermo del Lotto E.
- **Dove si vede.** Scheda utente → pagina «Perimetro di controllo» (centri e commesse calcolati, sola
  lettura); scheda del centro → «Responsabile del centro»; scheda azienda → pagina «Controllo di gestione» →
  «I responsabili vedono i sottocentri» (acceso di default).

## Cosa resta scoperto, dichiarato

- **Somma delle regole di Odoo (DL-119, DL-121).** Il perimetro è una regola di gruppo, e Odoo somma le regole di
  gruppo. Un Responsabile che è anche **contabile** di Odoo vede tutte le righe in Contabilità; uno che è anche
  **approvatore dei fogli ore** o **amministratore dei progetti** vede le ore di tutti i centri, con dipendente e
  costo. Fissato da un test (RN-040). Chiuderlo vuol dire cambiare cosa vedono quelle persone nelle app di Odoo:
  domanda 1.
- **Report del responsabile (DL-119).** Le 14 regole dei report, budget e KPI seguono ancora il proprietario del
  centro di responsabilità, non il nuovo «Responsabile del centro». Un responsabile senza centro di responsabilità
  vede le righe del suo centro ma non i suoi report. Si allinea in D2.
- **Il Project manager** vede i nomi dei centri, non i loro importi (DL-119).
- **Avviso «N righe non visibili al tuo profilo» del drill-down TS-008.** Nessun profilo che apre una cella ha oggi
  righe nascoste: il ramo resta come guardia e nessun test lo raggiunge.
- **Elenco dei centri leggibile da ogni utente interno**, aprendo l'URL diretto: sono i diritti della contabilità
  analitica di Odoo, che D1 non cambia (la regola di perimetro vale per i Responsabili). Domanda 3.
- **Avviso preesistente.** `cmc_tdabc`, vista `cmc.tdabc.activity.form`: incoerenza di diritti sul campo
  `cmc_tdabc_can_edit` (log «Access Rights Inconsistency»). Non toccato da D1, test fragile no: segnalazione da
  guardare con il modulo.

## Prove

- Test rossi scritti prima: 60 (57 rossi, 3 guardie verdi). Dopo lo sviluppo: tutti verdi; 9 test correggevano la
  fixture (conti neutri e progetto interno contati come centri, riscaldamento della misura di costo, scheda utente
  completa e non finestra rapida).
- Test esistenti cambiati: `test_menu_tabs.py` (4 schede ora della Direzione), versione in
  `test_f2_01f_close_guards.py`, `test_ts008_drilldown_rights.py` (l'Analista non ha più righe nascoste, DL-120).
- **Regressione 23 moduli, prima di ronin: 3733 test, 0 falliti, 0 errori** (`qa_d1_run1.log`).
- Correzioni ronin: 1474 test sui 3 moduli toccati, 0 falliti (`d1_rn15.log`), 7 test nuovi.
- **Regressione finale 23 moduli, con le correzioni di ronin: 3740 test, 0 falliti, 0 errori, 21/12 ore 22:29**
  (`qa_d1_run2.log`).
- Dopo, DL-123 (solo una vista e un test in `cmc_account`): `cmc_account` intero più i test del perimetro e dei
  profili: 0 failed, 0 error(s) of 468 tests (`d1_dl123.log`).
- Ronin, giro 15: OBIEZIONE, tre punti, tutti chiusi (DL-121, DL-122). Prove di ronin su una copia del db, poi
  cancellata.
- Non fatto: prova a schermo come Responsabile e Direzione con Playwright, video, ruff (non installato nell'ambiente),
  la popolazione sui db dei clienti (nessun db cliente ha la suite).

## Chi deve agire dopo

- Giulia: OK al push del branch.
- Al rilascio, `-u` di tutti i moduli `cmc_*` toccati (18 su 23). Dopo l'aggiornamento chi amministra gli utenti
  assegna i profili nuovi (Direzione, Contabile CdG, Project manager) e compila «Responsabile del centro» sui centri.

## Domande aperte

1. **Responsabili che sono anche contabili, approvatori dei fogli ore o amministratori dei progetti.** Oggi vedono
   tutto per le regole di Odoo. Raccomandata: lasciarlo così e dirlo al cliente; chi deve restare nel perimetro non
   riceve quei ruoli. Alternativa: una regola che restringe sempre il Responsabile, a costo di cambiare cosa vede
   nelle app Fogli ore e Progetti (lavoro a parte, circa 4 ore).
2. **Ore dei fogli ore visibili ad Analista e Direzione** (DL-120). Esempio: l'Analista apre le righe analitiche e
   vede 8 ore di Abigail Peterson su VER con il costo. Raccomandata: confermare, è il costo della manodopera. Va
   insieme alla domanda sulla riservatezza degli stipendi (§15).
3. **Elenco dei centri per ogni utente interno.** Raccomandata: lasciarlo, i nomi dei centri non sono importi.
   Alternativa: una regola che lo restringe a chi ha un profilo CdG (circa 1 ora, cambia cosa vedono gli altri utenti
   nei campi analitici di Odoo).
4. Dal Lotto C1, ancora aperte: QC-06 rinviato a E; tolleranza di QC-04 in percentuale o in importo; stampa PDF e
   xlsx salvati sul periodo, lotto a parte o con E.
