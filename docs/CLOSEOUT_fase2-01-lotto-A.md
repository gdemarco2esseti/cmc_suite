# Close-out — specifiche 2026-12, fase 2 area 01, Lotto A «Fondamenta e integrazione»

Ramo `feat/specs-2026-12-fase2-01` (worktree `.worktrees/fase2-01`), da `origin/fix/review-2026-09-17` @ 0bf532f.
Lavoro interno, senza ticket, in autonomia su mandato di Giulia: le scelte sono in `docs/decisioni.md`, da DL-001 a DL-030.

**Stato.** Il lotto A copre FS-0105 (RF-BAS-025…029, AC-01…14) e FS-0111 RF-BAS-031, ed è sviluppato in TDD con il
roster odoo-delivery:
- versioni con revisione, riferimento e «superata»;
- periodi di controllo con chiusura e riapertura tracciate;
- guardie sui mesi chiusi;
- storno della contabilità nel primo mese aperto;
- conferma delle elaborazioni;
- fotografia degli input;
- registro delle elaborazioni;
- regole multi-azienda `in company_ids` su 144 regole dati.

Piano: `docs/plans/2026-12-20-fase2-01-lotto-A.md`. Nota di rilascio: `docs/RELEASE_NOTES_fase2-01-lotto-A.md`.

**Cosa resta (lotti successivi della stessa area).**
- **B**: FS-0101/0106.
- **C**: FS-0110, con capacità, tariffe e funzioni di costo nella fotografia.
- **D**: FS-0111 completa.
- **E**: il resto.
- Il rimedio pieno di RN-004, cioè le righe MRP e magazzino di un mese chiuso: lo decide Giulia (domanda 1).

**Catalogo.**
- **(a) QA + lint: OK.** Regressione completa dei 22 moduli del 21/12 su `cmc_f2_01`, dopo l'ultima correzione
  (DL-030): 0 falliti su 3.306 (`qa_f2_run7.log`).
  - I rossi dei giri precedenti avevano tutti una causa:
    - 11 test di sicurezza verificavano `parent_of`: contratto cambiato da DL-003, test aggiornati;
    - 2 test TS-008 erano superati da DL-020;
    - 3 sforamenti del budget di query erano difetti veri, corretti nel codice senza alzare i budget. Due venivano
      dalla sequenza del registro, che leggeva il fuso e l'azienda dell'utente, un costo che cambiava con la cache.
      Uno dal cruscotto, dove la valuta si leggeva con le regole;
    - 1 test fragile: il numero `EL-…-\d{3}`, mentre la sequenza standard non torna indietro al rollback;
    - 2 rossi d'ambiente, dovuti ai dati lasciati dall'UX test sul db (periodi chiusi), poi ripuliti.
  - ruff (E, F, W, B) sui file del lotto: corretti un import inutilizzato e uno `zip` senza `strict`. Restano 6 B023,
    falsi positivi su lambda passate a `filtered()`, più rilievi su codice già esistente: F401 negli `__init__`,
    B018 nei manifest, 3 B905, 1 E741.
- **(b) i18n: OK.** 21 moduli con 0 msgid senza traduzione rispetto al POT, `msgfmt -c` OK. Caricati in `cmc_f2_01`, e
  le etichette sono verificate da db. Il lotto aveva lasciato in inglese i campi del mixin delle elaborazioni in
  tutti i moduli che lo ereditano: ora sono tradotti.
