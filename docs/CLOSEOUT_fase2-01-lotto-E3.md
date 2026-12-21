# Close-out — Area 01, Lotto E3: comportamento dei costi e funzioni di costo (22/12/2026)

Branch `claude/specs-2026-12-fase2-01-lotto-e-c1eaed`, sopra il commit del Lotto E2 (6f06178). Mandato di autonomia di
Giulia. Decisioni DL-209, DL-210; architettura AD-208 (comportamento come configurazione datata); contratto
`docs/plans/2026-12-21-lotto-E3-contract.md`. Terzo degli otto sotto-lotti (DL-200).

Requisito: FS-0102 (comportamento dei costi: fissi, variabili, semivariabili, a gradini; funzioni di costo).

## Cosa è cambiato

### Comportamenti dei costi (`cmc_base`, `cmc_account`)
- **Dove.** «Controllo di gestione → Configurazione → Struttura dei costi → Comportamenti dei costi» (Controller).
- Per una natura, per un centro o per tutti, e per un periodo: fisso, variabile, semivariabile o a gradini. Variabile e
  semivariabile chiedono il driver di volume; a gradini chiede ampiezza e costo del gradino. Due comportamenti della
  stessa natura e centro non si sovrappongono.
- **Le righe analitiche** prendono il comportamento dichiarato quando nessuno le ha già classificate: regole, ponti e
  scelte manuali vincono. Il comportamento del centro vince su quello generico.
- **Correggere o cancellare un comportamento** riclassifica le righe dei mesi aperti che aveva riempito (RN-105). Le
  righe dei mesi chiusi restano com'erano (I1).

### Funzioni di costo (`cmc_base`)
- **Dove.** «… → Struttura dei costi → Funzioni di costo».
- **Ciclo di vita**: una funzione nasce **proposta** e non alimenta niente; il **Controller l'approva**; approvata non
  si modifica né si cancella (RN-104). Una nuova approvata sostituisce la precedente dal giorno della sua validità, e la
  vecchia continua a servire le date passate (AC-11). La validità deve partire in un mese aperto (RN-106).
- **Stima**: «Carica le osservazioni» porta i mesi con costo e misura (minimo di mesi in Impostazioni, default
  quello della spec); si possono escludere mesi con il motivo. La stima mostra K e v con il metodo dei minimi quadrati e,
  accanto, con il metodo alto-basso; l'R² sotto soglia dà un avviso. Rifiuti con messaggio: misura che non varia, costo
  variabile negativo, mesi insufficienti, intervallo rilevante oltre i volumi osservati.
- **Le elaborazioni** usano la funzione valida il primo giorno di ogni mese. L'ABC scrive le ipotesi usate nel
  registro dell'elaborazione (numero, K, v, intervallo) e avvisa quando il volume esce dall'intervallo rilevante.
- **CVR**: gli avvisi d'intervallo leggono solo funzioni approvate e valide.
- **Impostazioni → Controllo di gestione → Funzioni di costo**: mesi minimi e soglia R².

## Cosa cambia per chi lavora (regola 22)
- **Analista**: può creare e stimare una funzione di costo (prima serviva il Controller), ma non approvarla.
- **Controller**: una funzione nuova non entra nei calcoli finché non la approva. Prima entrava subito.
- **Il `-u` di cmc_base** (19.0.1.16.0) numera le funzioni esistenti e le rende approvate e valide dal 01/01/1900:
  i calcoli di oggi non cambiano. Se due funzioni coprono lo stesso centro e natura, la prima per nome resta approvata
  e le altre tornano proposte, con un avviso nel log: sono quelle che oggi il calcolo già ignorava.
- **Il `-u` di cmc_account** aggiunge alla riga analitica il segno «comportamento da dichiarazione». Su una copia con
  comportamenti già dichiarati prima di questo rilascio non ce n'è nessuno (E3 non è rilasciato).
- `cmc_abc` 19.0.3.1.4, `cmc_direct_costing` 19.0.1.4.3. `cmc_account` resta 19.0.1.12.0 (DL-203).
- Popolazione non misurata sulle copie dei clienti.

## Catalogo di close-out
QA OK 3895/3895 (regressione dei 23 moduli su `cmc_f2_e01` dopo le correzioni di ronin; prima 3887/3888 per il test fragile qui sotto) · i18n OK 53 voci aggiunte in coda a `cmc_base/i18n/it.po`, `msgfmt -c` pulito, verificate in DB
(«Comportamenti dei costi», «Approvata da», «Valido dal», «Avviso R2») · UX N/A per `odoo-ux-tester` non girato:
viste di configurazione del Controller · ronin OBIEZIONE → RN-104 (data di fine e cancellazione di una funzione
approvata), RN-105 (correzione di un comportamento che non raggiungeva le righe già riempite), RN-106 (validità in un
mese chiuso) accolte e corrette con semplificazione della scelta della funzione (DL-210) · test fragile:
`cmc_fin_analysis` `test_m46` contava una query in più secondo quando passava il garbage collector (ambiente sudo
ricreato); il test ora raccoglie prima di misurare, il codice non cambia · popolazione non misurata · fedeltà N/A ·
rilascio commit «lot E3» sul branch del lotto E, **non pushato**, non su stage né in produzione; frammento
`release-notes` N/A per convenzione del repo · prima esecuzione INCERTO: nessuna copia di un cliente; la migrazione è
provata sulla copia locale e dai test · security N/A per `odoo-security-reviewer` non girato: due modelli nuovi
(comportamento, osservazione) con ACL e regola d'azienda; l'approvazione è controllata nel codice.

## Limiti noti
- Le ipotesi della funzione arrivano solo nel registro dell'ABC: budget, costo standard e CVR non le scrivono ancora.
- I comportamenti precaricati della spec (§6) non sono stati creati: si dichiarano a mano.
- Le domande aperte di FS-0102 §15 restano aperte.
- `odoo-dev-lead` non è girato: il contratto l'ha fissato il test-writer, partizione model → view.
