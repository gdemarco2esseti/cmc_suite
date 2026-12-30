# Area 04 — Domande aperte, elenco unico (30/12/2026)

Finché non c'è una risposta vale la raccomandata, che è il comportamento di oggi salvo dove è scritto «da fare».

## 1. Decide Giulia
1. **Vecchio TDABC autonomo** accanto al nuovo, che sta dentro l'elaborazione ABC. **Raccomandata: ritirarlo, come lavoro a parte da quotare** (da fare).
2. **Esempio Trimake** (DL-410): la specifica non stampa la ripartizione per prodotto dei driver; i test ne usano una che dà gli stessi totali.
   **Raccomandata: confermare, o darmi la tabella originale.**
3. **Arrotondamento dei costi al minuto** (DL-424, DL-478): i centesimi si distribuiscono, i minuti non si arrotondano. La specifica diceva il contrario.
   **Raccomandata: correggere il testo della specifica.**
4. **Classi di valore aggiunto** (DL-371): le tre vecchie non diventano da sole le quattro nuove. **Raccomandata: riclassificare a mano, è un giudizio.**
5. **Metodo dei passaggi consecutivi** (specifica §E.3): è nostro, non dei manuali. **Raccomandata: un pilota con 30 osservazioni cronometrate, prima di
   usarne i tempi** (da fare).
6. **Nota di miglioramento sui driver di durata** (DL-415): la specifica la vuole obbligatoria. **Raccomandata: consiglio, non blocco.**
7. **Campagna di giudizio alla cieca:** il Responsabile non vede i costi delle attività, ma continua a vedere il costo contabile del suo centro.
   **Raccomandata: accettarlo.**
8. **Ore da classificare** (DL-463): l'Analista le vede, ma cambia solo le proprie. **Raccomandata: dare il diritto Odoo sui fogli ore di tutti a chi classifica.**
9. **Nome del documento nelle osservazioni di tempo** (DL-496): nascosto, perché può contenere il nome di una persona. **Raccomandata: lasciarlo nascosto.**
10. **Menu:** circa 50 voci in «Calcolo costi» e 47 nelle analisi. **Raccomandata: un riordino dei menu, a parte** (da fare).
11. **Capofila di progetto:** non vede le attività delle sue commesse, perché la suite non ha quel perimetro. **Raccomandata: fuori dal primo impianto.**
12. **Costi degli ordini chiusi dopo mezzanotte:** corretto sul ramo `fix/cmc-mrp-midnight-date` (DL-546). Le righe vecchie restano come sono; quante sono lo dice
    `scripts/count_mrp_cost_days.sql` (non conta quelle di Odoo su progetto e dipendente). **Raccomandata: contarle dal cliente, poi correggere a mano solo i mesi ancora aperti.**
13. **Difetto più vecchio, in quattro maschere** (prenotazioni di capacità, obiettivi KPI, eccezioni di controllabilità, assegnazioni dei centri): un record
    nuovo cerca le voci senza azienda, quindi alcuni elenchi risultano vuoti. Letto nel codice, non visto a schermo. **Raccomandata: correggerlo a parte** (da fare).
14. **Stampa del confronto tradizionale/ABC:** oggi si esportano solo gli elenchi. **Raccomandata: aggiungerla se il cliente la chiede** (da fare).
15. **«Numero ordini» nella scheda del cliente** (redditività) conta le fatture registrate, non gli ordini. Era così già prima. **Raccomandata: chiamarlo
    «Numero fatture»** (da fare).
16. **Difetto più vecchio:** il Responsabile che filtra la distinta delle attività per oggetto di costo riceve un errore di accesso. **Raccomandata: togliere
    quel filtro dalla sua ricerca** (da fare).
17. **Difetto più vecchio, in produzione:** un ordine senza ordini di lavoro registra i materiali alla **fine prevista**, non alla chiusura. Provato: ordine previsto per
    il 20 novembre e chiuso il 30 dicembre, materiali al 20 novembre. **Raccomandata: usare la chiusura effettiva, come lavoro a parte** (da fare): cambia i mesi di
    tutti gli ordini chiusi in ritardo o in anticipo.
