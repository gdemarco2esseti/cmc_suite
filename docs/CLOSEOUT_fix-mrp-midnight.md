# Close-out — Data dei costi degli ordini chiusi dopo mezzanotte — 30/12/2026

Ramo `fix/cmc-mrp-midnight-date`, da `136afcc` (specifica 04, PR 13). Solo locale, nessun push. `cmc_mrp` 19.0.1.9.1. Scelta: DL-546.

## Cosa cambia
Un ordine chiuso alle 00:30 dell'1 febbraio registra i costi all'1 febbraio, non più al 31 gennaio. Vale per materiali, lavorazioni, anomalie senza centro e
componenti resi da uno smontaggio. Il giorno è quello dell'azienda, chiunque chiuda l'ordine.

**Non cambia:** le righe già registrate tengono la loro data, anche se poi l'ordine si corregge.

Le righe create da Odoo stesso (ordini con progetto, centri di lavoro senza centro di costo, ore dei dipendenti) prendono il giorno in cui sono registrate, nel fuso
dell'azienda; non quello di chiusura dell'ordine.

## Rilascio
1. **Prima di aggiornare, controllare il fuso di ogni azienda:** è quello del suo calendario di lavoro (campo «Fuso orario»). Se lì c'è UTC va corretto subito: con UTC
   il difetto resta, e le righe create da Odoo, oggi giuste per un utente italiano, diventerebbero sbagliate.
2. `-u cmc_mrp`, prima su una copia. Nessun dato riscritto, nessuna etichetta nuova.
3. Contare le righe vecchie, in sola lettura: `psql -d <database> -f scripts/count_mrp_cost_days.sql`. La prima tabella mostra il fuso di ogni azienda: con UTC le altre due
   non valgono. Non conta le righe di Odoo su progetto e dipendente. Raccomandata: correggere a mano solo i mesi aperti.

## Verifiche
| Riga | Esito | Evidenza |
|---|---|---|
| Test | OK | Suite completa sul codice definitivo: **6.330 test, 0 rossi**, 5 saltati perché chiedono una combinazione di moduli diversa. 11 test nuovi. |
| Prova di notte | OK, con limiti | `cmc_mrp` con l'orologio alle 00:50 dell'1 agosto: 3 rossi, tutti sulla quantità prodotta (domanda 18), presenti anche prima. |
| Ronin | OK | Tre giri, sette obiezioni, tutte trattate nel codice o nei testi. Dopo l'ultimo giro sono cambiati solo i testi e i commenti dello script. |
| Traduzioni, schermate | N/A | Nessuna stringa e nessuna vista toccata. |
| Video | N/A | Nessuna schermata cambia. |
| Aggiornamento su copia con dati | INCERTO | Non provato: nessuna migrazione, ma va fatto prima del rilascio. |
| Righe vecchie da correggere | INCERTO | Nessuna copia con dati reali di produzione su cui contarle. |

## Trovato lungo la strada, non corretto
- **Ordini senza ordini di lavoro:** i materiali vanno alla fine prevista, non alla chiusura. Provato: ordine previsto per il 20/11 e chiuso il 30/12, costo al 20/11.
  Pesa più della mezzanotte (domanda 17). **Corretto dopo, sul ramo `fix/cmc-material-date` (DL-551).**
- **Stesso errore di fuso in altri moduli** (domanda 18). **Corretto dopo, sul ramo `fix/cmc-company-day` (DL-547): questo punto e il prossimo sono chiusi.** La quantità prodotta si conta ancora nel fuso di chi lancia la raccolta: per un ordine chiuso dopo mezzanotte, da un
  lavoro pianificato può restare nel mese prima, mentre il costo è nel mese giusto. **È un effetto nuovo:** prima sbagliavano insieme. Il calcolo a mano la rifà nel fuso di
  chi lo lancia, quindi con un utente italiano torna.
- **Scostamenti dai costi standard:** scelgono gli ordini del mese in orario UTC. Un ordine chiuso dopo mezzanotte il primo del mese resta nell'analisi del mese prima, mentre
  la sua riga di costo ora è nel mese giusto. Anche questo è nuovo.
