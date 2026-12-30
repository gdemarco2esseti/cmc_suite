# Close-out: data dei materiali alla chiusura dell'ordine

Ramo `fix/cmc-material-date`, da `c5434d9`. Unito nel ramo di sviluppo con la PR 17. `cmc_mrp` 19.0.1.9.3. Scelta: DL-551.

## Cosa cambia
Ordine di produzione **senza ordini di lavoro**, previsto per il 20/11 e chiuso il 30/12, materiali 500:

| | Prima | Ora |
|---|---|---|
| Costo dei materiali | 20/11 | **30/12** |
| Quantità prodotta | 30/12 | 30/12 |

Vale anche per un ordine chiuso in anticipo o prodotto solo in parte. Una correzione fatta dopo resta sul giorno della chiusura.

## Cosa non cambia
- **Ordini con ordini di lavoro:** materiali e trasferimento restano al giorno in cui finisce l'ultima lavorazione (domanda 19).
- **Righe già registrate:** tengono la loro data. I mesi prima del rilascio seguono la regola vecchia: nel confronto fra mesi c'è un gradino.
- Smontaggi e righe che Odoo registra sul centro di lavoro.

## Conseguenza per chi lavora
Una produzione finita a novembre ma chiusa in Odoo a dicembre conta a dicembre. **Gli ordini vanno chiusi entro il mese.**

## Rilascio
1. Aggiornare `cmc_mrp`. Nessuna migrazione.
2. Controllare il fuso dell'azienda (DL-546).
3. Contare le righe vecchie con `scripts/count_mrp_cost_days.sql`: sola lettura. La voce «other date» comprende anche gli ordini con lavorazioni finite prima della chiusura, che sono giusti.

## Verifiche
- Test nuovi rossi sul codice di prima, verdi ora.
- Suite completa sul codice finale: 6.357 test, 0 falliti. `cmc_mrp` anche con l'orologio dopo mezzanotte: 0 falliti.
- Ronin, due giri. RN-001: la prima versione cambiava anche gli ordini con ordini di lavoro, senza dirlo; ora è limitata a quelli senza, con un test. RN-002: i test riscritti non coprivano
  più le correzioni dopo la chiusura; aggiunti i test su componente aggiunto dopo e su produzione parziale, e la prova con il codice alterato ora fallisce. Secondo giro sulla versione di rilascio: nessuna regressione;
  RN-003 è il limite qui sotto, RN-004 una frase aggiunta nel README del rilascio.

## Limiti
- Con l'ultima lavorazione annullata, o lavorazioni finite fuori ordine, la data può essere ancora sbagliata, come prima (domanda 20). **Corretto dopo, sul ramo `fix/cmc-workorder-date` (DL-552).**
- Quante righe siano interessate sui dati reali non è stato misurato.
- Conto lavoro ed Enterprise: letto il codice, non provati a mano.
