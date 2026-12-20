# Decisioni — Fase 2, area 01 (Fondamenta e integrazione)

Registro delle scelte prese in autonomia (mandato di Giulia del 20/12/2026: «decidi tu, prendi la raccomandata»).
Riferimenti: `docs/specifiche-2026-12/01_fondamenta_integrazione.md` (spec), `docs/specifiche-2026-12/gap/gap_01_fondamenta_integrazione.md` (gap).
Ramo `feat/specs-2026-12-fase2-01`, worktree `.worktrees/fase2-01`, base `origin/fix/review-2026-09-17` (0bf532f).

Formato: scelta · alternativa scartata · perché.

## Lotto A — multi-azienda (FS-0111 base) + versioni, periodi, elaborazioni (FS-0105)

**DL-001 — Ordine dei lotti.** Lotto A = RF-BAS-031 (multi-azienda) + FS-0105 (RF-BAS-025…029). Poi B = FS-0101/0106
(nature, classificazione, esclusioni, coda), C = FS-0110 (riconciliazione e controlli), D = FS-0111 completo (sei profili,
perimetri), E = FS-0103/0104/0107/0108/0109/0102.
· Scartata: seguire alla lettera §E.1 (profili completi per primi).
· Perché: è la proposta raccomandata del 20/12 (lotti 1+2); i profili toccano le ACL di 22 moduli e FS-0105 ha bisogno
solo di Controller e Analista, che esistono già (DL-002). §E.1 resta rispettato nell'ordine dei servizi: multi-azienda,
poi periodi, poi tutto il resto.

**DL-002 — Controller e Analista = gruppi esistenti.** Controller = `cmc_base.group_cmc_manager`, Analista =
`cmc_base.group_cmc_user`. I sei profili di FS-0111 arrivano nel lotto D.
· Scartata: creare ora «Controller CdG» e «Analista CdG».
· Perché: stessa semantica (Manager approva e riapre, Utente calcola); evita un doppio giro sulle ACL.

**DL-003 — Multi-azienda: `parent_of` solo sulle anagrafiche.** Regole d'azienda dei modelli di *configurazione*
(nature, driver, attributi, oggetti di costo, funzioni di costo, centri di responsabilità, regole di classificazione,
servizi fra centri) restano `['|', ('company_id','=',False), ('company_id','parent_of',company_ids)]`. Tutti i *dati*
(elaborazioni e loro righe/risultati, versioni e ipotesi, misure, tariffe, utilizzi, capitale, rapporti, riconciliazioni,
periodi, registro) passano a `('company_id','in',company_ids)` (con `company_id = False` ammesso solo dove il campo non
è obbligatorio).
· Scartata: `in company_ids` ovunque (anche sulle anagrafiche).
· Perché: è il correttivo raccomandato dalla gap (§3, rilievo 4); una filiale continua a leggere il modello della
madre, ma non i suoi numeri.

**DL-004 — Il Consuntivo resta implicito (versione vuota).** Periodi, misure ed elaborazioni con `version_id` vuoto
sono il Consuntivo; il tipo «Consuntivo» non è selezionabile sulle versioni, quindi AC-01 («una sola versione
Consuntivo per azienda») vale per costruzione.
· Scartata: un record «Consuntivo» per azienda creato all'installazione.
· Perché: tutti i motori dei 22 moduli leggono il consuntivo come `version_id = False`; migrare fatti e domini costerebbe
settimane senza cambiare un numero.

**DL-005 — Stati della versione.** Restano Bozza → Approvata (lo `state` del ciclo delle elaborazioni). Si aggiungono
`revision` (numero), `is_reference` (una per tipo e intervallo, alla approvazione) e `superseded` (la precedente
approvata della stessa discendenza diventa Superata quando la copia viene approvata). Copia di una versione:
nome «<radice> rev.N», N = massima revisione della discendenza + 1. «In approvazione» non c'è.
· Scartata: quattro stati con «In approvazione».
· Perché: il workflow di approvazione multilivello è fuori scope (spec §12, doc 05); lo stato Superata come flag non
tocca i controlli `state == "done"` dei moduli che leggono le versioni.

