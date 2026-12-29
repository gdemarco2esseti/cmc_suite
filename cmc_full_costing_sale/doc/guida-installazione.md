# CMC – Ponte full costing e vendite (cmc_full_costing_sale): guida all'installazione

Destinatari: Controller e consulente che installano e configurano il modulo.
Versione del modulo: 19.0.1.0.0 · Guida aggiornata al 29/12/2026.

## 1. Cosa fa il modulo e cosa non fa

**Cosa fa.**

- Aggiunge al preventivo il pulsante **Verifica costo**: confronta il prezzo di ogni riga con l'ultima scheda di costo confermata e
  con la capacità ancora libera.
- Mostra al venditore solo un **esito**: verde copre il costo pieno, giallo solo il costo variabile, rosso nemmeno quello.

**Cosa non fa.**

- **Non blocca** la conferma del preventivo.
- Non mostra al venditore costi, margini o importi.
- Non verifica i servizi. Un prodotto senza scheda confermata ferma la verifica.

## 2. Prerequisiti e installazione

Prerequisiti: **CMC - Full Costing** (`cmc_full_costing`) e **Vendite** (`sale`).

**Il modulo si installa da solo** quando ci sono tutti e due. Se erano già installati, si installa durante l'aggiornamento
che porta `cmc_full_costing` alla 19.0.1.8.0:

```
odoo-bin -c <file di configurazione> -d <database> -u cmc_base --stop-after-init
```

Provare prima su una copia del database del cliente. Per installarlo a mano: `-i cmc_full_costing_sale` al posto di `-u cmc_base`.

**Cosa crea o riscrive l'installazione**

| Elemento | Effetto |
|---|---|
| Gruppo «Verifica offerta: solo esito» | Creato, senza utenti |
| Preventivi esistenti | Nessuna modifica |

**Cosa cambia per chi lavora**

| Chi | Cosa cambia |
|---|---|
| Venditori | Nulla, finché non ricevono il gruppo. |
| Direzione, Analista, Controller | Il pulsante sui preventivi che possono modificare, e il dettaglio della verifica. |

## 3. Configurazione, passo per passo

1. **Impostazioni → Utenti e aziende → Utenti**: aprire il venditore e aggiungere il gruppo **Verifica offerta: solo esito**.
   Lo fa l'amministratore.
2. Controllare che i prodotti venduti abbiano una scheda di costo in un'elaborazione di costing **confermata**.

## 4. Diritti: chi vede, chi modifica

| Profilo | Cosa può fare |
|---|---|
| Venditore con il gruppo | Verifica i preventivi che può modificare; vede esito e messaggio. |
| Venditore senza il gruppo | Non vede né pulsante né esito. |
| Direzione, Analista, Controller | Vedono anche livelli di costo, margine di contribuzione e capacità. |

## 5. Prova dopo l'installazione

Eseguire sul database di prova.

1. Entrare come venditore, creare un preventivo con un prodotto finito e premere **Verifica costo**.

   ![Preventivo visto dal venditore](img/01-preventivo-venditore.png)
2. Cambiare il prezzo: l'esito sparisce, perché valeva per il prezzo di prima. Premere di nuovo **Verifica costo**.
3. Come Controller aprire **Controllo di gestione → Calcolo costi → Costo pieno (full costing) → Verifica offerta**: la stessa verifica
   mostra i livelli di costo.

   ![Verifica vista dal Controller](img/02-verifica-controller.png)

## 6. Come si spegne o si disinstalla

- **Spegnere**: togliere il gruppo ai venditori.
- **Disinstallare**: si perdono esiti e messaggi sui preventivi. Ordini e prezzi non cambiano.

## 7. Punti da decidere con il cliente

1. **Quali venditori** ricevono il gruppo. Chi prova molti prezzi può risalire al costo dal cambio di colore: darlo solo a chi può saperlo.
2. **Esito rosso**: oggi avvisa. Se deve fermare la conferma, è uno sviluppo a parte.
3. **Ogni quanto** si conferma il full costing: la verifica vale quanto l'ultima scheda confermata.
