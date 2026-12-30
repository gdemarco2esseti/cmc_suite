# Close-out — Stesso giorno dell'azienda in tutta la suite — 30/12/2026

Ramo `fix/cmc-company-day`, da `6d9913f` (PR 14). Solo locale, nessun push. Ordine di unione: PR 12, 13, 14, poi questo. Scelte: DL-547…DL-550.

## Cosa cambia
Un documento delle 00:30 dell'1 febbraio conta a febbraio, chiunque lanci il calcolo, anche un lavoro notturno. Il fuso è quello del calendario di lavoro dell'azienda.

| Modulo | Cosa segue ora il giorno dell'azienda |
|---|---|
| `cmc_base` 1.25.0 | Raccolte per mese (vendite, magazzino, produzione), promemoria, centri di responsabilità correnti |
| `cmc_stock` 1.3.1, `cmc_mrp` 1.9.2 | Date delle righe di costo |
| `cmc_abc` 4.0.1, `cmc_tdabc` 2.0.1 | Documenti contati e tempi misurati |
| `cmc_standard_cost` 1.3.1, `cmc_job_costing` 1.5.1, `cmc_profitability` 1.3.1 | Ordini del periodo, avanzamento alla data, margine per ordine |
| `cmc_kpi` 1.5.1, `cmc_direct_costing` 1.7.1, `cmc_full_costing_stock` 1.0.1 | Puntualità, giorno di firma in stampa ed Excel, confronto con le giacenze di Odoo |

## Rilascio, in quest'ordine
1. **Controllare il fuso di ogni azienda PRIMA di aggiornare:** Impostazioni → Funzioni tecniche → Risorsa → Orari lavorativi (modalità sviluppatore), campo «Fuso orario». Con UTC il difetto resta.
   Correggerlo dopo ricalcola la puntualità di tutti i trasferimenti già fatti, anche nei mesi chiusi.
2. Contare, in sola lettura: `psql -d <database> -f scripts/count_company_day_shift.sql`. Elenca i documenti che cambiano mese e dice il fuso di ogni azienda.
3. `-u cmc_base`, prima su una copia: aggiorna tutti i moduli della suite. Se manca, installa `resource` (modulo base di Odoo): in quel caso il punto 1 si rifà subito dopo, prima di lavorarci.
4. Raccogliere di nuovo i mesi elencati al punto 2 con `scripts/refresh_company_day_months.py`. Senza `APPLY = True` mostra i numeri prima e dopo e non salva niente.

## Cosa cambia nei numeri
- **Mese scorso e mese corrente:** si correggono da soli, la notte dopo l'aggiornamento.
- **Mesi aperti più vecchi:** solo con il punto 4. Senza, un documento a cavallo conta in tutti e due i mesi.
- **Elaborazioni in bozza:** al ricalcolo. **Confermate e mesi chiusi:** restano come sono. Accanto a un mese aperto, un documento a cavallo può contare due volte o nessuna:
  le colonne `one_closed` e `confirmed_runs` del conteggio dicono dove. Le quantità lette da un'elaborazione confermata sono bloccate solo per i costi per attività.
- **Puntualità già calcolata e righe di costo già registrate:** restano come sono.
- **Scritture contabili di magazzino di Odoo:** restano nel fuso di chi valida (letto nel codice). Con un lavoro notturno, la riga di costo e la scrittura possono avere due giorni diversi.

## Verifiche
| Riga | Esito | Evidenza |
|---|---|---|
| Test | OK | Suite completa sul codice definitivo: **6.352 test, 0 rossi**. I test nuovi erano rossi sul codice di prima: inverno, estate, utente di New York, nessun fuso. |
| Prova di notte | OK, con limiti | Suite intera con l'orologio dopo mezzanotte dell'1 agosto: 5 rossi, tutti già presenti sul codice di partenza. Nascono dall'orologio finto (il database segue quello vero) o da date fisse nei test. I tre di `TestProducedFeeder` ora passano. |
| Ronin | OBIEZIONE, accolta | RN-001 (giacenze di Odoo, DL-550) e RN-002 (doppio conteggio fra mesi aperti, DL-549), corrette e provate. Nessun secondo giro dopo le correzioni. |
| Aggiornamento | OK su dati demo | `-u cmc_base` da `6d9913f`, con `resource` già presente. Il caso in cui `-u` deve installarlo non è provato. |
| Strumenti di rilascio | OK su dati demo | Doppio conteggio riprodotto (ottobre 1, novembre 1), elencato dal conteggio e tolto dalla raccolta. |
| Dati reali | INCERTO | Nessuna copia di produzione: popolazione non misurata. |
| Traduzioni, schermate, video | N/A | Nessuna stringa e nessuna vista cambiata. |

## Resta aperto
- Domanda 17 dell'area 04: materiali alla fine prevista dell'ordine, invece che alla chiusura. **Corretta dopo, sul ramo `fix/cmc-material-date` (DL-551).**
- «Versione di budget in corso»: usa la data del server del database. Conta solo a cavallo di un mese e non cambia nessun importo.
