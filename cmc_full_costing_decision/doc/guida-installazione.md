# CMC – Ponte full costing e decisioni (cmc_full_costing_decision): guida all'installazione

Destinatari: Controller e consulente che installano e configurano il modulo.
Versione del modulo: 19.0.1.0.0 · Guida aggiornata al 29/12/2026.

## 1. Cosa fa il modulo e cosa non fa

**Cosa fa.** Dalla verifica di un'offerta apre l'**analisi dell'ordine speciale**, con quantità, prezzo, costo variabile, costo pieno e
capacità già scritti.

**Cosa non fa.** Non calcola da solo la decisione: costi dedicati all'ordine e margine delle vendite sacrificate li scrive l'Analista.

## 2. Prerequisiti e installazione

Prerequisiti: **CMC - Full Costing** (`cmc_full_costing`) e **CMC - Direct Costing** (`cmc_direct_costing`).

**Il modulo si installa da solo** quando ci sono tutti e due. Se erano già installati, si installa durante l'aggiornamento
che porta `cmc_full_costing` alla 19.0.1.8.0:

```
odoo-bin -c <file di configurazione> -d <database> -u cmc_base --stop-after-init
```

Provare prima su una copia del database del cliente. Per installarlo a mano: `-i cmc_full_costing_decision` al posto di `-u cmc_base`.

**Cosa crea o riscrive l'installazione**: nessun campo, nessun dato. Aggiunge un pulsante.

**Cosa cambia per chi lavora**: Analista e Controller vedono il pulsante **Apri analisi ordine speciale** sulla verifica offerta. Per gli altri, nulla.

## 3. Configurazione, passo per passo

Nessuna impostazione.

## 4. Diritti: chi vede, chi modifica

| Profilo | Cosa può fare |
|---|---|
| Analista, Controller | Aprono l'analisi e la completano. |
| Direzione | Legge le analisi salvate; non vede il pulsante. |
| Venditore | Nulla. |

## 5. Prova dopo l'installazione

Eseguire sul database di prova.

1. **Controllo di gestione → Calcolo costi → Costo pieno (full costing) → Verifica offerta**: scrivere prodotto, quantità e prezzo, e premere **Verifica**.
2. Premere **Apri analisi ordine speciale**: quantità, prezzo e costi sono già compilati.

   ![Analisi dell'ordine speciale](img/01-ordine-speciale.png)
3. Completare i costi dedicati e premere **Calcola**.

**Capacità pratica** e **volume già impegnato** sono in unità del prodotto, sul centro con meno ore libere. Il volume impegnato comprende le altre righe dello stesso preventivo.

## 6. Come si spegne o si disinstalla

- **Spegnere**: non usare il pulsante.
- **Disinstallare**: sparisce il pulsante. Le analisi già aperte restano.

## 7. Punti da decidere con il cliente

Nessuno.
