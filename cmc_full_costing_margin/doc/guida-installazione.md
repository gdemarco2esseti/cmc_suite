# CMC – Raccordo direct e full costing (cmc_full_costing_margin): guida all'installazione

Destinatari: Controller e consulente che installano e configurano il modulo.
Versione del modulo: 19.0.1.0.0 · Guida aggiornata al 29/12/2026.

## 1. Cosa fa il modulo e cosa non fa

**Cosa fa.** Spiega perché il risultato a direct costing e quello a full costing dello stesso periodo sono diversi: i costi fissi sospesi nelle
rimanenze finali e quelli rilasciati dalle iniziali.

**Cosa non fa.**
- Non corregge le due elaborazioni e non scrive in contabilità.
- Non accetta versioni di budget.
- Se una parte della differenza non è spiegata, il calcolo si ferma ed elenca i prodotti da controllare.

## 2. Prerequisiti e installazione

Prerequisiti: **CMC - Direct Costing** (`cmc_direct_costing`) e **CMC - Full Costing** (`cmc_full_costing`).

**Il modulo si installa da solo** quando ci sono tutti e due. Se erano già installati, si installa durante l'aggiornamento
che porta `cmc_direct_costing` alla 19.0.1.7.0:

```
odoo-bin -c <file di configurazione> -d <database> -u cmc_base --stop-after-init
```

Provare prima su una copia del database del cliente. Per installarlo a mano: `-i cmc_full_costing_margin` al posto di `-u cmc_base`.

**Cosa crea o riscrive l'installazione**: una voce di menu e un documento nuovo. Nessun dato esistente cambia.

**Cosa cambia per chi lavora**: Analista, Controller e Direzione trovano la voce **Raccordo direct/full costing**. Per gli altri, nulla.

## 3. Configurazione, passo per passo

Nessuna impostazione. Servono, sullo stesso periodo:

1. un'elaborazione direct costing **calcolata**;
2. una valorizzazione delle rimanenze **calcolata**, a **costo industriale**: con un altro livello il raccordo si ferma.

## 4. Diritti: chi vede, chi modifica

| Profilo | Cosa può fare |
|---|---|
| Analista, Controller | Creano e calcolano il raccordo. |
| Direzione | Legge e stampa. |
| Responsabile di centro | Nulla: sono cifre di tutta l'azienda. |

## 5. Prova dopo l'installazione

Eseguire sul database di prova.

1. **Controllo di gestione → Analisi e decisioni → Analisi dei costi → Raccordo direct/full costing → Nuovo**: scegliere il periodo.
   Le due elaborazioni compaiono da sole nella scheda **Fonti**.
2. Premere **Calcola raccordo**: si legge il passaggio da un risultato all'altro, e sotto il dettaglio per prodotto.

   ![Raccordo fra direct e full costing](img/01-raccordo.png)
3. Premere **Vista di stampa**: da lì si stampa e si legge il cumulato di più mesi.

**Limite.** I costi variabili registrati su un centro senza prodotto coprono in proporzione gli scarti dei prodotti: una differenza fra due prodotti può
restare nascosta. Lo scarto totale è sempre esatto.

## 6. Come si spegne o si disinstalla

- **Spegnere**: non creare raccordi.
- **Disinstallare**: spariscono i raccordi salvati. Le elaborazioni di partenza restano.

## 7. Punti da decidere con il cliente

Nessuno.
