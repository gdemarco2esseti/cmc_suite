# Close-out — Lotto F (quello che mancava della specifica 01) — 28/12/2026

Ramo `feat/specs-2026-12-fase2-01-lotto-f-unito`, con il Lotto E, FS-0112 e le due correzioni sugli accessi del costo standard.

## Cosa c'è
| Pezzo | Specifica | Cosa fa |
|---|---|---|
| Canale e famiglia sui ricavi | FS-0108 AC-09/10, FS-0103 AC-11 | Modulo nuovo `cmc_sale`: il team della fattura su ogni riga di ricavo. Famiglia di prodotto dal campo standard. |
| Costi per configurazione | FS-0109 AC-07 | Costo complessivo, figurativi, economico-tecnico, per periodo. |
| Prospetto | FS-0110 §6, §8.4 | Stampa PDF; copia Excel conservata alla chiusura del mese, apribile dal periodo. |
| Funzioni di costo | FS-0102 §6, §8.3, AC-09 | Dichiarate da varianze standard, forecast e pareggio. Tre comportamenti precaricati con il piano iniziale. |
| Pezzi piccoli | FS-0104 AC-12, FS-0103 §7.2, RF-INT-022, QC-05 | Misure da Excel, consumi per commessa, revisione per nuovi prodotti, avviso sul centro chiuso, regole da file (standard Odoo). |
| Tre misure | FS-0104 §6, RF-BAS-020 | Movimenti di magazzino, ordini di vendita per cliente, quantità vendute (dalle fatture). |
| Una sola schermata dei consumi | FS-0108 §8.2 | «Consumi di magazzino» comprende i materiali di produzione: stesso totale della riga H. |

Versioni: cmc_base 19.0.1.23.0, cmc_account 19.0.1.17.0, cmc_mrp 19.0.1.9.0, cmc_stock 19.0.1.3.0, cmc_budget 19.0.1.6.0,
cmc_standard_cost 19.0.1.3.0, cmc_direct_costing 19.0.1.5.0, cmc_sale 19.0.1.0.0 (nuovo). Scelte: DL-230…242.

## Rilascio
`-u cmc_base`, prima su una copia. Il solo `-u cmc_stock` non basta. L'aggiornamento installa da solo `cmc_sale` e
`cmc_account_asset`, se Vendite e Cespiti ci sono. Guide: `cmc_sale/doc/`, `cmc_stock/doc/`.

## Cosa cambia per chi lavora (regola 22)
- **Chiusura del mese:** lascia una copia Excel del prospetto sul periodo. Se il file non si riesce a creare, la chiusura si ferma.
- **Ricavi passati:** ricevono il canale, mesi chiusi compresi, con il team che la fattura ha oggi. Importi invariati. Un team usato
  si archivia, non si elimina.
- **Famiglia di prodotto:** è viva. Cambiare categoria a un prodotto sposta anche il passato tra le famiglie, non i totali.
- **«Consumi di magazzino»:** entrano i materiali di produzione, escono le righe con un conto di contabilità generale.
- **«Vai alle righe»:** apre l'elenco dei costi, con gli importi; sui movimenti contabili servono i diritti di contabilità.
- **Elenchi di costo raggruppati:** la riga del gruppo mostra il totale. Nei pivot sulle righe analitiche c'è una misura in più, «Costo», spenta.
- **Pareggio (CVR):** avvisi e funzioni usate subito a schermo; le analisi esistenti le mostrano al primo ricalcolo.
- **Aziende con una data di revisione del modello:** possono ricevere l'attività «nuovi prodotti». Non blocca mai.
- **Ordini di produzione (FS-0112):** correggere un materiale di un ordine finito riallinea tutti i materiali dell'ordine.
- **Costo standard:** su distinte condivise tra aziende, le operazioni con durata «Calcolata» si misurano solo sugli ordini
  dell'azienda della versione. I costi standard possono cambiare al prossimo calcolo.

Popolazione dei clienti **non misurata**: prima del rilascio, contare su una copia fresca le righe di ricavo senza canale, le righe
che escono da «Consumi di magazzino» e le distinte condivise.

## Verifiche
- Regressione completa sul codice finale (`248ae8e`): **4714 test, 1 rosso, 0 errori**. Il rosso è il tour del cruscotto, e la causa è
  la copia di prova: nel suo filestore mancano i file degli asset, tra cui la libreria dei grafici. Con gli asset rigenerati, sullo
  stesso codice, il tour passa (1/1).
