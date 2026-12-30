# CMC – Confronto tradizionale/ABC (cmc_abc_comparison): guida all'installazione

Destinatari: Controller e consulente che installano e configurano il modulo.
Versione del modulo: 19.0.1.0.0 · Guida aggiornata al 30/12/2026.

## 1. Cosa fa il modulo e cosa non fa

**Cosa fa.** Mette a confronto, prodotto per prodotto, il costo del full costing tradizionale e il costo ABC (a base attività) dello stesso periodo:

- costo unitario e totale con i due metodi, differenza in valore e in percentuale;
- le cause della differenza, attività per attività;
- la riconciliazione dei perimetri: le voci di costo che un metodo porta sui prodotti e l'altro no;
- la matrice volume/complessità e il confronto su un ordine quotato.

**Cosa non fa.**

- Non corregge le due elaborazioni e non scrive in contabilità: il costo di bilancio resta quello del full costing.
- Non lavora su elaborazioni non confermate, né su elaborazioni di aziende, periodi o versioni diverse.
- Non ha una stampa dedicata.
- Se nel perimetro comune i totali differiscono oltre la tolleranza, il calcolo si ferma e indica l'importo.

Il modulo è diverso dalla voce **Calcolo costi → ABC vs tradizionale**, un elenco rapido interno all'elaborazione ABC, che resta com'è.

## 2. Prerequisiti e installazione

Prerequisiti: **CMC - Activity-Based Costing** (`cmc_abc`) e **CMC - Full Costing** (`cmc_full_costing`).

**Il modulo si installa da solo**, quando ci sono entrambi i prerequisiti: su un database nuovo con la suite, su uno già in uso con l'aggiornamento che porta
`cmc_abc` alla versione 19.0.4.0.0.

```
odoo-bin -c <file di configurazione> -d <database> \
    -u cmc_base \
    --i18n-overwrite --stop-after-init
```

Se è stato disinstallato, si reinstalla dal menu **App**, cercandolo per nome.

**Attenzione a `--i18n-overwrite`**: aggiorna le etichette italiane già presenti e **riscrive anche quelle modificate a mano dal cliente**. Se ce ne sono,
annotarle prima. Provare sempre prima su una copia del database del cliente.

**Cosa crea l'installazione**: le voci di menu **Confronto tradizionale/ABC** e **Prodotti: tradizionale e ABC**, il documento di confronto e il riquadro
**Quadranti ABC** nelle Impostazioni. I costi e le elaborazioni esistenti non vengono modificati.

**Cosa cambia per chi lavora**: Analista, Controller e Direzione trovano le due voci nuove; il Responsabile di centro trova la seconda. Per gli altri, nulla.

## 3. Configurazione, passo per passo

### 3.1 Parametri (facoltativi)

Si trovano in **Impostazioni → Controllo di gestione** e richiedono un **amministratore**. Valgono per azienda.

| Parametro | Valore iniziale | A cosa serve |
|---|---|---|
| Soglia di volume (riquadro **Quadranti ABC**) | 0 = mediana dei prodotti | Sopra la soglia il volume di un prodotto è alto. |
| Soglia di complessità (riquadro **Quadranti ABC**) | 0 = mediana dei prodotti | Dalla soglia in su il prodotto è complesso. La complessità è il costo delle attività di lotto e di prodotto per unità. |
| Soglia sussidio incrociato % | 10 | Proposta nel campo **Evidenzia oltre il %** del confronto. |
| Tolleranza di quadratura ABC | 1,00 | Scarto massimo ammesso fra i due totali. |

I primi tre valori sono proposti su ogni nuovo confronto, dove si possono cambiare finché è in **Bozza**.

### 3.2 Il primo confronto

Servono un'elaborazione full costing e un'elaborazione ABC **confermate**, della stessa azienda, dello stesso periodo e della stessa versione.

