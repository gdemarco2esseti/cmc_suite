# Close-out — Specifica 03, direct costing, CVR e decisioni — 29/12/2026

Ramo `feat/specs-2026-12-fase2-03`, da `7ba74c4`. Commit locali, nessun push. Piano: `docs/plans/2026-12-29-fase2-03-direct-costing.md`.

## Cosa c'è
| Pezzo | Specifica | Cosa fa |
|---|---|---|
| Conto a margini | FS-0301, FS-0302 | Margine per prodotto, cliente, canale e centro, con dettaglio di ogni cella, consuntivo contro budget, bozza e confermato, stampa ed Excel. |
| Raccordo con il costo pieno | FS-0303 | Spiega la differenza tra i due risultati con la variazione delle rimanenze. |
| Pareggio e simulazioni | FS-0304, FS-0305 | Quantità e fatturato di pareggio, margine di sicurezza, scenari a confronto prima del salvataggio. |
| Decisioni | FS-0306…0311 | Make or buy, eliminazione, ordine speciale, mix, sostituzione, investimento, preventivo, generica: voci rilevanti ed escluse, esito, una o due firme, stampa, verifica a posteriori. |
| Redditività a livelli | FS-0312 | Margini per prodotto, cliente e canale fino al costo di servizio. |

Versioni: cmc_base 19.0.1.24.2, cmc_direct_costing 19.0.1.7.0, cmc_full_costing_decision 19.0.1.1.0, cmc_profitability 19.0.1.2.0, cmc_suite 19.0.1.4.0.
Moduli nuovi, 19.0.1.0.0: `cmc_direct_costing_budget`, `cmc_full_costing_margin`. Scelte: DL-285…365.

## Rilascio
`-u cmc_base`, prima su una copia. L'aggiornamento installa da solo i due moduli nuovi, se le loro dipendenze sono già installate. Guide in PDF:
`cmc_direct_costing_budget/doc/guida-installazione.pdf` e `cmc_full_costing_margin/doc/guida-installazione.pdf`.

**Subito dopo l'aggiornamento**
1. Assegnare il profilo «Approva decisioni» ad almeno due persone. Nessuno lo riceve da solo, e senza approvatori l'invio è rifiutato.
2. Classificare i costi fissi in specifici o comuni: le righe non classificate bloccano la conferma del conto a margini.
3. Riportare in bozza e ricalcolare le decisioni già calcolate che si vogliono inviare: hanno una sola alternativa.

## Cosa cambia per chi lavora (regola 22)
- **Controller e Analista:** una decisione passa da bozza a in valutazione ad approvata o rifiutata. Oltre 100.000 servono due firme, e chi l'ha
  preparata non può approvarla. Nel mix la soglia guarda il margine totale, quindi spesso servirà la seconda firma.
- **Direzione:** legge conti a margini e decisioni. Approva solo chi ha il profilo.
- **Responsabile:** vede i margini dei suoi centri e dei clienti assegnati, senza costi comuni né totali aziendali. Il suo secondo margine può quindi
  differire da quello della Direzione: una nota a schermo lo dice.
- **Chi calcola una decisione:** se manca una cifra che entra nell'esito, Calcola si ferma e la nomina. Lo zero vero si conferma con un pulsante. Anche la
  verifica dell'offerta può chiedere una cifra in più: il margine delle vendite spostate, quando la capacità è piena.
- **Ordini speciali rimasti in bozza:** le cifre a zero vengono chieste una volta, al primo ricalcolo.
- **Configurazione:** tipo e livelli di uno schema, e il modo di leggere un oggetto di costo, non cambiano finché li usa un'elaborazione calcolata.
- **Budget e pareggio:** quantità, volume e costo fisso negativi scritti a mano sono rifiutati.
- **Elaborazioni già calcolate:** le cifre non cambiano.

## Verifiche
- Regressione completa sul codice finale (`12c5d3b`; dopo, solo documenti): **5.478 test, 0 rossi, 0 errori**.
- Il primo giro completo aveva 1 rosso, un difetto vero e corretto: tre campi della decisione bloccati e modificabili insieme (DL-348).
- Aggiornamento vero su copie di due database: 0 errori, i due moduli nuovi si installano da soli. Conti a margini, pareggi e decisioni già calcolati non
  cambiano. Su una copia cambiano capacità e avanzamento commesse, ma identici anche aggiornando al codice di partenza: vengono dalle specifiche prima.
- Prova da utente, in italiano, in quattro giri con Controller, Analista, Direzione, approvatori e Responsabile. Bloccanti trovati e corretti, tra cui:
  make or buy calcolato con costo interno zero, schema modificabile dopo l'uso, preventivo stampato senza prezzo né costi.
- Conferma finale a schermo sul codice corretto: margini 8 punti su 8, decisioni 6 su 6, cifre mancanti 3 su 3. Prove ostili superate: volumi zero e
  negativi, doppio clic, indietro e ricarica durante l'approvazione, decisioni e conti di un'altra azienda aperti da indirizzo.
- Ultimo controllo a schermo: «Nuovo» dava errore nella verifica a posteriori e, dalla Fase 1 del 18/12, nell'analisi di capacità vuota. Corretti, con test
  che passano dalla maschera. Poi controllo di tutte le maschere della suite come Controller non amministratore: 69 aperte, 32 righe aggiunte e compilate un
  campo alla volta, nessun altro errore su ciò che l'utente può creare. Non copre 77 tabelle in sola lettura a documento vuoto.
