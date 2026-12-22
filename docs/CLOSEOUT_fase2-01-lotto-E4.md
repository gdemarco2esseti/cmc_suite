# Close-out — Area 01, Lotto E4: consumi di magazzino, riga H, QC-04, QC-10 (22/12/2026)

Branch `claude/specs-2026-12-fase2-01-lotto-e-c1eaed`, sopra il commit del Lotto E3 (ecc4329). Mandato di autonomia di
Giulia. Decisioni DL-211, DL-212; architettura AD-200 (nuovo modulo `cmc_stock`), AD-201 (contributi uniti in riga H),
AD-202 (controlli tra ponti), AD-206 (le fonti operative non bloccano mai); contratto
`docs/plans/2026-12-21-lotto-E4-contract.md`. Quarto degli otto sotto-lotti (DL-200).

Requisito: FS-0108, parte magazzino (AC-04, 05, 07, 08, 11, 12), riga H del prospetto di FS-0110, QC-04 e QC-10.

## Cosa è cambiato

### Nuovo modulo `cmc_stock`
- **Prelievi per centro o commessa.** Sul trasferimento: centro di costo di destinazione o commessa (conto
  analitico). Un tipo d'operazione «prelievo interno per centro» chiede il centro alla convalida. Il tipo «Prelievo
  interno per centro» è precaricato sul magazzino principale, con destinazione «Consumption for Cost Centers».
- **Natura di consumo** sulla categoria prodotto (per azienda, la scrive solo il Controller) e momento del consumo: al
  prelievo o alla consegna al cliente. Senza natura la categoria non si registra.
- **Consegne di merci, scarti e rettifiche d'inventario** vanno sui centri indicati in Impostazioni (centro merci,
  centro e natura delle differenze d'inventario).
- **Le righe** valgono il valore del movimento di magazzino, con la sua data (o la data contabile forzata). Le righe che
  il core già crea per i progetti sono adottate, non duplicate. I resi stornano.
- **Correzioni dopo la convalida** (quantità corretta, prodotto aggiunto a un trasferimento fatto): il ponte aggiunge
  una riga di differenza, senza riscrivere (RN-108).
- **Mese chiuso**: una riga di magazzino datata in un mese chiuso va al primo mese aperto con la sua competenza; una
  riga di un mese chiuso non si riscrive, la differenza va nel primo mese aperto. Il magazziniere non riceve mai un
  errore del controllo di gestione (AD-206, RN-107).
- **Dove**: «Controllo di gestione → Rilevazione costi → Base di costo → Consumi di magazzino»; impostazioni in
  «Impostazioni → Controllo di gestione → Consumi di magazzino»; natura sulla categoria prodotto («Controllo di
  gestione»).

### Anomalie delle fonti operative (`cmc_account`)
- «Controllo di gestione → Rilevazione costi → Qualità dei dati → Anomalie delle fonti operative»: quello che il ponte
  non ha potuto registrare (costo zero, centro mancante, movimento non valorizzato), con l'importo. Dalla scheda si apre
  il documento d'origine; «Registra di nuovo» registra il consumo dopo la correzione e archivia l'anomalia (RN-109).

### Prospetto e controlli (`cmc_account`)
- **Riga H** (consumi da magazzino): un'unica riga anche con più contributi (AD-201); conta solo i consumi registrati,
  non le stime del core.
- **QC-04**: acquisti + variazione delle rimanenze contro i consumi, tolleranza 1% della riga H; dentro la tolleranza è
  superato con il messaggio della differenza.
- **QC-10**: anomalie aperte delle fonti operative del mese, con il link.

## Cosa cambia per chi lavora (regola 22)
- **Magazziniere**: sui tipi «prelievo per centro» la convalida chiede il centro (o la commessa). Sugli altri tipi non
  cambia niente; non riceve mai errori del controllo di gestione.
- **Controller**: configura la natura sulle categorie e i centri in Impostazioni; finché non lo fa, il modulo non
  registra niente.
- **Utente CdG (Analista)**: legge le anomalie, apre il trasferimento d'origine (lettura su trasferimenti e movimenti
  di magazzino), le registra di nuovo o le archivia.
- **Installazione** (`-i cmc_stock`): crea l'ubicazione «Consumption for Cost Centers» e il tipo «Prelievo interno per
  centro» sul magazzino principale. Un magazzino creato dopo non riceve il tipo: va creato a mano. QC-04 e QC-10 entrano
  nel catalogo di un'azienda esistente alla prima valutazione di un periodo.
- `cmc_base` e `cmc_account` cambiano senza nuova versione (DL-203 per `cmc_account`); popolazione non misurata sulle
  copie dei clienti.

## Catalogo di close-out
QA OK 3962/3962 (regressione dei 24 moduli con `cmc_stock` su `cmc_f2_e01`, dopo le correzioni di ronin) · i18n OK: `cmc_stock/i18n/it.po` nuovo (53 voci), 21 voci in coda a `cmc_account/i18n/it.po`,
`msgfmt -c` pulito, verificate in DB («Anomalie delle fonti operative», «Consumi di magazzino», «Natura di consumo»,
«Prelievo interno per centro») · UX N/A per `odoo-ux-tester` non girato · ronin OBIEZIONE → RN-107 (stima del core in un
mese chiuso che bloccava la convalida), RN-108 (correzioni dopo la convalida), RN-109 (configurazioni che facevano
sparire il costo senza segnale) accolte e corrette (DL-212); cmc_base + cmc_account + cmc_stock 1564/1564 · test fragile
E3: il numero delle funzioni di costo superava 999 sul db di test (sequenza globale, mai annullata), i test accettano 3
o più cifre · popolazione non misurata · fedeltà N/A · rilascio commit «lot E4» sul branch del lotto E, **non
pushato**, non su stage né in produzione; `cmc_stock` 19.0.1.0.0, guida di installazione in `cmc_stock/doc/` (regola
29), frammento `release-notes` N/A per convenzione del repo · prima esecuzione INCERTO: nessuna copia di un cliente ·
security N/A per `odoo-security-reviewer` non girato: un modello nuovo con ACL e regola d'azienda; lettura nuova di
trasferimenti e movimenti per l'utente CdG, con le regole d'azienda del core.

## Limiti noti
- **Stima del core in un mese chiuso**: la stima resta nel mese chiuso fuori dalla riga H, e nel mese aperto la riga H
  porta solo la differenza. QC-04 del mese aperto può mostrare uno scarto pari alla stima: va letto con il dettaglio.
- Un movimento fatto che perde tutte le sue righe, o una quantità azzerata su una stima di un mese chiuso, non sono
  coperti (il secondo dà ancora l'errore di periodo).
- Proposta aperta (DL-212): una sola politica in `cmc_base` per le righe di sistema nei mesi chiusi, invece di una per
  ponte.
- Fuori da E4: scarti legati agli ordini di produzione (E5), menu dei consumi per commessa (§5.4).
- `odoo-dev-lead` non è girato: il contratto l'ha fissato il test-writer, partizione model → view.
- Dalla guida di installazione: per configurare servono tre profili insieme (Amministratore per le Impostazioni,
  Amministratore Magazzino per i tipi d'operazione, Controller per il blocco CdG); il magazziniere arriva ai prelievi
  interni dalla Panoramica del magazzino, non dal menu Operazioni. Un'anomalia «Costo zero» non si registra di nuovo: si
  corregge il costo per i prelievi successivi e la si archivia (il pulsante non compare per quel tipo).
