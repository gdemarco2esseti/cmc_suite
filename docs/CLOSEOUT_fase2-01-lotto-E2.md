# Close-out — Area 01, Lotto E2: driver, misure, capacità, QC-08 (21/12/2026)

Branch `claude/specs-2026-12-fase2-01-lotto-e-c1eaed`, sopra il commit del Lotto E1 (0e636fc). Mandato di autonomia di
Giulia. Decisioni DL-206…DL-208; architettura AD-209 (raccoglitori che aggiornano invece di ricreare); contratto
`docs/plans/2026-12-21-lotto-E2-contract.md`. Secondo degli otto sotto-lotti (DL-200).

Requisito: FS-0104 (driver, misure e capacità), AC-01…AC-12, e QC-08 di FS-0110.

## Cosa è cambiato

### Driver (`cmc_base`)
- **Dove.** «Controllo di gestione → Configurazione → Struttura dei costi → Driver di costo», scheda del driver.
- **Usato come**: sei caselle (driver di risorsa, di attività, di volume, output del centro, base di ripartizione,
  parametro di ubicazione). Un driver di attività dice se è di transazione, durata o intensità (AC-01).
- **Comportamento nel periodo**: flusso (la misura di un intervallo è la somma dei mesi) o stock (vale l'ultimo mese).
- **Responsabile**: chi conferma le misure ogni mese; se manca, il responsabile del centro. Il driver ha chatter e
  attività.
- Quattro driver di partenza: superficie (m²), organico, energia elettrica (kWh), valore dei cespiti.

### Misure (`cmc_base`)
- **Origine** di ogni misura: automatica, manuale, importata, riportata. Una misura **manuale Actual** chiede la
  **nota** (la fonte: planimetria, lettura del contatore). Autore e data d'inserimento si scrivono da soli.
- **Storico**: ogni cambio di quantità resta nella scheda della misura (prima, dopo, chi, quando).
- Una misura **automatica** non si corregge a mano: si corregge il documento d'origine o la si converte in manuale con
  una nota.
- Se la misura è usata da un'**elaborazione confermata**, la scheda lo dice: l'elaborazione non cambia; per usare il
  nuovo valore la si riporta in bozza e la si ricalcola.
- **Una sola misura** per driver × mese × centro × oggetto (× attività, con l'ABC: RN-102). Il messaggio dice quale
  esiste già.
- La lista resta modificabile in riga, con il pulsante per aprire la scheda.

### Importazione e misure mancanti (`cmc_base`)
- «Controllo di gestione → Rilevazione costi → Base di costo → **Importa misure**»: CSV UTF-8 con intestazione
  `driver_code,center_code,quantity,note`. Le righe buone entrano o aggiornano; le righe difettose sono scartate con
  riga e motivo nel registro (driver o centro sconosciuto, quantità non numerica o negativa, misura automatica, misura
  ripetuta nel file).
- «… → **Misure mancanti**»: le misure manuali del mese scorso che questo mese mancano o sono solo riportate.
- **Riporto** (impostazione): il primo del mese un cron propone le misure manuali del mese prima con origine
  «riportata» e crea un'attività al responsabile, con scadenza al giorno lavorativo indicato (default il 5°). Un mese
  chiuso non riceve riporti (I1).

### Capacità (`cmc_base`)
- **Capacità pratica** proposta in tre modi: quota della teorica (default dell'azienda 80%), mese di picco dell'ultimo
  anno (con l'avviso «conferma che non ha avuto straordinari»), o a mano. Il parametro aziendale vale per le analisi
  **nuove**: cambiarlo non riscrive le analisi esistenti (RN-103).
- **Livello di riferimento** (teorica, pratica, normale, budget): la capacità per cui si dividono i coefficienti.
- **Raccogli l'effettiva** legge la capacità effettiva dalle misure; se supera la pratica, un avviso chiede di rivedere
  la stima. Pratica, normale e budget non superano la teorica (messaggio con i valori).

### Revisione del modello e QC-08
- **QC-08**: misure manuali mancanti o riportate del mese, con il link alle misure.
- Prima della chiusura: se l'organico di un centro è cambiato oltre la soglia dall'ultima revisione, un avviso
  chiede di rivedere il modello (AC-12).
- **Impostazioni → Controllo di gestione**: riporto, giorno di scadenza, % pratica, mesi per il picco, data
  dell'ultima revisione e soglia.

## Cosa cambia per chi lavora (regola 22)
- **Chi inserisce misure a mano** deve scrivere la nota (fonte del dato) sulle misure Actual: prima non serviva.
- **Chi correggeva a mano una misura automatica** ora riceve un errore con la strada giusta.
- **Responsabili dei driver**: dal mese dopo il rilascio, se il riporto è acceso, ricevono un'attività al mese per
  confermare le misure. Il riporto è **spento** di default: non cambia niente finché il Controller non lo accende.
- **Il `-u` di cmc_base** (19.0.1.15.0) mette sul metodo «a mano» le analisi di capacità esistenti (i valori non
  cambiano), toglie due CHECK SQL sostituiti da vincoli Python con messaggio, segna l'origine delle misure esistenti
  (automatiche se hanno una chiave di raccolta, manuali le altre) e crea i quattro driver di partenza. `cmc_abc`
  19.0.3.1.3 aggiunge l'attività alla chiave della misura.
- Popolazione non misurata sulle copie dei clienti.

## Catalogo di close-out
QA OK 3832/3832 (regressione dei 23 moduli su `cmc_f2_e01`, baseline E1 3746; 3827 prima di ronin, 3832 dopo le correzioni) ·
i18n OK 131 voci aggiunte in coda a `cmc_base/i18n/it.po`, `msgfmt -c` pulito, verificate in DB («Importa misure»,
«Misure mancanti», «Origine», «Nota») · UX N/A per `odoo-ux-tester` non girato su E2: viste di configurazione e una
lista già esistente; la lista misure resta modificabile in riga · ronin OBIEZIONE → RN-102 (grana ABC della misura),
RN-103 (impostazione aziendale che riscriveva la capacità dei mesi chiusi) accolte e corrette (DL-208), cmc_base +
cmc_abc 1223/1223; nel giro di correzione due difetti E2 trovati e corretti (etichetta dell'oggetto di costo nel
messaggio di duplicato, codice driver sconosciuto nell'import) · popolazione non misurata · fedeltà N/A · rilascio
commit «lot E2» sul branch del lotto E, **non pushato**, non su stage né in produzione; cmc_base 19.0.1.15.0, cmc_abc
19.0.3.1.3, frammento `release-notes` N/A per convenzione del repo · prima esecuzione INCERTO: nessuna copia di un
cliente; la migrazione è provata sulla copia locale e dai test · security N/A per `odoo-security-reviewer` non girato:
un modello di storico in sola lettura, un wizard, ACL e regola d'azienda come le altre configurazioni.

## Limiti noti
- Il gruppo Responsabile non legge i driver: non apre l'attività di promemoria che gli arriva. Assetto dei gruppi del
  Lotto D (lista del merge).
- La scadenza della spec (07/11) cade di sabato: si usa il 5° giorno lavorativo (06/11). Da confermare.
- Fuori da E2: lo stimolo «nuovi prodotti oltre il 10% dei ricavi» (AC-12), l'import xlsx, la restrizione delle ACL
  della capacità.
- I raccoglitori aggiornano le quantità con una sola query parametrica (DL-207): salta gli agganci di `write()`, solo su
  misure automatiche Actual di mesi aperti.
- `odoo-dev-lead` non è girato: il contratto l'ha fissato il test-writer, partizione model → view.