- Ronin, otto giri: ultimo verdetto «nessuna obiezione bloccante». Le obiezioni bloccanti sono tutte accolte; RN-168 e tre residui lievi stanno nei limiti.
- Motore del mix confrontato con la ricerca esaustiva su 5.994 casi: 0 differenze.
- Traduzioni: nessun termine mancante nei cinque moduli.
- Non girati: ruff e pre-commit (non installati su questa macchina).

## Dove provarlo
In locale: `bash /Volumes/WDEXSSD/2ST/05_DEV/odoo19/video-guide/cmc/prep/t07/gira.sh server`, poi `http://127.0.0.1:8178`. Utente `h1_controller`, password
nello stesso script. Menu «Controllo di gestione > Analisi e decisioni»: «Elaborazioni direct costing», «CVR / punto di pareggio», «Decisioni».
A ogni avvio i dati tornano a quelli di partenza. Non c'è ancora un ambiente condiviso: serve il push.

## Video (regola 28)
`/Volumes/WDEXSSD/2ST/05_DEV/odoo19/video-guide/cmc/out/t07_direct_costing.mp4` (2:51), voce di catalogo «Rossana», dati finti. Mostra il conto a
margini, il pareggio con il prezzo obiettivo e una decisione approvata dalla Direzione. Non copre mix, preventivo, sostituzione e redditività a
livelli. Nei primi secondi si vede l'avviso di scadenza del database di prova.

## Fuori dalla specifica, da decidere
- **Righe di budget:** il totale in fondo alla lista somma ricavi e costi insieme. Era così già prima; non toccato.
- **Elenchi di redditività:** il totale in fondo somma elaborazioni diverse dello stesso periodo; i totali per elaborazione sono giusti.
- **Impostazioni della suite:** il Controller non le apre, perché Odoo le riserva agli amministratori. Soglie e tassi li cambia un amministratore.

## Limiti noti
- **Prestazioni non misurate su volumi veri.** Il dettaglio di una cella mostra al massimo 2.000 righe, e il totale è quello della pagina.
- **Mix:** se dopo un calcolo si toglie l'unica risorsa, il consumo sulla riga torna a 1 e va riscritto (RN-168). I consumi si scrivono a mano.
- **Make or buy creati con il motore precedente:** se si svuota il prezzo di acquisto e si ricalcola, vale zero. Quelli nuovi lo chiedono.
- **Oggetti di costo fuori dallo schema** (per esempio «Agente»): cambiarne la regola di lettura sposta le colonne dei conti già calcolati, non il totale.
  Se invece l'oggetto è nello schema di un'elaborazione usata da una decisione approvata, la regola resta bloccata.
- **Eliminazione o investimento con importi tutti a zero:** l'esito esce lo stesso, «mantieni» o «indifferente».
- **Importo mancante di un'alternativa:** prima di Calcola si legge 0,00 e il confronto mostra già una differenza; Calcola però si ferma e lo nomina.
- **Stessa bozza aperta in due schede:** vince l'ultimo salvataggio, senza avviso. È il comportamento standard di Odoo.
- **Decisioni con lo stesso titolo:** nei messaggi di blocco non si distinguono, perché il numero DEC non compare.
- **Mix:** il consumo scritto sulla riga del prodotto prima di aggiungere la risorsa non si vede fino a Calcola, poi compare nella tabella dei consumi.
- **Pareggi già salvati con valori negativi:** restano e si ricalcolano; il rifiuto scatta quando si salva il valore.
- **Sostituzione:** il sistema chiede almeno un flusso per alternativa, non può sapere se sono completi. Le imposte non entrano nel calcolo.
- **Verifica a posteriori:** non c'è per mix e investimento (DL-346).
- **Decisioni create prima dell'aggiornamento:** non riportano chi le ha preparate né l'origine delle cifre; i costi già proposti nel make or buy valgono
  come scritti a mano.
- **Raggruppamento per famiglia** dei costi fissi: si fa per centro. Il valore contabile di un cespite si scrive a mano.
- **Budget:** non ha la dimensione cliente, quindi il confronto per cliente mostra solo il consuntivo.
- **Menu:** chi ha sia il profilo Controller sia quello Responsabile vede due voci «Decisioni».
- **Etichette italiane sui database già in uso:** si aggiornano solo con `--i18n-overwrite`, che riscrive anche quelle cambiate a mano dal cliente.
- **Maschere provate solo da codice:** 12 moduli della suite non hanno test che passano dalla maschera. Il controllo qui sopra è stato fatto una volta, non è un
  test permanente.
- Consolidamento proposto da ronin, da quotare a parte (DL-334).

Domande aperte: `DOMANDE-APERTE_area03.md`.

## Chi deve agire dopo
1. **Giulia:** OK al push; poi unione nel ramo principale.
2. **Chi rilascia:** `-u cmc_base` sull'istanza dove il cliente lavora, verificata prima, e i tre passi qui sopra.
3. **Controller del cliente:** approvatori, soglia, classificazione dei costi fissi.
