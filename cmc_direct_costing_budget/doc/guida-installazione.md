# CMC – Direct costing sul budget (cmc_direct_costing_budget): guida all'installazione

Destinatari: Controller e consulente che installano e configurano il modulo.
Versione del modulo: 19.0.1.0.0 · Guida aggiornata al 29/12/2026.

## 1. Cosa fa il modulo e cosa non fa

**Cosa fa.** Il conto a margini si calcola anche su una versione di budget o di previsione, e si confronta con il consuntivo.

**Cosa non fa.** Non crea il budget e non lo corregge. Non entra nel raccordo fra direct e full costing, che vale solo sul consuntivo.

## 2. Prerequisiti e installazione

Prerequisiti: **CMC - Direct Costing** (`cmc_direct_costing`) e **CMC - Budget** (`cmc_budget`).

**Il modulo si installa da solo** quando ci sono tutti e due. Se erano già installati, si installa durante l'aggiornamento
che porta `cmc_direct_costing` alla 19.0.1.7.0:

```
odoo-bin -c <file di configurazione> -d <database> -u cmc_base --stop-after-init
```

Provare prima su una copia del database del cliente. Per installarlo a mano: `-i cmc_direct_costing_budget` al posto di `-u cmc_base`.

**Cosa crea o riscrive l'installazione**: quattro campi vuoti sulle righe di budget (prodotto, quantità, specificità del costo fisso, famiglia).
Le righe già scritte non cambiano.

**Cosa cambia per chi lavora**: chi compila il budget trova i quattro campi nuovi, facoltativi. Per gli altri, nulla.

## 3. Configurazione, passo per passo

Le righe di budget devono dire a quale prodotto si riferiscono. La compilano l'Analista o il Controller.

1. **Controllo di gestione → Budget e scenari → Budget e scostamenti → Righe di budget**.
2. Su ogni ricavo: **Prodotto** e **Quantità**.
3. Su ogni costo variabile: **Prodotto**.
4. Su ogni costo fisso: la specificità, se è diversa da quella della sua natura.
5. Approvare la versione: il conto a margini rifiuta una versione non approvata.

## 4. Diritti: chi vede, chi modifica

| Profilo | Cosa può fare |
|---|---|
| Analista, Controller | Compilano le righe e calcolano il conto a margini della versione. |
| Direzione | Legge il conto a margini e il confronto. |
| Responsabile di centro | Legge solo le cifre dei suoi centri. |

## 5. Prova dopo l'installazione

Eseguire sul database di prova.

1. **Controllo di gestione → Analisi e decisioni → Direct costing e decisioni → Elaborazioni direct costing**: creare un'elaborazione,
   scegliere la **Versione** di budget e premere **Calcola**.
2. Calcolare anche l'elaborazione del consuntivo, senza versione, sullo stesso periodo.
3. Aprire il conto a margini del consuntivo e scegliere nel confronto l'elaborazione di budget: compaiono le colonne del budget e degli scostamenti.

   ![Confronto fra consuntivo e budget](img/01-confronto-budget.png)

## 6. Come si spegne o si disinstalla

- **Spegnere**: non scegliere una versione nelle elaborazioni.
- **Disinstallare**: spariscono i quattro campi delle righe di budget **con quello che contengono**. Le elaborazioni già calcolate restano leggibili,
  ma quelle di una versione non si ricalcolano più.

## 7. Punti da decidere con il cliente

Fino a che livello compilare il budget: per prodotto o per famiglia. **Consigliato: per famiglia il primo anno.**
