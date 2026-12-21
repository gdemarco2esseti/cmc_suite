# Nota di rilascio — Lotto B1 «Nature, mappatura dei conti, classificazione»

Moduli: `cmc_base` 19.0.1.12.0, `cmc_account` 19.0.1.10.0, `cmc_hr_timesheet` 19.0.1.7.0.
Comando: `-u cmc_base,cmc_account,cmc_hr_timesheet` (gli altri moduli `cmc_*` non cambiano).

## Cosa c'è di nuovo

- **Nature di costo**: un piano di partenza da caricare con un clic, già tradotto, e la controllabilità per centro di
  responsabilità.
- **Mappatura dei conti**: ogni conto di costo e ricavo è collegato a una voce di costo, con una data di inizio. Il
  pulsante «Proponi» la compila partendo dal piano dei conti italiano. La completezza mostra, mese per mese, quanto
  resta da mappare.
- **Classificazione alla registrazione**: quando una fattura o una scrittura viene registrata, le righe di costo e
  ricavo vanno ai centri secondo regole, ripartizioni e la regola «personale», che segue i fogli ore. Quello che non si
  sa classificare va nella coda «Non classificati», con il motivo.
- **Coda, forzature, riclassificazione**: l'Analista classifica a mano una riga e può rifare la classificazione di un
  periodo. Prima vede un'anteprima delle differenze, poi conferma.
- **Mesi chiusi**: ogni riga ricorda il suo mese di controllo. Un mese chiuso resta com'era, e le correzioni arrivate
  dopo vanno nel primo mese aperto.

## Cosa cambia per chi lavora

- **Contabile**: con un mese di controllo chiuso, una fattura rimessa in bozza si riregistra solo con gli stessi
  importi e conti. Per cambiarli, un Controller deve riaprire il mese.
- **Controller**: un mese si chiude solo se la coda dei «Non classificati» del mese è sotto la soglia.

## Cosa fa l'aggiornamento

- Aggiunge il campo «mese di controllo» sulle righe contabili e lo compila per quelle già registrate: un aggiornamento
  SQL unico, per azienda.
- Aggiunge nuove viste, menu, gruppi di diritti e regole multi-azienda per mappatura, coda e regole.
- Provato su una copia di `cmc_demo`: 0 errori, 78 righe su 78 compilate.

## Limiti noti

- Annullare una fattura di un mese chiuso lascia una differenza nel primo mese aperto, da sistemare riaprendo il mese.
  La correzione definitiva è il ridisegno proposto in DL-074.
- Se `cmc_base` è installato da solo con mesi chiusi, prima di installare `cmc_account` va seguita la procedura di
  DL-071.
