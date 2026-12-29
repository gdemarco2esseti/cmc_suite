# CMC – Ponte full costing e produzione (cmc_full_costing_mrp): guida all'installazione

Destinatari: Controller e consulente che installano e configurano il modulo.
Versione del modulo: 19.0.1.0.0 · Guida aggiornata al 29/12/2026.

## 1. Cosa fa il modulo e cosa non fa

**Cosa fa.**

- Collega un **pool di costo** a un **centro di lavoro**: le ore di ogni prodotto arrivano dagli ordini di lavoro finiti.
- Legge l'**uso standard per unità** dal ciclo di lavorazione della distinta.
- **Propone** la tariffa calcolata come costo orario del centro di lavoro. Il Controller approva o rifiuta.

**Cosa non fa.**

- Non cambia il costo degli ordini di produzione già finiti.
- Non aggiorna da solo il costo orario.

## 2. Prerequisiti e installazione

Prerequisiti: **CMC - Full Costing** (`cmc_full_costing`) e **CMC - Ponte produzione** (`cmc_mrp`), quindi Produzione.

**Il modulo si installa da solo** quando ci sono tutti e due. Se erano già installati, si installa durante l'aggiornamento
che porta `cmc_full_costing` alla 19.0.1.8.0:

```
odoo-bin -c <file di configurazione> -d <database> -u cmc_base --stop-after-init
```

Provare prima su una copia del database del cliente. Per installarlo a mano: `-i cmc_full_costing_mrp` al posto di `-u cmc_base`.

**Cosa crea o riscrive l'installazione**

| Elemento | Effetto |
|---|---|
| Centro di lavoro sui pool di costo | Campo nuovo, vuoto |
| Centri di lavoro, distinte, ordini | Nessuna modifica |

**Cosa cambia per chi lavora**

| Chi | Cosa cambia |
|---|---|
| Controller, Analista | Il centro di lavoro sul pool e una voce di menu per le proposte. |
| Produzione | Nulla, finché il Controller non approva una proposta. Da quel momento il costo orario nuovo vale per gli ordini di lavoro successivi. |

## 3. Configurazione, passo per passo

1. **Controllo di gestione → Configurazione → Struttura dei costi → Pool di costo e basi**: aprire il pool del centro.
2. Indicare il **Centro di lavoro**.
3. In **Uso per prodotto** scegliere le misure effettive, oppure lo standard per unità.

   ![Pool collegato al centro di lavoro](img/01-pool.png)

## 4. Diritti: chi vede, chi modifica

| Profilo | Cosa può fare |
|---|---|
| Direzione | Legge pool e proposte. |
| Controller | Collega i centri di lavoro, propone, approva o rifiuta. |

Il Controller non ha bisogno dei diritti di Produzione.

## 5. Prova dopo l'installazione

Eseguire sul database di prova.

1. Finire un ordine di produzione con ore registrate sul centro di lavoro del pool.
2. **Calcolo costi → Costo pieno (full costing) → Elaborazioni di costing**: creare un'elaborazione sulla base «Pool di costo della
   configurazione» e calcolarla. Le ore del prodotto sono quelle dell'ordine di lavoro.
3. Sul pool premere **Proponi costo orario** e aprire la proposta.

   ![Proposta di costo orario](img/02-proposta.png)
4. Premere **Approva**: il costo orario del centro di lavoro cambia.

## 6. Come si spegne o si disinstalla

- **Spegnere**: togliere il centro di lavoro dai pool. Le ore si leggono di nuovo dalle misure.
- **Disinstallare**: si perdono collegamenti e proposte. I costi orari già applicati restano.

## 7. Punti da decidere con il cliente

1. **Ore effettive o standard** per ogni centro.
2. **Quando** aggiornare il costo orario: cambia il costo degli ordini di produzione da quel momento in poi.
