# CMC – Timesheet Grid Bridge (cmc_timesheet_grid)

Modulo **ponte** della suite CMC, disponibile **solo con Odoo Enterprise**. Dipende da
`timesheet_grid` (Fogli ore con griglia e validazione, Enterprise) e `cmc_hr_timesheet`.

## Obiettivo

Con Odoo Enterprise un foglio ore **validato** non è più modificabile da chi non è
approvatore dei fogli ore, nemmeno dal controller che deve solo correggerne la
classificazione. Questo modulo consente all'**Utente controllo di gestione** di modificare
**solo i campi di classificazione** (*Comportamento del costo*, *Imputazione*, *Elemento di
costo*) anche sui fogli ore validati. Ogni altra modifica (ore, data, progetto) resta
vietata e richiede un approvatore che riapra il foglio ore.

## Installazione e licenza

- Si installa **automaticamente** quando sono presenti sia `timesheet_grid` sia
  `cmc_hr_timesheet`: con **Odoo Community** non compare e non serve alcuna azione.
- Non è elencato tra le dipendenze di `cmc_suite`: in Enterprise si aggiunge da solo
  installando la suite.
- La licenza è **OPL-1** (e non LGPL-3 come gli altri moduli della suite) perché il modulo
  funziona solo sopra un modulo Enterprise.

## Utilizzo (step-by-step)

1. Aprire **Controllo di gestione › Rilevazione costi › Qualità dei dati › Righe di costo non
   classificate** (oppure **Base di costo › Registrazioni di costo**).
2. Sulla riga del foglio ore validato modificare *Comportamento del costo*, *Imputazione* o
   *Elemento di costo*.
3. La riga diventa **Classificata manualmente**: le regole automatiche non la modificano più.

## Note

- Non aggiunge menu, viste né campi propri.
- Se si tenta di cambiare le ore di un foglio ore validato, Odoo mostra un errore di accesso.
