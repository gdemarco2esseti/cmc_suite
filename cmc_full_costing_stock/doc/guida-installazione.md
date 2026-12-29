# CMC – Ponte full costing e magazzino (cmc_full_costing_stock): guida all'installazione

Destinatari: Controller e consulente che installano e configurano il modulo.
Versione del modulo: 19.0.1.0.0 · Guida aggiornata al 29/12/2026.

## 1. Cosa fa il modulo e cosa non fa

**Cosa fa.**

- Mette accanto al costo gestionale di ogni prodotto finito **quantità, costo e valore di Odoo** alla fine dello stesso periodo.
- **Propone** l'aggiornamento del costo standard quando la differenza supera una soglia. Il Controller approva o rifiuta.

**Cosa non fa.**

- Non scrive registrazioni contabili sue: dopo l'approvazione cambia il costo del prodotto, e la rivalutazione la fa Odoo.
- Non propone un prodotto senza costi diretti nel periodo: il suo costo primo è già il costo standard, e aggiornarlo lo farebbe crescere ogni mese.
- Non tocca i prodotti a costo medio o FIFO: per loro resta il solo confronto.

## 2. Prerequisiti e installazione

Prerequisiti: **CMC - Full Costing** (`cmc_full_costing`) e la valorizzazione di magazzino (`stock_account`).

**Il modulo si installa da solo** quando ci sono tutti e due. Se erano già installati, si installa durante l'aggiornamento
che porta `cmc_full_costing` alla 19.0.1.8.0:

```
odoo-bin -c <file di configurazione> -d <database> -u cmc_base --stop-after-init
```

Provare prima su una copia del database del cliente. Per installarlo a mano: `-i cmc_full_costing_stock` al posto di `-u cmc_base`.

**Cosa crea o riscrive l'installazione**

| Elemento | Effetto |
|---|---|
| Soglia «Differenza costo standard %» | 2% per ogni azienda |
| Costi, scorte, contabilità | Nessuna modifica |

**Cosa cambia per chi lavora**

| Chi | Cosa cambia |
|---|---|
| Controller, Analista, Direzione | Una voce di menu per il confronto, una per le proposte, colonne in più nella valorizzazione. |
| Magazzino e contabilità | Nulla, finché il Controller non approva una proposta. Da quel momento cambiano il costo standard del prodotto e il valore delle sue scorte. |

## 3. Configurazione, passo per passo

1. **Controllo di gestione → Configurazione → Impostazioni**, blocco del full costing: controllare **Differenza costo standard %**.
2. Nella categoria dei prodotti finiti, controllare il **metodo di costo**. L'aggiornamento vale solo per «Prezzo standard».
3. Con il responsabile contabile, controllare i **conti di valorizzazione** della categoria: decidono le scritture della rivalutazione.

## 4. Diritti: chi vede, chi modifica

| Profilo | Cosa può fare |
|---|---|
| Direzione | Legge confronto e proposte. |
| Analista | Calcola la valorizzazione e propone. |
| Controller | Approva o rifiuta. |

I dati sono separati per azienda. Nessuno scrive a mano il costo proposto.

## 5. Prova dopo l'installazione

Eseguire sul database di prova.

1. **Controllo di gestione → Calcolo costi → Costo pieno (full costing) → Valorizzazione delle rimanenze**: creare una valorizzazione su
   un'elaborazione di costing confermata e premere **Calcola**.

   ![Valorizzazione con il confronto](img/01-valorizzazione.png)
2. **Analisi e decisioni → Analisi dei costi → Confronto con il costo di magazzino**: ogni prodotto ha i due costi e la differenza.

   ![Confronto](img/02-confronto.png)
3. Dalla valorizzazione premere **Proponi costi standard**: i prodotti saltati sono elencati con il motivo. Poi aprire una proposta e controllare la **rivalutazione attesa**.
4. Come Controller premere **Approva** e confermare: il costo del prodotto cambia e la proposta diventa «Applicata».

Esempio: 200 pezzi a 50,00 €, costo gestionale 52,97 €. Il valore passa da 10.000,00 € a 10.594,00 €.

## 6. Come si spegne o si disinstalla

- **Spegnere**: non usare il pulsante. Il confronto da solo non cambia nulla.
- **Annullare un aggiornamento**: rimettere il costo precedente sul prodotto. Odoo registra una seconda rivalutazione.
- **Disinstallare**: si perdono proposte e confronti. I costi già applicati restano.

## 7. Punti da decidere con il cliente

1. **Chi decide il costo standard**: questa proposta oppure la versione standard annuale (`cmc_standard_cost`). L'ultima approvata vince, quindi se ne usa una sola.
2. **Soglia** oltre la quale vale la pena aggiornare il costo standard.
3. **Frequenza**: a ogni chiusura o una volta l'anno.
4. **Conto di contropartita** della rivalutazione, con il responsabile contabile.
