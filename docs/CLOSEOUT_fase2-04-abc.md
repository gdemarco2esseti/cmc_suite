# Close-out — Specifica 04, ABC, ABM e Time-Driven ABC — 30/12/2026

Ramo `feat/specs-2026-12-fase2-04`, da `4cd03dd` (specifica 03). Commit locali, nessun push. Piano: `docs/plans/2026-12-29-fase2-04-abc.md`.

## Cosa c'è
Le 12 schede della specifica sono sviluppate. Ognuno dei 169 criteri di accettazione ha almeno un test che lo richiama.

| Scheda | Cosa fa | Criteri |
|---|---|---|
| FS-0401 Dizionario | Processi e attività, livelli, classi di valore, responsabili, questionari | 14 |
| FS-0402 Risorse | Risorse, driver e distinta dei costi di ogni attività | 15 |
| FS-0403 Driver | Quantità lette dai documenti Odoo, oggetti di costo, «Dalle quantità» | 14 |
| FS-0404 Elaborazione | Più stadi, attività secondarie anche reciproche, distinta delle attività | 15 |
| FS-0405 Capacità | Capacità pratica, tariffe, capacità inutilizzata con un titolare | 15 |
| FS-0406 Time-Driven ABC | Costo al minuto ed equazioni di tempo sui documenti | 14 |
| FS-0407 Tempi misurati | Fogli ore, intervalli di lavoro, passaggi dei documenti | 15 |
| FS-0408 Costo per oggetto | Conto economico a strati per prodotto, cliente, canale e ordine | 14 |
| FS-0409 Curva e quadranti | Curva della balena, quadranti, azioni proposte | 10 |
| FS-0410 ABM | Iniziative, simulazioni, prezzi, varianze, piano d'azione | 15 |
| FS-0411 Confronto | Tradizionale contro ABC sullo stesso periodo, con le cause | 10 |
| FS-0412 Modello versionato | Versioni, prototipo, aggiornamento periodico | 18 |

**Diverso dalla specifica, per scelta** (le altre scelte: DL-366…545):
- la nota di miglioramento sui driver di durata è un consiglio, non un obbligo (DL-415);
- i centesimi si distribuiscono sui documenti, non vanno tutti sul più grande (DL-424);
- soglie dei quadranti e assegnazioni delle risorse non hanno una voce di menu propria (DL-447, DL-464);
- nelle osservazioni di tempo il nome del documento è nascosto (DL-496).

Versioni: cmc_abc 19.0.4.0.0, cmc_tdabc 19.0.2.0.0, cmc_profitability 19.0.1.3.0, cmc_base 19.0.1.24.4, cmc_abb 19.0.1.0.8, cmc_hr_timesheet 1.12.1,
cmc_suite 1.4.0. Modulo nuovo: `cmc_abc_comparison` 19.0.1.0.0.

## Rilascio
`-u cmc_base --i18n-overwrite`, prima su una copia. L'aggiornamento installa anche il modulo nuovo, se ABC e full costing sono già installati (provato). Senza `--i18n-overwrite` 11 etichette italiane restano quelle vecchie; con l'opzione si riscrivono anche
quelle cambiate a mano dal cliente. Guida del modulo nuovo: `cmc_abc_comparison/doc/guida-installazione.pdf`.

**Subito dopo l'aggiornamento**
1. Riclassificare le attività nelle quattro classi di valore: le tre vecchie non si convertono da sole.
2. Ricalcolare le elaborazioni a tempo da confrontare: quelle di prima mostrano ancora tariffe al minuto.
3. Tenere spenti i tempi letti dai documenti finché il consulente del lavoro non risponde.

## Cosa cambia per chi lavora (regola 22)
- **Controller e Analista:** l'elaborazione ABC può usare una versione approvata del modello. «Calcola» riempie da solo le attività senza archi e tiene quelli
  scritti a mano. Le elaborazioni di redditività chiedono un'ABC confermata. Prototipo, aggiornamento e sensibilità sono menu loro.
- **Tutti:** i rapporti ABC e di redditività si aprono sull'ultimo calcolo di ogni azienda attiva. Per vedere gli altri si toglie il filtro.
- **Direzione:** legge versioni e confronto, e approva le azioni strategiche.
- **Responsabile:** vede i costi delle sue attività e convalida i tempi del suo reparto, senza i costi degli altri.
- **Sconti e maggiorazioni:** un cliente che paga più del listino ora risulta con una maggiorazione.
- **Elaborazioni già calcolate:** le cifre salvate non cambiano.

