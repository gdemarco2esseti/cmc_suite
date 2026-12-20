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
- **(a) QA + lint:** OK. Regressione completa dei 22 moduli del 20/12 dopo le ultime correzioni: 0 falliti su 3.121.
  I 4 rossi del primo giro sono chiusi: t08 era un test fragile (leggeva la lingua del db, ora legge `en_US`);
  ac42 ×2 era un test superato dal codice (il dominio della coda vive nel codice da AD-124); m87 era un difetto vero
  (`str(_lt())` salvato in un campo non traducibile), corretto in `cmc_kpi_mrp` 19.0.1.2.0 con migrazione (17 KPI
  della libreria riscritti, 1 tenuto perché modificato a mano). ruff: 4 B023, falsi positivi.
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

Correzioni aggiunte dopo il primo close-out (20/12):
- **RN-001 coda non classificati:** l'azione server ha il path `cmc-unclassified-lines`, così F5, link e segnalibri
  rieseguono il filtro. Provato con Playwright come utente CMC non admin (`cmc.prova` sul db di prova): URL uguale e
  0 righe prima e dopo F5 (2 righe senza filtro). Ronin: nessuna obiezione sostenibile.
- **Fuori perimetro, da segnalare:** l'avviso del cruscotto «N righe di costo non classificate» apre «Cost Entries»
  con un filtro solo lato browser; da un link copiato il filtro si perde. Non corretto qui.
