# CMC – Ponte vendite (cmc_sale): guida all'installazione

Destinatari: Controller e consulente che installano e configurano il modulo.
Versione del modulo: 19.0.1.0.0 · Guida aggiornata al 28/12/2026.

## 1. Cosa fa il modulo e cosa non fa

**Cosa fa.**

- Scrive il **canale di vendita** (il team di vendita della fattura) su ogni riga di ricavo del Controllo di gestione.
  I ricavi si leggono e si raggruppano così per canale, accanto a venditore, cliente, provincia e famiglia di prodotto.
- Aggiunge la misura **«Ordini di vendita»** (codice SALE_ORDERS): il numero di ordini confermati nel mese, per cliente,
  raccolto in automatico. Gli ordini fatti da un contatto contano sulla sua azienda. È una misura **statistica**: da sola
  non ripartisce costi, può entrare come componente in un driver composto dell'ABC.

**Cosa non fa.**

- Non cambia importi, centri di costo né totali: aggiunge solo un dato descrittivo.
- Non copre il canale del **punto vendita**: gli incassi del punto vendita non passano da un team di vendita.
- Non deduce il canale: una fattura senza team resta con il canale vuoto. Un risconto prende il team delle fatture da cui
  nasce, solo se è lo stesso per tutte.

## 2. Prerequisiti e installazione

Prerequisiti: moduli **cmc_account** e **Vendite** (`sale`) installati.

**Il modulo si installa da solo** quando ci sono tutti e due:

| Situazione | Cosa succede |
|---|---|
| CMC è già installato e si aggiunge Vendite (o il contrario) | Si installa insieme al secondo |
| CMC e Vendite sono già installati | Si installa una volta sola, durante l'aggiornamento che porta `cmc_account` alla 19.0.1.17.0, con il comando qui sotto |

```
odoo-bin -c <file di configurazione> -d <database> -u cmc_base --stop-after-init
```

Serve `-u cmc_base`: aggiorna tutta la suite. Il solo `-u cmc_stock` non installa il ponte. Provare prima su una copia
del database del cliente.

Per installarlo a mano:

```
odoo-bin -c <file di configurazione> -d <database> -i cmc_sale --stop-after-init
```

**Se l'installazione di Vendite si ferma** con un errore su `ir_model_inherit`, il modulo standard
`account_edi_ubl_cii` è rimasto a una versione precedente del core. Aggiornarlo prima, con `-u account_edi_ubl_cii`, e
ripetere il comando.

**Cosa crea o riscrive l'installazione**

| Elemento | Effetto |
|---|---|
| Canale sulle righe di ricavo già registrate | Riempito con il team che la fattura ha **oggi**, anche nei **mesi chiusi**. Gli importi non cambiano e i mesi restano chiusi. |
| Misura «Ordini di vendita» | Creata, comune a tutte le aziende |

**Cosa cambia per chi lavora**

| Chi | Cosa cambia |
|---|---|
| Chi gestisce i team di vendita | Un team usato su almeno una riga di ricavo **non si può eliminare**: si archivia. |
| Controller e Utente CdG | Vedono la colonna, il filtro e il raggruppamento «Canale di vendita» in «Ricavi e quantità». |
| Commerciale e amministrazione | Nulla. |

## 3. Configurazione, passo per passo

Il modulo non ha impostazioni proprie. Il canale viene dal campo **Team di vendita** della fattura cliente.

1. Aprire **Contabilità → Clienti → Fatture** e una fattura in bozza.
2. Nella scheda **Altre informazioni**, controllare il **Team di vendita**. Lo può fare chi registra le fatture.
3. Confermare la fattura.

## 4. Diritti: chi vede, chi modifica

| Profilo | Cosa può fare |
|---|---|
| Controller, Utente CdG (Analista) | Leggono il canale sui ricavi. Nessuno lo modifica a mano: è in sola lettura. |
| Chi registra le fatture | Sceglie il team sulla fattura, come prima. |

I dati sono separati per azienda.

## 5. Prova dopo l'installazione

Eseguire sul database di prova.

1. Registrare e confermare una fattura cliente con un **team di vendita**, su un conto di ricavo.
2. Aprire **Controllo di gestione → Rilevazione costi → Ricavi e quantità**: la riga porta il team nella colonna
   «Canale di vendita».

   ![Ricavi con il canale di vendita](img/01-ricavi-canale.png)
3. Raggruppare per **Canale di vendita**: i ricavi si dividono per team; quelli senza team stanno sotto «Nessuno».

   ![Ricavi raggruppati per canale](img/02-ricavi-per-canale.png)
4. Registrare una nota di credito sulla fattura: compare sotto lo stesso canale, con segno opposto.

## 6. Come si spegne o si disinstalla

- **Spegnere**: non c'è un interruttore. Chi non usa i team di vendita vede solo una colonna vuota.
- **Disinstallare**: Applicazioni → «CMC - Sales Bridge» → Disinstalla. Si perdono il canale sulle righe di ricavo e la
  misura «Ordini di vendita»; importi e centri non cambiano. Prima, togliere quella misura dai driver composti dell'ABC che la usano.
  Gli aggiornamenti successivi della suite non lo installano di nuovo: per riaverlo, usare il comando `-i cmc_sale`.

## 7. Punti da decidere con il cliente

1. **Uso dei team**: un team per canale (agenti, sito, negozio) o altro criterio. Il report vale quanto la regola con cui
   si compilano le fatture.
2. **Fatture passate con un team cambiato nel frattempo**: il canale dei mesi passati è quello che la fattura ha oggi.
3. **Fatture senza team**: chi le completa, e da quando.