1. **Controllo di gestione → Analisi e decisioni → Analisi dei costi → Confronto tradizionale/ABC → Nuovo**.
2. Dare un nome al confronto e scegliere **Elaborazione full costing** ed **Elaborazione ABC**. Sono proposte solo le elaborazioni confermate.
3. Facoltativo, scheda **Ordini quotati**: aggiungere il prodotto, la quantità e il ricarico, oppure il **Prezzo quotato**. Con prezzo zero vale il costo
   tradizionale più il ricarico. Il campo **Ordine in ABC** vuoto usa quantità per costo unitario ABC.

   ![Nuovo confronto in bozza con un ordine quotato](img/01-nuovo-confronto.png)
4. Premere **Calcola confronto**.
5. Il Controller, controllati i risultati, preme **Conferma**.

Per cambiare un confronto calcolato (soglie o ordini) si preme **Riporta in bozza**: i risultati vengono cancellati e si ricalcola. Un confronto
confermato richiede prima **Annulla conferma**.

## 4. Diritti: chi vede, chi modifica

| Profilo | Cosa può fare |
|---|---|
| Controller | Crea, calcola, riporta in bozza, conferma, annulla la conferma. Elimina un confronto solo dopo averlo riportato in bozza. |
| Analista | Crea, calcola e riporta in bozza. Non conferma e non elimina. |
| Direzione | Legge confronti, prodotti, cause e matrice; apre le due elaborazioni di partenza. Non modifica. |
| Responsabile di centro | Legge in **Performance → Prodotti: tradizionale e ABC** i prodotti caricati dai suoi centri nel full costing. Non apre il confronto. |

Il Responsabile di centro, per i suoi prodotti, vede **costi totali, ricavi e margini del prodotto intero**, non solo la parte del suo centro. Nelle cause
della differenza vede il costo diretto e le voci dei suoi centri; non vede il campo **Attività con la differenza maggiore** né apre le due elaborazioni.
Un responsabile senza centri nel confronto non vede alcun prodotto.

L'esportazione in foglio di calcolo segue il diritto standard di Odoo all'esportazione: senza quel diritto la voce **Esporta** non compare.

## 5. Prova dopo l'installazione

Eseguire sul database di prova. Le immagini usano l'esempio «Trimake»: tre prodotti (X, Y, Z) e 915.000 € di costo.

1. Creare e calcolare un confronto (paragrafo 3.2). **Differenza non spiegata** deve essere zero o entro la tolleranza: **Costo totale tradizionale** e **Costo totale ABC** coincidono. Il costo
   dei soli prodotti può invece differire, per le voci elencate nella scheda **Riconciliazione dei perimetri**.

   ![Confronto calcolato e confermato](img/02-confronto-calcolato.png)

   Nell'esempio non ci sono ricavi: per questo il risultato è negativo.
2. Nella scheda **Prodotti** aprire una riga: si leggono le **cause della differenza**. Per X l'attrezzaggio delle macchine, che il metodo tradizionale
   non vede, pesa 25.642,73 €.

   ![Cause della differenza del prodotto X](img/03-cause-prodotto.png)
3. Premere **Volume / Complessità** in alto: ogni prodotto presente in entrambi i metodi compare in un quadrante.

   ![Matrice volume/complessità](img/04-matrice.png)
4. Scheda **Ordini quotati**: dopo il calcolo si leggono prezzo, costi e risultato con i due metodi. Nell'esempio l'ordine guadagna 130,00 € con il
   metodo tradizionale e perde 399,50 € con l'ABC.

   ![Confronto su un ordine quotato](img/05-ordine-quotato.png)

Un prodotto presente in un solo metodo compare con la nota che lo dice, e non entra nella matrice.

## 6. Come si spegne o si disinstalla

- **Spegnere**: non creare confronti.
- **Disinstallare**: spariscono i confronti salvati e le soglie dei quadranti. Le elaborazioni full costing e ABC restano. Dopo la disinstallazione
  l'aggiornamento non reinstalla il modulo.

## 7. Punti da decidere con il cliente

1. **Soglie dei quadranti.** Con le mediane un prodotto risulta «alto» o «basso» solo rispetto agli altri. Proposta: lasciare le mediane alla prima
   elaborazione, poi fissare valori stabili.
2. **Soglia di evidenza.** 10%: confermare o cambiare.
3. **Responsabili di centro.** Confermare che possano leggere costi, ricavi e margini dell'intero prodotto: la
   risposta va data prima di installare sul database in uso.