**DL-006 — Periodi di controllo pigri.** `cmc.control.period` (azienda, versione o vuoto, mese, Aperto/Chiuso, storico).
Un mese senza record è Aperto. Il pulsante «Genera periodi» crea i dodici mesi di un anno; l'installazione crea
l'anno corrente e il successivo del Consuntivo per ogni azienda.
· Scartata: periodi obbligatori, senza record = errore.
· Perché: i dati esistenti (e i test esistenti) restano validi senza generare nulla; la chiusura è l'unico atto che
serve davvero.

**DL-007 — Cosa congela un periodo chiuso.** Nel mese chiuso di una versione: (a) righe analitiche del Consuntivo:
modifica dei campi di costo ed eliminazione rifiutate; (b) misure della versione: creazione, modifica, eliminazione
rifiutate; (c) forzature manuali di classificazione sulle righe del mese rifiutate; (d) elaborazioni il cui intervallo
tocca il mese: Calcola, Riporta in bozza e Togli conferma rifiutati. La mappatura conto → natura non è datata e non si
congela (arriva datata nel lotto B, RF-BAS-002).
· Scartata: congelare anche la mappatura o affidarsi al blocco date della contabilità core.
· Perché: spec §7.1 passo 5 e AC-05/AC-14; il blocco core chiude la generale, non l'analitica (spec §12).

**DL-008 — Registrazioni arrivate a periodo chiuso: solo il default.** Una riga analitica di contabilità (con
`move_line_id`) datata in un mese chiuso del Consuntivo entra nel primo mese aperto successivo, con
`cmc_competence_date` = data originale. Le altre righe (fogli ore, registrazioni a mano) in un mese chiuso sono
rifiutate con il messaggio del periodo chiuso. Il parametro «restano in attesa della riapertura» non è implementato.
· Scartata: implementare subito anche l'attesa; spostare anche i fogli ore.
· Perché: il default è quello della spec ed è la scelta «più semplice per la PMI»; l'alternativa è una domanda aperta
assegnata a Giulia (spec §15). Spostare un foglio ore ne cambierebbe la data per il dipendente.

**DL-009 — Conferma = segno sulle elaborazioni calcolate, non un terzo stato.** `cmc_confirmed` (con utente e data) su
ogni elaborazione `done`; Conferma e Togli conferma solo per il Controller; conferma solo se tutte le origini registrate
(`cmc.run.usage`) sono confermate (le versioni contano se approvate); Togli conferma rifiutato se un consumatore è
confermato; Riporta in bozza di un'elaborazione confermata solo per il Controller.
· Scartata: aggiungere `confirmed` alla selezione `state`.
· Perché: decine di controlli `state == "done"` nei 22 moduli tratterebbero una confermata come bozza; il segno lascia
intatta la semantica «calcolata» e aggiunge la conferma sopra.

**DL-010 — Fotografia degli input generica, per centro × natura.** Al Calcola il mixin salva in `cmc.run.snapshot` i
costi della base di costo dell'azienda nell'intervallo dell'elaborazione, per centro × natura (hook
`_cmc_snapshot_inputs`, sovrascrivibile); le elaborazioni senza intervallo non fotografano. «Input cambiati» = totale
attuale − totale fotografato, calcolato a richiesta; un'origine con input cambiati dà l'avviso «a monte con input
cambiati». La ripartizione per fonte (regole, magazzino, figurativi) arriva con FS-0110 (lotto C).
· Scartata: fotografare ogni riga d'origine.
· Perché: per centro × natura basta a dire «quanto e dove» (AC-11) senza duplicare le righe analitiche.

**DL-011 — Registro delle elaborazioni come tabella unica.** `cmc.run.register`: una riga per elaborazione (modello,
id, numero EL-AAAA-MM-NNN al primo calcolo, metodo, azienda, intervallo, versione, stato, calcolata/confermata da e
il, totale fotografato, ipotesi, avviso di riapertura), scritta dal mixin. Conferma e Togli conferma si comandano dal
registro.
· Scartata: aggiungere i pulsanti nei 22 form delle elaborazioni; vista SQL in unione sulle tabelle.
· Perché: un solo schermo per il Controller (spec §13), nessuna eredità di vista per modulo, nessuna UNION da
mantenere a ogni modulo nuovo.