## Verifiche
| Riga | Esito | Evidenza |
|---|---|---|
| a. Test e lint | OK | Suite completa su `f981291` (dopo, solo documenti): **6.321 test, 0 rossi**. Ruff pulito. |
| b. Traduzioni | OK | Nessuna etichetta mancante; restano fuori solo sigle e un nome tecnico. |
| c. Uso a schermo | OK, con limiti | Due prove da utente per area, più una sulle ultime correzioni: Controller, Analista, Direzione e Responsabile, non amministratori. Nell'ultima solo Controller e Responsabile. Le etichette e la ricerca corrette dopo sono coperte dai test. |
| d. Ronin | OK | Nove giri, l'ultimo su `f981291`: «nessuna obiezione bloccante». Le obiezioni bloccanti sono tutte corrette, con un test. |
| e. Popolazione | INCERTO | Provato fino a 9.000 documenti, non su volumi veri. |
| f. Fedeltà | OK | Esempi numerici della specifica nei test. Copia con dati vecchi: 13 elaborazioni ricalcolate, cifre uguali al codice di prima. |
| g. Rilascio | OK | Aggiornamento della copia con dati su `c3bffa0`: 13 secondi, 0 errori, cifre identiche, modulo nuovo installato. La copia non ha gruppi di tempo. |
| h. Primo avvio | OK | Installazione da zero di tutta la suite nel database di regressione. |
| i. Modello dati | OK | Nessuna cifra salvata riscritta dall'aggiornamento. |
| j. Sicurezza | OK | Revisione dedicata, più i menu dei rapporti provati per quattro profili. |

**Un test più vecchio** (`cmc_mrp`, ordine chiuso a cavallo del mese) diventa rosso solo se gira fra mezzanotte e l'una: è un difetto vero, precedente, nelle
domande aperte.

## Dove provarlo
In locale: `bash /Volumes/WDEXSSD/2ST/05_DEV/odoo19/video-guide/cmc/prep/t08/gira.sh server`, poi `http://127.0.0.1:8250`. Utenti `t08_controller` e `t08_warehouse`
(Responsabile), password nello stesso script. Menu «Controllo di gestione > Calcolo costi > Activity-Based Costing» e «Analisi e decisioni > Redditività».
A ogni avvio i dati tornano a quelli di partenza. Non c'è ancora un ambiente condiviso: serve il push.

## Video (regola 28)
`/Volumes/WDEXSSD/2ST/05_DEV/odoo19/video-guide/cmc/out/t08_abc_tempi.mp4`, 6 minuti e 8 secondi, girato su `f981291` con Controller e Responsabile, dati
inventati. Mostra modello, equazioni di tempo, calcolo, capacità non usata, margine del cliente, confronto tradizionale/ABC e convalida dei tempi.
Controllato un fotogramma per battuta. **Da fare a orecchio:** la pronuncia, che nessuno ha ascoltato. Restano pause di lettura fino a 19 secondi.

## Limiti noti
- **Prestazioni** oltre 9.000 documenti e **uso contemporaneo** di più utenti: non misurati.
- **Driver che conta righe, o solo una parte dei documenti,** su un'attività a tempo: nessuna tariffa per unità, con un avviso. I minuti e il costo restano giusti.
- **Attività a tempo con un driver senza quantità, o con documenti senza cliente:** la tariffa è per documento, lo si legge a schermo, e non si confronta con
  elaborazioni senza tempi. Basta un documento senza cliente.
- **Quantità bloccate da un'elaborazione confermata:** se dopo arrivano altri documenti, la nuova elaborazione non pubblica la tariffa e avvisa con i due numeri.
- **Confronto tradizionale/ABC:** nessuna stampa propria, solo l'esportazione degli elenchi.
- **Tariffe a tempo sui dati veri del cliente:** mai provate, la copia non ha gruppi di tempo.
- **Menu lunghi** e alcune **intestazioni di colonna tagliate** sugli schermi piccoli.
- **Quadranti dei clienti:** due voci dicono ancora «costo di servizio al cliente» invece di «costo per servire il cliente». Solo testo.
- **Due elaborazioni** su 13 della copia non si ricalcolano: era così anche con il codice di prima.

Domande aperte: `DOMANDE-APERTE_area04.md`.

## Chi deve agire dopo
1. **Giulia:** OK al push, poi unione della specifica 03 (PR 12, da cui questo ramo parte).
2. **Chi rilascia:** il comando qui sopra sull'istanza dove il cliente lavora, verificata prima, e i tre passi.
3. **Controller del cliente:** titolari della capacità, classi di valore, soglie. **Consulente del lavoro:** tempi letti dai documenti.
