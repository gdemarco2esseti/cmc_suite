# Close-out — Area 01, Lotto D2: nature di gruppo, infragruppo, report sul perimetro (22/12/2026)

Branch `feat/specs-2026-12-fase2-01`, sopra 368b4cb (Lotto D1, commit locale, push in attesa dell'OK di Giulia).
Stesso mandato di autonomia di «Parti con D». Decisioni DL-124…DL-126. Chiude FS-0111 insieme a D1.

## Cosa è cambiato per chi lavora (regola 22)

| Chi | Prima | Dopo D2 |
|---|---|---|
| Responsabile di centro che non possiede un centro di responsabilità | vede le righe del suo centro (D1), non i report | vede anche **report del centro, righe e confronti di budget, KPI e valori dei KPI** dei centri del suo perimetro |
| Proprietario di un centro di responsabilità con un centro padre | vede la riga del sottocentro sommata nel padre | vede anche la riga propria del sottocentro (DL-125); chi non vuole i sottocentri spegne l'impostazione dell'azienda |
| Controller | — | crea il catalogo «Nature di gruppo» (Controllo di gestione → Configurazione → Struttura dei costi → Nature di gruppo) e accende «Nature di gruppo» nella scheda azienda |
| Analista, Direzione | — | leggono le nature di gruppo nei report: righe analitiche raggruppate per natura di gruppo; filtro «Infragruppo» e raggruppamento per azienda controparte |
| Chi registra fatture | — | niente da fare: l'infragruppo si segna da solo |

- **Nature di gruppo (AC-11).** Catalogo comune a tutte le aziende, codice univoco. Con l'impostazione accesa una
  natura non si salva senza natura di gruppo, e la natura di gruppo deve avere la stessa classe economica (DL-126).
  Le nature già presenti restano come sono finché non si salvano. Con l'impostazione accesa il piano di partenza si
  rifiuta: va caricato prima.
- **Infragruppo (AC-13).** Una riga è infragruppo quando il suo partner è il partner di un'altra azienda del
  database; la controparte è quell'azienda. L'aggiornamento marca anche le righe di prima, con una sola query.
- **Aggiornamento.** `-u` di `cmc_base` 19.0.1.15.0, `cmc_account` 19.0.1.14.0, `cmc_budget` 19.0.1.5.0,
  `cmc_kpi` 19.0.1.5.0. Le colonne nuove sulle righe analitiche le crea la pre-migrazione: nessun ricalcolo di tutte le
  righe. Collegare una natura a una natura di gruppo aggiorna le sue righe: misurati 200.006 righe in 9,1 secondi.

## Cosa resta scoperto, dichiarato

- **Doppioni del partner di un'azienda del gruppo (RN-044).** Un fornitore «Beta Servizi Srl» registrato prima di
  creare l'azienda Beta resta esterno: la riga non è infragruppo e il consolidato non la elimina. Rimedio per il
  cliente: nelle fatture fra aziende del gruppo si usa il partner dell'azienda. Domanda 1.
- **Il menu «Nature di gruppo» si vede anche con l'impostazione spenta**: un menu di Odoo non dipende da un campo
  dell'azienda. Lo vede solo il Controller.
- **Il report consolidato** è la tabella pivot delle righe analitiche raggruppate per natura di gruppo: i report del
  doc 08 non sono di quest'area.

## Prove

- Test rossi scritti prima: 41 (34 rossi, 7 guardie). Dopo lo sviluppo: tutti verdi.
- Test esistenti cambiati: `test_menu_tabs.py` (azione del catalogo per il Controller), `test_wp01_responsible_security.py`
  (DL-125), versione in `test_f2_01f_close_guards.py`, un test di D2 che ricollegava una natura a una classe diversa.
- Regressione 23 moduli prima di ronin: **3782 test, 0 falliti, 0 errori** (`qa_d2_run1.log`).
- Ronin, giro 16: OBIEZIONE. RN-042 (codice duplicato) e RN-043 (classe diversa) corretti con 4 test; RN-044
  dichiarato. Prove su una copia del db, poi cancellata.
- **Regressione finale 23 moduli, con le correzioni di ronin: 3786 test, 0 falliti, 0 errori, 22/12 ore 01:41** (`qa_d2_run2.log`).
- Non fatto: prova a schermo con Playwright, video, ruff (non installato), misura dei doppioni su una copia reale
  (nessun db cliente ha la suite).

## Chi deve agire dopo

- Giulia: OK al push (D1 e D2 insieme, o D1 prima).
- Al rilascio: `-u` dei 4 moduli sopra, insieme a D1. Il Controller compila il catalogo e collega le nature prima di
  accendere l'impostazione, oppure accende e collega natura per natura.

## Domande aperte

1. **Doppioni dei partner delle aziende del gruppo.** Raccomandata: un controllo nel quadro dei controlli dei dati che
   elenchi i partner con la partita IVA di un'azienda del gruppo diversi dal suo partner (circa 2 ore, lotto a parte).
   Alternativa: solo la nota al cliente.
2. Le domande aperte di D1 restano valide (close-out D1, domande 1-4).