**DL-012 — Ipotesi dichiarate minime e generiche.** Il registro compone metodo, periodo, versione, elaborazioni a monte
e il campo «Capacità di riferimento» quando l'elaborazione lo ha; hook `_cmc_declared_assumptions()` per i moduli.
AC-13 (funzione di costo fuori range nel budget flessibile) resta al doc 05.
· Scartata: testo libero obbligatorio dall'Analista.
· Perché: il dato che si può derivare non si chiede (regola 19 di Carlo).

**DL-013 — Controlli bloccanti della chiusura: hook, primo controllo = non classificati.** `cmc.control.period`
chiama `_cmc_period_blocking_checks()`; `cmc_base` non ne ha, `cmc_account` aggiunge «Non classificati» (righe della
base di costo senza comportamento nel mese) con soglia per azienda, default 0,00.
· Scartata: aspettare FS-0110 per avere la chiusura.
· Perché: AC-04 chiede il blocco già ora; gli altri controlli si aggiungeranno allo stesso hook nel lotto C.

**DL-014 — Casi di confine della classificazione configurazione/dati (RF-BAS-031).** 178 regole: 144 dati → `in`,
34 configurazione → `parent_of`. Dati anche: `cmc.abm.initiative` (date, importi, run di baseline), le tabelle per anno di
`cmc_fin_analysis` (override, storico, input, cambi di criterio), `cmc.figurative.cost`, `cmc.capacity.analysis`,
`cmc.kpi.target`, `cmc.job.rate`, `cmc.standard.price/rate/card` (per versione). Configurazione: benchmark e indici
di `cmc_fin_analysis`, stagionalità del budget, anagrafiche ABC/TDABC/KPI. Dove c'era `'|' company_id = False` sui
dati si usa `in` puro: su quei modelli `company_id` è sempre valorizzato (required o related di un padre required).
· Scartata: tenere `parent_of` per i valori per anno di `cmc_fin_analysis`.
· Perché: sono numeri dell'azienda (scelte e valori annui), non modello condiviso; se un gruppo vorrà condividerli lo
farà con le nature di gruppo (lotto D).

**DL-015 — Versione di riferimento per discendenza.** `is_reference` e `superseded` valgono dentro la discendenza
(stesso antenato radice delle copie): due budget dello stesso anno nati separati restano entrambi di riferimento.
· Scartata: una sola di riferimento per tipo e intervallo (lettura letterale di DL-005).
· Perché: due discendenze indipendenti sono ipotesi diverse (es. budget prudente e budget di crescita); la regola
«la copia approvata supera l'originale» non deve toccare l'altra. Correzione di DL-005.

**DL-016 — Le guardie di periodo valgono anche per il superutente.** Righe, misure e forzature di un mese chiuso
rifiutano anche le scritture in sudo; unica eccezione il motore di classificazione automatica, che salta le righe del
mese chiuso senza errore.
· Scartata: esenzione `env.su`.
· Perché: quasi tutti i motori scrivono in sudo; un'esenzione renderebbe la chiusura aggirabile proprio dove serve.

**DL-017 — Guardie a costo zero quando nulla è chiuso.** `res.company.cmc_closed_period_count` (scritto solo alla
chiusura/riapertura di un mese) fa saltare la query sui periodi alle aziende senza mesi chiusi; con mesi chiusi una
sola query per lotto. Il motore di classificazione filtra prima i mesi chiusi (`_cmc_open_lines`) e scrive senza
guardia; il cron delle misure salta i mesi chiusi invece di fallire.
· Scartata: query sui periodi a ogni create/write di riga analitica.
· Perché: la riga analitica è la tabella più scritta della suite (fatture, fogli ore, produzione); il budget di
query esistente (`test_classification_writes_are_batched`, 130) resta invariato.

