# CMC – Consumi di magazzino (cmc_stock): guida all'installazione

Destinatari: Controller e consulente che installano e configurano il modulo.
Versione del modulo: 19.0.1.3.0 · Guida aggiornata al 28/12/2026.

## 1. Cosa fa il modulo e cosa non fa

**Cosa fa.** Porta nel Controllo di gestione i costi che nascono in magazzino, valorizzati come il magazzino li ha
valorizzati (valore del movimento, alla sua data):

- i **prelievi per centro di costo o per commessa**, sul tipo di operazione «Prelievo interno per centro»;
- le **consegne di merci** ai clienti, per le categorie che lo prevedono;
- gli **scarti** e le **rettifiche d'inventario**, sul centro indicato nelle Impostazioni;
- i **resi**, che stornano la riga originale.

Mostra inoltre i consumi in due elenchi:

- **«Consumi di magazzino»**: tutti i consumi dell'azienda in uso, compresi i **materiali degli ordini di produzione**
  (con il modulo `cmc_mrp`). Il totale di un periodo è quello della riga H del prospetto;
- **«Consumi per commessa»**: i soli consumi registrati su una commessa, raggruppati per commessa.

Aggiunge la misura **«Movimenti di magazzino»** (codice STOCK_MOVES): il numero di movimenti eseguiti nel mese da tutta
l'azienda, raccolto in automatico. È una misura **statistica**, senza centro né prodotto: si legge, non ripartisce costi.

Ogni riga compare in «Consumi di magazzino» e alimenta la riga H del prospetto e i controlli QC-04 e QC-10. Quello che
non può essere registrato (costo zero, centro mancante) non blocca il magazziniere: finisce in «Anomalie delle fonti
operative».

**Cosa non fa.**

- Non registra nulla finché la categoria del prodotto non ha una **natura di consumo**.
- Non riscrive mai una riga già registrata: una correzione dopo la convalida aggiunge una riga di differenza. Se il mese
  è chiuso, la differenza va nel primo mese aperto.
- Non attribuisce all'ordine di produzione gli **scarti di componenti** fatti dall'ordine: il costo va sul centro delle
  differenze d'inventario, come ogni altro scarto.
- Non mostra in «Consumi di magazzino» le righe che hanno un conto di contabilità generale: quelle sono già nelle righe
  della contabilità, e contarle due volte falserebbe la riga H.
- Non crea il tipo «Prelievo interno per centro» sui magazzini creati dopo l'installazione.

## 2. Prerequisiti e installazione

Prerequisiti: moduli **cmc_account** e **stock_account** installati (il modulo li richiede e li installa se mancano).

Comando di rilascio, su database di prova prima, poi sul database del cliente:

```
odoo-bin -c <file di configurazione> -d <database> -i cmc_stock --stop-after-init
```

**Aggiornamento da una versione precedente**: usare `-u cmc_base`, che aggiorna tutta la suite. Il solo
`-u cmc_stock` lascia indietro `cmc_account` e non basta.

```
odoo-bin -c <file di configurazione> -d <database> -u cmc_base --stop-after-init
```

L'aggiornamento cambia l'elenco «Consumi di magazzino»: compaiono i materiali di produzione e spariscono le righe con un
conto di contabilità generale. Gli importi registrati non cambiano.

**Cosa crea l'installazione**

| Elemento | Dove |
|---|---|
| Ubicazione «Consumption for Cost Centers» (non valorizzata) | Magazzino principale |
| Tipo di operazione «Prelievo interno per centro» (prefisso PCK/C, con la spunta «Prelievo interno per centro») | Magazzino principale |
| Controlli QC-04 e QC-10 | Si aggiungono al catalogo di un'azienda esistente alla **prima valutazione di un periodo** |

Il nome dell'ubicazione resta in inglese anche con l'interfaccia in italiano.

**Cosa cambia per chi lavora**

| Chi | Cosa cambia |
|---|---|
| Magazziniere | Sui tipi «Prelievo interno per centro» la convalida richiede il **centro di costo** (o la commessa). Sugli altri tipi non cambia nulla. Non riceve mai errori del controllo di gestione. |
| Controller | Configura natura di consumo e centri. Finché non lo fa, il modulo non registra nulla. |
| Utente CdG (Analista) | Legge le anomalie, apre il trasferimento d'origine, le registra di nuovo o le archivia. |