18. **Stesso errore di fuso in altri moduli** (letto nel codice): quantità prodotte e altre raccolte per mese (`cmc_base`, già nell'area 01), costo per ordine di vendita
    (`cmc_profitability`), documenti contati (`cmc_abc`, `cmc_tdabc`), puntualità delle consegne (`cmc_kpi`), movimenti di magazzino chiusi da un lavoro pianificato
    (`cmc_stock`), scostamenti dai costi standard (`cmc_standard_cost`), avanzamento delle commesse (`cmc_job_costing`), data di approvazione in stampa (`cmc_direct_costing`). **Raccomandata: una correzione unica con la regola della DL-546, presto:** dopo la
    correzione della domanda 12, costo e quantità dello stesso ordine notturno possono finire in due mesi (da fare).

## 2. Controller del cliente
1. **Titolare della capacità inutilizzata:** il responsabile del centro o la Direzione. **Raccomandata: il responsabile del centro.**
2. **Capacità pratica delle persone:** 80% (Kaplan) o 75% (Turney). **Raccomandata: 80%, modificabile.**
3. **Costo dei gruppi a tempo:** di budget o del mese. **Raccomandata: di budget, con la varianza di spesa a parte.**
4. **Soglie dei quadranti:** oggi sono le mediane, quindi anche un cliente con il 90% di margine può risultare «basso». **Raccomandata: obiettivi fissi dopo
   la prima elaborazione vera.**
5. **Fogli ore per attività:** per tutti o solo per i gruppi misurati a ore. **Raccomandata: solo per quei gruppi.**
6. **Ordine di vendita sul prodotto:** per righe o per valore. **Raccomandata: per righe.**
7. **Canale di vendita:** da squadra, listino o etichetta del cliente. **Serve prima dell'avvio.**
8. **Ricavi netti di premi di fine anno:** come si attribuiscono. **Serve prima della prima redditività per cliente.**
9. **Azioni ABM:** le operative le approva il Controller, le strategiche anche la Direzione (DL-450). **Raccomandata: confermare.**
10. **Questionario scaduto** (DL-451): si chiude con le quote precedenti. **Raccomandata: confermare.**
11. **Ricavo perso per un'eliminazione** (DL-453): si scrive a mano. Chi lo fornisce?
12. **Aggiornamento del modello:** trimestrale, con soglie 10% organico e 5% ricavi. **Raccomandata: confermare e rivedere dopo un anno.**
13. **Soglia della varianza ABM** al 15% anche in produzione, e **pausa** di 30 minuti negli uffici. **Raccomandata: confermare.**
14. **Chi certifica il beneficio realizzato.** **Raccomandata: il Controller.**
15. **Fornitori senza ricavi** che compaiono fra i clienti nella redditività: vanno esclusi? **Raccomandata: sì** (da fare).
16. **Confronto tradizionale/ABC, Responsabile di centro:** per i suoi prodotti legge costi, ricavi e margini del prodotto intero, anche con costi di altri centri.
    **Raccomandata: confermare, prima del rilascio.**

## 3. Consulenti del cliente
1. **Consulente del lavoro, prima di accendere i tempi letti dai documenti.** L'art. 4 della legge 300/1970 (testo in vigore dall'8/10/2016, letto il 30/12/2026)
   esclude dall'accordo sindacale gli strumenti usati per lavorare (comma 2), ma chiede sempre un'adeguata informazione ai lavoratori e il rispetto della privacy
   (comma 3). La suite legge l'utente per calcolare l'intervallo e non lo salva (DL-428). Le due letture possibili: Odoo resta strumento di lavoro anche quando se
   ne ricavano i tempi, e basta l'informativa; oppure la misura è un controllo a distanza a sé, e serve l'accordo o l'autorizzazione dell'Ispettorato (comma 1).
   **Raccomandata: metodo spento fino alla risposta.**
2. **Commercialista:** onere sul capitale dei clienti con il WACC o con un tasso fisso. **Raccomandata: un tasso fissato dalla Direzione, lo stesso dell'area 03.**
