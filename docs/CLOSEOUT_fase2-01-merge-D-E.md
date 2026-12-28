# Close-out — Unione dei lotti D (D1, D2) ed E (E1…E8), area 01 — 28/12/2026

Ramo `claude/specs-2026-12-fase2-01-lotto-e-c1eaed`, con dentro `feat/specs-2026-12-fase2-01` (`d85e9b7`). Il ramo del Lotto D
non è stato toccato. Decisioni: DL-224, DL-225.

## Cosa è cambiato rispetto ai due lotti
- **Migrazioni in versioni nuove:** `cmc_base` 19.0.1.20.0, `cmc_account` 19.0.1.15.0, `cmc_stock` 19.0.1.0.2. I due lotti
  usavano gli stessi numeri per passi diversi. Il riempimento dei ricavi di E7 ora gira da solo.
- **Perimetro:** segue le assegnazioni datate di E1 e la tipologia dei centri; le righe di una commessa non sono più neutre.
- **Direzione:** legge i dati nuovi del Lotto E; apre le schede TDABC, che prima davano un avviso di accesso.
- **Nuove voci:** «Costi per natura di gruppo» (Analisi e decisioni); menu delle misure per il Responsabile (Performance).
- Altre versioni: cmc_budget 1.5.1, cmc_hr_timesheet 1.11.0, cmc_mrp 1.7.2, cmc_abc 3.1.6, cmc_tdabc 1.2.3.

## Cosa cambia per chi lavora (regola 22)
- **Responsabile e Project manager:** non vedono più i costi e i ricavi registrati sul conto di un progetto altrui, compreso
  il progetto interno di Odoo. Il Project manager vede quelli delle sue commesse anche senza progetto sulla riga.
- **Responsabile:** apre le misure dei suoi centri e modifica solo quelle manuali, indicando la fonte.
- **Controller:** il centro di ricavo deve essere un centro di costo.
- **Analista e Direzione:** un consumo di magazzino consegnato a un'azienda del gruppo non è più infragruppo; la vendita sì.

## Verifiche
- Regressione completa su `cmc_f2_e01`: 4436 test verdi su 4437. Il rosso era il gruppo mancante sulla voce «Costi per
  natura di gruppo»; corretto, `cmc_base` rilanciato tutto: 1108/1108. La regressione intera si ripete sul commit seguente.
- **Aggiornamento da tre partenze**, su copie: prima dei due lotti (base 1.11), database del Lotto D (1.15), database del
  Lotto E (1.19). Stesse righe, stessi importi, stessi ruoli dei centri. Ripetuta sul commit seguente per le
  prime due partenze, e per la terza prima delle ultime due righe (RN-139).
- **Ronin:** due giri. RN-134 (dati di commessa visibili a tutti), RN-135 e RN-136 corrette con i test; RN-137 dichiarata;
  RN-138 corretta nel commit seguente.

## Limiti e punti aperti
- **Una commessa senza progetto non è protetta** (RN-137). Va detto al cliente, come per le paghe su conti generici.
- Nessuna prova nel browser su questo codice unito.
- La migrazione di `cmc_stock` 1.0.2 è provata a mano su una copia, senza un test automatico.
- Con le nature di gruppo accese il piano iniziale non si ricarica: `N.FIG.03` si crea a mano (DL-224).
- **Tempi su 400.545 righe** (copia di prova, una sola azienda, 8 progetti, misura lato database): elenco e pivot sotto
  0,9 s per il Responsabile e 0,5 s per il Project manager; sotto 0,1 s per la Direzione.

## Commit seguente: correzione E7 e centri in uso (RN-138)
- **Difetto di E7:** dalle Impostazioni l'instradamento dei ricavi non si accendeva né si spegneva insieme al centro. La
  pagina salva un campo alla volta e il controllo scattava prima che arrivasse il centro. Ora i due valori si scrivono
  insieme. Segnalato dalla sessione che gira il video; riprodotto con un test che salva nell'ordine della pagina.
- **Un centro che riceve ricavi instradati o costi figurativi non può perdere il ruolo**, e un costo figurativo non si può
  mettere su un conto generico. L'aggiornamento scrive un avviso nel log per i casi già salvati, ma non li corregge.
- **Anche da archiviato** un costo figurativo tiene il suo centro (RN-139, trovata da ronin): per togliere il ruolo si sposta
  o si elimina prima l'impostazione.
- **Un database già a `cmc_account` 19.0.1.15.0 non riceve gli avvisi**: la versione non cambia, perché non è mai uscita.
- **Regressione completa sul codice definitivo: 4446/4446.** Avvisi nel log provati su una copia con un caso sbagliato.
