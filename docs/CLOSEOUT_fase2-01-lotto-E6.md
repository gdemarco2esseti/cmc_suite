# Close-out — Lotto E6 (FS-0107 completa: ore dei fogli ore come manodopera diretta; QC-09) — 28/12/2026

## Cosa c'è
- **Il trasferimento registra le ore che legge** (`cmc.labour.transfer.read`, DL-217): una riga di foglio ore è letta da un
  solo trasferimento eseguito (indice unico), e QC-09 confronta le ore di oggi con quelle lette.
- **Ore di un mese chiuso:** il dipendente le registra e le corregge senza blocchi; il mese chiuso non si muove, e il primo
  mese aperto le riporta in QC-09. Cancellare è rifiutato solo per le righe lette da un trasferimento.
- **Anomalie del trasferimento:** dipendente senza costo orario, senza centro di costo, ore oltre le disponibili (calendario
  meno festività, o ore mensili sul dipendente, con tolleranza), tariffa approvata mancante (blocco).
- **Proposta delle tariffe** dal Budget approvato o dal consuntivo, con una procedura guidata per mese.
- **Perimetro:** progetti segnati come commesse, oppure progetti sul piano delle commesse. Solo ore convalidate
  (`cmc_timesheet_grid`), a scelta dell'azienda.
- Versioni: cmc_hr_timesheet 19.0.1.10.0 (migrazione), cmc_timesheet_grid 19.0.1.1.0, cmc_account ferma a 19.0.1.12.0.

## Cosa cambia per chi lavora (regola 22)
- **Dipendenti:** possono registrare e correggere ore in un mese chiuso, prima era un errore.
- **Analista e Controller:** QC-09 si chiama «Anomalie delle ore» e segnala più casi; le aziende esistenti tengono il nome
  vecchio nel catalogo. I valori predefiniti delle nuove impostazioni lasciano il calcolo com'era.
- **Aggiornamento:** `cmc_hr_timesheet` ora dipende da `cmc_budget`, che si installa da solo e porta i suoi menu. La
  migrazione ricostruisce le letture dei trasferimenti già eseguiti.
- **Con fonte = operatori di produzione** il trasferimento dei fogli ore si ferma con un messaggio (DL-216).

## Verifiche
- Regressione completa su `cmc_f2_e01`, dopo le correzioni di ronin: **4104/4104** (aggiornamento sul db, test in quattro
  parti parallele su copie temporanee).
- Copia temporanea con `project_timesheet_holidays`: 220/220 per fogli ore e convalida, comprese le ferie rifiutate e
  annullate in un mese chiuso (nel db di lavoro il modulo manca e quel test si salta).
- Italiano importato, nessun testo mancante nei moduli toccati.
- Viste caricate come Analista e come Controller; procedura delle tariffe eseguita come Analista (shell, non browser).
- Ronin, due giri: RN-113…115 accolte con un cambio di disegno (DL-217); RN-116…118 accolte (DL-218). Le correzioni di
  DL-218 non hanno avuto un terzo giro.

## Limiti e punti aperti
- **Prima del rilascio a un cliente:** contare su una sua copia fresca i trasferimenti con ore ricostruite che non tornano
  (avviso nel trasferimento). Popolazione non misurata.
- Nessuna prova nel browser delle viste nuove. Lint non eseguito (ruff non installato).
- Impostazioni cambiate dopo la chiusura (perimetro, uso del progetto, solo convalidate): i mesi chiusi non si muovono e
  non lo segnalano (voluto, DL-218).
- Una riga senza centro o a costo zero conta in due categorie di QC-09 (DL-216).
- Preesistente: con i fogli ore installati, «Apri righe» dei controlli sulle righe analitiche apre l'elenco dei fogli ore
  anche per le righe di costo. Verificato (la vista predefinita diventa quella di `hr_timesheet`); da correggere a parte.
- La proposta di DL-212 (regola unica in `cmc_base` per le righe di sistema nei mesi chiusi) è alla terza conferma.
- `odoo-dev-lead` non girato: contratto fissato dal test-writer.