- Ronin, due giri: RN-144…149, sei obiezioni, tutte accolte (DL-239, DL-241).
- Aggiornamento vero su una copia con Vendite già installato: `cmc_sale` si installa da solo e riempie il canale su 38 righe su 38.
- Aggiornamento vero da una versione precedente (cmc_account 19.0.1.12.0) con `-u account_edi_ubl_cii,cmc_base`: righe, importi per
  mese e centro, misure e stato dei periodi **identici** prima e dopo.
- I due casi che quella copia saltava, ferie rifiutate in un mese chiuso e piano dei conti italiano, girano su una copia con i moduli
  installati: 28/28 nelle loro classi.
- Dopo la regressione è cambiata una sola riga di codice, la larghezza della colonna Importo nell'Excel: 50 test sul prospetto, 0 rossi. La suite
  completa non è stata ripetuta. Il file non è stato aperto in Excel.
- Prova nel browser, in italiano, con Controller, contabile e utente interno: due giri. Il primo ha trovato 3 punti su 10 da
  correggere (DL-240). Nel secondo 7 punti su 8 passano; l'ottavo è il limite delle traduzioni, qui sotto. Corretta anche la
  larghezza della colonna Importo nell'Excel, che troncava le cifre lunghe.
- Non provati a schermo: il controllo QC-06 con diritti di contabilità e un'importazione di misure andata a buon fine.
- Non girati: ruff e pre-commit (non installati su questa macchina).

## Video (regola 28)
In `video-guide/cmc/out/`, fuori dal repository, voce di catalogo «Rossana», girati su `248ae8e`:
- `t05_canali_consumi_chiusura.mp4` (2:51): canale, consumi, costi per configurazione, copia alla chiusura.
- `t04_ore_ricavi_figurativi.mp4` (5:19): le funzioni del Lotto E.

## Criteri non coperti, dichiarati
- **FS-0110 AC-07 e righe A, B, C, F, QC-01, QC-06, QC-15, QC-16:** Analista e Controller aprono i movimenti contabili solo se hanno
  anche i diritti di contabilità (DL-241).
- **Canale del punto vendita** e **ricevute di vendita** nelle quantità vendute: fuori.
- **Costi figurativi in versione Budget** e **nature da neutralizzare:** non sottratte, il prospetto lo scrive. Aspetta il commercialista.
- **Commesse su un altro piano analitico:** in «Consumi per commessa» stanno sotto «Nessuno».

## Limiti noti
- **Movimenti a cavallo del mese (precedente al lotto).** Le raccolte per data e ora seguono il fuso di chi le lancia: un movimento
  delle prime due ore del mese può contare nel mese prima, o in tutti e due.
- Due chiusure dello stesso mese nello stesso minuto danno due file con lo stesso nome.
- Richiudere un mese con una quota diversa di nuovi prodotti apre una seconda attività.
- **Etichette italiane sui database già in uso:** l'aggiornamento non sostituisce le traduzioni esistenti. Restano per esempio
  «Importazione», «Numero importate», «Numero scartate». Si aggiornano aggiungendo `--i18n-overwrite` al comando di rilascio, che
  riscrive però anche le traduzioni cambiate a mano dal cliente.
- Un materiale di produzione, in «Consumi di magazzino», non dice da quale ordine arriva.
- A 1440 punti di larghezza «Ricavi e quantità» taglia alcune intestazioni: le colonne facoltative si possono nascondere.
- Tabelle «what-if» del pareggio con i numeri in formato inglese; codici «OTHER» e «CTRL» a vista nel prospetto.
- Proposta di pulizia, senza effetti per gli utenti: i due riempimenti massivi dei ricavi hanno la stessa struttura (ronin).

Domande aperte di tutta l'area: `DOMANDE-APERTE_area01.md`.

## Chi deve agire dopo
1. **Giulia:** OK al push; poi unione nel ramo principale.
2. **Chi rilascia:** `-u cmc_base` sull'istanza dove il cliente lavora, verificata prima; conteggi su copia fresca.
3. **Controller del cliente:** team di vendita sulle fatture, soglia dei nuovi prodotti, nature di consumo per categoria.