**DL-018 — Forzatura manuale datata sulla riga analitica.** `cmc.manual.classification` guarda la data della riga
analitica collegata (dopo l'eventuale spostamento al primo mese aperto), non la data contabile.
· Scartata: data della riga contabile.
· Perché: una fattura tardiva spostata a novembre deve restare classificabile mentre ottobre è chiuso (AC-12).

**DL-019 — Registro: numero per anno, prima riga di registro poi fotografia.** `ir.sequence` con intervalli annuali:
EL-AAAA-MM-NNN con NNN progressivo nell'anno (non nel mese). La riga di registro nasce prima della fotografia, che le
appartiene. Le run già calcolate prima del rilascio entrano nel registro al primo ricalcolo; le versioni non entrano
nel registro. Riporta in bozza dell'ultima versione approvata di una discendenza: torna di riferimento la revisione
approvata precedente.
· Scartata: contatore mensile (servirebbero intervalli di date mensili creati a mano).
· Perché: il numero resta unico e leggibile; l'ordine nel mese si legge dalla data.

**DL-020 — Drill-down della matrice da filiale: tolto il consiglio «attiva quell'azienda».** Con la chiusura dato
d'azienda (DL-003) chi legge una cella ha già attiva la sua azienda; il ramo del messaggio diventa irraggiungibile ed
è rimosso; i due test TS-008 che lo provavano sono sostituiti da un test di accesso negato dalla filiale.
· Scartata: lasciare il ramo morto.
· Perché: un messaggio che non può più comparire è codice da mantenere senza effetto.

### Dopo ronin (giro 1, 20/12/2026)

**DL-021 — RN-001 accolta: la chiusura CdG non blocca la contabilità generale.** Quando la contabilità elimina o
ricrea le righe analitiche di un mese chiuso del Consuntivo (Reimposta a bozza, cambio di distribuzione analitica),
la riga originale resta nel mese chiuso, staccata dalla riga contabile (`cmc_reversal_id`), e nel primo mese aperto
nasce la sua riga di storno (importo opposto, stessa classificazione, `cmc_competence_date` = data originale). Le
righe nuove ricreate dalla contabilità entrano nel primo mese aperto per DL-008. Restano rifiutate le modifiche
dirette dei campi di costo e l'eliminazione delle righe senza riga contabile (fogli ore, costi a mano).
· Scartata: blocco dichiarato con messaggio «chiedi al Controller».
· Perché: la spec (FS-0105 §12) lascia il blocco della generale al core e al Contabile; un blocco CdG sulla fattura
fermerebbe chi non ha il diritto di riaprire. Lo storno è il gemello di DL-008: ottobre resta com'era, la correzione si
vede a novembre con la sua competenza.

**DL-022 — RN-002 accolta in parte: la fotografia include le misure.** Oltre ai costi per centro × natura, la
fotografia salva le quantità delle misure della versione dell'elaborazione nell'intervallo (driver × centro);
«input cambiati» segnala anche una misura cambiata (`cmc_measures_changed`). Capacità, tariffe e funzioni di costo
restano fuori fino al lotto C e la nota di rilascio lo dice; le elaborazioni senza intervallo non fotografano.
· Scartata: solo dichiarare il limite.
· Perché: il passo 3 della spec (cascata con i m²) è il caso tipico di input non di costo; le misure sono un solo
modello con chiave regolare, quindi stanno nello stesso hook generico.

**DL-023 — RN-003 accolta: un periodo chiuso non cambia mese, versione né azienda.** `date`, `version_id`,
`company_id` di un periodo chiuso si rifiutano in scrittura; si cambiano solo dopo la riapertura.
· Scartata: affidarsi al readonly della vista.
· Perché: il Controller ha il diritto di scrittura e una RPC sposta la chiusura senza storico.

**DL-024 — SIMPLIFY accolto: un solo segno «superata» per le versioni.** `cmc_job_costing.cmc_superseded` diventa
un campo collegato al `superseded` di `cmc_base` (stessa colonna di verità, migrazione che porta i valori esistenti);
il re-baseline usa la discendenza di `cmc_base`. 
· Scartata: tenere i due segni.
· Perché: divergono già (bozza del re-baseline: la base riporta B0 di riferimento, la EVM la nasconde).

**Domanda lasciata a Giulia (non bloccante)**: soglia dei «Non classificati» sul netto (costo e suo rimborso si
annullano) o sulla somma dei valori assoluti delle righe.

**DL-025 — L'Analista legge i periodi di controllo.** Menu Periodi di controllo visibile all'Analista (sola lettura,
senza Chiudi/Riapri/Genera), spostato da Configurazione ad Analisi accanto al Registro delle elaborazioni, come la matrice di FS-0111 §3 («Versioni, periodi: Analista L»).
· Scartata: menu solo per il Controller (com'era dopo il view-dev).
· Perché: l'Analista deve sapere quali mesi sono chiusi prima di calcolare; rilievo T5 dell'UX test.

**DL-026 — Rilievi di testo dell'UX test.** Registro: la colonna Metodo mostra il nome del modello nella lingua di chi
legge (`method_label`), `method` resta memorizzato per il raggruppamento. Periodi: la colonna mostra «febbraio 2026 —
Consuntivo» al posto della data «1 feb»; «Genera periodi» notifica quanti mesi ha creato (o che non c'era niente da
creare). Il messaggio di accesso negato in inglese era una chiamata RPC senza lingua nel contesto: la traduzione c'è.
· Scartata: lasciare i rilievi a un lotto successivo.
· Perché: sono schermate nuove di questo lotto, costo minimo.

**DL-027 — Patch di versione sui 14 moduli con le sole regole cambiate.** cmc_abb, cmc_abc, cmc_budget,
cmc_direct_costing, cmc_fin_analysis, cmc_full_costing, cmc_joint_costs, cmc_kpi, cmc_process_costing,
cmc_profitability, cmc_scenario, cmc_standard_cost, cmc_target_lcc, cmc_tdabc: +1 sull'ultima cifra.
· Scartata: lasciare la versione (le regole si ricaricano comunque con `-u`).
· Perché: chi rilascia legge le versioni per sapere cosa è cambiato; regole di sicurezza diverse sono un cambiamento.

### Dopo ronin (giro 2, 21/12/2026)

**DL-028 — RN-004 accolta in parte: chi non può riaprire legge «chiedi al Controller».** Il blocco del mese chiuso
colpisce anche le righe analitiche senza riga contabile che il core riscrive da solo (ore dei centri di lavoro di
mrp_account, movimenti di stock_account): l'operatore di produzione o il magazziniere ricevono ora «chiedi a un
Controller di riaprirlo», non «riaprilo». Il rimedio pieno (differenza nel primo mese aperto, come DL-008/021, con la
riga staccata dai legami `wc_analytic_account_line_ids`/`analytic_account_line_ids`) è un lotto a parte con la sua
tabella di casi: è la seconda obiezione sullo stesso punto (regola 10), e cambia il comportamento per chi non l'ha
chiesto (regola 22) → domanda a Giulia.
· Scartata: un terzo intervento puntuale su mrp/stock in questo lotto.
· Perché: senza invariante scritto e casi di prova sarebbe la terza toppa sulla stessa superficie.

**DL-029 — RN-005 accolta: lo storno porta la competenza originale.** `cmc_competence_date` dello storno =
competenza della riga se c'è, altrimenti la sua data (una riga già spostata a novembre e stornata a dicembre dice
ancora 15/10).

### Dopo ronin (giro 3, 21/12/2026)

**DL-030 — RN-006 accolta: il messaggio di DL-028 arriva anche quando il core scrive in sudo.** `mrp_account` e
`stock_account` toccano le righe analitiche in `sudo()`: la scelta del messaggio guarda l'utente reale
(`env.user`), non `env.su`; solo il superuser vero (shell, script) legge «riaprilo». Test sul percorso reale:
`cmc_mrp/tests/test_f2_01_closed_period_mrp.py` (operatore MRP che allunga un ordine di lavoro del mese chiuso).
· Scartata: correggere le frasi della nota di rilascio lasciando il messaggio sbagliato.
· Perché: il messaggio era stato scritto proprio per l'operatore; costo di due righe.
