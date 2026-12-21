# Close-out — Area 01, fotografia completa alla chiusura (21/12/2026)

Branch `feat/specs-2026-12-fase2-01`. Questo lavoro va sopra a803abd, la fotografia del saldo, che è già pushata.
Decisioni DL-086…DL-093. Si sono fatti due passi, il secondo dopo la scelta di Giulia del 21/12 («sì, fotografia
completa»):
1. **Consolidamento «un mese di riferimento» (DL-086…088).** Chiude RN-027, ma il giro 11 di ronin ha trovato altre
   tre obiezioni sulla stessa giuntura (RN-028…030). Per la regola 10 il lavoro si è fermato e Giulia ha scelto il
   ridisegno.
2. **Fotografia completa (DL-090…093).** Alla chiusura di un mese Actual si salvano tutte le componenti di AC-15 per
   conto: saldo, classificato, coda ed escluso con il suo motivo, ognuna con la sua `baseline` e il suo `carried`.

## Cosa è cambiato
- **Lettura.**
  - Un mese chiuso legge la sua fotografia.
  - Un mese aperto legge il vivo più, per ogni componente, le differenze dei mesi chiusi che arrivano in lui.
  - AC-15 torna per costruzione. Il costo è di 13 query, fisse con 3, 12 o 23 mesi chiusi (9-16 ms). Una chiusura
    costa 45 query (22-26 ms).
- **Coda viva.**
  - Una voce di coda sta sempre nel mese di riferimento della sua riga.
  - Una voce superata si cancella se il mese è aperto, e si archivia se il mese è chiuso.
  - L'Analista vede le voci archiviate con il filtro «Archiviate (mesi chiusi)».
  - Sono stati tolti gli specchi e le compensazioni della coda (DL-058/083/086 §2), gli storni di coda alla messa in
    bozza e `_cmc_restore_gaps`.
- **Controlli (DL-093).**
  - Archiviare, disapprovare o riportare a «proposta» un'esclusione che copre un mese chiuso si rifiuta (RN-031).
  - Le righe di distribuzione analitica del core nascono alla data di riferimento, come quelle del motore (RN-032).
  - **Un mese che non quadra non si chiude più (RN-033).** Il messaggio dà i conti con gli importi e dice cosa fare:
    riclassificare oppure correggere la riga analitica.
  - Spostare solo la data di fine di un'esclusione approvata che copre un mese chiuso non toglie più l'approvazione
    (RN-030, DL-092).
- **Migrazione.** C'è una sola `migrations/19.0.1.11.0`, che fotografa tutte le componenti dei mesi già chiusi. La
  1.12 non è mai stata rilasciata ed è fusa nella 1.11 (DL-093).

## Catalogo
- **(a) Test.**
  - `cmc_account`: 380 su 380, verdi nella regressione.
  - Nuovi: `test_f2_01e_full_photograph.py` (8) e `test_f2_01f_close_guards.py` (13).
  - 35 controlli dei test esistenti sono passati dall'elenco delle voci ai totali per componente (`# DL-090`).
  - Regressione dei 22 moduli: vedi la riga in fondo.
- **(b) Ronin.**
  - Giro 11: OBIEZIONE (RN-028…030), da cui è nato il ridisegno.
  - Giro 12: OBIEZIONE, ma il ridisegno regge. Ha trovato RN-031…033, chiusi in DL-093.
  - Giro 12, controlli rifatti: RN-019…030 rilanciati con i loro script, differenza 0, salvo due stati che aspettano
    una riclassificazione. Sono identici al giro 10 e restano visibili, e RN-033 ne blocca la chiusura.
  - Giro 12, componenti tolti: nessun codice morto degli specchi.
- **(c) Migrazione.** Provata su una copia di `cmc_demo` portata a 1.11 con 9 mesi chiusi:
  - da un db ≤1.10 (righe cancellate): 6 righe ricreate, uguali al riferimento;
  - da un db 1.11 con il solo saldo: componenti ricaricate, uguali al riferimento.
- **(d) i18n.** `msgfmt -c` passa.
- **(e) Non fatto.**
  - pre-commit e pylint-odoo non girati.
  - Le righe di timesheet e MRP nei mesi chiusi le ha guardate ronin solo nel codice (non hanno `move_line_id`,
    quindi restano fuori da AC-15).
  - Nessuna prova a schermo del nuovo filtro della coda.
  - Il costo di RN-032: `_prepare_analytic_lines` legge il mese di riferimento riga per riga. Con mesi chiusi è una
    query per riga, non misurata su volumi veri.

## Cosa cambia per chi lavora (regola 22)
- **Contabile.**
  - Può riregistrare in un mese riaperto una fattura che vive più avanti: la quadratura torna senza riclassificare.
  - La distribuzione analitica cambiata in un mese riaperto va nel mese giusto.
- **Analista.**
  - Le voci superate dei mesi chiusi non spariscono: si trovano con il filtro «Archiviate (mesi chiusi)».
  - Non può archiviare un'esclusione che copre un mese chiuso.
- **Controller.**
  - Un mese con una differenza di quadratura non si chiude, e il messaggio dice dove guardare. Prima si chiudeva e la
    differenza restava nella storia.
  - Con questo cade il caso dichiarato RN-027 della nota di a803abd.
- **Installazione e aggiornamento.** Il `-u cmc_base,cmc_account` fotografa una volta sola i mesi già chiusi.
  `cmc_base` va aggiornato insieme. Nessun db rilasciato ha mesi chiusi: `main` è a `cmc_account` 1.6.1.

## Chi deve agire dopo
- **Giulia:** autorizza il push del commit di consolidamento, poi B2.
- **Rilascio:** nessuno, finché la PR non viene rivista. Il codice è solo sul branch; non è su stage né in produzione.

## Domande aperte
1. **Push** del commit «fotografia completa» sul branch `feat/specs-2026-12-fase2-01`.
2. **RN-033 blocca la chiusura,** non la avvisa soltanto (DL-093). È la scelta raccomandata. In alternativa si può
   rendere un avviso, che però lascia nella storia la differenza.
3. Restano aperte le domande 2-6 del Lotto B1 e le 8 del Lotto A (`CLOSEOUT_fase2-01-lotto-B1.md`,
   `CLOSEOUT_fase2-01-lotto-A.md`).

## Regressione
22 moduli, 21/12 ore 14:28: **0 failed, 0 error(s) of 3569 tests** (`qa_photo_run7.log`). `cmc_account` è compreso.
