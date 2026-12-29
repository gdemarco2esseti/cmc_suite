# Close-out — Specifica 02, centri di costo e full costing — 29/12/2026

Ramo `feat/specs-2026-12-fase2-02`, da `44af08a` (Lotto F). Commit locali, nessun push. Piano: `docs/plans/2026-12-29-fase2-02-full-costing.md`.

## Cosa c'è
| Pezzo | Specifica | Cosa fa |
|---|---|---|
| Localizzazione e chiusura | FS-0201…0203 | Regole datate per portare i costi sui centri e chiudere gli ausiliari: diretto, a gradini, reciproco. Quadro Analisi Costi con il dettaglio di ogni cella. |
| Servizi interni | FS-0204, FS-0205 | Prenotazione della capacità, doppia tariffa, listini interni con sei criteri di prezzo. |
| Scheda di costo | FS-0206…0208 | Pool per centro, capacità inutilizzata separata, livelli primo / industriale / complessivo / economico-tecnico, simulazione. |
| Rimanenze | FS-0209 | Valorizzazione a costo primo, variabile o industriale; confronto con Odoo; proposta di costo standard. |
| Conto economico gestionale | FS-0210 | A margini o a costo pieno, riconciliato con i costi registrati, stampa PDF. |
| Prezzi e offerte | FS-0211 | Prezzi cost-plus, verifica dell'offerta, esito al venditore, analisi dell'ordine speciale già compilata. |

Versioni: cmc_base 19.0.1.24.0, cmc_budget 19.0.1.7.0, cmc_full_costing 19.0.1.8.0, cmc_hr_timesheet 19.0.1.12.0, cmc_suite 19.0.1.3.0.
Moduli nuovi, 19.0.1.0.0: `cmc_full_costing_mrp`, `cmc_full_costing_stock`, `cmc_full_costing_sale`, `cmc_full_costing_decision`.
Scelte: DL-250…284.

## Rilascio
`-u cmc_base`, prima su una copia. L'aggiornamento installa da solo i ponti le cui dipendenze sono già installate. Guide in PDF:
`cmc_full_costing_{mrp,stock,sale,decision}/doc/guida-installazione.pdf`.

## Cosa cambia per chi lavora (regola 22)
- **Aziende esistenti:** il metodo di chiusura resta quello diretto. Chiusure ed elaborazioni già calcolate non cambiano.
- **Chi usa il metodo a gradini:** le chiusure **nuove** ordinano i centri per quota di servizi ceduti, quindi le quote possono cambiare. Per
  tenere l'ordine di prima si sceglie «Numero di centri serviti» sulla chiusura.
- **Centri di periodo:** entrano nel Quadro Analisi Costi con una colonna loro.
- **Venditori:** nulla, finché non ricevono il profilo «Verifica offerta: solo esito».
- **Magazzino e contabilità:** nulla, finché il Controller non approva una proposta di costo standard. Da quel momento il costo del prodotto cambia
  e Odoo rivaluta le scorte, con le sue scritture.
- **Produzione:** nulla, finché il Controller non approva un costo orario.

Popolazione dei clienti **non misurata**: prima del rilascio contare, su una copia fresca, le aziende che chiudono a gradini.

## Verifiche
- Regressione completa sul codice finale (`6a4aecc`): **4.856 test, 0 rossi, 0 errori**.
- Il primo giro completo aveva 2 rossi, tutti e due difetti veri e corretti: due menu nella stessa posizione, e proposte di costo standard già
  applicate che un ritorno in bozza cancellava.
- Aggiornamento vero su copie di tre database (cmc_base 1.11.0 e 1.23.0): 0 errori; chiusure, costing, analitica, contabilità e costi standard
  **identici** prima e dopo. Sull'ultima copia i quattro ponti si installano da soli.
- Browser, in italiano: Controller 17 schermate, Direzione 2, Responsabile respinto da schede e conto economico, venditrice per clic. Le schermate si
  aprono in 1,4–1,8 secondi a server caldo, 7 al primo accesso, su dati di prova piccoli: **non misurato** su volumi veri.
- Stampa PDF del conto economico generata e guardata.
- Revisione di sicurezza: 7 rilievi, 6 corretti (DL-278…280) e 1 accettato (DL-281).
- Ronin, primo giro: RN-150…152, tutte accolte (DL-276…278). Secondo giro sulle correzioni: RN-153…155, tutte accolte (DL-284).
- Non girati: ruff e pre-commit (non installati su questa macchina).

## Video (regola 28)
`/Volumes/WDEXSSD/2ST/05_DEV/odoo19/video-guide/cmc/out/t06_full_costing.mp4` (3:07), voce di catalogo «Rossana», dati finti. Non copre le regole di
chiusura, i listini interni e la proposta di costo orario. Nei primi secondi si vede l'avviso di scadenza del database di prova.

## Limiti noti
- Provando più prezzi, un venditore con il profilo può risalire al costo (DL-281).
- Il confronto con il magazzino di Odoo a una data **passata** non è coperto da un test: quello che c'è usa una data futura.
- Un costo primo preso dal costo standard non si vede nella riconciliazione: la valorizzazione lo scrive nell'avviso (DL-276).
- Gli importi sotto 10.000 nel conto economico a schermo sono senza separatore delle migliaia («€ 7000,00»); in stampa ci sono.
- A 1440 punti alcune intestazioni di colonna sono tagliate.
- **Etichette italiane sui database già in uso:** si aggiornano solo con `--i18n-overwrite`, che riscrive anche quelle cambiate a mano dal cliente.
- Consolidamento proposto da ronin, da quotare a parte (DL-283).

## Dove provarlo
`http://127.0.0.1:8176`, sul Mac di Giulia: database `cmc_f2_g02_demo`, dati finti. Utenti `sheet_controller`, `sheet_analyst`, `sheet_direction`,
`sheet_tag` (Responsabile), `sheet_seller`; la password è in `video-guide/cmc/prep/t06/gira.sh`, che riporta anche il database allo stato iniziale.

Domande aperte: `DOMANDE-APERTE_area02.md`.

## Chi deve agire dopo
1. **Giulia:** OK al push; poi unione nel ramo principale.
2. **Chi rilascia:** `-u cmc_base` sull'istanza dove il cliente lavora, verificata prima.
3. **Controller del cliente:** basi e capacità dei centri, soglie, profilo ai venditori.
