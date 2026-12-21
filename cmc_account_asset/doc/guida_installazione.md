# Guida all'installazione: ponte cespiti (cmc_account_asset)

Destinatari: amministratore del sistema e responsabile contabile del cliente.
Suite Controllo di gestione CMC, Odoo 19 Enterprise.

## 1. Cosa fa il modulo e cosa non fa

**Cosa fa.** Quando una quota d'ammortamento di un cespite non ha un centro di costo, il modulo impedisce che venga attribuita da una regola per conto. La quota va nella coda dei movimenti non classificati, con il motivo **Cespite senza centro** e il nome del cespite. L'Analista del controllo di gestione decide poi dove va.

**Perché.** Una regola per conto vale per tutti i movimenti di quel conto. Senza il modulo, la quota di un cespite senza centro finirebbe sul centro della regola «a indovinare».

**Cosa non fa.**

- Non crea una regola «per cespite»: il centro si indica sul cespite stesso, con la Distribuzione analitica, e il sistema standard lo porta già sulle scritture d'ammortamento.
- Non legge il modulo OCA di gestione dei cespiti (`account_asset_management`). Quel collegamento non è ancora realizzato: vedere il punto 9.
- Non cambia le scritture contabili e non modifica i cespiti.
- Non tocca le quote dei cespiti che hanno una distribuzione analitica al 100%.

## 2. Prerequisiti

1. Odoo 19 **Enterprise**, con il modulo **Cespiti** (`account_asset`) installato. Il modulo funziona solo sopra Enterprise (licenza OPL-1).
2. Il modulo **CMC - Accounting Bridge** (`cmc_account`) installato e attivo.
3. Il motore di classificazione della suite attivo e i conti d'ammortamento mappati su una natura (per esempio il conto 68.01 «Ammortamenti»): è la configurazione normale di `cmc_account`, non cambia con questo modulo.

## 3. Installazione

Il modulo si installa **da solo** quando sono presenti sia `cmc_account` sia `account_asset`. Non serve altra azione.