Il modulo non è stato ancora misurato su una copia di
dati di un cliente.

## 3. Configurazione, passo per passo

Chi la può fare: serve un utente con **tutti e tre** i profili seguenti. Il solo profilo Controller non basta,
perché non vede le Impostazioni né il menu Configurazione del Magazzino.

- Controller (gruppo «Controllo di gestione / Manager»);
- Amministratore (per le Impostazioni);
- Amministratore del Magazzino (per Configurazione → Tipi di operazioni e Categorie).

### Passo 1 – Centri e natura delle differenze d'inventario

Percorso: **Impostazioni → Controllo di gestione → blocco «Consumi di magazzino»**, poi **Salva**.

![Impostazioni, blocco Consumi di magazzino](img/01-impostazioni-consumi.png)

| Campo | Cosa mettere |
|---|---|
| Centro delle differenze d'inventario | Il centro di costo che riceve scarti e rettifiche d'inventario |
| Natura delle differenze d'inventario | La natura di costo di scarti e rettifiche. **Vuoto: non si registrano.** |
| Centro delle merci | Il centro di costo che riceve le merci consegnate ai clienti |

Senza un centro, i movimenti che lo richiedono non vengono registrati e compaiono nelle anomalie come «Centro di costo
mancante».

### Passo 2 – Natura di consumo di ogni categoria prodotto

Percorso: **Magazzino → Configurazione → Categorie → (aprire la categoria) → blocco «Controllo di gestione»**.

![Categoria prodotto con natura di consumo](img/03-categoria-natura-consumo.png)

- **Natura di consumo**: la natura di costo con cui si registrano i prodotti della categoria. Una categoria senza
  natura non si registra e non genera nessuna anomalia.
- **Momento del consumo**: «Al prelievo» (predefinito) oppure «Alla consegna al cliente».

Ripetere per ogni categoria che interessa il controllo di gestione.

### Passo 3 – Verifica del tipo di operazione

Percorso: **Magazzino → Configurazione → Tipi di operazioni → Prelievo interno per centro**.

![Tipo di operazione con la spunta Prelievo interno per centro](img/02-tipo-operazione-prelievo-per-centro.png)

La spunta **«Prelievo interno per centro»** è già attiva. Per altri tipi di operazione interni che devono chiedere il
centro, attivare la stessa spunta. La destinazione predefinita del tipo deve essere un'ubicazione **non valorizzata**
(non «interna»): in caso contrario il sistema non consente di salvare, perché il consumo non verrebbe registrato.

**Magazzini creati dopo l'installazione**: non ricevono il tipo. Va creato a mano, con la spunta e con destinazione
«Consumption for Cost Centers».

## 4. Diritti: chi vede, chi modifica

| Profilo | Cosa può fare |
|---|---|
| Magazziniere (utente Magazzino) | Crea e convalida i prelievi, indicando il centro o la commessa. Non vede i consumi né le anomalie. |
| Controller | Vede e imposta natura e momento del consumo sulle categorie (solo lui li vede e li modifica); configura le Impostazioni. |
| Utente CdG (Analista) | Legge «Consumi di magazzino» e «Anomalie delle fonti operative»; in sola lettura può aprire il trasferimento e i movimenti d'origine; registra di nuovo o archivia le anomalie. |

I dati sono separati per azienda: la natura di consumo di una categoria vale per l'azienda in uso.

## 5. Prova dopo l'installazione

Eseguire con un utente magazziniere (o con il Controller) sul database di prova.

1. **Magazzino → Panoramica**: aprire la scheda «Prelievo interno per centro».
2. Creare un trasferimento (o aprirne uno pronto): scegliere un prodotto con costo diverso da zero, di una categoria
   con natura di consumo, e indicare il **Centro di costo di destinazione** (in alternativa la **Commessa**).

   ![Trasferimento con centro di costo](img/04-trasferimento-con-centro.png)