- **(c) UX: OK.** Playwright headless con due utenti non developer it_IT («Controller Prova», «Analista Prova»):
  11 scenari, più 9 prove della passata ostile (doppio clic, ricarica, conferma via RPC dall'Analista), con 0 BUG e
  0 FUORI SPEC. I rilievi di testo T1, T3, T5 e T6 sono corretti (DL-025/026). Screenshot in
  `/tmp/odoo_tests/cmc_f2_01_lottoA/`. Due limiti:
  - liste misurate solo su pochi record: tempo d'apertura sul volume vero non misurato;
  - multi-azienda non provata a schermo, solo nei test (`TestF201MultiCompany`).
- **(d) ronin: OK, tre giri.**
  - **Giro 1** (OBIEZIONE): RN-001, RN-002 e RN-003 accolte (DL-021…023); SIMPLIFY sui due segni «superata»
    accolto (DL-024).
  - **Giro 2** (OBIEZIONE):
    - RN-005 corretta (DL-029);
    - RN-004 accolta in parte. Il messaggio ora manda chi non può riaprire al Controller (DL-028). Il rimedio pieno
      è un ridisegno: è la seconda obiezione sullo stesso punto, regola 10.
  - **Giro 3** (OBIEZIONE): RN-006 corretta (DL-030), vedi sotto.
- **(e) popolazione: INCERTO.**
  - Su una copia di `cmc_demo`: 34 regole restano `parent_of`, tutte di configurazione (DL-014); 96 periodi generati,
    tutti aperti; 0 righe di registro, perché le elaborazioni già calcolate non hanno riga finché non si ricalcolano.
  - Su tutti i db `cmc%` locali: 0 re-baseline approvate (misura di ronin), quindi la migrazione DL-024 non cambia
    nessun dato.
  - `cmc_corso` non misurato.
- **(f) fedeltà: N/A.** Il lotto non dichiara fedeltà a una sorgente esterna.
- **(g) rilascio: commit locale sul ramo, nessun push, nessuna PR, non su stage, non in produzione.** Il push e la PR
  aspettano l'OK di Giulia. I frammenti `release-notes` non ci sono, per la convenzione del repo: nota in `docs/`.
- **(h) prima esecuzione: OK.** `-u` dei 21 moduli installati su una copia di `cmc_demo` (`cmc_base` da 19.0.1.6.1, più
  migrazioni intermedie), senza errori. L'unico avviso, un'etichetta doppia «Method», è corretto. La copia
  `cmc_f2_upg_demo` è rimasta come riferimento.
- **(i) modello: OK.**
  - Decisioni DL-001…030, ognuna con l'alternativa scartata.
  - Un solo segno «superata» (DL-024): `cmc_job_costing` usa la discendenza di `cmc_base`, e `_cmc_lineage` e
    `_newest_in_lineage` sono rimossi.
  - Il `write()` della riga analitica ora regge quattro sentinelle: punto caldo da sorvegliare (ronin, 蓄).
- **(j) security: OK, senza una revisione dedicata.**
  - Le 144 regole sono passate da `parent_of` a `company_id in company_ids`. Ronin ha controllato la catena dei
    `company_id` obbligatori: nessun record dati senza azienda.
  - I `sudo()` nuovi hanno il loro `# why`:
    - lo storno, per `hr_timesheet._check_can_write`;
    - la valuta del cruscotto;
    - registro, fotografia e storico dei periodi, scritti dal motore;
    - le etichette di `ir.model`.
  - L'Analista che conferma via RPC riceve AccessError, provato a schermo.
  - `odoo-security-reviewer` non è girato.

**Ronin giro 3** (OBIEZIONE): RN-006. Il messaggio «chiedi al Controller» non arrivava a produzione e magazzino,
perché il core scrive in sudo e il codice guardava `env.su`. Corretto (DL-030), con un test sul percorso reale di
un ordine di lavoro (rosso prima, verde dopo). Con questa, nessuna obiezione resta aperta dentro il lotto. Il
rimedio pieno di RN-004 è la domanda 1.

**Domande aperte per Giulia (in fondo, un solo elenco):**

1. **Righe di produzione e magazzino di un mese chiuso (RN-004).** Esempio: un ordine di lavoro avviato il 30/10
   crea una riga di −100 € a ottobre; ottobre si chiude il 3/11; il 4/11 l'operatore lo porta a «Fatto» con 90
   minuti. Oggi il sistema rifiuta e gli dice di chiedere al Controller.
   - **(a) raccomandata:** come per le fatture, ottobre resta −100 e a novembre nasce la differenza di −50.
     È un lotto a parte, con una tabella di casi: ore dei centri di lavoro e trasferimenti di magazzino rifatti.
   - **(b)** blocco dichiarato: il Controller riapre ottobre per il tempo della correzione.
2. **Soglia dei «Non classificati» (AC-13).** Oggi conta la somma dei valori assoluti: un costo di −1.500 e il suo
   rimborso di +1.500 danno 3.000 e possono bloccare la chiusura.
   - **(a) raccomandata:** lasciare così. Due scritture non classificate sono due errori da sistemare, anche se si
     annullano.
   - **(b)** usare il netto (0 nell'esempio).
3. **Elaborazioni a basso impatto confermate dall'Analista.** La spec lo lascia aperto. Oggi conferma solo il
   Controller.
   - **(a) raccomandata:** resta così.
   - **(b)** dare la conferma all'Analista per i metodi senza ribaltamenti.
4. **Periodi trimestrali.** Oggi ci sono solo periodi mensili, e un trimestre si chiude chiudendo i tre mesi.
   - **(a) raccomandata:** resta così.
   - **(b)** aggiungere un tipo di periodo trimestrale.
5. **Politica «in attesa» per i costi tardivi in un mese chiuso.** La spec indica tre politiche. Oggi c'è solo quella
   di default, che porta il costo nel primo mese aperto, con la competenza (DL-008).
   - **(a) raccomandata:** aggiungere le altre solo se un cliente le chiede.
6. **Consuntivo implicito.** Il Consuntivo è «versione vuota» e non un record di versione (DL-004).
   - **(a) raccomandata:** resta implicito.
   - **(b)** creare una versione «Consuntivo» esplicita, con una migrazione su tutte le righe.
7. **Tabelle per anno di `cmc_fin_analysis` classificate come dati** (regole `in company_ids`, DL-014).
   - **(a) raccomandata:** confermare.
8. **Posizione dei menu.** Registro e Periodi stanno sotto *Analisi*, visibili anche all'Analista (DL-025).
   - **(a) raccomandata:** confermare.
   - **(b)** Periodi sotto *Configurazione*, solo per il Controller.