Comando di rilascio, per chi installa dal server (a cura dell'amministratore di sistema, con una copia di sicurezza del database):

```
odoo-bin -c <file di configurazione> -d <database> -u cmc_account -i cmc_account_asset --stop-after-init
```

In alternativa, da Odoo: **Applicazioni**, cercare «CMC - Asset Bridge», pulsante **Attiva**.

### Cosa crea o riscrive l'installazione

- Nessun nuovo modello, nessuna vista, nessun menu, nessun dato iniziale.
- Cambia soltanto la destinazione della parte delle righe d'ammortamento che la loro distribuzione analitica non copre.

### Cosa cambia per chi lavora

1. **Cespite senza distribuzione analitica.** Da quando il modulo è installato, la sua quota d'ammortamento mensile non è più presa da una regola per conto. Va nella coda dei movimenti non classificati (motivo **Cespite senza centro**, dettaglio: nome del cespite). L'Analista trova più voci in coda, una per cespite e per mese.
2. **Cespite con distribuzione analitica.** Al 100%: nessun cambiamento, la quota va sul centro indicato. Parziale (per esempio 50%): la parte coperta va sul centro, il resto in coda con motivo **Cespite senza centro**, mai a una regola per conto.
3. **Scritture d'ammortamento non legate a un cespite** (per esempio la scrittura riepilogativa di uno studio esterno sullo stesso conto): nessun cambiamento, restano ripartite dalla regola.
4. **Quote già registrate.** Il modulo decide sulla riga d'ammortamento com'è stata registrata, non sul cespite di oggi. Dare un centro al cespite dopo vale per le quote ancora da registrare (Odoo copia la distribuzione sulle scritture d'ammortamento in bozza); le quote già registrate restano in coda finché l'Analista non le forza (punto 5). La riclassificazione del periodo non le sposta. I mesi chiusi non si toccano.
5. Per chi inserisce fatture, registra scritture o gestisce i cespiti non cambia nessuna schermata.

*schermata da aggiungere: coda dei movimenti non classificati con la voce «Cespite senza centro»*

## 4. Configurazione passo per passo

La configurazione è sul cespite. La può fare chi ha il diritto di modificare i cespiti (profilo contabile con accesso ai Cespiti).

1. Aprire il menu **Contabilità → Contabilità → Asset e passività → Cespiti**.
2. Aprire il cespite (per esempio «Carrello elevatore»).
3. Nel campo **Distribuzione analitica** indicare il centro di costo e la percentuale (per esempio 100% sul centro «MON»). Salvare.
4. Ripetere per ogni cespite, a partire da quelli in uso.

Per i cespiti che non hanno ancora un centro non serve fare nulla: le quote aspetteranno in coda.

*schermata da aggiungere: scheda del cespite con il campo Distribuzione analitica compilato*

## 5. Come l'Analista lavora la voce in coda

1. Aprire il menu **Controllo di gestione → Rilevazione costi → Qualità dei dati → Movimenti contabili non classificati**.
2. Cercare le voci con motivo **Cespite senza centro**. Il campo **Dettaglio del motivo** riporta il nome del cespite.
3. Per risolvere il caso singolo, cliccare **Forza** sulla riga, scegliere il centro e indicare il motivo.
4. Per risolvere la causa, indicare la Distribuzione analitica sul cespite (punto 4): vale per le quote dei mesi successivi. Le quote già registrate si chiudono con **Forza** (punto 3), che conserva motivo, autore e data.
5. Se necessario, assegnare la voce a un collega nella colonna **Assegnato a**.

## 6. Diritti

| Chi | Cosa può fare |
|---|---|
| Contabile con accesso ai Cespiti | Indica o modifica la Distribuzione analitica sul cespite. |
| Utente controllo di gestione | Vede la coda dei non classificati, forza la classificazione di una riga, la assegna. |
| Manager controllo di gestione | Come l'utente; in più può creare una regola dalla coda. |

Il modulo non aggiunge gruppi né permessi.

## 7. Prova dopo l'installazione

1. Creare (o scegliere) un cespite **senza** Distribuzione analitica, con un ammortamento mensile registrato.
2. Aprire **Movimenti contabili non classificati** (punto 5).
3. Verificare che compaia **una sola voce** per il mese della quota, con motivo **Cespite senza centro**, dettaglio uguale al nome del cespite e importo uguale alla quota.
4. Verificare che un cespite con distribuzione analitica **non** compaia in coda e che la sua quota sia sul centro indicato.

*schermata da aggiungere: elenco della prova, una voce per il mese*

## 8. Come si spegne o si disinstalla

1. Menu **Applicazioni**, cercare «CMC - Asset Bridge», scegliere **Disinstalla**.
2. Dopo la disinstallazione il comportamento torna come prima: le quote dei cespiti senza centro tornano sotto le regole per conto.
3. Le voci già in coda con motivo **Cespite senza centro** restano in coda (dal codice, non misurato): riclassificare il periodo (**Riclassifica il periodo**) le manda alle regole per conto.

Il modulo non lascia dati propri da rimuovere.

## 9. Punti ancora da decidere con il cliente

1. **Ponte OCA.** Se il cliente usa `account_asset_management` di OCA al posto del modulo Cespiti Enterprise, questo modulo non funziona: serve un secondo ponte, stimato in mezza giornata, da avviare solo se il cliente lo chiede.
2. **Licenza.** Il modulo ha licenza OPL-1: vale solo sopra Odoo Enterprise con licenza valida.
3. **Cespiti esistenti senza centro.** Decidere se dare la distribuzione a tutti i cespiti prima dell'installazione (la coda resta vuota) o dopo (la coda si riempie con le quote dei cespiti non ancora sistemati).

---
Versione modulo: 19.0.1.0.0
Aggiornato il: 21/12/2026