3. Premere **Valida**. Il trasferimento passa a «Completato».
4. **Controllo di gestione → Rilevazione costi → Base di costo → Consumi di magazzino**: deve comparire una riga con
   fonte «Prelievo», centro (nella colonna del suo piano analitico, per esempio «Progetto» o «Reparti»; nella prova «Direzione & Staff» è in «Project»), natura e costo pari al valore del movimento (nella prova: 2 pezzi a 600 = 1.200,00).

   ![Consumi di magazzino](img/05-consumi-di-magazzino.png)

   Le righe senza fonte, nella stessa schermata, sono i materiali degli ordini di produzione. I prelievi fatti per una
   commessa si leggono anche in **Rilevazione costi → Consumi per commessa**, con il totale di ogni commessa:

   ![Consumi per commessa](img/08-consumi-per-commessa.png)
5. Ripetere con un prodotto a **costo zero**. La convalida riesce, ma in «Consumi di magazzino» non compare nessuna
   riga. Aprire **Controllo di gestione → Rilevazione costi → Qualità dei dati → Anomalie delle fonti operative**: c'è
   un'anomalia di tipo «Costo zero» con quantità e importo.

   ![Anomalie delle fonti operative](img/06-anomalie-elenco.png)

Dalla scheda dell'anomalia:

- **Apri il documento d'origine**: apre il trasferimento che l'ha generata;
- **Registra di nuovo** (anomalie «Centro di costo mancante» e «Non valorizzato»): dopo aver corretto la
  configurazione (per esempio il centro merci in Impostazioni), registra il consumo e archivia l'anomalia. Se la causa
  c'è ancora, il sistema risponde «Ancora non registrabile, correggi prima…» e l'anomalia resta aperta.
- **Costo zero**: il valore di un movimento si fissa alla convalida, quindi correggere dopo il costo del prodotto non
  cambia quel movimento. Si corregge il costo del prodotto per i prelievi successivi e si archivia l'anomalia
  (Azioni → Archivia). Per questo tipo il pulsante «Registra di nuovo» non compare.

![Scheda dell'anomalia](img/07-anomalia-scheda.png)

Le anomalie aperte del mese sono richiamate anche dal controllo QC-10.

## 6. Come si spegne o si disinstalla

- **Spegnere la registrazione senza disinstallare**: svuotare **Natura di consumo** su tutte le categorie (e la natura
  delle differenze d'inventario nelle Impostazioni). I nuovi movimenti non generano più righe né anomalie. Le righe già
  registrate restano.
- **Disinstallare**: Applicazioni → «CMC - Stock Bridge» → Disinstalla. Prima di farlo, fare una copia del database e
  concordare con il Controller cosa fare delle righe di consumo già registrate e della riga H del prospetto.

## 7. Punti da decidere con il cliente

1. **Natura di consumo per categoria**: quale natura di costo per ciascuna categoria, e quali categorie lasciare fuori.
2. **Momento del consumo**: «Al prelievo» o «Alla consegna al cliente» per le merci rivendute.
3. **Centri**: centro delle differenze d'inventario, centro delle merci, natura delle differenze.
4. **Magazzini aggiuntivi**: chi crea il tipo «Prelievo interno per centro» sui magazzini nuovi.
5. **Mesi chiusi**: una stima del sistema in un mese poi chiuso resta fuori dalla riga H, e nel mese aperto la riga
   porta solo la differenza. Il controllo QC-04 del mese aperto può quindi mostrare uno scarto pari alla stima: va
   letto con il dettaglio.
6. **Casi non coperti**: un movimento già eseguito che perde tutte le sue righe, o una quantità azzerata su una stima
   di un mese chiuso (quest'ultima dà ancora l'errore di periodo).
7. **Politica dei mesi chiusi**: è proposta una regola unica per tutti i ponti del Controllo di gestione, da quotare a
   parte.

## Appendice – Come sono state prodotte le schermate

Le schermate provengono da un database di prova locale, con l'interfaccia in italiano, usando un «utente di prova» con i
profili descritti al capitolo 3. I dati (prodotti, centri, importi) sono di prova.
