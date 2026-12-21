# Close-out — Area 01, Lotto E1: centri, responsabilità, tipi di oggetto di costo (21/12/2026)

Branch `claude/specs-2026-12-fase2-01-lotto-e-c1eaed`, tagliato da `feat/specs-2026-12-fase2-01` a 8693be6 (Lotto C1).
Mandato di autonomia di Giulia. Decisioni DL-200…DL-204; architettura AD-200…AD-210
(`docs/adr/2026-12-fase2-01-lotto-E-AD-200-210.md`); contratto `docs/plans/2026-12-21-lotto-E1-contract.md`.
Il Lotto E è diviso in otto sotto-lotti (DL-200): questo è il primo.

Requisito: FS-0103 (centri di costo, centri di responsabilità, oggetti di costo e dimensioni analitiche).

## Cosa è cambiato

### Centri di costo (`cmc_base`)
- **Dove.** «Controllo di gestione → Rilevazione costi → Base di costo → Centri di costo», scheda del centro.
- **Tipologia** (produttivo, ausiliario, comune, funzionale, misto, virtuale) e **livello** (intermedio, finale). Con la
  tipologia il livello è obbligatorio (RN-100). Un centro finale dice se i suoi costi sono **di prodotto o di
  periodo**; un centro produttivo o ausiliario ha la sua **unità di output** (un driver).
- **Date di apertura e chiusura.** Una riga datata dopo la chiusura del centro va in coda con il motivo «Centro chiuso»
  («Centro MAG chiuso dal …»), solo nei mesi aperti: i mesi chiusi restano com'erano (I1). QC-13 conta anche queste
  righe.
- **Centro di raggruppamento**: un flag esplicito, oltre al caso «ha dei figli». Non riceve costi.
- **Non si cancella un centro con movimenti**: «imposta una data di chiusura invece di cancellarlo».
- **Codice unico per azienda** fra i centri con tipologia (commesse e centri vecchi esclusi).
- Il vecchio «tipo di ribaltamento» e il flag «di periodo» restano: si calcolano dalla tipologia, così i moduli che li
  leggono non cambiano.

### Centri di responsabilità (`cmc_base`)
- **Assegnazioni datate.** Un centro appartiene a un solo centro di responsabilità alla volta (le sovrapposizioni sono
  rifiutate). Dove: «Controllo di gestione → Performance → Contabilità per responsabilità → Assegnazioni dei centri»
  e la scheda del centro di responsabilità.
- Il report di responsabilità legge le assegnazioni datate: un centro conta solo per le righe dentro la sua
  assegnazione.
- «Centri correnti» è l'insieme di oggi, aggiornato da un cron dopo la mezzanotte (RN-101); lo leggono le regole di
  accesso esistenti.
- Nuovo tipo **spesa discrezionale** e **centro superiore** (gerarchia, senza cicli).

### Tipi di oggetto di costo (`cmc_base`)
- «Controllo di gestione → Configurazione → Struttura dei costi → Tipi di oggetto di costo»: per ogni tipo (prodotto,
  famiglia, commessa, progetto, cliente, canale, zona, agente, ordine di produzione, linea di business, servizio) se si
  legge da un piano analitico o da un attributo della riga, con la regola di lettura proposta dalla spec (§5.3).

## Cosa cambia per chi lavora (regola 22)
- **Controller**: nella scheda del centro compaiono tipologia, livello, destinazione, unità di output, date e flag di
  raggruppamento. Un centro nuovo con tipologia chiede livello, destinazione (se finale) e unità di output (se
  produttivo/ausiliario).
- **Chi cancella un centro con movimenti** ora riceve un errore: si chiude con una data.
- **Responsabili**: vedono i centri assegnati alla data di oggi; il cambio di responsabile si registra con le date.
- **Il `-u` di cmc_base** (19.0.1.14.0) riscrive tipologia e livello dei centri esistenti dal vecchio tipo e trasforma i
  legami centro ↔ responsabilità in assegnazioni dal 01/01/1900. Un centro legato a due centri di responsabilità resta
  legato a entrambi, con un avviso nel log: va sistemato a mano chiudendo una delle due assegnazioni.
- Popolazione non misurata sulle copie dei clienti: sulla copia locale 0 legami e 0 assegnazioni.

## Catalogo di close-out
QA OK 3746/3746 (regressione dei 23 moduli su `cmc_f2_e01`, baseline 3673; dopo QA 2 rossi di `TestMenuTabs` corretti), lint senza nuovi E/F · i18n OK 91 voci aggiunte in coda a `it.po`, `msgfmt -c` pulito, verificate in DB («Tipologia del
centro», «Tipi di oggetto di costo») · UX OK con riserva: `odoo-ux-tester` con Controller non sviluppatore in italiano, flussi e passata ostile verdi; corretti traduzioni, nome del tipo di oggetto, etichetta (DL-205); **KO fuori da E1**: senza il gruppo contabile il Controller non apre la scheda del centro (preesistente, al Lotto D) · ronin OBIEZIONE → RN-100, RN-101 accolte e corrette (DL-204) ·
popolazione N/A (il diff non allarga una selezione con effetto economico; la coda «centro chiuso» parte da 0 righe:
nessun centro ha data di chiusura) · fedeltà N/A (non si dichiara fedeltà) · rilascio commit «lot E1» sul branch del lotto
E, **non pushato**, non su stage né in produzione; cmc_base 19.0.1.14.0, frammento `release-notes` N/A per convenzione
del repo (nota in `docs/`) · prima esecuzione INCERTO: nessuna copia di un cliente; la migrazione è provata sulla copia
locale (0 legami) e dai test · modello OK AD-200…AD-210 con contratto d'invarianti · security N/A per
`odoo-security-reviewer` non girato: due modelli di configurazione nuovi con ACL e regole di azienda come le altre
configurazioni, l'assetto dei gruppi è del Lotto D.

## Limiti noti
- Il responsabile del centro è del Lotto D (`cmc_manager_id`, DL-201): E1 non lo definisce.
- Le regole di accesso leggono l'insieme corrente, non le assegnazioni datate: il rimedio è al merge col Lotto D.
- Fuori da E1 (DL-202): analisi per cliente senza conto per cliente (E7), avviso alla chiusura di un centro puntato da
  regole, allineamento nomi centro/conto, rifiuto di una forzatura verso un centro chiuso.
- Il Controller senza gruppo contabile non apre la scheda del centro: preesistente, segnalato al Lotto D (DL-205).
- `odoo-dev-lead` non è girato: il contratto d'integrazione l'ha fissato il test-writer, partizione model → view.
