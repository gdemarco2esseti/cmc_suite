# Close-out — Lotto E7 (FS-0108 AC-09/10/13, FS-0103 AC-11, QC-06: ricavi analitici) — 28/12/2026

## Cosa c'è
- **Instradamento dei ricavi** (Impostazioni, per azienda, spento all'inizio): alla conferma, la quota di ricavo che nessuno
  ha distribuito va al centro di ricavo. Un ricavo distribuito su qualunque piano conta come distribuito (DL-219).
- **Dimensioni sulle righe di ricavo:** cliente, prodotto, addetto vendite, provincia e nazione. Una nota di credito prende
  quelle della riga di fattura con lo stesso prodotto.
- **Menu «Ricavi e quantità»** (Rilevazione): elenco in sola lettura, per l'Analista e il Controller.
- **QC-06 «Ricavi analitici uguali alla contabilità generale»**, bloccante: risponde delle registrazioni del mese, ogni euro
  segnalato ha la sua riga (DL-220). Con l'instradamento spento è «Non applicabile» e non blocca.
- **Riclassificazione:** instrada le registrazioni dei mesi aperti confermate prima dell'accensione. I mesi chiusi non si muovono.
- **Righe analitiche modificate a mano** (costi e ricavi, DL-221): la riga modificata diventa distribuzione, le altre
  restano al motore. Prima un costo da regola spostato a mano spariva alla riclassificazione.
- Versioni: cmc_base 19.0.1.18.0; cmc_account ferma a 19.0.1.12.0 (fissata da un test).

## Cosa cambia per chi lavora (regola 22), anche con l'instradamento spento
- **Quantità dei ricavi distribuiti:** divise in proporzione, negative sulle note di credito. Prima l'intera quantità si
  ripeteva su ogni riga. Sulle registrazioni che non sono fatture la quantità delle righe nuove è 0.
- **Catalogo dei controlli:** compare QC-06, «Non applicabile».
- **Distribuzione di una registrazione** dopo una modifica alle righe analitiche: contiene solo la parte decisa a mano.
- **Contabile:** nessun passaggio nuovo e nessun blocco alla conferma.

## Verifiche
- Regressione completa su `cmc_f2_e01`, dopo tutte le correzioni di ronin: **4195/4195** (quattro parti parallele su copie
  temporanee).
- Italiano importato, nessun testo mancante in cmc_account e cmc_base.
- Viste caricate come Analista e come Controller (shell, non browser).
- Ronin: RN-119…121 (DL-220), RN-122…124 (DL-221, regola riscritta e non rattoppata). Terzo giro: il ridisegno regge; RN-125 e
  RN-126 corrette con i loro test, senza un quarto giro.

## Limiti e punti aperti
- **Aggiornamento:** il riempimento delle dimensioni sulle righe esistenti sta nella migrazione 19.0.1.12.0. Un db già a
  quella versione va riempito a mano: `env["account.move.line"]._cmc_fill_revenue_dims()`. Durata su un db grande non misurata.
- **Punto cassa:** le quantità delle registrazioni nuove risultano 0; quelle esistenti non si toccano.
- **Chiusura annuale:** una scrittura di chiusura sui conti di ricavo verrebbe instradata anch'essa. Da chiedere se i
  clienti la registrano.
- Un costo etichettato su un piano senza destinazioni conta ancora due volte nel prospetto (DL-219, precedente a E7), anche
  quando una riga già distribuita viene lasciata solo su una campagna.
- Canale di vendita non trattato (richiede `sale`), come da contratto.
- Nessuna prova nel browser. Lint non eseguito (ruff non installato). `odoo-dev-lead` non girato.
