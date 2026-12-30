# Close-out: data dei costi con lavorazioni annullate o finite fuori ordine

Ramo `fix/cmc-workorder-date`, da `30b12f8`. Solo locale, nessun push. `cmc_mrp` 19.0.1.9.4. Scelta: DL-552.

## Cosa cambia
Materiali e trasferimenti di un ordine chiuso il 30/12:

| Lavorazioni | Prima | Ora |
|---|---|---|
| Unica annullata, fine prevista 20/11 | 20/11 | **30/12** |
| Unica annullata, ordine pianificato al 10/2 | 10/2 | **30/12** |
| Prima finita il 28/12, seconda annullata, ordine pianificato al 10/2 | 10/2 | **28/12** |
| Seconda finita il 25/11, prima il 29/12 | 25/11 | **29/12** |
| Finite a novembre, una spostata nel calendario al 10/2 prima della chiusura | 10/2 se era l'ultima | **30/12** |
| Finita il 30/11, componente aggiunto il 5/1 | componente al 30/12 | **30/11**, con gli altri |

L'anomalia «centro mancante» tiene la sua data anche se le ore vengono corrette dopo la chiusura.

## Cosa non cambia
- Ordini con le lavorazioni finite in sequenza, e ordini senza ordini di lavoro.
- **Righe già registrate:** tengono la loro data.
- Quantità prodotta e scostamenti: restano alla chiusura (domanda 19).

## Rilascio
Aggiornare `cmc_mrp`, nessuna migrazione. `scripts/count_mrp_cost_days.sql` segue la regola nuova: conta le righe registrate con quella vecchia, senza più segnalare quelle giuste.
Nel README di `19.0-main` vanno tolti il limite dichiarato e l'avviso sulle righe giuste.

## Verifiche
- Test nuovi rossi sul codice di prima, verdi ora.
- Suite completa: 6.362 test, 0 falliti. `cmc_mrp` anche con l'orologio dopo mezzanotte: 159 test, 0 falliti.
- Aggiornamento da `19.0-main` su due copie demo: nessun errore, righe identiche.
- Ronin, un giro: chiude RN-003 e apre RN-005 (la prima versione poteva portare i costi oltre la chiusura). Corretta con il limite alla chiusura e un test. Trascinamento nel
  calendario letto nelle viste, non provato a schermo.

## Limiti
- Una lavorazione conclusa e spostata indietro, o in avanti ma prima della chiusura, continua a contare con la data nuova.
- Frequenza sui dati reali non misurata.
