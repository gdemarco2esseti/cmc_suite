# CMC – Direct Costing & Decisioni (cmc_direct_costing)

Modulo capillare della suite CMC. Dipende da `cmc_base`.

## Obiettivo

Strato **decisionale** basato sul margine di contribuzione (direct costing):

- **Direct costing** semplice ed evoluto: margine di contribuzione lordo e semilordo
  per linea/prodotto.
- **CVR / break-even**: punto di pareggio, utile obiettivo, margine di sicurezza,
  **leva operativa**. Modalità *consuntivo* (costi fissi dai gruppi di costo) o *simulazione*.
- **Analisi differenziale**: wizard make-or-buy, eliminazione linea, sostituzione
  prodotto, con verdetto live.

![Elenco CVR](static/description/cvr.png)

## Configurazione (step-by-step)

1. Installa `cmc_direct_costing` (richiede `cmc_base`).
2. Nessuna anagrafica dedicata obbligatoria: i dati si inseriscono nelle analisi.
   Per la modalità *consuntivo* servono costi registrati in `cmc_base`
   (i costi fissi sono derivati dai gruppi di costo).

## Utilizzo (step-by-step)

### Direct costing (margine di contribuzione)

1. **Analisi e decisioni › Direct costing e decisioni › Direct costing (MC)** → **Nuovo**.
2. Aggiungi le righe (prodotto/linea): ricavo, costo variabile, costo fisso specifico.
3. Imposta il costo fisso comune. Il sistema calcola MC lordo/semilordo e risultato.

### CVR / break-even

1. **Analisi e decisioni › Direct costing e decisioni › CVR / punto di pareggio** → **Nuovo**.

   ![Form CVR](static/description/cvr_form.png)

2. Inserisci prezzo unitario, costo variabile unitario, costi fissi, volume e
   (opzionale) utile obiettivo.
3. Il record calcola break-even (quantità e fatturato), margine di sicurezza, leva
   operativa e la curva di pareggio. Se MC ≤ 0 il break-even è disattivato (guardia).

### Analisi differenziale (make-or-buy)

1. **Analisi e decisioni › Direct costing e decisioni › Decisioni** → **Nuovo**.
2. Scegli lo scenario (produrre/acquistare, eliminare linea, sostituire) e compila i
   costi rilevanti. Il **verdetto** si aggiorna in tempo reale.

## Run persistente, preventivo, mix, investimento

- **Decisioni**: ogni decisione è un'**elaborazione persistente** (con stato Bozza/Calcolata):
  si compila, si preme **Calcola** e, una volta calcolata, i dati di input sono bloccati; per
  modificarli occorre **Riportare in bozza**. Il **Direct costing (MC)** e il **CVR** invece non
  hanno stato: i totali si aggiornano a ogni modifica (il CVR ha il pulsante **Ricalcola**).
- **Tipi di decisione** (campo *Tipo di decisione*): Make or buy, Eliminazione linea di prodotto,
  **Preventivo / Ordine speciale**, Sostituzione macchinario, Alternative generiche,
  **Mix di prodotto** e **Investimento**.
- **Preventivo**: i costi delle attività si valorizzano con le **tariffe** pubblicate da
  un'elaborazione calcolata (tipicamente il Calcolo ABC) nel mese della *Data* della decisione;
  senza tariffe del mese le attività restano a zero. Finché la decisione è calcolata,
  l'elaborazione che ha pubblicato le tariffe non si può riportare in bozza né eliminare.
- **Mix di prodotto** (risorsa scarsa): graduatoria per contribuzione (o Throughput/TOC) per unità
  di risorsa; i prodotti sono assegnati in ordine fino a esaurire la risorsa disponibile.
- **Investimento**: calcola VAN, TIR, payback e ROI dai flussi di cassa inseriti.
- Il **CVR multiprodotto** (mix costante) usa le quantità di riga sia come pesi del mix sia come
  volume effettivo; il campo *Volume* è ignorato.

## Note

- CVR consuntivo: i costi fissi arrivano da `_cmc_cost_groups`; simulazione: campi editabili.
- Termini consolidati in inglese lasciati tali (CVR, break-even, make-or-buy).
