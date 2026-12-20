# Close-out — specifiche 2026-12, fase 0+1 «Numeri giusti» (E1-E13)

Ramo `feat/specs-2026-12-fase1` (da `fix/cmc-anomalie-corso` @ 720d3c5). Lavoro interno, senza ticket.

**Stato.** Lotti L1-L5 sviluppati in TDD: test d'accettazione FS-01xx..08xx, correzione degli errori E1-E13, giro di
ronin su ogni lotto. Regressione dei 22 moduli: 3.114 test, solo i 4 rossi già noti.

**Causa e scelta.** L2 (capacità pratica con trasferimento della manodopera): ronin ha obiettato più volte. Con la
regola 10, Carlo ha deciso il 18/12 «limite ora, ridisegno dopo». Il limite dichiarato copre i centri finali tutti
fissi (pool variabile lordo zero, compreso il variabile ricevuto dalla chiusura) con il driver «Ore dei fogli ore»,
che si controlla solo in base pratica. Ogni altro trasferimento viene rifiutato da `_check_transfer_limit`. Il
ridisegno netto/lordo è un lotto separato (AD-130, AD-136 in `docs/adr/2026-12-fase1-AD-129-140.md`).

**Cosa resta.**
- prove di aggiornamento su copie di `cmc_demo` e `cmc_corso`, con le misure prima/dopo;
- controllo UX delle viste nuove, video e guida;
- frammenti `release-notes` (saltati su decisione di Carlo).

Nota di rilascio: `docs/RELEASE_NOTES_specs-2026-12-fase1.md`.

**Catalogo.**
- **(a) QA + lint:** OK. 3.114 test, 2 falliti e 2 errori, tutti noti: t08 è un test fragile (dipende dalla lingua
  del db); ac42 ×2 è un difetto vero (`ast.literal_eval` su False); m87 è un difetto vero (`str(_lt())`). Gli ultimi
  ritocchi danno 275/275 su full_costing + hr_timesheet. ruff: 4 B023, falsi positivi.
- **(b) i18n:** OK. 11 moduli, 0 msgid senza traduzione rispetto al POT, `msgfmt -c` OK, caricati in `cmc_f1_all`
  e verificati da shell (azioni, campi, messaggi Python).
- **(c) UX:** N/A (saltato su decisione di Carlo, 20/12).
- **(d) ronin:** OK. L2 giro 6: nessuna obiezione sostenibile. Su L2 i giri 2-5 hanno sollevato obiezioni, tutte
  accolte e chiuse oppure dichiarate come limite. Verdetti integrali nei transcript della sessione.
- **(e) popolazione:** INCERTO. Su cmc_demo: Delta Servizi −15,4%, azienda 1 −23.030, nessun trasferimento, 13
  analisi su driver diversi da «Ore dei fogli ore». Non misurata su cmc_corso.
- **(f) fedeltà:** N/A (non si dichiara fedeltà).
- **(g) rilascio:** commit pushati su `origin/feat/specs-2026-12-fase1` (f283777), nessuna PR né merge, non su stage, non in produzione.
  Frammenti: N/A (saltati su decisione di Carlo, 20/12).
- **(h) prima esecuzione:** INCERTO. Nessuna prova di aggiornamento su copie dei db demo o corso.
- **(i) modello:** OK. AD-129..140, con il limite di L2 dichiarato come contratto.
- **(j) security:** OK. Revisione del 18/12 (C1 e W1 corretti). I `sudo()` aggiunti dopo portano il loro `# why`
  ma non sono stati rivisti di nuovo.

Rossi fuori perimetro, da segnalare: m87 e ac42 sono difetti veri della suite e non sono stati corretti qui.
