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

## Lotto B (21/12/2026) — FS-0101 / FS-0106

Adottate in autonomia le opzioni raccomandate del piano `docs/plans/2026-12-21-fase2-01-lotto-B.md` §3 (testo integrale qui sotto). Si sviluppa prima B1 (DL-041).


**DL-031 — Le righe della suite nascono nel gancio del core.** Per la quota non distribuita di una riga di costo
registrata, il motore aggiunge i suoi valori in `account.move.line._prepare_analytic_lines()` (con `move_line_id`
valorizzato e `cmc_origin`), così nascono al Registra, muoiono con «Reimposta in bozza» e con il cambio di
distribuzione, e passano per le guardie di periodo del Lotto A (DL-008, DL-021).
· Alternativa: scrivere la destinazione nella `analytic_distribution` della riga contabile (modelli di distribuzione
o scrittura sul registrato); oppure un modello di righe CdG separato.
· Perché: la spec vuole che la classificazione non tocchi il documento contabile (§8) e mostri l'origine; i 22
motori leggono già `account.analytic.line`; nel gancio il ciclo di vita è quello del core, senza sincronizzazioni.

**DL-032 — Distribuzione della riga = AS-IS; le regole lavorano solo sul residuo.** I modelli di distribuzione core
restano la prima fonte. Quota residua = 100% − la massima percentuale distribuita su un piano radice che contiene
destinazioni (centri CdG, cioè `cmc_center_type` o `cmc_is_period`, o conti del piano Progetti). 60% su C-101 → 40% alle
regole; 100% su un piano «linea di business» → 100% alle regole.
· Alternativa: residuo per piano (un centro per ogni piano scoperto).
· Perché: AC-01 e AC-03 coi loro numeri; un piano facoltativo non deve togliere il centro.

**DL-033 — Mappatura datata per azienda, il campo sul conto diventa una facciata.** Nuovo `cmc.account.mapping`
(azienda, conto, esito, natura o motivo, dal/al, stato proposta/confermata, approvazione). `account.account.
cmc_cost_element_id` diventa calcolato (mappatura valida oggi per `env.company`) con inverse che chiude la mappatura
aperta e ne crea una dal primo giorno aperto. Migrazione: per ogni conto mappato, una mappatura confermata per ogni
azienda del conto, dal 01/01/2000.
· Alternativa: tenere il campo globale e aggiungere solo la validità.
· Perché: in v19 `account.account` è condiviso fra aziende (commento in `account_account.py:6`); validità ed esclusioni
sono per azienda; la facciata tiene vivi vista e test esistenti (`test_classification.py:21`).

**DL-034 — La coda dei non classificati diventa una coda di righe contabili.** `cmc.unclassified.item`: una riga per
(riga contabile, motivo), con importo residuo, età, assegnatario. Il controllo bloccante della chiusura (DL-013) legge
questa coda. L'elenco di oggi (righe analitiche senza comportamento) resta, rinominato «Righe di costo senza
comportamento», non bloccante finché FS-0102 (Lotto E) non deriva il comportamento dalla natura.
· Alternativa: due controlli bloccanti (coda + senza comportamento).
· Perché: AC-07/AC-09 della spec (una forzatura senza natura né comportamento svuota la coda); il Lotto A non è
rilasciato, quindi nessun utente vede cambiare il blocco. Si riscrivono le fixture di `test_f2_01_period_close.py`
(AC-04 FS-0105). Resta aperta la domanda del Lotto A a Giulia (soglia sul netto o sui valori assoluti).

**DL-035 — Motore attivo solo dove c'è una mappatura.** `res.company.cmc_mapping_count` (scritto da create/write/
unlink delle mappature, come DL-017) + impostazione «Classifica alla registrazione» (default sì, spec §6). Senza
mappature il gancio esce dopo una lettura in cache.
· Alternativa: motore sempre attivo (ogni riga di costo di ogni azienda in coda «Conto non mappato»).
· Perché: costo zero e nessun cambiamento per le aziende (e i 3.309 metodi di test della suite, contati il 21/12) che non hanno configurato il
CdG sulla generale.

**DL-036 — Esclusione: decide la mappatura, vince sulla distribuzione, vale solo approvata.** Righe senza
distribuzione su conto escluso e approvato: nessuna riga analitica, nessuna coda. Righe distribuite su conto escluso:
le righe del core nascono ma sono marcate `cmc_excluded` con `cmc_exclusion_reason` (scritte in sudo dopo la create,
come i gemelli MRP). Esclusione non approvata = conto non mappato (coda «Conto non mappato»; nella completezza
«esclusione da approvare»). Approvare riclassifica subito le righe di quel conto nei mesi aperti.
· Alternativa: la distribuzione vince sull'esclusione; approvazione efficace solo alla prossima riclassifica.
· Perché: spec §2 («la natura sempre dalla mappatura oppure l'esclusione»); AC-06 FS-0101 vuole il conto fuori dalla
completezza e dentro gli esclusi subito dopo l'approvazione, senza doppio conteggio coda + esclusi.

**DL-037 — Forzatura di destinazione solo sul residuo, motivo obbligatorio, storico.** La forzatura di FS-0106 sceglie
la destinazione della quota non distribuita (riga in coda o assegnata da regola); la distribuzione scritta sul
documento la cambia il Contabile sul documento. `cmc.manual.classification` guadagna `reason`, `forced_destination`,
`active` + chi/quando ha annullato; l'indice unico diventa parziale `WHERE active`. Motivo obbligatorio per le
forzature dal wizard; la modifica in linea degli attributi di una riga già in analitica (comportamento, diretta,
natura) resta com'è, senza motivo obbligatorio.
· Alternativa: motivo obbligatorio anche sulle modifiche in linea.
· Perché: la CdG non riscrive la distribuzione contabile; il motivo dappertutto romperebbe la lista modificabile e una
ventina di test della forzatura persistente senza valore per AC-08.

**DL-038 — Si estende `cmc.classification.rule`, niente modello nuovo.** Campi nuovi: `code`, `rule_type`
(conto / ripartizione fissa; il ponte ore aggiunge «centro del dipendente»), `destination_id`, righe di ripartizione,
`journal_id`, `product_id`, `label`, `date_from/date_to`, statistiche. Instradamento = prima regola per priorità *con
destinazione* che combacia; la compilazione degli attributi resta quella di oggi (prima regola che combacia). Il
prefisso accetta una lista come nel core («6310, 6311»); niente intervallo da/a. `code` e `date_from` facoltativi nel
DB (regole esistenti), obbligatori nel form. Il criterio «centro» non instrada mai (il residuo non ha centro).
· Alternativa: modello nuovo di «regole di destinazione».
· Perché: una sola tabella con una sola priorità, come chiede AC-12; le regole esistenti restano valide.

**DL-039 — Personale per centro del dipendente: peso = retribuzione mensile della versione alla data.** Tipo
`employee` in `cmc_hr_timesheet`: la scrittura si ripartisce sui centri `hr.employee.cmc_center_id` in proporzione a
`hr.version.wage` della versione valida alla data della scrittura (dipendenti attivi dell'azienda). La quota dei
dipendenti senza centro va in coda «Dipendente senza centro»; senza nessuna retribuzione, tutto in coda «Nessun costo
dei dipendenti». Chiude le domande 1-2 di FS-0106 §15 (costo, campo esistente).
· Alternativa: peso sulle ore registrate del mese; centro dal conto analitico predefinito.
· Perché: le ore mescolano classificazione e localizzazione (lo dice la spec); il campo c'è già.

**DL-040 — Cespiti: AS-IS dalla distribuzione del cespite, ponte solo per il motivo.** Con `account_asset` Enterprise
la distribuzione del cespite arriva sulle scritture d'ammortamento: nessun tipo di regola «per cespite». Un ponte
`cmc_account_asset` (auto_install su `cmc_account` + `account_asset`, ~30 righe) manda in coda con «Cespite senza
centro: {cespite}» le righe d'ammortamento di un cespite senza distribuzione. La scrittura riepilogativa per conto
(da studio esterno) si ripartisce con una regola a percentuale fissa.
· Alternativa: tipo di regola «per cespite» che legge il registro.
· Perché: il core fa già il lavoro; OCA non verificabile qui.

**DL-041 — Lotto diviso: B1 (Must + riclassificazione) e B2 (competenza + ponte cespiti).** B1: FS-0101 intero,
FS-0106 RF-INT-001/002/003/004/005/007/022. B2: RF-INT-006 (AC-14) e RF-INT-008 (AC-05), Should.
· Alternativa: un solo lotto.
· Perché: la riclassificazione serve ad AC-11 FS-0101 e all'approvazione delle esclusioni, quindi sta in B1; B2 è
indipendente e porta un modulo nuovo (guida d'installazione, regola 29).

**DL-042 — Competenza mensile nel gancio, solo analitica.** `cmc_accrual_date_from/to` sulla riga contabile (scheda
«Controllo di gestione», gruppo CdG); in `_prepare_analytic_lines` ogni valore (del core e della suite) si divide in
quote mensili uguali, resto sull'ultimo mese, datate al primo del mese (il primo mese alla data della registrazione).
Se la riga ha `deferred_start_date` Enterprise la suite non spalma. «Rinviati per competenza» = righe datate oltre il
periodo di righe contabili del periodo.
· Alternativa: riga unica e spalmatura solo in lettura.
· Perché: tutti i motori leggono la data della riga; AC-14 si verifica con un filtro di date.

**DL-043 — Nature: si estende `cmc.cost.element`; piano di partenza a richiesta.** Etichetta a schermo «Natura»,
modello invariato (49 file lo leggono). Classe economica, diretta/indiretta, configurazioni e costo di prodotto/
periodo facoltativi nel DB e obbligatori nel form. Il piano di partenza (~25 nature su 9 classi, codici `N.MAT.01`…)
si carica con il pulsante «Carica il piano di partenza» per l'azienda attiva, non all'aggiornamento. «Proponi
mappatura» usa la tabella dei prefissi l10n_it e, fuori dall'Italia, il tipo di conto; cerca le nature per codice
nell'azienda.
· Alternativa: 25 nature condivise caricate all'installazione/aggiornamento.
· Perché: all'aggiornamento ogni azienda si troverebbe 25 nature nuove in lista (regola 22).

**DL-044 — Configurazioni di costo = quattro booleani; conferma esplicita per «di periodo» nell'industriale.**
`cmc_in_prime_cost`, `cmc_in_industrial_cost`, `cmc_in_full_cost`, `cmc_in_economic_cost`, `cmc_cost_timing`
(prodotto/periodo), `cmc_industrial_period_confirmed`. Natura figurativa → solo economico-tecnico e di periodo, forzati
in create/write. Natura di ricavo → campi nascosti e svuotati.
· Alternativa: Many2many verso un'anagrafica delle configurazioni.
· Perché: le quattro configurazioni sono fisse nella dottrina; l'uso nei motori resta al doc 02.

**DL-045 — Eccezioni di controllabilità per centro di responsabilità, solo nei report di responsabilità.**
`cmc.controllability.exception` (centro di responsabilità, natura, controllabile). Le applica
`_cmc_responsibility_summary` per ogni centro di responsabilità; `_cmc_cost_groups(controllable=)` e la vista SQL
`cmc.center.cost.report` restano al flag della natura (sono per centro di costo, non per responsabilità).
· Alternativa: eccezioni per centro di costo.
· Perché: RF-BAS-004/016 e AC-08 parlano di centro di responsabilità; un centro può stare in più centri di
responsabilità (`test_wp01_responsibility.py:114`).

**DL-046 — Totali della classificazione in un lettore, prospetto nel Lotto C.** `account.move.line.
_cmc_classification_totals(company, date_from, date_to)` → totale costi CoGe, classificati, sostituiti, esclusi per
motivo, in coda, rinviati, differenza; provato con AC-15, AC-06 (FS-0106) e AC-14. Il prospetto e il controllo
bloccante «non quadra» restano a FS-0110 (Lotto C). Correttivo minimo alla riconciliazione esistente: «Neutrali» esclude
le righe contabili che hanno righe della suite.
· Alternativa: riscrivere ora la riconciliazione.
· Perché: è FS-0110 (DL-001); senza il correttivo, appena un'azienda mappa i conti la riconciliazione conterebbe due
volte la stessa riga.

**DL-047 — Chi fa cosa fino al Lotto D (estende DL-002).** Analista (`group_cmc_user`) fa da Contabile: crea e
propone mappature, lavora la coda, forza con motivo, lancia l'anteprima e la completezza. Controller
(`group_cmc_manager`): nature, regole, approvazione delle esclusioni, «Applica» della riclassificazione, eccezioni di
controllabilità.
· Alternativa: tutto al Controller.
· Perché: la spec dà la mappatura al Contabile e l'anteprima all'Analista; approvare e applicare restano al Controller.

**DL-048 — Ricavi e cruscotto fuori dal Lotto B.** Le regole instradano solo i residui dei conti di costo
(`EXPENSE_TYPES`); i ricavi prendono la natura dalla mappatura sulle righe distribuite (l'instradamento dei ricavi è
FS-0108). Il cruscotto non cambia: l'avviso della coda arriva con i controlli del Lotto C.
· Alternativa: avviso della coda subito nel cruscotto.
· Perché: il tetto di query AD-004/F4 (`cmc_suite/tests/test_dashboard_perf.py`, 54) resta intatto; E3 (un ricavo non è
mai costo) resta vero per costruzione.

---


**DL-049 — Precisazioni al contratto del Lotto B1 (dal test-writer, 21/12).** Adottate così:
- «Primo giorno aperto» = giorno dopo l'ultimo periodo chiuso del Consuntivo dell'azienda; senza periodi chiusi,
  01/01/2000 per le proposte di «Proponi mappatura», oggi per la nuova mappatura creata dalla facciata
  `account.account.cmc_cost_element_id` (la vecchia chiude al giorno prima).
- Il vincolo di unicità della mappatura solleva `ValidationError` con il testo della spec prima dell'indice unico.
- `%(total)s` delle percentuali formattato senza decimali inutili («90%»).
- Wizard di completezza: righe e totale calcolati alla creazione; `action_map()` apre `cmc.account.mapping` con
  `default_account_id`.
- `_cmc_classification_totals`: chiave `replaced` separata da `excluded`.
- Regole di tipo `employee` e `split` contano come «con destinazione» (DL-038).
- La forzatura resta dell'utente che la crea (nessun sudo che cambi `create_uid`).
· Scartata: tornare al pianificatore per riscrivere il §4.
· Perché: sono chiarimenti compatibili con il piano, fissati dai test.

**DL-050 — Delta di sviluppo del Lotto B1 accettati (model-dev, 21/12).** `_cmc_destination_shares()` in batch al posto
di `_cmc_destination_share()`; nessuna sentinella `CMC_GATE` (sudo con `# why`); l'Analista crea forzature
(`cmc.manual.classification` 1,1,1,0, DL-047); il forzamento vince su «conto non mappato» (AC-09); la sovrapposizione delle
regole si controlla solo fra regole con destinazione; il contatore `cmc_mapping_count` (mappature attive e confermate)
spegne il motore senza query (DL-035), tenuto da create/write/unlink e dalla migrazione. Limiti dichiarati: il motivo
«centro chiuso» non è attivo; `PROPOSAL_PREFIXES` di «Proponi mappatura» presuppone il piano dei conti italiano; i nomi
delle nature del piano di partenza non si traducono. Due test di budget di query misuravano il primo accesso a cache
fredda contro la cache calda: aggiunto un riscaldamento (come TestFinEngine), il confronto resta sul volume.
· Scartata: alzare i budget.
· Perché: con la cache calda i conteggi coincidono a 2 e 22 nature, a 1 e 31 righe.

**DL-051 — Viste del Lotto B1: limiti accettati (view-dev, 21/12).** Pulsanti della coda (Forza, Proponi mappatura,
Crea regola) come azioni con contesto precompilato, senza metodi nuovi; «Crea regola» solo per il Controller (regole in
sola lettura all'Analista). «Carica il piano di partenza» nella lista delle nature (metodo di modello). Il wizard di
completezza mostra il mese in cui si apre (nessun ricalcolo al cambio data); la coda non ha un filtro «vecchie» (solo
evidenziate) né la soglia a schermo. La lista delle nature apre il form (prima era modificabile in riga).
· Scartata: aggiungere ora campi e metodi al modello per questi tre punti.
· Perché: non sono criteri di accettazione della spec; si rivedono dopo l'UX test.

**DL-052 — Invariante «mese effettivo di una riga contabile» (ronin RN-007, 21/12; terza obiezione sul mese chiuso,
regola 10: invariante + casi, niente toppa locale).** Per azienda e versione Consuntivo, il mese effettivo di una riga
contabile è:
1. il mese di competenza delle sue righe analitiche (`cmc_competence_date` o `date`, DL-029) o della sua voce di coda, se
   ne ha;
2. altrimenti il mese della sua data, se aperto;
3. altrimenti il primo mese aperto successivo (DL-008).

Un'unica funzione lo calcola, in batch, e la usano coda, forzatura, ricostruzione delle righe della suite, anteprima e
applicazione della riclassifica, e il controllo di copertura delle mappature. Una forzatura o una riclassifica che
cambierebbe un mese chiuso resta rifiutata (DL-016/028).

| Caso | Atteso |
|---|---|
| Riga del 28/10, ottobre chiuso, tutta in coda | voce al 01/11; la forzatura è accettata; riga della suite con competenza novembre; coda vuota; novembre si chiude |
| Stessa riga, 60% distribuito dal core | le righe del core vanno a novembre (Lotto A); la forzatura sui 400,00 residui crea la riga; coda vuota |
| Riga tardiva + mappatura dal 01/11 + riclassifica di novembre | la riga entra nell'anteprima e viene classificata in novembre |
| Riga tardiva + nuova regola + riclassifica di novembre | idem |
| Riga di ottobre classificata prima della chiusura | mese effettivo ottobre: forzatura e riclassifica rifiutate o escluse; la riclassifica di novembre non la tocca |
| Riga di novembre normale | invariata (comportamento B1) |
· Scartata: correggere solo `_cmc_period_keys` della forzatura.
· Perché: quattro funzioni davano quattro risposte diverse; la terza toppa sullo stesso punto non chiude il caso.

**DL-053 — La forzatura rifiuta un centro di sola sintesi (ronin RN-008).** Stesso controllo della regola
(«centro non di raggruppamento», FS-0106 §11), sia al salvataggio sia con un dominio sul campo del wizard.
· Scartata: ammettere la forzatura su un padre.
· Perché: la spec lo vieta «al salvataggio e alla classificazione»; i lettori della suite non ridistribuiscono il costo del padre ai figli.

**DL-054 — Precisazioni a DL-052/053 (dai test, 21/12).**
1. Caso 2 con fattura da 1.000,00 (60% distribuito, 400,00 residui).
2. Mappature e regole si scelgono sulla «data di riferimento» della riga: la sua data se il mese è aperto, altrimenti il
   primo giorno del mese effettivo. Vale sempre: per le righe non tardive coincide con la data.
3. Una mappatura che copre un mese chiuso resta rifiutata (DL-023); la riga tardiva si copre con una mappatura dal primo
   mese aperto.
4. Il controllo di completezza conta la riga nel suo mese effettivo.
5. RN-008: il rifiuto sta nel modello (create/write della forzatura, stesso messaggio della regola); il wizard ha in più un
   dominio statico sui centri senza figli.
· Scartata: applicare la data di riferimento solo alle righe tardive.
· Perché: una regola in più per lo stesso concetto riaprirebbe RN-007.

**DL-055 — Esito dell'UX test del Lotto B1 (21/12).** Corretti nel lotto: pulsante «Carica il piano di partenza»
(TypeError), «Totale non mappato» che escludeva le proposte, titoli tecnici dei due modelli, nomi delle nature del piano
tradotti, «Proponi» che dice quante proposte ha creato. Decisi senza codice:
- la voce di coda senza assegnatari configurati resta non assegnata (filtro «Non assegnate»): ripiegare su chi registra
  manderebbe la voce a un contabile che non vede il menu del controllo di gestione;
- l'Analista raggiunge la mappatura dalla coda e dal controllo di completezza, non dal menu Configurazione (DL-025);
- proposte su piani dei conti non italiani poco affidabili: restano proposte da confermare (DL-050);
- date-picker che si apre da solo nella riclassifica e campo «Impegno» senza valore nel form natura: difetti estetici,
  registrati come limiti.
· Scartata: assegnare la coda a chi registra; aprire Configurazione all'Analista.
· Perché: un avviso va a chi può agire (regola oca-python «un gruppo è una promessa di capacità»); la Configurazione resta del Controller.

**DL-056 — Precisazioni allo sviluppo di DL-052 (21/12).** La funzione unica è `account.move.line._cmc_effective_months()`
(batch multi-azienda; zero query senza mesi chiusi). Il punto 1 dell'invariante legge la `date` delle righe analitiche,
non `cmc_competence_date`: il Lotto A sposta già la `date` delle righe tardive al primo mese aperto e lascia la competenza
alla data originale. Anche i totali di classificazione passano dalla funzione. Il riparto del personale pesa i dipendenti
alla data della riga contabile, non a quella di riferimento.
· Scartata: competenza come chiave del mese effettivo.
· Perché: con la competenza la riga tardiva tornerebbe in ottobre chiuso (caso 2 della tabella).

**DL-057 — Esito della revisione di sicurezza del Lotto B1 (21/12).** Da correggere nel lotto:
- W1: la facciata `account.account.cmc_cost_element_id` ha `groups="cmc_base.group_cmc_user"`; l'inverse rifiuta chi non è
  Analista o Controller e non tocca mai un'esclusione (la si cambia dalla mappatura).
- W2: i contesti del motore (`cmc_gl_outcomes`, `cmc_gl_posting`, `cmc_gl_memo`) diventano sentinelle oggetto di modulo,
  come `CMC_GATE`/`CMC_AUTO`: un valore arrivato dal client non apre la guardia.
- W3: la riclassifica controlla che l'azienda sia fra quelle dell'utente prima del sudo; `preview_done` lo scrive solo il
  server; all'applicazione il diff si ricalcola e deve coincidere con l'anteprima, altrimenti si chiede di rifarla.
- W4: `date_to` entra nei campi protetti dei mesi chiusi; cambiare le date di un'esclusione ne toglie l'approvazione.
- W5: le mappature hanno la regola `company_id in company_ids`, non `parent_of` (il motore legge l'azienda esatta);
  `action_approve` controlla l'azienda prima del sudo.
- W6: la regola «dipendenti» mette in coda una sola voce aggregata «dipendenti senza centro (N)», senza nomi né quote per
  persona.
- I1: statistiche della regola solo per gli utenti CdG e per le aziende dell'utente; righe di ripartizione leggibili solo
  agli utenti CdG.
- I2: `check_company` su destinazione della forzatura e centro della classificazione manuale.
- I4: l'assegnatario «contabile» della coda si sceglie fra gli utenti CdG (una voce va a chi la può vedere).
- Ogni `sudo()` ha il suo `# why` accanto.
Accettato: I5, la cancellazione di righe del motore da parte del contabile, che vengono ricreate dal giro successivo.
· Scartata: dichiarare W1-W5 come limiti.
· Perché: sono aggiramenti di ruoli e aziende su dati di controllo, e la correzione è piccola.

**DL-058 — Il mese chiuso è una fotografia anche per la coda; ogni modifica successiva va al primo mese aperto (ronin
RN-009/010, 21/12).** Quarta obiezione sul mese chiuso: l'invariante di DL-052 si estende a chi scrive, con la stessa
regola che DL-021 applica alle righe analitiche.
1. Una voce di coda con data in un mese chiuso non si modifica e non si cancella più: resta come fotografia del mese.
2. Se la ricostruzione di una riga cambia il suo residuo, la differenza va al primo mese aperto, come voce a sé con il
   suo segno («differenza su chiusura di <mese>»). Si risolve lì con forzatura, mappatura o riclassifica.
3. Il punto 1 dell'invariante diventa: il mese effettivo di una riga per una scrittura nuova è il primo mese aperto a
   partire dal mese della sua prima traccia (righe analitiche o voce di coda) o, se non ne ha, dalla sua data. I lettori
   di un mese chiuso leggono la fotografia; quelli di un mese aperto la fotografia più le differenze.
4. L'approvazione di un'esclusione ricostruisce le righe con la funzione unica (`_cmc_window_lines`), non per data.
5. `button_draft` che cancella le voci di una riga tocca solo quelle dei mesi aperti; per i mesi chiusi vale il punto 2.

| Caso | Atteso |
|---|---|
| 7. Riga tardiva del 28/10 (ottobre chiuso), esclusione dal 01/11 approvata | la voce di novembre sparisce senza riclassifica; completezza e totali di novembre in pari; novembre si chiude |
| 8. Residuo 400 al 01/11, novembre chiuso con tolleranza, distribuzione portata al 50% | la voce da 400 di novembre resta; a dicembre nasce una voce da +100; forzandola, dicembre torna in pari; novembre invariato |
| 9. Stesso caso con distribuzione portata al 100% | la voce da 400 di novembre resta; a dicembre una voce da -400 che pareggia; i totali di dicembre sono in pari |
| 10. Reset in bozza della fattura dopo la chiusura di novembre | la voce di novembre resta; a dicembre lo storno della voce; nessun residuo |
· Scartata: vietare la chiusura con la coda non vuota (toglierebbe la soglia di tolleranza della spec) oppure una toppa
  locale in `_cmc_sync_queue`.
· Perché: è la stessa regola delle righe analitiche (DL-021) e chiude la classe di difetti invece del caso. Se arriva una
  quinta obiezione sul mese chiuso, la proposta di ronin è un unico registro dei mesi chiusi, da quotare a parte.

**DL-059 — SIMPLIFY di ronin: un solo percorso di calcolo per completezza e totali.** `_cmc_completeness` e
`_cmc_classification_totals` tengono un solo ramo, che passa dalla funzione unica, invece di due rami (con o senza mesi
chiusi). Il budget di query resta il vincolo: se il ramo unico supera un budget, si tiene la scorciatoia senza mesi
chiusi, dimostrando con un test che i due rami danno lo stesso risultato.
· Scartata: tenere due rappresentazioni dello stesso calcolo senza un test che le confronti.
· Perché: RN-007 era nato da due rappresentazioni dello stesso calcolo.

**DL-060 — Precisazioni ai test di DL-057/058 (21/12).**
1. W6 cambia il contratto: il test B1 che voleva il nome del dipendente nella voce di coda si aggiorna (solo
   quell'asserzione, con il riferimento a DL-057).
2. I4 con un dominio sugli utenti CdG, non con un vincolo: una configurazione salvata prima resta leggibile e i test
   esistenti non cambiano; la scelta a schermo propone solo chi vede la coda.
3. Caso 10: dopo `button_draft` la fotografia del mese chiuso vale per la coda; `gl_total` e classificato leggono le righe
   registrate, come oggi.
4. Caso 8: la forzatura della differenza a dicembre crea la riga netta (-100), non il residuo pieno.
5. W3: con un diff diverso dall'anteprima, Applica si rifiuta con un messaggio che chiede di rifare l'anteprima.
· Scartata: un vincolo su `cmc_queue_accountant_id`.
· Perché: romperebbe configurazioni già salvate senza proteggere dati: la voce la vede comunque chi ha la coda.

**DL-061 — Esito dello sviluppo di DL-057..060 (21/12).** Il mese di una riga ha due viste in `_cmc_effective_months`:
quella di chi legge (`home=True`, il mese della prima traccia) e quella di chi scrive (il primo mese aperto da lì). Una riga
non tardiva di un mese chiuso resta nel suo mese anche per chi scrive: la forzatura resta rifiutata (DL-052 caso 5), e solo
la differenza della sua coda va al primo mese aperto. Le voci dei mesi chiusi sono immutabili per il motore, senza
una guardia sul modello. «Dipendenti senza centro» è una voce aggregata con il conteggio fra parentesi.
· Scartata: portare anche le righe non tardive al primo mese aperto (riscriverebbe DL-052 caso 5).
· Perché: la riga di un mese chiuso si cambia riaprendo il mese (DL-028).
Aperto per ronin: il mese di casa di una riga dipende dalle sue tracce (rischio se spariscono tutte) e completezza/totali
leggono le righe invece di aggregare (costo da misurare su volume).

**DL-062 — Il mese di casa di una riga contabile è memorizzato (ronin RN-011, CONSOLIDA, 21/12; quinta obiezione sul
mese chiuso).** Un campo `cmc_month` (data, primo giorno del mese) su `account.move.line`, indicizzato, scritto dal
motore alla registrazione: il primo mese aperto per il Consuntivo dell'azienda a partire dal mese della data. È
immutabile finché il suo mese è chiuso; si ricalcola solo quando la registrazione torna in bozza e viene registrata di
nuovo. La migrazione lo riempie dal valore attuale (`home=True`) per le righe registrate di costo e ricavo.
`_cmc_effective_months` diventa la lettura del campo: per chi scrive, il mese di casa se aperto, altrimenti il primo mese
aperto. Completezza, totali e diff della riclassifica tornano a `_read_group` su `cmc_month`: niente più giro all'indietro
sui mesi chiusi né due viste del mese (DL-061 superata).
Scenari che devono restare verdi: A (riga tardiva senza tracce: chiudere novembre non sposta la riga a dicembre); B
(ridistribuzione al 100% dopo la chiusura: novembre invariato, dicembre in pari); casi 1-10 di DL-052/058; budget di query
dei lettori costante al crescere dei mesi chiusi.
· Scartata: una sesta correzione al calcolo dalle tracce; oppure rimandare il campo a una corsia separata.
· Perché: il difetto è nella forma del dato. Il campo costa circa 6-7 ore, chiude RN-011 e il costo di lettura (0,56 s con 7
  mesi chiusi su 24.000 righe, stimato circa 12 s a regime), e B1 non è ancora rilasciato. È scritto solo alla
  registrazione, nessun cron (regola dei record caldi).

**DL-063 — Cancello di chiusura con le differenze negative (ronin RN-012).** Il non classificato di un mese è la somma,
riga per riga, della parte positiva del saldo netto delle sue voci: `Σ max(0, Σ voci della riga)`. Una voce negativa
(«differenza su chiusura», DL-058) è una correzione, non un non classificato: non blocca la chiusura e non compensa le
voci di altre righe. La forzatura di una voce negativa è rifiutata con un messaggio che lo spiega.
· Scartata: il valore assoluto per voce, perché bloccherebbe un mese per una voce che nessuno può risolvere.
· Perché: nello scenario 2 di ronin, -400 su una riga e +400 su un'altra davano 0 e chiudevano il mese con 400 non classificati.

**DL-064 — Regola «dipendenti»: o tutti hanno un centro, o la quota va in coda intera (ronin RN-013).** Se anche un solo
dipendente pesato non ha un centro, la riga non si ripartisce: tutta la quota della regola va in coda come una voce
«Dipendenti senza centro (N)», con l'importo della riga e non con quello delle persone. Si sblocca assegnando il centro ai
dipendenti, oppure con una forzatura.
· Scartata: la voce aggregata della sola parte non ripartita, perché con una persona sola rivela la sua quota di stipendio.
· Perché: non espone dati personali, e un riparto parziale nasconderebbe una configurazione incompleta.

**DL-065 — Precisazioni a DL-062/064 (dai test, 21/12).**
1. `cmc_month` si scrive sulle righe di costo e di ricavo di tutte le aziende, con il motore acceso o spento: senza mesi
   chiusi è il mese della data, senza query in più. Così chi accende il motore più tardi trova lo storico già pronto. Le
   righe di bilancio restano vuote.
2. DL-064: va in coda la quota della regola (il residuo non distribuito dal core), non la riga intera.
3. I tre test W6 che si aspettano un riparto parziale si aggiornano a DL-064, con il riferimento nel commento.
· Scartata: scrivere `cmc_month` solo con il motore acceso.
· Perché: accendere il motore dopo mesi chiusi richiederebbe un riempimento a parte.

**DL-066 — Le righe della suite nate dal motore non sono classificazioni manuali (ronin RN-014, 21/12).** Il motore crea
le sue righe (regola, ripartizione, dipendenti) sotto la sentinella `CMC_AUTO`, e non nasce nessun record
`cmc.manual.classification` per loro. Rimettere in bozza e registrare di nuovo un documento dopo la chiusura del suo mese
torna a funzionare per il contabile. Le forzature restano classificazioni manuali.
· Scartata: allentare la guardia del periodo sulla classificazione manuale.
· Perché: il difetto è nel segno «manuale» dato a una riga del motore, non nella guardia.

**DL-067 — Un solo riempimento di `cmc_month`, all'installazione e all'aggiornamento (ronin RN-015).** La stessa
funzione serve al `post_init_hook` di cmc_account e alla migrazione 19.0.1.10.0. Regola: il mese della prima traccia
(righe analitiche o voce di coda) se è più avanti del mese della data, cioè una riga tardiva; altrimenti il mese della
data, anche se è chiuso. Una riga senza tracce non viene mai spostata: il riempimento non cambia la fotografia di un mese
chiuso. Nessun database con mesi chiusi del Lotto A è stato rilasciato (9e240b3 è solo locale), quindi il caso «tardiva
senza tracce» nello storico non esiste.
· Scartata: copiare `home=True` (spostava le righe senza tracce) oppure dedurre la tardività da `create_date`.
· Perché: è la stessa regola di DL-062 senza indovinare. Lo storico vero non ha righe tardive senza tracce.

**DL-068 — La forzatura rifiuta ogni voce datata in un mese chiuso (ronin RN-016).** Il wizard rifiuta la voce di un mese
chiuso, positiva o negativa, con lo stesso messaggio della riga normale. Il controllo vale anche quando il wizard si apre
da una riga contabile senza voce: la voce si ricava dalla riga. Una voce congelata si lavora solo riaprendo il mese
(DL-028); le correzioni successive arrivano al primo mese aperto (DL-058).
· Scartata: accettare la forzatura e applicarla alla riapertura del mese.
· Perché: una forzatura che non fa niente fa credere all'Analista di aver mandato il costo a un centro.

**DL-069 — Precisazioni a DL-066/068 (dai test, 21/12).**
1. Una riga forzata rimessa in bozza e registrata dopo la chiusura del suo mese: la registrazione riesce, la fotografia
   del mese chiuso resta ferma, la forzatura resta attiva e non viene riscritta, la riga rinasce nel primo mese aperto
   sulla destinazione forzata, e il primo mese aperto è in pari.
2. Con il suo mese chiuso, `cmc_month` resta quello di prima anche se la data cambia (DL-062: immutabile); si ricalcola
   solo con il mese aperto.
3. Il wizard aperto da una riga contabile lavora sulla voce aperta della riga: se è negativa vale il rifiuto di DL-063.
· Scartata: riscrivere la forzatura sul mese nuovo.
· Perché: la forzatura è un atto dell'Analista con la sua data, e la guardia del mese chiuso la protegge.

**DL-070 — Riregistrare con numeri diversi una riga di un mese di controllo chiuso si rifiuta (ronin RN-017, 21/12).** Alla
registrazione, una riga di costo o ricavo il cui `cmc_month` è chiuso non può cambiare saldo, conto o azienda rispetto a
prima della bozza. Il messaggio è quello di DL-028: chiedere a un Controller di riaprire il mese. La stessa riga con gli
stessi numeri si riregistra (DL-066), anche con la data spostata (DL-069). I numeri di prima si leggono dalle righe
analitiche della fotografia (DL-021) o dalla voce di coda congelata.
· Scartata: una quinta regola di calcolo sul saldo vivo; oppure il ridisegno «fotografia salvata alla chiusura» dentro
  questo lotto.
· Perché: regola 10 di Carlo. Alla terza obiezione sullo stesso invariante non si mette un'altra toppa: si applica la regola
  già scritta (un mese chiuso si cambia riaprendolo), e il ridisegno va proposto a parte, con invariante, tabella e tempo.
  La guardia colpisce solo chi cambia i numeri di una fattura di un mese che il controllo di gestione ha già chiuso:
  il caso va nella guida (regola 22).

**DL-071 — Installare cmc_account dove cmc_base ha già chiuso dei mesi (ronin RN-018): caso dichiarato.** Con cmc_base da
solo, una riga rimessa in bozza e riregistrata dopo la chiusura ha le righe analitiche originali staccate (DL-021), e il
riempimento di DL-067 la porterebbe al primo mese aperto. La guida di installazione conta prima del `-i` le righe
staccate (`cmc_reversal_id` valorizzato); se ce ne sono, si riapre il mese prima di installare cmc_account.
· Scartata: un collegamento persistente fra la riga staccata e la sua riga contabile, in cmc_base.
· Perché: nessuna installazione con cmc_base da solo e mesi chiusi è stata rilasciata. Il collegamento rientra nel
  ridisegno proposto con DL-070.

**DL-072 — Precisazioni a DL-070 (dai test, 21/12).** Il controllo del mese chiuso alla riregistrazione si fa in una lettura
per documento (`_cmc_check_open_many`), non riga per riga: oggi fa due query per riga. Dopo il rifiuto la fattura resta
in bozza e i totali del mese chiuso restano quelli di subito prima (DL-021: il saldo contabile legge solo le righe
registrate). Il cambio di azienda di una riga resta senza test, perché la fixture non ha un caso realistico. Il messaggio
nomina il mese di `cmc_month`.
· Scartata: togliere o dichiarare rosso il test delle query.
· Perché: il costo per riga è un difetto vero sulla superficie che il lotto tocca.

**DL-073 — Sviluppo di DL-070/072 (21/12).** I numeri «di prima» stanno in un campo `cmc_draft_numbers` (Json) che
`button_draft` scrive per le righe con `cmc_month`, nelle aziende con mesi chiusi: dopo il reset le righe analitiche del
mese chiuso sono staccate (DL-021), quindi non direbbero più a quale riga appartenevano. Il controllo alla registrazione
non aggiunge letture; lo spostamento delle righe tardive in cmc_base raggruppa per azienda e mese (da 2 query per riga a
costanti). Il test della riga tardiva rifiutata si aspetta anche lo storno di dicembre nato al reset (DL-058 caso 10):
l'asserzione è corretta dall'orchestratore. Non coperti: una riga cancellata e ricreata in bozza (id nuovo) e una
fattura rimessa in bozza prima dell'aggiornamento (nessun database con mesi chiusi è stato rilasciato).
· Scartata: leggere i numeri di prima dalle righe analitiche staccate.
· Perché: perdono `move_line_id` al reset, quindi il conto e la riga non si ricostruiscono.

**DL-074 — Fine delle toppe sul mese chiuso nel Lotto B1 (ronin RN-019/020, CONSOLIDA, 21/12; regola 10).** L'invariante
«un mese chiuso è una fotografia» ha avuto otto interventi (DL-021, 028, 052, 058, 062, 069, 070, 073). Nel lotto si fa
solo l'ultimo intervento piccolo, poi la modalità si ferma e il ridisegno va a Carlo:
- RN-019, corretto: `button_draft` azzera `cmc_month` delle righe il cui mese è ancora aperto (sotto `CMC_HOME_MONTH`), così
  una fattura in bozza durante la chiusura prende alla registrazione il primo mese aperto. Test «bozza a cavallo della
  chiusura», con numeri uguali e diversi.
- RN-020, dichiarato: annullare una fattura di un mese chiuso, o cancellarne e ricrearne una riga in bozza, cambia il
  saldo contabile letto dal mese chiuso. Il primo mese aperto resta con una differenza che non ha una riga da classificare.
  Misura di ronin: fattura di novembre chiuso da 1.000 annullata → novembre (0, -1.000), dicembre (0, +1.000); riga
  ricreata a 1.500 → novembre (0, -1.000), dicembre (1.500, +1.000). Va nella guida (regola 22) e nella nota di consegna.
- Il ridisegno «fotografia salvata alla chiusura» va fra le domande finali: saldo, classificato, esclusi e coda salvati per
  azienda, mese e conto alla chiusura; i mesi chiusi leggono quella, il primo mese aperto il vivo più le differenze. Prima
  va decisa una scelta funzionale: la differenza di un mese chiuso che non ha una riga contabile (annullamento, riga
  ricreata) come si classifica? Tabella dei casi minima: bozza a cavallo della chiusura (numeri uguali e diversi),
  annullamento, riga ricreata, storno, installazione dopo mesi chiusi (RN-018). Stima dal basso, con una tolleranza
  ampia: 1,5-2,5 giorni.
· Scartata: una nona toppa per l'annullamento e la riga ricreata, oppure il ridisegno senza una decisione funzionale.
· Perché: regola 10. I lotti successivi (B2, C, D, E) leggono i mesi chiusi: farli prima del ridisegno vuol dire rifarli.

**DL-075 — RN-021 dichiarato con RN-020 (ronin giro 7, 21/12).** C'è un altro caso non coperto, simile a RN-020. Una
riga tenuta in un mese chiuso (DL-069), con la classificazione nel primo mese aperto, torna in bozza mentre quel mese
si chiude. La chiusura fotografa una differenza senza riga, e alla registrazione il mese dopo resta con la differenza
opposta. Misura di ronin, con soglia 0: fattura del 15/10 da 1.000 con ottobre chiuso, più una riga da 200; in bozza
durante la chiusura di novembre dà novembre (0, +1.000) e dicembre (200, −1.000). Senza il fix di DL-074 era novembre
(200, 1.200) e dicembre (0, −1.200): il fix migliora il caso, ma non lo elimina. Il caso entra nella tabella del
ridisegno (domanda 1).
· Scartata: una regola che rifiuta la bozza di una fattura con righe di un mese chiuso.
· Perché: regola 10, nessuna toppa ulteriore. Rifiutare la bozza bloccherebbe il contabile anche sugli storni legittimi.

**DL-076 — Ridisegno «fotografia salvata alla chiusura» (domanda 1 del Lotto B1, risposta di Giulia del 21/12: «sì, prima
di B2»).** Il saldo contabile di un mese chiuso non si legge più dal vivo: alla chiusura si salva, per azienda, mese,
conto e data di riferimento, in un modello nuovo `cmc.gl.month.balance` (righe di sistema, nessuna interfaccia).
Le righe analitiche (DL-021) e la coda (DL-058) erano già fotografie; adesso lo è anche il saldo.
- **Invariante.** Un mese chiuso legge la sua fotografia e non cambia più, per qualunque strada passi la contabilità
  (riregistrazione, annullamento, riga cancellata o ricreata, bozza a cavallo della chiusura, storno). Il mese aperto
  legge il vivo (`cmc_month`, DL-062) più le differenze dei mesi chiusi che hanno lui come primo mese aperto. Una
  differenza è il vivo del mese chiuso meno la sua base. La somma di tutti i mesi è sempre il vivo.
- **Tre numeri per riga.**
  - `photo`: quello che il mese chiuso mostra, scritto alla chiusura;
  - `baseline`: da dove si contano le differenze. È uguale a `photo` alla chiusura, poi si aggiorna quando un mese
    successivo si chiude e assorbe le differenze;
  - `carried`: una differenza resa fissa su un mese quando un mese si riapre.
- **Chiusura del mese M.** Il valore è il vivo di M, più `carried` di M, più le differenze dei mesi chiusi che arrivano
  in M. `photo` e `baseline` prendono quel valore. I mesi chiusi le cui differenze sono entrate in M prendono come
  `baseline` il loro vivo più `carried`. Da lì le loro differenze nuove vanno al primo mese aperto dopo.
- **Riapertura del mese M.** Le differenze ancora in sospeso di M, e dei mesi chiusi prima di M che arrivavano nello
  stesso primo mese aperto, diventano `carried` su quel mese, dove stanno già i loro storni analitici e di coda. M
  riceve un `carried` che gli fa leggere ancora la sua fotografia, uguale alle righe analitiche staccate che tiene.
  Dopo, M legge il vivo.
- **Scelta funzionale: come si classifica una differenza senza riga.** Non si classifica di nuovo. È lo specchio di
  quello che il mese chiuso teneva per quella riga: gli storni analitici di DL-021 e le voci di coda di DL-058 nascono
  già nel primo mese aperto. Il saldo del primo mese aperto porta la differenza per conto, con data di riferimento il
  primo giorno del mese, quindi con la mappatura valida in quel giorno. Esempio di ronin: fattura di novembre chiuso da
  1.000 annullata a dicembre. Prima era novembre (0, −1.000) e dicembre (0, +1.000). Adesso è novembre (1.000, 0) e
  dicembre (−1.000, 0): saldo −1.000 e classificato −1.000.
· Scartata: una voce di coda «differenza di mese chiuso» per l'Analista. Conterebbe due volte quello che lo storno ha
  già rimesso. Scartata anche un'altra guardia su annullamento e cancellazione: è la nona toppa, regola 10.
· Perché: è la stessa regola già usata per le righe analitiche e per la coda, estesa al saldo. Una differenza si
  calcola dal vivo e non da un evento, quindi nessuna strada nuova la aggira.

**DL-077 — Cosa toglie il ridisegno di DL-076.**
- Via la guardia di DL-070/072/073, con il campo `cmc_draft_numbers`. Una riga di un mese chiuso si riregistra con
  numeri diversi, e la differenza va al primo mese aperto, con gli storni.
- Restano DL-069 (la riga tiene `cmc_month` del mese chiuso) e DL-074 (alla bozza si libera `cmc_month` di un mese
  aperto): sono la regola dei mesi, non toppe, e la fotografia li rende innocui.
- RN-020 e RN-021 sono chiusi dalla fotografia.
- RN-018 si riduce. All'installazione e all'aggiornamento si fotografano i mesi già chiusi dal vivo
  (`post_init_hook` e migrazione 19.0.1.11.0). Resta dichiarato solo lo scarto che c'era già prima dell'installazione
  fra le righe staccate di `cmc_base` e il saldo.
· Scartata: tenere la guardia come difesa in più. Rifiuterebbe al contabile una correzione che il disegno ormai assorbe.
· Perché: meno sentinelle su `account_move_line.py`, che è il punto caldo indicato dalla valutazione CONSOLIDA di ronin.

**DL-078 — Precisazioni allo sviluppo di DL-076 (21/12).**
1. Alla chiusura `photo` è quello che il mese legge, con le differenze in arrivo. `baseline` è il vivo del mese più
   `carried`, senza quelle differenze. Con `baseline = photo` la catena (test 7) contava due volte la differenza di
   novembre a gennaio.
2. La fotografia si scrive prima del controllo di chiusura, perché `cmc_base.action_close` non ha un punto fra i
   controlli e la scrittura dello stato. Se il controllo rifiuta, la transazione torna indietro e la fotografia con
   lei. `cmc_base` resta intatto.
3. Il lettore legge i periodi chiusi a ogni chiamata, anche dove non c'è niente di chiuso: una query in più, costante,
   pagata per avere lo stesso costo con 0 o N mesi chiusi. In tutto sono 3 query: periodi, vivo e fotografia.
4. Una differenza nulla (4 decimali) non crea righe. Il `domain` di `_cmc_window_balances` può filtrare solo su
   `account_id.*`, perché vale anche sulle righe della fotografia: i chiamanti di oggi lo rispettano.
5. Il modello non ha interfaccia: i CMC lo leggono, nessuno lo scrive dal client, il motore scrive con `sudo`.
· Scartata: aggiungere in `cmc_base` un punto dopo i controlli di chiusura. Toccherebbe il modulo base per un
  ordinamento che il rollback garantisce già.
· Perché: è il diff più piccolo che rispetta l'invariante.

**DL-079 — La differenza di un mese chiuso si classifica con la mappatura del mese chiuso (ronin RN-022, giro 8).** La
differenza arriva nel primo mese aperto. Come data di riferimento, che sceglie la mappatura, ha però il primo giorno
del mese chiuso da cui viene. Il lettore la restituisce con chiave (conto, primo giorno del mese chiuso). Lo stesso vale
per `carried` alla riapertura. Così la differenza è davvero lo specchio dello storno analitico (DL-021), che tiene la
classificazione del mese chiuso. Le righe escluse non hanno storno, e l'esclusione si calcola dal saldo con la stessa
mappatura.
· Scartata: la mappatura del primo giorno del mese aperto, scelta in DL-076. Un conto escluso dal 01/12 rompeva la
  quadratura di dicembre di +1.000 (misura di ronin).
· Scartata anche: la mappatura del giorno esatto di ogni riga. Costa un gruppo per giorno su tutta la storia (RN-024).
  Lo scarto c'è solo se la mappatura cambia a metà di un mese chiuso che poi riceve una differenza: è dichiarato.
· Perché: è la regola dello specchio di DL-076 applicata fino in fondo. Non serviva una nuova domanda funzionale.

**DL-080 — Una riga riregistrata prende il primo mese aperto dalla sua data (ronin RN-023, giro 8). Supera DL-069 §2.**
Alla registrazione `cmc_month` si scrive sempre: è il primo mese aperto a partire dal mese della data, anche per una
riga che prima viveva in un mese chiuso. Il mese chiuso perde la riga dal vivo, e la differenza (lo storno) arriva al
primo mese aperto. La riga vive lì: riclassificazione, approvazione delle esclusioni e forzatura la trovano. Una riga
mai rimessa in bozza resta nel suo mese chiuso (DL-052 caso 5).
· Scartata: allargare `_cmc_window_lines` e i mesi effettivi alle righe di un mese chiuso che alimenta la finestra
  (proposta di ronin). Aggiunge un'altra eccezione ai lettori riga per riga.
· Perché: con la fotografia salvata il mese chiuso non ha più bisogno che la riga resti da lui. Tenerla lì (DL-069) era
  il modo di fotografarla dal vivo.

**DL-081 — Il costo della lettura non cresce con il numero di righe della storia (ronin RN-024, giro 8).** Le differenze
dei mesi chiusi si leggono raggruppate per mese e conto, senza giorno, come chiede DL-079. Alla chiusura si scrive la
`baseline` solo sulle righe dove cambia. Le query restano costanti. Il volume letto cresce con mesi × conti, non con
i giorni.
· Scartata: un saldo incrementale tenuto a ogni evento. Gli eventi sono proprio quello che il ridisegno ha tolto.
· Perché: è la misura di ronin, 23 mesi chiusi con 9.600 gruppi, e lo stesso rimedio serve a DL-079.

**DL-082 — Sviluppo di DL-079/080/081 e una misura corretta (21/12).**
- Il lettore costa 5 query costanti: periodi, vivo per giorno, vivo per mese, fotografia per giorno, fotografia per
  mese. I mesi che alimentano soltanto la finestra si leggono per mese e conto.
- `_cmc_stamp_home_months` non trattiene più le righe nel mese chiuso (DL-080). La riga `carried` ha `day` uguale al
  primo giorno del mese di provenienza, e conta nel mese di arrivo (DL-079).
- L'orchestratore ha corretto il test `test_dl081_feeder_read_does_not_grow_with_days`: conta solo le letture di
  `account_move_line` e di `cmc_gl_month_balance`. Il flush di `_capture_queries` leggeva utenti e partner per il bus,
  in modo diverso fra i due casi: 5 contro 3 righe che non c'entrano con il lettore.
· Scartata: accettare il test rosso o togliere l'asserzione.
· Perché: la misura deve contare il lettore, non il bus.

**DL-083 — Invariante «un mese di riferimento» (ronin RN-025/026, giro 9; regola 10).** RN-025 è la seconda obiezione
sulla stessa giuntura fra chi scrive e chi legge (RN-019/020/021/023). Non si mette una terza toppa: si scrive
l'invariante, la tabella dei casi e un tempo massimo.
- **Invariante.** Riga analitica del motore (regola, forzatura), voce di coda e `cmc_month` di una riga contabile hanno
  lo stesso mese di riferimento: il mese effettivo di `_cmc_effective_months`. Il motore porta la data di riferimento
  negli esiti di `_cmc_classify_gl`. Le righe analitiche di regola e forzatura nascono con quella data, e con
  `cmc_competence_date` uguale alla data della riga quando le due date sono diverse, come lo spostamento di DL-008.
  È un punto solo: `_cmc_suite_line_vals`. Le righe di ripartizione del contabile nascono solo alla registrazione, e
  lì lo spostamento di `cmc_base` le porta già nel mese giusto.
- **Tabella dei casi** (test): evento (registrazione, bozza, annullamento, forzatura, annullamento della forzatura,
  riclassificazione, approvazione dell'esclusione) × mese della data (aperto, chiuso, riaperto dopo una
  riregistrazione). In ogni stato: differenza AC-15 = 0 in ogni mese, I3, e nessun mese chiuso si muove.
- **RN-026.** Alla chiusura i mesi che la alimentano si leggono per mese e conto. Una differenza non nulla si assorbe
  sommandola alla `baseline` della riga (conto, primo giorno del mese chiuso), senza riscrivere le righe per giorno.
- **Tempo massimo.** Se il giro 10 di ronin trova un'altra obiezione su questa giuntura, il lavoro si ferma e va
  dichiarato. Poi si propone la corsia di consolidamento separata: una sola funzione «mese di riferimento» per tutti
  quelli che scrivono.
· Scartata: alla riapertura, riportare `cmc_month` delle righe al mese della data. Sposta il vivo sotto la fotografia
  appena salvata in `carried`.
· Perché: la data di riferimento la calcola già il motore. Usarla dove nasce la riga analitica chiude la famiglia di
  obiezioni in un punto, invece che a ogni evento.

**DL-084 — Sviluppo di DL-083: due precisioni prese nello sviluppo (21/12; le controlla il giro 10 di ronin).**
1. **Assorbimento nelle righe di regola e di forzatura.** Una riga di regola o forzatura assorbe solo quello che tiene
   un mese chiuso (DL-058 caso 8). Una voce di un mese riaperto, datata prima del mese della riga, resta fotografia: si
   compensa con la coda dello stesso motivo e con lo storno, ma non con le righe del motore. Il caso RN-025: la riga
   forzata vale −1.500, dicembre ha lo storno di coda −1.000, novembre tiene la sua voce da 1.000, e i due mesi sono
   in pari.
2. **Esiti esclusi.** Una riga esclusa non compensa la coda: la differenza del saldo si legge già come esclusa, e uno
   storno la conterebbe due volte. Le voci datate prima del mese della riga, di un mese riaperto, si cancellano; quelle
   di un mese chiuso restano. Lo storno di una voce congelata a `button_draft` prende la data più avanti fra il primo
   mese aperto dalla data della voce e il mese effettivo della riga.
· Scartata: la compensazione uniforme di tutte le voci precedenti, come quelle congelate. Rompe RN-025 o DL-058 caso 8.
· Perché: le due letture fanno quadrare la tabella di DL-083 (21 casi) e i casi 8, 9 e 10 di DL-058.

**DL-085 — Tempo massimo di DL-083 raggiunto: RN-027 dichiarato, il consolidamento diventa una corsia separata (ronin giro 10,
CONSOLIDA, 21/12).** RN-025 e RN-026 sono chiusi. Le misure di ronin:
- novembre e dicembre in pari dopo la forzatura e dopo la richiusura;
- chiudere il 23° mese costa 0,06 s e 33 query, contro 0,50 s e 63.

RN-027 è sulla stessa giuntura. Riga di novembre riregistrata a dicembre, novembre riaperto, esclusione del conto
approvata **da dicembre**. La voce di coda del 15/11 viene cancellata (DL-084 §2): novembre +1.000, dicembre −1.000. Il
caso non si ripara annullando l'esclusione. Come dice DL-083, non si mette una toppa.
- **Dichiarato** nella nota di consegna e nella guida (regola 22). Con un mese riaperto che contiene righe riregistrate
  in un mese successivo, non si approvano esclusioni che partono dopo quel mese prima di averlo richiuso. Se succede,
  il Controller vede la differenza nella quadratura del mese. Va corretta prima della chiusura. Per farlo: riaprire,
  rimettere in bozza e registrare di nuovo la fattura.
- **Corsia di consolidamento** (da quotare, prima di B2): una sola funzione «mese di riferimento» per ogni oggetto che
  scrive (riga analitica, voce di coda, `cmc_month`, `carried`). Ogni voce di coda porta il suo mese. Mappata o
  esclusa si decide per mese della voce, non per riga contabile. La tabella dei casi si allarga con il mese da cui parte
  l'esclusione o la regola e con l'annullamento dell'evento. Stima dal basso: 1-1,5 giorni.
· Scartata: una undicesima correzione dentro questa consegna. Lo vieta la regola 10, e lo dice il tempo massimo che
  DL-083 si era dato.
· Perché: la fotografia del saldo regge su ogni strada che ronin ha provato in tre giri, cioè 27 stati più la tabella
  di 21 casi. Resta scoperto un caso stretto, visibile nella quadratura, che chiede tre condizioni insieme.

**DL-086 — Consolidamento «un mese di riferimento» (RN-027; risposta di Giulia del 21/12: «sì, prima di B2»).** Chiude la
famiglia di obiezioni sulla giuntura fra chi scrive e chi legge (RN-019…027) con due regole sole, in un posto solo.
1. **Mese di riferimento di una riga contabile.** Lo calcola una sola funzione, `_cmc_reference_months`: il mese
   effettivo (DL-062/080) e la data di riferimento. La usano tutti quelli che scrivono:
   - il timbro di `cmc_month`;
   - le righe del motore (DL-083);
   - la coda (sync e storni a `button_draft`);
   - la riclassificazione e l'approvazione.

   Le funzioni di oggi (`_cmc_effective_months`, `_cmc_home_months`, `_cmc_skip_closed`, il primo mese aperto
   calcolato in `_cmc_sync_queue` e in `button_draft`) diventano chiamate a quella.
2. **Una voce di coda appartiene al suo mese.** Una voce datata prima del mese di riferimento della sua riga è
   fotografia del suo mese. La regola si decide con la mappatura alla data della voce, non con l'esito della riga
   contabile:
   - **mappatura alla data della voce non esclusa:** la voce resta; nel mese di riferimento nasce il suo specchio
     (compensazione di DL-058, storno). Vale anche quando la riga oggi è esclusa: la differenza del saldo si legge con
     la mappatura del mese della voce (DL-079), quindi non è esclusa;
   - **mappatura alla data della voce esclusa e approvata:** se il mese della voce è aperto, la voce si toglie, perché
     il saldo di quel mese è letto come escluso. Se è chiuso, la voce resta: l'approvazione su un mese chiuso è già
     rifiutata. In tutti e due i casi non c'è specchio.

   Le due eccezioni di DL-084 §2 («un esito escluso salta la compensazione» e «le voci di un mese riaperto si
   cancellano») cadono.
- **Tabella dei casi allargata** (test). Assi:
  - lo stato del mese della data (aperto, chiuso, riaperto dopo una riregistrazione);
  - l'evento (registrazione, bozza, annullamento, forzatura, annullamento della forzatura, riclassificazione,
    approvazione);
  - il mese da cui parte l'esclusione o la regola: il mese della data, oppure il mese dopo;
  - l'annullamento dell'evento: esclusione tolta, forzatura annullata.

  In ogni stato: AC-15 = 0 in ogni mese, I3, e nessun mese chiuso che si muove.
· Scartata: correggere solo DL-084 §2. Sarebbe l'undicesima toppa sulla stessa giuntura.
· Perché: le obiezioni nascevano tutte da chi scrive con un'idea sua del mese. Una funzione e una regola per voce
  tolgono la causa.

**DL-087 — Precisioni a DL-086 dai test (21/12).**
1. **Una voce tolta da un'esclusione la ricrea la ricostruzione della riga.** Il caso: la mappatura alla data della
   voce esclusa, e il mese della voce è aperto. Quando l'esclusione si toglie, la riclassificazione o l'annullamento
   ricostruisce la voce del mese aperto come specchio della differenza di quel mese: stessa chiave di DL-079, data al
   primo giorno del mese. Così il mese torna in pari senza ricordare la voce cancellata.
2. **La prova della funzione unica è leggera.** Il test controlla che la registrazione passi da `_cmc_reference_months`.
   Le altre strade (sync, bozza, riclassificazione, approvazione) le controlla la revisione del codice: nessun calcolo
   del mese fuori da quella funzione. Ronin lo verifica con `grep`.
3. **Da guardare nello sviluppo (x4).** Riregistrazione a 1.200 sotto esclusione su novembre riaperto: novembre legge
   2.200. I3 torna, ma il numero va spiegato o corretto.
· Scartata: ricordare la voce cancellata con un campo, per rimetterla uguale.
· Perché: la ricostruzione dal mese della voce è la stessa regola di DL-086. Un campo sarebbe un altro stato da tenere
  allineato.

**DL-088 — Sviluppo di DL-086/087 (21/12).**
- `_cmc_reference_months` è l'unico calcolo del mese di una riga, set-based: una query per azienda con mesi chiusi,
  nessuna senza. Ha due modi:
  - `restamp`, per il timbro di `cmc_month`;
  - `open_only`, per la sync della coda.

  `_cmc_effective_months` è diventato un involucro. `_cmc_home_months` e `_cmc_skip_closed` sono tolti. `button_draft`
  e `_cmc_sync_queue` non calcolano più il primo mese aperto da soli.
- Le voci di coda si classificano con la mappatura alla loro data (`_cmc_excluded`, `_cmc_mirrored`).
- DL-087 §1 è fatto con `_cmc_restore_gaps`. Guarda solo conti e mesi aperti con `carried` diverso da zero: una query
  se non ce ne sono. Nel mese ricrea come voce di coda la parte del saldo che nessuna voce, nessuna riga analitica e
  nessun esito del motore copre. La voce è datata al primo giorno del mese. Se più righe stanno sullo stesso conto, va
  a quella con l'id più basso.
- DL-087 §3, spiegazione: novembre legge 2.200 per costruzione di DL-076. È 1.200 di vivo più 1.000 di `carried`
  rimasti dalla riapertura, mentre dicembre ha −1.000. Il totale è il vivo, 1.200. Era rotto solo l'annullamento, che
  adesso si ricostruisce.
- L'orchestratore ha corretto un test che si contraddiceva: l'elenco atteso non era in ordine di data.
· Scartata: ricordare la voce cancellata.
· Perché: è la regola di DL-087. Ronin giudica se il riempimento del vuoto è una regola o una toppa.

**DL-089 — Ronin giro 11 (OBIEZIONE): il consolidamento chiude RN-027, ma la giuntura resta aperta. Si ferma la
modalità (regola 10) e si propone il ridisegno a Giulia (21/12).**
- **Chiuso, con i numeri:** RN-027, nelle varianti x1–x4 e y1–y2. La funzione unica `_cmc_reference_months` è
  fatta. Ci sono 360 test di `cmc_account` e le tabelle da 21 e da 36 casi.
- **RN-028, residuo già presente su a803abd.** Si riregistra in un mese riaperto una fattura che vive oltre quel mese.
  Risultato: novembre +1.000, dicembre −1.000, finché qualcuno non riclassifica.
- **RN-029.** `_cmc_restore_gaps` (DL-088) è un tappo sul residuo, non una regola. Toglie ad AC-15 anche le
  differenze vere: una riga analitica di ripartizione cambiata a mano diventa una voce di coda su un'altra fattura.
- **RN-030, già presente.** Accorciare la data di fine di un'esclusione approvata toglie l'approvazione anche ai
  mesi chiusi che copre, e la fotografia del mese chiuso cambia (I1).
- **Cosa c'è sotto.** Il saldo è una fotografia (DL-076). Classificato, esclusi e coda invece si tengono in pari con
  specchi scritti evento per evento (DL-058, 083, 086): ogni strada nuova ne chiede uno. Undici giri di ronin
  e nove obiezioni sulla stessa giuntura lo confermano.
- **Proposta (domanda 1 a Giulia).** Fotografare alla chiusura anche classificato, esclusi e coda per azienda, mese e
  conto, come diceva la prima proposta di DL-074. Un mese chiuso legge tutti e quattro dalla fotografia. Il primo mese
  aperto legge il vivo più le differenze di ognuno dei quattro. AC-15 torna per costruzione, e gli specchi della coda
  (DL-058/083/086) e `_cmc_restore_gaps` si tolgono. Stima dal basso: circa 1 giorno, con la stessa tabella dei casi.
  - Alternativa: tenere il codice di oggi, togliere `_cmc_restore_gaps` perché nasconde le differenze, e dichiarare
    RN-028 e i casi di annullamento x2/x4.
· Scartata: correggere `_cmc_restore_gaps` e chiamarlo anche alla registrazione, come proponeva ronin (0,5-1 giorno).
  Sarebbe il dodicesimo intervento sulla stessa giuntura.
· Perché: regola 10, alla seconda obiezione sullo stesso punto. La causa è che la fotografia c'è per un solo
  componente su quattro.
· Ambiente di test: il contatore degli id delle aziende sul db `cmc_f2_01` era salito oltre 10.000 a forza di giri, e
  82 classi di test della contabilità non partivano più. È stato riportato a 3, le aziende vere. La copia con lo
  stesso valore riproduce l'errore: non è il codice. La causa nel core non è stata indagata.

**DL-090 — Fotografia completa alla chiusura (risposta di Giulia del 21/12: «sì, fotografia completa»). Supera gli specchi
di DL-058/083/086/087/088.**
- **La fotografia.** Alla chiusura di un mese Actual, `cmc.gl.month.balance` salva per azienda, mese, conto e data di
  riferimento tutte le componenti di AC-15: saldo (`photo`), classificato, coda, escluso, con il motivo
  dell'esclusione (sostituito compreso). Le componenti hanno ognuna la sua `baseline` e il suo `carried`.
- **Lettura.** `_cmc_classification_totals`, la completezza e il lettore del saldo seguono la stessa regola:
  - un mese chiuso legge la sua fotografia;
  - un mese aperto legge il vivo, più per ogni componente la differenza (vivo − `baseline` + `carried`) dei mesi
    chiusi che arrivano in lui.
  - AC-15 torna per costruzione in ogni mese, perché ogni componente porta con sé la sua differenza.
- **Il motore torna semplice: tutto è vivo.** Una voce di coda sta sempre nel mese di riferimento della sua riga
  (DL-086 §1). Quando non serve più:
  - in un mese aperto si cancella, come oggi;
  - in un mese chiuso si archivia (`active = False`): la fotografia la ricorda, il vivo no, e la differenza va al
    primo mese aperto.

  Si tolgono la compensazione delle voci congelate (`_cmc_frozen_queue`, `_cmc_net_outcomes`), gli storni di coda a
  `button_draft`, `_cmc_restore_gaps` e la regola per voce di DL-086 §2. Le righe analitiche restano quelle di
  `cmc_base` (DL-021: staccate e stornate), e sono coerenti con la fotografia.
- **RN-030.** Spostare solo la data di fine di un'esclusione approvata non toglie l'approvazione. Una modifica che
  cambia l'esito su un mese chiuso si rifiuta, con il messaggio di DL-028. Il mese chiuso, comunque, legge la sua
  fotografia.
- **Tabella dei casi.** È la stessa (21 + 36 casi), più RN-028: riregistrazione di una fattura in un mese riaperto,
  allo stesso prezzo, a un prezzo nuovo e forzata. I test controllano I1, I2, I3 e i totali per componente. Non
  controllano più l'elenco delle voci.
· Scartata: tenere gli specchi della coda, che chiedono un intervento per ogni strada (9 obiezioni in 11 giri).
  Scartata anche: cancellare le voci dei mesi chiusi, perché si perderebbe il dettaglio di quello che il mese
  conteneva.
· Perché: è la prima proposta di DL-074 completa. Il disegno lo decide la fotografia, non gli eventi.

**DL-091 — Precisione a DL-090 dai test (21/12).** In un mese riaperto, un'esclusione approvata da quel mese vale sul
vivo. Le componenti fissate alla riapertura (`carried`) restano quelle della fotografia.

Esempio:
- La fattura B è di novembre, ma vive a dicembre.
- Novembre viene riaperto, e il conto viene escluso da novembre.
- Novembre resta (saldo 1.000, coda 1.000, escluso 0). È la sua fotografia, e la riga che la portava è a dicembre.
- Dicembre ha saldo 500, escluso 1.500, coda −1.000, differenza 0.

· Scartata: applicare la mappatura di oggi anche ai `carried`. Così un mese riaperto cambierebbe per la sola
  configurazione, che è proprio il difetto di RN-030.
· Perché: il `carried` è la storia fissata alla riapertura. La mappatura cambia solo quello che è vivo.

**DL-092 — Sviluppo di DL-090/091 (21/12).**
- **RN-030.** Se si sposta solo la data di fine di un'esclusione approvata che copre un mese chiuso, l'approvazione
  resta. Se l'esclusione non copre mesi chiusi, l'approvazione cade come prima (DL-057 W4, l'Analista la riapprova).
  Una modifica che cambia l'esito su un mese chiuso si rifiuta (DL-028).
- **Motivo dell'esclusione.** È un attributo della riga di fotografia, non entra nella chiave. Il caso limite: in
  un mese riaperto la mappatura cambia motivo mentre ci sono insieme un `carried` e un escluso vivo. La ripartizione
  per motivo può spostarsi alla chiusura dopo, mentre il totale e AC-15 restano giusti.
- **Migrazione 19.0.1.12.0.** Completa le componenti dei mesi già chiusi, partendo dal vivo; il saldo salvato non si
  tocca.
- **Coda.** Le voci superate di un mese chiuso sono archiviate. L'Analista le trova con il filtro «Archiviate (mesi
  chiusi)».
- **Forzatura.** Il wizard aperto da una riga senza voci rifiuta se il mese salvato della riga è chiuso (DL-068).
· Scartata: tenere sempre l'approvazione quando si sposta la data di fine. Romperebbe la regola W4 di sicurezza
  (DL-057), che vale per le esclusioni su mesi aperti.
· Perché: si protegge solo il mese chiuso, che è l'unico a cui serve.

**DL-093 — Ronin giro 12 (OBIEZIONE, il ridisegno regge): tre guard dentro questa consegna, nessuno specchio nuovo (21/12).**
- **RN-031.** Se un'esclusione copre un mese chiuso, archiviarla, toglierle l'approvazione o riportarla a «proposta» si
  rifiuta, con lo stesso messaggio di DL-028. Il guard di DL-028 vale ora anche per `active`, `state` e i campi
  di approvazione.
- **RN-032.** Le righe di distribuzione analitica del core nascono alla data di riferimento della riga contabile,
  come quelle del motore (DL-083): `_prepare_analytic_lines` passa da `_cmc_reference_months` per la data e per la
  competenza.
- **RN-033.** La chiusura di un mese Actual si rifiuta se AC-15 non torna (differenza ≠ 0 al centesimo). Il messaggio
  dà i conti e gli importi e dice cosa fare: riclassificare il mese, oppure correggere la riga analitica. È il
  pavimento di tutta la famiglia di difetti: una differenza non diventa mai storia senza che qualcuno lo veda.
- **Migrazioni.** Le 19.0.1.11.0 e 19.0.1.12.0 non sono mai state rilasciate (`main` è alla 1.6.1). Si fondono in una
  sola 19.0.1.11.0, che fotografa tutte le componenti, e il modulo torna a 19.0.1.11.0. Va fatto prima del merge,
  perché una migrazione rilasciata resta per sempre.
- **Semplificazione.** Il rimando `_cmc_effective_months` si toglie, e chi lo chiama usa `_cmc_reference_months`.
· Scartata per RN-033: un avviso che non blocca la chiusura. La fotografia renderebbe la differenza storia, mentre
  DL-063 blocca già la chiusura per la soglia della coda.
· Scartata per RN-031: salvare l'esclusione sulle righe. È un nuovo componente da tenere in pari, e il guard costa
  meno.
· Perché: sono scrittori fuori dal disegno. Non sono una terza toppa sullo stesso meccanismo, e la regola 10
  riguarda gli specchi della coda.

## Lotto B2 — competenza mensile (RF-INT-006, AC-14) e ponte cespiti (RF-INT-008, AC-05)

Avvio del 21/12, risposta di Giulia «Sì, parti con B2», sotto il mandato di autonomia.

**DL-094 — Perimetro B2: competenza mensile e ponte cespiti Enterprise; il ponte OCA si dichiara.** Il lotto
copre RF-INT-006 (AC-14) e RF-INT-008 (AC-05) con `account_asset` Enterprise, come da DL-040.
`account_asset_management` OCA 19.0 esiste nel workspace (`oca/account-financial-tools`), ma non sta
nell'`addons_path` della suite. Esclude `account_asset` e chiede `report_xlsx_helper`: per provarlo serve un
secondo db. Il ponte OCA, stimato in mezza giornata con il suo db di prova, va nelle domande aperte.
· Scartata: i due ponti insieme. Raddoppia la prova per un solo cliente di oggi, che usa Enterprise.
· Perché: la suite ha già un ponte Enterprise (`cmc_timesheet_grid`), quindi lo schema è già usato.

**DL-095 — Competenza mensile: due date sulla riga contabile, quote uguali, solo analitica (conferma DL-042).**
- **Campi.** `account.move.line.cmc_accrual_date_from` e `cmc_accrual_date_to`, nella scheda «Controllo di
  gestione» della riga e come colonne facoltative (nascoste) delle righe di fattura.
- **Mesi.** Sono i mesi di calendario toccati dall'intervallo (01/11/2026-31/10/2027 = 12). La quota è uguale per
  ogni mese, senza pesare i giorni, e il resto dell'arrotondamento va sull'ultimo mese (FS-0106 §11).
- **Quali righe si spalmano.** Le righe analitiche classificate: la distribuzione del core, le regole e le
  forzature. La voce di coda e l'esclusione restano intere nel mese di riferimento, perché si spalma solo ciò che
  ha una destinazione.
- **Date delle quote.** La prima quota è alla data di riferimento della riga (`_cmc_reference_months`), le altre al
  primo giorno del loro mese. Le quote dei mesi che vengono prima del mese di riferimento (mesi chiusi, o
  competenza iniziata prima della registrazione) si sommano nel mese di riferimento (FS-0106 §7.2: «primo periodo
  aperto con competenza»).
- **Il mese che riceve la quota.** Un mese successivo la mostra quando i report lo leggono, perché la riga è
  datata lì. AC-14 «all'apertura di dicembre» è un filtro di date.
- **Vincoli.** Le date vanno messe entrambe o nessuna, e `al` non può precedere `dal`.
· Scartata: pesare le quote sui giorni. La spec dice «parti uguali sui mesi».
· Perché: tutti i motori leggono la data della riga analitica (DL-042).

**DL-096 — Competenza della suite e risconti Enterprise si escludono.** Una riga con `deferred_start_date`
Enterprise rifiuta le date di competenza della suite, e il contrario vale lo stesso. Il messaggio dice di usare
una sola delle due. Il controllo c'è solo se il campo Enterprise esiste.
· Scartata: ignorare in silenzio le date della suite (prima idea di DL-042). L'utente le vedrebbe salvate
  senza nessun effetto.
· Perché: le scritture di risconto di Enterprise spalmano già la contabilità generale. Spalmare anche
  l'analitica raddoppierebbe l'effetto.

**DL-097 — AC-15 ha la quinta componente «Rinviati per competenza», viva e fotografata.**
- **Campo.** Nuovo `account.analytic.line.cmc_reference_date`, memorizzato: la data di riferimento della riga
  contabile. Le righe senza competenza lo lasciano vuoto.
- **Calcolo.** Una quota datata in un mese diverso da quello di riferimento vale +importo nel mese di riferimento
  (la quota rinviata) e −importo nel mese della quota (la quota che arriva). Sono due letture raggruppate, quindi
  il numero di query non cresce con i mesi.
- **Fotografia.** `cmc.gl.month.balance` riceve `deferred`, `deferred_baseline` e `deferred_carried`. Si leggono e
  si fotografano come le altre componenti.
- **Totali.** Dai lettori, `deferred` e `difference = gl − classificato − sostituito − esclusi − coda − rinviati`.
- **Numeri di AC-14.** La finestra di novembre dà rinviati 5.500. Quella di dicembre dà −500, e la finestra
  novembre-dicembre 5.000, cioè «i rinviati scendono a 5.000».
- **Versione.** Il modulo resta a 19.0.1.11.0, che non è mai stata rilasciata (DL-093). Le colonne nuove nascono
  a 0 con il `-u`, il valore giusto, perché prima di B2 non c'era competenza. Non serve migrazione.
· Scartata: leggere il classificato per mese di riferimento invece che per data. I report mensili non vedrebbero
  la quota di novembre.
· Perché: la conservazione per mese contabile resta vera, e il rinvio diventa un numero, non una differenza.

**DL-098 — Ponte `cmc_account_asset` (auto_install su `cmc_account` + `account_asset`).** Riguarda la riga di
costo di una scrittura d'ammortamento (`move.asset_id`) di un cespite senza distribuzione analitica. Il suo
residuo non passa alle regole: va in coda con il motivo «Cespite senza centro» e il dettaglio del nome del
cespite (AC-05). Un cespite con distribuzione resta AS-IS, perché il core porta la distribuzione sulla scrittura.
Il modulo nuovo ha la sua guida d'installazione in `cmc_account_asset/doc/` (regola 29).
· Scartata: un tipo di regola «per cespite». Il core fa già il lavoro (DL-040).
· Perché: senza il ponte, la quota del cespite senza centro finirebbe in una regola per conto e verrebbe
  attribuita a indovinare.

**DL-099 — Rischio dichiarato: la competenza della suite e i risconti di fine anno del commercialista.** La
competenza della suite non scrive contabilità generale (FS-0106 §12). Il caso, con la polizza di AC-14:
- il commercialista registra il risconto al 31/12 sullo stesso conto di costo (5.000 in avere) e lo storna
  all'01/01;
- dicembre riceve +500 dalla suite e −5.000 dal risconto, gennaio +5.000 dallo storno più +500 dalla suite;
- l'effetto è doppio.

L'OIC 18 decide che il risconto c'è. La norma non decide su quale conto lo registra lo studio, ed è quello che
serve sapere. Va nelle domande aperte, con la proposta raccomandata: un conto di rettifica dedicato, mappato come
escluso con motivo «Straordinario / neutrale» (correzione di ronin, RN-036).
· Scartata: riconoscere da soli le scritture di risconto. Vorrebbe dire attribuire a indovinare (regola 26).
· Perché: la decisione spetta allo studio del cliente, e il rimedio di configurazione esiste già.

**DL-100 — Precisazioni al contratto B2 (dal test-writer, 21/12).**
- **Chi scrive le date di competenza.** Il Contabile (`account.group_account_invoice`), come dice US-07. Sui due campi
  non ci sono `groups=`. La pagina «Controllo di gestione» della riga resta del gruppo CdG; le colonne nelle righe
  di fattura sono visibili a chi registra fatture. Corregge DL-042, che diceva «gruppo CdG».
- **Competenza che inizia dopo il mese di riferimento** (gennaio-marzo 2027, registrata il 15/11). Le quote sono
  datate al primo del loro mese, e novembre non riceve niente: l'intero importo è «rinviato». La data di
  riferimento vale solo per la quota del mese di riferimento.
- **Licenza del ponte.** `cmc_account_asset` è OPL-1, come l'altro ponte Enterprise `cmc_timesheet_grid`: funziona
  solo sopra Enterprise.
· Scartata: le date solo per il gruppo CdG. Il Contabile, che registra la polizza, non potrebbe indicarne la
  competenza.
· Perché: la user story è del Contabile.

**DL-101 — Ronin giro 13 (OBIEZIONE): tre correzioni dentro la consegna (21/12).**
- **RN-034.** Il caso: un mese successivo che contiene una quota è chiuso, e la riga si riregistra nel mese di
  riferimento riaperto. Lo storno della quota perdeva `cmc_reference_date`, perché il campo è `copy=False` e lo
  storno nasce da `copy_data`. Novembre restava a −500 e non si richiudeva. Ora lo storno porta la data di
  riferimento, con un override di `_cmc_reversal_vals` in `cmc_account`. Il test copre: ott/nov/dic chiusi,
  novembre riaperto, riregistrazione, novembre e gennaio a 0, e novembre si richiude.
- **RN-034 bis.** Cambiare le date di competenza di una riga registrata il cui mese di riferimento è chiuso veniva
  salvato senza effetto. Ora si rifiuta, con il messaggio di DL-028: lo stesso esito che DL-096 scarta.
- **RN-035.** Il ponte decide sulla riga come è stata registrata, non sul cespite di oggi. Una riga d'ammortamento
  (`move.asset_id`) manda in coda «Cespite senza centro» tutto il residuo che la sua distribuzione non copre,
  anche se la distribuzione è parziale. Le regole per conto non lo prendono mai. Dare un centro al cespite dopo
  la registrazione non sposta le quote già registrate: le chiude l'Analista con una forzatura, che porta motivo e
  storico.
- **RN-036.** Correzione del contratto. Le date di competenza si mettono solo dalle colonne facoltative «Competenza
  dal / al» delle righe della fattura o della scrittura: la riga non ha una scheda «Controllo di gestione»
  (corregge DL-095 e DL-100). Su un documento registrato si cambiano rimettendolo in bozza, come ogni altro dato
  della riga nel core. Le etichette e i tre messaggi sono tradotti in `it.po`. Dove si trovano lo dicono il close-out
  e la nota di rilascio (regola 24).
- **Dichiarato, nessun RN.** Se un'esclusione si toglie dopo la registrazione, la riga del core resta intera e non
  viene spalmata. AC-15 torna. La spalmatura arriva con la prossima riregistrazione o riclassificazione della riga.
· Scartata per RN-034: `copy=True` sul campo. Ogni copia di una riga analitica fatta da altri moduli si porterebbe
  dietro la data di riferimento.
· Scartata per RN-035: guardare la distribuzione attuale del cespite. Così si ridecide il passato (I1 di fatto), e
  la regola attribuisce a indovinare.
· Perché: è la seconda volta, dopo RN-005, che un attributo della riga analitica si perde nello storno. Ronin non
  propone ancora la corsia refactor. Se capita una terza volta: un elenco dichiarato dei campi «di contabilità»
  che ogni motore deve copiare.

## Lotto C — prospetto di riconciliazione e controlli di qualità (FS-0110, 21/12)

Base: passaggio del software-architect (AD-141…AD-150), letto dal codice e non misurato su db.

**DL-102 — Perimetro: C1 adesso, il resto al Lotto E.**
- **C1** porta il prospetto (righe A…G, K, la riga di controllo, la sezione ricavi), la riga H dei soli consumi di
  produzione (`cmc_mrp`), la riga L della sola manodopera (`cmc_hr_timesheet`), la riga J come lettura delle righe
  analitiche di natura figurativa, il «vai alle righe», l'esportazione xlsx e il motore dei controlli con 11
  controlli: QC-01, 02, 03, 05 (manodopera), 07, 09 (ore a costo zero), 11, 12, 13, 15, 16.
- **Lotto E** (FS-0107/0108/0109): H completo (consegne, rottami, inventari), QC-04, QC-10, l'instradamento dei
  ricavi con QC-06, il generatore dei figurativi con QC-14, QC-08, il resto di QC-09, le lavorazioni dentro L e
  dentro QC-05.
- **QC-06 resta fuori da C1.** Oggi una fattura di vendita senza distribuzione dà ricavo analitico minore del
  ricavo in contabilità: bloccante come da spec fermerebbe la chiusura di ogni azienda che non distribuisce i
  ricavi. Entra con l'instradamento dei ricavi.
- Criteri coperti in C1: AC-01 (con H da una produzione), 02, 04, 07, 08, 09, 10, 12, 13. Rinviati: AC-03, 05, 06, 11.
· Scartata: QC-06 in C1 come avviso. Un avviso sempre rosso su chi non distribuisce i ricavi insegna a ignorare i
  controlli.
· Perché: le righe e i controlli rinviati dipendono da dati che oggi nessun modulo produce.

**DL-103 — Il motore dei controlli sta in `cmc_base`, con un registro nel codice.**
- `cmc.quality.check._cmc_qc_definitions()` è esteso con `super()` dal modulo che possiede i dati: `cmc_base`
  registra QC-11/12/13, `cmc_account` QC-01/02/03/07/15/16, `cmc_hr_timesheet` QC-05/09. Con un modulo
  disinstallato il suo controllo sparisce, senza dipendenze inverse.
- Il catalogo è per azienda e si crea quando serve (`_cmc_ensure_catalog`): gravità e tolleranza sono
  dell'azienda. Un codice senza definizione si ignora.
- QC-01, QC-05 e QC-13 hanno `locked`: la gravità resta bloccante, altrimenti «Il controllo {codice} è sempre
  bloccante» (AC-12).
· Scartata: tutto in `cmc_account`, che dovrebbe dipendere dai ponti; dati XML `noupdate` globali, che non reggono
  la gravità per azienda.
· Perché: AD-141, AD-142.

**DL-104 — Il prospetto si calcola a ogni apertura, riusando i lettori della fotografia.**
- `cmc.coge.statement` (transient, in `cmc_account`). Il mese chiuso legge B…G dalla fotografia; A si legge dal vivo
  per data; **F = A − `gl_total` del lettore**: positivo nel mese chiuso (AC-09), negativo nel primo mese aperto che
  riceve le differenze dei mesi chiusi (DL-090).
- H, J, L arrivano da un gancio, `_cmc_statement_contributions(company, date_from, date_to)`, esteso da `cmc_mrp`
  (H) e `cmc_hr_timesheet` (L). Le righe analitiche senza conto generale che nessun modulo reclama vanno in una
  riga esplicita «Altre righe analitiche senza contabilità»: niente resta nascosto e niente conta due volte.
- Numero di query costante al crescere di mesi e righe: solo `_read_group`.
· Scartata: un prospetto salvato. DL-090 rende già riproducibile il mese chiuso; una seconda fotografia
  divergerebbe dalla prima.
· Perché: AD-143, AD-144.

**DL-105 — Un solo cancello di chiusura: «controlli bloccanti non superati».**
- Gli esiti si salvano per periodo (`cmc.quality.check.result`): si ricalcolano finché il periodo è aperto, si
  congelano alla chiusura e non si scrivono più. È la «fotografia dei controlli» del §8.3; `check_summary` ne diventa
  la sintesi.
- RN-033 diventa QC-01, DL-063 diventa QC-02. Si tolgono l'override di `_cmc_period_blocking_checks` in
  `cmc_account` e la chiamata diretta a `_cmc_check_balanced`. La valutazione avviene prima di `_cmc_take_photo`, solo
  sull'Actual. Il messaggio è quello del §11: «Il periodo non si può chiudere: {n} controllo bloccante non superato
  ({elenco})».
- La soglia di QC-02 resta `company.cmc_unclassified_threshold`; su QC-02 la tolleranza del controllo non si usa.
· Scartata: tenere RN-033 e DL-063 accanto al motore. Due cancelli sulla stessa regola divergono (regola 10).
· Perché: AD-145, AD-146, AD-147.

**DL-106 — «Vai alle righe» per dominio; vecchio prospetto fuori dal menu; xlsx con intestazione.**
- Ogni riga del prospetto e ogni esito porta `res_model` e `domain`, non un elenco di id. Per un mese chiuso il
  dominio delle righe B…G comprende le voci di coda archiviate.
- `cmc.coge.reconciliation` esce dal menu ma resta, perché il cruscotto lo usa. Si toglie in un lotto successivo,
  con la sua migrazione.
- L'esportazione è un metodo che scrive azienda, periodo e data di estrazione in testa (AC-13), con `xlsxwriter` del
  core.
· Scartata: l'esportazione standard della lista, che non mette l'intestazione.
· Perché: AD-148, AD-149, AD-150.

**DL-107 — Rischio coperto da un test: ricavo escluso con distribuzione.**
Se un conto di ricavo escluso porta anche una distribuzione analitica, quel ricavo non deve contare sia tra i
classificati sia tra gli esclusi. C1 lo copre con un test; se il test è rosso, la correzione entra nel lotto.

**DL-108 — Precisazioni al contratto C1 (dal test-writer, 21/12).**
- **K comprende la riga «Altre righe analitiche senza contabilità»**: K = G + H + J + Altre. Il §5.1 dice
  K = G + H + J; con «Altre» a zero coincidono. Così K resta il totale dell'analitica e niente resta fuori.
- **Forma del prospetto.** Le righe si calcolano con `_cmc_compute_lines()` e non si duplicano a un secondo calcolo.
  B ha una riga per motivo di esclusione. I ricavi usano gli stessi codici (A, B, G, CTRL) con sezione «revenue».
  Gli importi sono positivi.
- **Le esclusioni da approvare restano in D** (sono in coda da DL-036) e si vedono in QC-03, non in B.
- **QC-12 vale per ogni centro con un tipo**, compreso «Finale / comune»: nel ribaltamento i centri finali sono i
  reparti produttivi finali, e hanno una capacità. I centri senza tipo (commesse) non contano.
- **Importi degli esiti.** QC-09 riporta le ore; QC-11, QC-12 e QC-15 il numero dei casi.
- **Chi è rifiutato** nei test dei diritti: un utente interno senza gruppi CdG. Il profilo Contabile è di FS-0111.
- **Test esistenti da aggiornare.** I test che controllano i vecchi messaggi di chiusura (RN-033, «Unclassified»)
  passano al messaggio unico di DL-105.
· Scartata: QC-12 sui soli centri ausiliari e intermedi. Un reparto finale senza capacità non avrebbe avviso.
· Perché: sono le scelte che i 69 test rossi fissano; si registrano prima dello sviluppo.

**DL-109 — Scostamenti dello sviluppo C1 dal contratto (21/12).**
- **Gravità bloccata come controllo in `create`/`write`**, non come `@api.constrains`: un vincolo lascerebbe il
  valore rifiutato nella cache, e il test AC-12 rilegge la gravità dopo il rifiuto.
- **La sezione ricavi ha le righe da A a G più il controllo**, non solo A, B, G e CTRL: senza C, D, E ed F la riga di
  controllo dei ricavi non torna.
- **Tolleranza in percentuale**: si calcola su una base che il controllo dichiara. Nessun controllo di C1 la usa.
- **Versioni**: cmc_base 19.0.1.13.0, cmc_account 19.0.1.12.0 (con la migrazione di DL-107), cmc_hr_timesheet
  19.0.1.8.0, cmc_mrp 19.0.1.6.0. Il test di DL-093 che vietava una migrazione 19.0.1.12.0 ora la attende.
- **DL-107 misurato**: sul db di prova `cmc_f2_01` la migrazione marca 0 righe. Altre copie non misurate.
· Scartata: `@api.constrains` sulla gravità. Il rifiuto deve lasciare il dato com'era.
· Perché: sono le scelte con cui i 69 test sono passati verdi (1463 test dei 4 moduli, 0 errori).

**DL-110 — Ronin giro 14 (OBIEZIONE): due correzioni dentro la consegna (21/12).**
- **RN-037.** Un controllo bloccato (QC-01, QC-05, QC-13) proteggeva solo la gravità: un Controller poteva
  archiviarlo o dargli una tolleranza enorme, e la chiusura avrebbe congelato una differenza AC-15 nella fotografia.
  Prima di C1 RN-033 lo rifiutava sempre. Ora su un controllo bloccato non si possono togliere l'attivo né mettere una
  tolleranza; la valutazione prende i controlli bloccati anche se archiviati e ne ignora la tolleranza. Nella lista
  i due campi sono in sola lettura sulle righe bloccate.
- **RN-038.** DL-107 marcava come esclusi i ricavi, ma nessun percorso li smarcava: archiviare la mappatura o cambiarne
  l'esito e poi riclassificare lasciava il ricavo fuori dai classificati. Ora la riclassificazione considera anche i
  ricavi, solo per l'esclusione (niente coda, niente regole), e solo nei mesi aperti.
- **Migrazione di DL-107.** Legge la mappatura alla data di riferimento della riga, come il codice (DL-086), e non tocca
  le righe dei mesi chiusi (I1). Su 5 copie locali le righe interessate sono 0; le copie dei clienti non sono misurate.
· Scartata per RN-037: togliere la configurazione dei controlli bloccati dalla lista. Il Controller deve vederli e
  sapere perché non si spengono.
· Perché: la garanzia di RN-033 (nessuna differenza AC-15 diventa storia senza che qualcuno la veda) non può dipendere da
  una configurazione.

## Lotto E — FS-0102/0103/0104/0107/0108/0109 e i rinvii di C1 (21/12)

Base: passaggio del software-architect (AD-200…AD-210, `docs/adr/2026-12-fase2-01-lotto-E-AD-200-210.md`), letto dal
codice a 8693be6. Le copie locali non hanno righe di lavorazione, figurativi, funzioni di costo né periodi chiusi: i
rischi di migrazione sono «popolazione non misurata».

**DL-200 — Il lotto E si divide in otto sotto-lotti, uno per commit.**
- E1 anagrafica dei centri e responsabilità (FS-0103) · E2 driver, misure, capacità e QC-08 (FS-0104) · E3
  comportamento e funzione di costo (FS-0102) · E4 consumi di magazzino, riga H completa, QC-04, QC-10 (FS-0108,
  nuovo modulo `cmc_stock`) · E5 lavorazioni come giroconti a somma zero, L e QC-05 generici (FS-0108) · E6 ore,
  completamento e resto di QC-09 (FS-0107) · E7 instradamento dei ricavi e QC-06 (FS-0108/0103) · E8 generatore dei
  figurativi, J e QC-14 (FS-0109).
- Ordine: E1 → E2 → E3 → E4 → E5 → E6 → E7 → E8.
· Scartata: un solo commit per il lotto. Sei specifiche e tre moduli ponte in un diff non si rivedono.
· Perché: ogni sotto-lotto chiude criteri suoi e si prova da solo.

**DL-201 — Il responsabile del centro è il campo del Lotto D.**
- FS-0103 chiede un responsabile obbligatorio sul centro. Il campo è `account.analytic.account.cmc_manager_id` del
  Lotto D (AD-157), che alimenta il perimetro. Il Lotto E non lo definisce e non lo rende obbligatorio: lo farà il
  Lotto D, o il merge.
- Riservati al Lotto D anche i gruppi `group_cmc_direction`, `group_cmc_accountant`, `group_cmc_project_manager` e i
  campi di perimetro. La «misura richiesta al responsabile» di FS-0104 resta al Lotto E.
· Scartata: un campo responsabile del Lotto E. Due campi per la stessa persona divergono.
· Perché: nota di coordinamento della sessione del Lotto D, 21/12.

**DL-202 — E1: scelte del contratto (test-writer, 21/12).** Contratto in `docs/plans/2026-12-21-lotto-E1-contract.md`.
- **Tipologia e livello.** Sul centro `cmc_center_typology` (produttivo, ausiliario, comune, funzionale, misto,
  virtuale), `cmc_center_level` (intermedio, finale), `cmc_cost_destination` (prodotto, periodo),
  `cmc_output_driver_id`, `cmc_date_from` / `cmc_date_to`, `cmc_is_grouping`. `cmc_center_type` e `cmc_is_period`
  restano campi calcolati e memorizzati, scrivibili dai nuovi: i circa 38 file che li leggono non cambiano.
  Corrispondenza: ausiliario → ausiliario/intermedio; intermedio → produttivo/intermedio; finale →
  produttivo/finale/prodotto; `cmc_is_period` → funzionale/finale/periodo.
- **La migrazione non scrive driver e non rilancia i vincoli sui centri vecchi.** Un centro migrato resta senza unità
  di output finché qualcuno non lo modifica.
- **Il codice è unico solo fra i centri con tipologia**: centri vecchi e commesse ne restano fuori.
- **Legami senza data → assegnazione dal 01/01/1900, aperta.** Se la migrazione trova un centro legato a due centri
  di responsabilità, tiene i due legami e scrive un avviso nel log: non sceglie.
- **Il report di responsabilità legge le assegnazioni datate**: un centro conta solo per le righe dentro
  l'assegnazione e il periodo.
- **`cmc_date_from` non è obbligatoria** (le commesse stanno nello stesso modello). Solo `cmc_date_to` muove la coda
  (`closed_center`, solo nei mesi aperti) e QC-13.
- **ACL dei due modelli di configurazione nuovi**: utente in sola lettura (1,0,0,0), responsabile completo, come le
  altre configurazioni di `cmc_base`. Il Lotto D le rimappa al merge.
- **Fuori da E1**: l'analisi per cliente senza conto analitico per cliente (E7); l'avviso alla chiusura di un centro
  ancora puntato da regole; il responsabile del centro (DL-201); l'obbligo del centro di responsabilità sul centro;
  l'allineamento dei nomi fra centro e conto analitico; il rifiuto di una forzatura verso un centro chiuso.
· Scartata: ACL utente 1,1,0,0 sulle configurazioni. Diverge da tutte le altre configurazioni del modulo.
· Perché: sono le scelte che i 70 test rossi fissano.

**DL-203 — E1: scostamenti dello sviluppo dal contratto (21/12).**
- **Nessun savepoint nei `create` dei modelli.** Lo sviluppo ne aveva messo uno nei `create` del centro,
  dell'assegnazione e del tipo di oggetto di costo, perché `assertRaisesRegex` (a differenza di `assertRaises` di Odoo)
  non apre un savepoint e i test rileggevano il record rifiutato. Il savepoint passa nei test
  (`with self.assertRaisesRegex(...), self.env.cr.savepoint():`).
- **Due regole di record in più sull'assegnazione**: il responsabile legge le sue, l'utente tutte, come le eccezioni di
  controllabilità. Al merge col Lotto D si possono togliere senza toccare altro.
- **Messaggio di sovrapposizione**: nomina il centro di responsabilità dell'assegnazione più vecchia.
- **`cmc_account` resta a 19.0.1.12.0**: il cambiamento è solo codice Python, senza migrazione; il test di DL-093 fissa
  quella versione.
- **`closed_center` senza ramo per i mesi chiusi**: i mesi chiusi non si riclassificano (`_cmc_open_lines`) e una riga
  tardiva prende la data del primo mese aperto; il test di I1 lo conferma.
· Scartata: savepoint nel codice di produzione per far passare i test. Costa un savepoint a ogni creazione di un conto
  analitico e cambia il comportamento di chi chiama.
· Perché: il comportamento voluto è quello di `assertRaises`; il test deve proteggersi da sé.

**DL-204 — Ronin su E1 (OBIEZIONE): RN-100 e RN-101 accolte dentro la consegna (21/12).**
- **RN-100.** Un centro con tipologia e senza livello non aveva ruolo (`cmc_center_type` vuoto) e usciva in silenzio
  dalla chiusura, dal mixin delle elaborazioni e dai controlli dei dati. Ora con la tipologia il livello è obbligatorio
  («Indicate whether the center is intermediate or final.»), anche in vista. I centri migrati hanno sempre un livello.
- **RN-101.** Il cron dell'insieme corrente girava all'ora dell'installazione: per quasi tutta la giornata le regole di
  record leggevano le assegnazioni del giorno prima. Ora parte alle 23:05 UTC (00:05 in inverno, 01:05 in estate in
  Italia). Il rimedio robusto, regole costruite sulle assegnazioni datate, va al merge col Lotto D, che possiede le regole.
- Scartate da ronin stesso, dopo verifica: andata e ritorno della migrazione, scrittori vecchi sovrascritti dal compute,
  sovrapposizione dell'assegnazione dal 1900, I1 sui mesi chiusi, `sudo` della guardia di cancellazione.
· Scartata per RN-101: lasciare l'ora del cron al caso e documentarla. Le regole e il report direbbero cose diverse.
· Perché: i due difetti si correggono in poche righe e toccano chiusura e accessi.

**DL-205 — E1: esito della prova a schermo (odoo-ux-tester, 21/12).**
- Prova con un Controller non sviluppatore in italiano: campi del centro, filtri, assegnazioni con sovrapposizione
  rifiutata, tipi di oggetto di costo, passata ostile (doppio salvataggio, ricarica, utente senza gruppi CdG): i flussi
  di E1 funzionano.
- Corretti dentro E1: le voci di `it.po` già tradotte non avevano i riferimenti dei campi nuovi (etichette e valori in
  inglese a schermo); il tipo di oggetto di costo non aveva un nome a schermo (`display_name` dal tipo); l'etichetta
  «Centro di responsabilità superiore».
- **Fuori da E1, al Lotto D** (gruppi): il Controller con il solo gruppo CdG non apre la scheda di nessun centro (errore di
  accesso sui movimenti contabili, dai contatori fatture del core); un utente con il solo gruppo interno legge la lista
  dei centri da URL. Preesistenti. Segnalati alla sessione del Lotto D.
· Scartata: dare a `group_cmc_manager` il gruppo contabile in sola lettura dentro E1. È disegno dei profili, del Lotto D.
· Perché: un gruppo si cambia in un posto solo.

**DL-206 — E2: scelte del contratto (test-writer, 21/12).** Contratto in `docs/plans/2026-12-21-lotto-E2-contract.md`.
- **Le regole dell'inserimento a mano** (nota obbligatoria, quantità ≥ 0, una misura per chiave, misure automatiche
  non modificabili) valgono solo sull'Actual e solo per scritture non `su`. Unicità controllata in Python, senza indice:
  i doppioni storici non sono misurati.
- **Lo storico delle misure sta in un modello suo** (`cmc.measure.quantity.history`), non nel tracciamento della chat:
  la tabella dei fatti è voluminosa e i raccoglitori scrivono a lotti.
- **I raccoglitori aggiornano per chiave** (AD-209). Una misura manuale sulla stessa chiave vince: il raccoglitore non
  la sovrascrive e non la duplica. Le chiavi sparite si cancellano ancora.
- **Usi ammessi del driver**: sei caselle. Il responsabile del driver non è obbligatorio (driver storici).
- **Il riporto delle misure mancanti è facoltativo** (flag dell'azienda, spento): nulla cambia sui db esistenti. Il
  promemoria parte sempre: un'attività per driver × responsabile, sul driver.
- **Chi riceve il promemoria**: il responsabile del driver; poi `cmc_manager_id` del centro, se il campo esiste (Lotto
  D, DL-201); poi il titolare del centro di responsabilità alla data (assegnazioni di E1).
- **Capacità pratica**: calcolata e memorizzata ma modificabile; percentuale pratica = 100 − fermi, così il calcolo
  di oggi non cambia. La migrazione mette le analisi esistenti a «manuale». La capacità effettiva si legge dalle misure
  quando non è data, o con «Raccogli».
- **Messaggio di AC-11** senza unità, col nome del centro. **Import** solo CSV, righe numerate da 1.
- **Scadenza del promemoria**: il quinto giorno lavorativo del mese dopo. L'esempio della spec dice 07/11/2026, che è
  un sabato: si usa 06/11.
- **Fuori da E2**: lo stimolo «prodotti nuovi oltre il 10 % dei ricavi» (E7); i diritti di scrittura del responsabile
  sulle misure dei suoi centri (Lotto D); il comportamento «stock» dentro le fotografie delle elaborazioni; il livello
  di riferimento nei coefficienti a valle (doc 02); l'import xlsx; la stretta delle ACL delle capacità.
· Scartata: storico con `mail.thread` sulla misura. Un messaggio per riga a ogni raccolta riempie la chat e il db.
· Perché: sono le scelte che gli 81 test rossi fissano.

**DL-207 — E2: scostamenti dello sviluppo dal contratto (21/12).**
- **La migrazione 19.0.1.15.0 è un pre-migrate** e toglie i due CHECK SQL della capacità (pratica ≤ teorica, livelli
  limitati): il CHECK scattava all'inserimento, prima del messaggio di AC-09. Il vincolo «livelli ≥ 0» resta in SQL, le
  regole «≤ teorica» passano in Python con i messaggi della spec.
- **I raccoglitori aggiornano le quantità con un solo `UPDATE … FROM (VALUES …)` parametrico** e scrivono lo storico in
  un lotto. Salta gli agganci di `write()` (guardia dei periodi e delle elaborazioni): tocca solo misure automatiche
  Actual di mesi non congelati, e nessun campo memorizzato dipende dalla quantità. Senza, il test del numero di query
  di `cmc_kpi` fallisce (una scrittura ORM per valore distinto).
- **Import**: messaggi in più per quantità non numerica e misura già presente in una riga precedente; controllo
  dell'intestazione; una nota vuota nel file non cancella la nota esistente.
- **Picco**: a parità vince il mese più recente. **Slot con più misure non automatiche**: il raccoglitore non tocca nulla.
- **Test esistenti aggiornati** per la nota obbligatoria: `test_measure_quantity`, `test_f2_01_periods`,
  `test_f2_01_confirm_snapshot` (cmc_base) e `test_cb4_chargeback_relocation`, `test_security_company`
  (cmc_profitability). Il test E2 del numero di query filtra per azienda (residui di misure di altri test sul db).
- **Aperto per il Lotto D**: il gruppo Responsabile non legge i driver, quindi non apre l'attività di promemoria che
  gli arriva. Decisione sui gruppi.
· Scartata: aggiornare le misure con un `write()` per valore. Il costo cresce con i valori distinti e il cruscotto KPI
  ne ha già fissato il limite.
· Perché: il comportamento resta quello del contratto e il numero di query resta costante.

**DL-208 — E2: obiezioni di ronin RN-102 e RN-103 accolte (21/12).**
- **RN-102**: la chiave della misura (azienda, driver, mese, centro, oggetto) era scritta a mano in cinque punti e
  ignorava `activity_id`, che `cmc_abc` aggiunge alla grana. Due attività sullo stesso driver e giorno venivano rifiutate
  a un utente non amministratore, il riporto perdeva l'attività e QC-08 non vedeva la misura mancante di un'attività.
  Rimedio: un solo aggancio per i campi della grana, esteso da `cmc_abc`; test con utente reale.
- **RN-103**: la percentuale pratica e i mesi di picco dell'azienda stavano nei `depends` della capacità: cambiarli in
  Impostazioni riscriveva tutte le analisi, mesi chiusi compresi, e cancellava la % scritta a mano (I1). Rimedio: il
  parametro aziendale è il default alla creazione, non un innesco del ricalcolo.
· Scartata: rimandare al consolidamento. I due difetti toccano l'invariante I1 e la grana ABC già in uso.
· Perché: il rimedio è piccolo e sta nel perimetro di E2.

**DL-209 — E3: scelte del contratto e scostamenti dello sviluppo (22/12).**
- **Comportamento a gradini** = fisso sulla riga analitica; la selezione della riga resta a tre valori.
- **Il comportamento riempie la riga solo se nessuno l'ha già classificata** (regola, ponte o scelta manuale vincono).
  Creare o cambiare un comportamento riclassifica le righe dei mesi aperti che non ne hanno uno; i mesi chiusi restano
  com'erano (I1). L'aggancio sta in `cmc_account`, perché `cmc_base` non vede il motore di classificazione.
- **Funzione di costo**: nasce proposta e non alimenta nulla finché il Controller non l'approva; approvata non si
  modifica, neanche dal Controller; una funzione sostituita serve ancora le date vecchie (AC-11). Un'elaborazione usa la
  funzione valida il primo giorno di ogni mese. L'Analista crea e stima (ACL 1,1,1,0) ma non approva; numero, stato e
  approvazione li scrive solo il codice.
- **Migrazione 19.0.1.16.0**: le funzioni esistenti diventano approvate e valide dal 01/01/1900, così i consumatori di
  oggi non cambiano. Se due funzioni coprono lo stesso centro e natura, la prima resta approvata e le altre tornano
  bozza, con un avviso nel log.
- **Stime**: v con 6 decimali; R² sempre da OLS, mostrato accanto al metodo alto-basso; messaggi senza valuta.
- **Numerazione** delle funzioni globale, come quella delle elaborazioni. `cmc_account` resta 19.0.1.12.0 anche se il
  codice cambia (stesso motivo di DL-203: un test fissa le migrazioni piegate).
- **Nessun savepoint nella `create` del comportamento** (DL-203): il test avvolge le asserzioni.
- Fuori da E3: le ipotesi della funzione passate ai run di budget, costo standard e CVR (solo ABC le riceve); i
  comportamenti precaricati (§6); il CVR che legge anche funzioni bozza o sostituite per gli avvisi di intervallo.
· Scartata: funzioni nuove subito operative, come prima. Un valore stimato andava nei run senza che nessuno l'avesse
  validato, contro FS-0102 §3.
· Perché: è il flusso della spec, e la migrazione tiene fermi i dati esistenti.

**DL-210 — E3: obiezioni di ronin RN-104…RN-106 accolte (22/12).**
- **RN-104**: la data di fine di una funzione approvata si poteva scrivere da RPC, e una funzione approvata o
  sostituita si poteva cancellare. Così si interrompeva l'alimentazione, oppure due funzioni approvate valevano nella
  stessa data. Rimedio: `valid_to` fra i campi che scrive solo il sistema; una funzione non bozza non si cancella.
- **RN-105**: correggere o cancellare un comportamento non toccava le righe dei mesi aperti che aveva già riempito.
  Rimedio: la riga ricorda che il comportamento viene da una dichiarazione. Su modifica e cancellazione quelle righe dei
  mesi aperti si svuotano e si riclassificano. Regole, ponti e scelte manuali non si toccano; i mesi chiusi restano
  com'erano (I1).
- **RN-106**: l'approvazione accettava una validità dentro un mese chiuso, e le letture vive (CVR in consuntivo,
  actual del budget) ricalcolavano i mesi chiusi. Rimedio: la validità deve partire in un mese aperto.
- **Semplificazione**: una sola funzione sceglie la funzione valida (prima quella del centro, poi la generica), usata
  dalla ripartizione, dal costo a una data e dal comportamento. Il CVR la usa anche per gli avvisi di intervallo, così
  non legge più funzioni proposte o sostituite. Corretto il commento sulla cache delle ipotesi, che non si svuota al
  rollback.
· Scartata: lasciare RN-105 come limite noto. Un errore di dichiarazione si correggeva solo riga per riga.
· Perché: le tre falle toccano l'invariante che E3 dichiara (una sola funzione approvata per data, immutabile) e I1.

**DL-211 — E4: consumi di magazzino, riga H, QC-04 e QC-10 (22/12).**
- **Nuovo modulo `cmc_stock`** (AD-200), dipende da `cmc_account` e `stock_account`. La natura di consumo sta sulla
  categoria prodotto (per azienda) e la scrive solo il Controller: senza natura nessuna riga e nessuna anomalia. Le
  rettifiche d'inventario e gli scarti usano la natura d'inventario dell'azienda.
- **Commessa** = conto analitico sul prelievo (`cmc_job_id`), senza dipendere da `project`. Centro e commessa passano
  ai resi.
- **Costo zero**: nessuna riga, solo un'anomalia. Le anomalie stanno in un archivio unico `cmc.operational.anomaly` in
  `cmc_account`, letto da QC-10; E5 aggiunge il suo tipo. L'utente CdG le legge e le archivia come risolte.
- **QC-04** dentro la tolleranza (1% del consumo, base H) = superato con messaggio. Riga H unica per codice anche con
  più contributi (AD-201).
- **Data della riga**: `force_period_date` del core se c'è, altrimenti la data del movimento nel fuso dell'utente.
- **Righe del core** (`project_stock_account`) adottate, non duplicate: il collegamento al movimento si mette alla
  nascita, così una riga di un mese chiuso si sposta al primo mese aperto invece di bloccare il magazziniere (AD-206).
- **Scostamenti**: vincolo d'azienda esplicito sul prelievo (il prelievo non ha `_check_company_auto`); righe create
  senza dipendente per non pagare una ricerca per riga quando `hr_timesheet` è installato.
- QC-04 e QC-10 entrano nel catalogo di un'azienda esistente alla prima valutazione di un periodo.
· Scartata: dipendere da `project` per la commessa. Il cliente che non usa i progetti non avrebbe potuto usare il
  modulo.
· Perché: è la scelta del contratto, e tiene il modulo leggero.

**DL-212 — E4: obiezioni di ronin RN-107…RN-109 accolte (22/12).**
- **RN-107**: una riga del core stimata in un mese poi chiuso veniva riscritta alla convalida, e la guardia del
  periodo bloccava il magazziniere (contro AD-206). Rimedio in `cmc_stock`: una riga di magazzino di un mese chiuso non
  si riscrive né si cancella; la differenza entra come riga nuova nel primo mese aperto. La riga H conta solo i consumi
  registrati (`cmc_stock_source` valorizzato), non le stime del core.
- **RN-108**: una quantità corretta dopo la convalida, o un movimento aggiunto a un trasferimento già fatto, non
  arrivavano alle righe del ponte. Rimedio: il ponte si riallinea anche su quei percorsi, sempre con una riga di
  differenza, mai riscrivendo.
- **RN-109**: (a) un prelievo per centro verso un'ubicazione interna chiedeva il centro e poi non registrava niente: il
  tipo con «prelievo per centro» deve avere una destinazione non valorizzata in magazzino; il tipo «Prelievo interno per
  centro» della spec è precaricato. (b) L'anomalia «centro mancante» porta l'importo del movimento e un'azione
  «Registra di nuovo» che, dopo la correzione della configurazione, registra il consumo e archivia l'anomalia.
- **Fuori da E4, proposta aperta**: una sola politica in `cmc_base` per le righe di sistema nei mesi chiusi (mai
  riscrivere, sempre una differenza nel primo mese aperto). Oggi ogni ponte la risolve da sé: RN-004/RN-006,
  `cmc_mrp` b16c9f3 e ora RN-107. Va quotata come lavoro a parte.
· Scartata: lasciare RN-108 come limite noto. H resterebbe sbagliata senza segnale, e QC-04 la darebbe per buona
  dentro la tolleranza.
· Perché: AD-206 è ciò che E4 certifica, e H è la base di QC-04.

**DL-213 — E5: coppia degli ordini di lavoro e righe del core (22/12).**
- **La riga del core di un centro di lavoro esce dalla base di costo solo quando la coppia la sostituisce**, cioè
  quando il centro di lavoro e l'ordine di produzione hanno entrambi un centro CdG (campo memorizzato
  `cmc_has_pair` sull'ordine di lavoro: senza centro sull'ordine la coppia non nasce, e la riga non deve sparire). Senza centro CdG la riga del core resta nella base di costo come prima, e
  si apre l'anomalia «centro di lavoro senza centro di costo». Così il costo standard di processo e i calcoli di oggi non
  perdono il costo di conversione, e una riga resta in un solo posto.
- La coppia va sul centro dell'ordine di produzione e sul centro del centro di lavoro (gamba di storno con
  comportamento fisso); legata con `cmc_workorder_id`, scritta con la sentinella delle elaborazioni. Un ordine senza
  centro CdG non produce niente.
- La guardia del mese chiuso non vale per le righe del core dei centri di lavoro: il core le riscrive alla modifica
  della durata e le cancella all'annullamento.
- QC-05 e la riga L passano in `cmc_account` e leggono un predicato unico delle gambe di trasferimento
  (`_cmc_transfer_leg_domain`), esteso da `cmc_hr_timesheet` e da `cmc_mrp` (AD-203).
- La fonte delle ore di lavoro (fogli ore / operatori di produzione) è un'impostazione dell'azienda; la valorizzazione
  degli operatori è fuori, è solo enterprise.
- **Test fragili trovati**: `cmc_base` test_cost_analysis e `cmc_full_costing` leggono i costi del mese corrente
  dell'azienda principale e cadono se il db ha consumi veri di oggi (lo ha mostrato una prova a schermo della guida di
  `cmc_stock`). Dati della prova tolti dalla copia; i test restano da isolare, lavoro a parte.
· Scartata: togliere sempre la riga del core dalla base di costo (prima versione). Venti test del costo di processo
  perdevano 30.000 di conversione: è la stessa perdita che avrebbe un cliente con centri di lavoro non configurati.
· Perché: nessun cambio per chi non configura il centro CdG sul centro di lavoro (regola 22).

**DL-214 — E5: l'Analista legge l'ordine di lavoro dell'anomalia (22/12).**
- Lettura (solo lettura) a `cmc_base.group_cmc_user` su `mrp.workorder`, `mrp.production`, `mrp.workcenter`: il
  pulsante «Apri il documento d'origine» di un'anomalia «centro di lavoro senza centro di costo» porta all'ordine di
  lavoro, e chi lavora la coda deve poterlo aprire (come per i trasferimenti in E4, RN-109). Test che agisce come
  Analista: `test_ac03_anomaly_opens_the_work_order`.
- Il centro CdG sul centro di lavoro lo scrive il Controller (`group_cmc_manager`, scrittura su `mrp.workcenter`).
· Scartata: lasciare il collegamento ai soli utenti di Produzione; l'Analista riceverebbe un errore di accesso sul
  pulsante che la coda gli indica.

**DL-215 — E5: la coppia di un ordine di lavoro si decide una volta, non segue i centri di oggi (RN-110, RN-111; 22/12).**
- `cmc_has_pair` non è più calcolato dai centri: lo scrive solo la sincronizzazione quando registra la coppia. Togliere
  o mettere un centro dopo non cambia cosa conta nei mesi passati (I1).
- Ordine di lavoro chiuso senza coppia (centro mancante): la riga del core resta nella base di costo per sempre, anche
  se il centro viene messo dopo; l'anomalia resta in coda e si archivia a mano. Nessuna coppia tardiva.
- Ordine di lavoro con coppia e centro tolto dopo: la variazione di durata va sugli stessi centri delle gambe già
  registrate, in delta (AD-206). Nessun doppio conteggio.
- Riga del core senza coppia in un mese chiuso (durata cambiata dopo): vale la regola di E4 (RN-107). La riga chiusa
  non si riscrive, e la differenza va al primo mese aperto. La guardia del mese chiuso si salta solo per le righe del
  core con coppia, che sono fuori dalla base di costo.
· Scartata: flag calcolato dai centri (prima versione DL-213): sposta i mesi chiusi senza scrivere una riga.
· Scartata: rifiutare il cambio di centro su un centro di lavoro con ordini passati; blocca la configurazione per un
  caso che si gestisce con la regola sopra.
· Rafforza la proposta di DL-212 (regola unica in `cmc_base` per le righe di sistema nei mesi chiusi): fuori da E5.

**DL-216 — E6: scelte sulle ore dei fogli ore (28/12).**
- **Ore spostate da un mese chiuso a uno aperto: non si trasferiscono una seconda volta.** La riga resta segnata
  (`cmc_after_close_month`) e ricorda il mese da cui viene (`cmc_late_origin_month`). Il trasferimento del mese M legge
  una riga segnata solo se M è il suo mese d'origine: vale anche se la riga va in un mese aperto precedente a quello
  chiuso. QC-09 la riporta. Una riga tardiva rimasta nel suo mese rientra se il mese viene riaperto e ricalcolato. Chi vuole contarle in un mese aperto
  registra lì ore nuove. · Scartata: togliere il segno allo spostamento, le stesse ore entrerebbero due volte.
- **Cancellare ore di un mese chiuso resta rifiutato**: sparirebbero senza traccia nel controllo. Si portano a 0, e la
  riga resta segnata. · Scartata: ammettere la cancellazione, come per creazione e modifica.
- **Fonte delle ore = operatori di produzione: il trasferimento dei fogli ore si rifiuta con un messaggio.** Una sola
  fonte per azienda (FS-0108 §11). La valorizzazione degli operatori non c'è (DL-213): lo dice l'aiuto
  dell'impostazione. · Scartata: trasferire comunque, l'impostazione non avrebbe effetto.
- **Centro senza costo del personale: nessuna tariffa proposta, con avviso.** · Scartata: proporre 0, che approvata
  farebbe valere zero le ore del centro.
- **Proposta delle tariffe: una procedura guidata con il mese** (predefinito il primo mese aperto), dall'elenco delle
  tariffe. Il contratto non nominava nessuna azione per l'utente.
- **Il lettore del Budget sta in `cmc_hr_timesheet`**, che ora dipende da `cmc_budget` (nessun ciclo): chi installa i
  fogli ore CdG installa anche il Budget.
- **QC-09 conta una riga in ogni categoria che la riguarda** (senza centro e a costo zero = due volte nel totale delle
  ore anomale): ogni categoria chiede una correzione sua, come da contratto §5.

**DL-217 — E6: il trasferimento registra quali ore ha letto (RN-113, RN-114, RN-115; 28/12).** Sostituisce i primi due
punti di DL-216. Terza obiezione sullo stesso meccanismo: niente altra toppa, si cambia disegno (regola 10).
- **Invariante:** ogni riga di ore è letta da un solo trasferimento eseguito, e ogni differenza fra le ore di oggi e
  quelle lette si vede in QC-09.
- **Come:** una tabella propria, `cmc.labour.transfer.read` (esecuzione, riga, mese, ore, progetto, dipendente), scritta
  al calcolo e tolta all'annullamento. Il trasferimento di un mese legge le righe datate in quel mese che nessun altro
  trasferimento eseguito ha letto. `cmc_late_origin_month` sparisce; `cmc_after_close_month` resta e dice solo quale mese
  aperto riporta la modifica.
- **Tabella dei casi:** ora sbagliata di mese e corretta; riga letta e poi spostata; spostata e mese riaperto; 8 → 4;
  8 → 0; ore convalidate dopo la chiusura; ore registrate fra calcolo e chiusura; attività passata a un altro progetto;
  mese riaperto e ricalcolato.
- **Cancellazione:** rifiutata solo se la riga è stata letta da un trasferimento; le altre (ferie rifiutate, ore
  interne, ore tardive mai lette) si cancellano come in un mese aperto.
- **Installazioni esistenti:** la migrazione ricostruisce le letture dei trasferimenti già eseguiti dai fogli ore del
  mese (nei mesi chiusi nessuno poteva cambiarli, prima di E6).
· Scartata: segnare le righe con il mese d'origine (DL-216): deduce ciò che il trasferimento ha letto, e sbaglia nei due
  sensi.
· Scartata: scrivere la lettura sulla riga del foglio ore: ogni calcolo riscriverebbe i record dei dipendenti.

**DL-218 — E6: seconda lettura di ronin (RN-116, RN-117, RN-118; 28/12).** Tutte accolte, il disegno di DL-217 resta.
- **Migrazione (RN-117):** una riga creata dopo il calcolo del trasferimento non risulta letta; il filtro sul costo zero
  si applica al gruppo dipendente × commessa, come nel calcolo; se le ore ricostruite non tornano con quelle registrate,
  lo scarto si scrive negli avvisi del trasferimento, dove il Controller lo vede. Prima del rilascio: contare sulla copia
  di ogni cliente i trasferimenti con scarto.
- **Righe che perdono la lettura (RN-116):** all'annullamento di un trasferimento, le righe rimaste in un mese chiuso si
  segnano sul primo mese aperto. Una riga passata a un'altra azienda la riporta l'azienda che l'ha trasferita.
- **Impostazioni cambiate dopo la chiusura** (perimetro, uso del progetto, solo convalidate): non spostano né segnalano i
  mesi chiusi (I1). È voluto: «ogni differenza» di DL-217 vale per le modifiche alle ore, non alle impostazioni.
- **Testi (RN-118):** «registrate, modificate o convalidate dopo la chiusura» al posto di «registrate dopo la chiusura»
  (il contratto §5 cambia: la frase era falsa per le ore solo convalidate); «ora X sulle commesse»; ore che cambiano
  insieme quantità e commessa si riportano come passate ad altra commessa.

**DL-219 — E7: un ricavo distribuito su qualunque piano è distribuito; si instrada solo il resto (28/12).**
Quota instradata = 100 − somma delle percentuali della distribuzione, su tutti i piani. Un ricavo al 100% su una campagna
non va al centro di ricavo; al 40%, va il 60%.
· Alternativa scartata: la regola dei costi (DL-032, contano solo i piani con destinazioni), scritta nel contratto §2.
Ogni percentuale è una riga analitica che porta già il ricavo: la parte etichettata entrerebbe due volte nel ricavo del
prospetto, e QC-06, che è bloccante, fermerebbe la chiusura di chi usa le etichette.
· Conseguenza: un ricavo solo etichettato non compare sotto nessun centro di ricavo. Per averli tutti e due si mettono
centro e campagna sulla stessa riga della distribuzione. Due righe al 100% su due piani restano un doppio conteggio
dell'utente: QC-06 lo segnala.
· Sui costi la stessa etichetta conta ancora due volte nel classificato del prospetto (DL-032, precedente a E7): da
decidere a parte, tocca i mesi fotografati.

**DL-220 — E7: QC-06 risponde delle registrazioni del mese (RN-119, RN-120, RN-121; 28/12).**
**Invariante:** l'importo di QC-06 è la somma degli scarti delle registrazioni di ricavo che vivono nel mese e che
l'instradamento governa; ogni euro segnalato ha una riga in elenco e un rimedio normale. Quello che arriva da mesi chiusi
non blocca: il messaggio lo riporta come «non confrontato», e il CTRL del prospetto continua a mostrarlo.

| Caso (FV 12.000, ottobre chiuso senza instradamento, poi acceso) | QC-06 di novembre | QC-06 di dicembre |
|---|---|---|
| FV annullata | superato, −12.000 non confrontati | superato |
| FV riportata a bozza e riconfermata a 13.000 | superato, 1.000 non confrontati | superato |
| FV spostata a dicembre | superato, −12.000 non confrontati | instradata, superato |
| 60% distribuito sulla FV confermata | superato, −7.200 non confrontati | superato |
| Fattura di novembre non instradata (acceso dopo) | bloccante, riga in elenco | superato |
| Ricavo distribuito due volte in novembre | bloccante, riga in elenco | superato |

· Alternativa scartata: differenza fra i totali (contratto §5). Blocca la chiusura senza niente da correggere.
· La decisione congelata vale finché la registrazione vive nel mese chiuso; spostata in un mese aperto si decide di nuovo.
- **RN-120:** quando il core riscrive la distribuzione partendo dalle righe analitiche, la riga instradata diventa
  «distribuzione»: la riclassificazione non la cancella più.
- **RN-121:** su una registrazione che non è una fattura la quantità è 0 (il core mette 1 a ogni riga con prodotto); un
  risconto prende il venditore della fattura di origine; le righe distribuite prima di E7 ricevono dimensioni e quantità
  dalla migrazione, importi e mesi non cambiano. Limite: le quantità del punto cassa registrate con prima nota restano a 0.
- **Scarti opposti nello stesso mese** (un ricavo mancante e uno doppio) non si compensano: se i segni sono diversi,
  l'importo di QC-06 è la somma dei valori assoluti.
- **Righe di costo:** una riga da regola o forzatura spostata a mano spariva alla riclassificazione (100 → 0, provato con
  un test, precedente a E7). La stessa correzione di RN-120 la copre, nei soli mesi aperti.
- **Aggiornamento:** il riempimento sta nella migrazione 19.0.1.12.0 (versione fissata da un test); un db già a quella
  versione non la riesegue e va riempito a mano con `env["account.move.line"]._cmc_fill_revenue_dims()`.

**DL-221 — E7: nella distribuzione c'è solo ciò che ha deciso una persona (RN-122, RN-123, RN-124; 28/12).**
Sostituisce RN-120 di DL-220 (adozione di tutte le righe del motore) e il suo punto «Righe di costo».
**Invariante:** per ogni registrazione, registro = righe distribuite da una persona + righe del motore (regola, forzatura,
instradamento) + coda. La riga del motore modificata a mano diventa «distribuzione», solo quella; le altre restano al
motore. La distribuzione scritta sulla registrazione è la somma, per chiave, delle sole righe distribuite. Alla
riclassificazione il residuo è il registro meno le righe distribuite che esistono, non meno le percentuali arrotondate.

| Caso | Dopo la modifica a mano | Dopo la riclassificazione |
|---|---|---|
| Costo 1.200 su 12 quote da regola su A, una quota spostata su B | B 100 distribuita, A 1.100 da regola | totale 1.200,00 |
| 40% distribuito su COM + 60% da regola su COM, una riga modificata | si sommano per chiave | totale invariato |
| 40 distribuiti su AMM + 60 forzati su COM, modificata la riga AMM | COM resta forzata | annullare la forzatura riporta 60 a regole o coda |
| Ricavo 12.000 in tre righe da 4.000 (33,33% ciascuna) | tre righe distribuite | niente instradato, QC-06 superato |
| Ricavo instradato su VEN, spostato a mano su COM | COM distribuita | 12.000 su COM |
| Quota di novembre modificata, ottobre riaperto | la quota di ottobre resta del motore | totale invariato |
| Riga del motore cancellata a mano | la distribuzione non cambia | il motore la ricrea |

· Alternativa scartata: adottare tutte le righe e sommare per chiave. Le forzature restano senza niente da annullare.
· **Uscita di sicurezza:** se l'invariante non regge su tutta la tabella con i vecchi test verdi, i costi escono da E7 e
tornano com'erano (difetto precedente, da trattare a parte); resta la sola parte dei ricavi.
- **RN-123:** una riga analitica copre la sua registrazione solo se è datata nel mese in cui la registrazione vive, o se è
  una quota di competenza (`cmc_reference_date`). Una registrazione congelata senza centro si segnala se è coperta oltre
  il suo importo.
- **RN-124:** il riempimento non tocca la quantità delle registrazioni che non sono fatture: quelle del punto cassa sono
  vere e non si potrebbero recuperare.
- **DL-221, casi aggiunti (RN-125, RN-126; 28/12):**
  - una riga di costo del motore che una persona lascia senza alcun centro o commessa (solo una campagna, per esempio)
    resta del motore: la riclassificazione la rimette a posto, totale invariato. Per i ricavi vale DL-219: qualunque piano
    conta, quindi la riga si adotta;
  - una quota di competenza divisa in due nelle Righe analitiche tiene la data di riferimento su tutti e due i pezzi:
    nessuno scarto falso in QC-06 né nel differito dei costi.

**DL-222 — E8: un costo della contabilità non prende una natura figurativa (28/12).**
Regole di classificazione, classificazione manuale, forzatura e scrittura diretta della natura su una riga analitica con
conto generale rifiutano una natura figurativa, come già fanno le mappature. Con AD-207 quel costo reale uscirebbe dalla
base costi e resterebbe nella riga G del prospetto, senza che nessuno lo dica.
· Alternativa scartata: considerare figurative solo le righe senza conto generale. Il costo resterebbe nella base, ma la
riga J, che legge per natura, lo conterebbe una seconda volta.
- **Un solo compenso figurativo per persona e periodo** nella stessa azienda: due impostazioni toglierebbero ognuna il
  compenso registrato.
- **Riapertura:** un mese riaperto e richiuso si ricalcola con le impostazioni di oggi. Per fermare un costo figurativo si
  mette la data di fine, non lo si archivia: l'aiuto del campo lo dice.
- **Righe figurative scritte a mano prima di E8:** escono dalla base costi e dai report, restano in J. Nel db di prova sono
  0; da contare sulla copia di ogni cliente prima del rilascio.
- **`N.FIG.03`** arriva alle aziende esistenti premendo di nuovo «Carica piano iniziale» (aggiunge solo i codici mancanti).

**DL-223 — E8: natura figurativa protetta, compenso per mese di controllo, patrimonio netto come in bilancio
(RN-127, RN-128, RN-129; 28/12).**
- **Natura (RN-127):** estende DL-222. Una natura con righe analitiche non si cancella (diventerebbe costo reale nei mesi
  chiusi). Una natura figurativa si rifiuta anche dove decide la natura di consumi, rimanenze, ribaltamenti e
  trasferimenti. Restano ammesse le righe del generatore e quelle a mano senza conto generale né fonte operativa.
- **Compenso registrato (RN-128):** si legge nel mese di controllo, come il costo reale: `cmc_month` per le registrazioni,
  quote per quelle con competenza. Mercato 6.000, 2.000 di ottobre registrati dopo la chiusura: ottobre e novembre danno
  12.000, non 14.000. La persona è il contatto esatto, se non è lei stessa l'azienda: due soci dello stesso contatto
  aziendale non si sommano. Il compenso registrato senza persona sui conti scelti dà un avviso.
- **Patrimonio netto da saldi (RN-129):** conti di patrimonio più il risultato degli esercizi precedenti non ancora chiuso,
  come lo stato patrimoniale di Odoo. Capitale 500.000 e utile 2025 100.000: 2.000,00 al mese, non 1.666,67.
  · Alternativa scartata: i soli conti di patrimonio (contratto §2). Una perdita di 600.000 non si vedrebbe.
  · Saldo zero: interessi 0,00 con avviso (per esempio, un'apertura datata 01/01). Conferma del commercialista: §15.
- **Doppioni:** indice unico su impostazione e data. Due interessi validi nello stesso mese danno un avviso, non un blocco
  (dividere il capitale su più centri è legittimo).
- **Avvisi alla chiusura:** quelli del generatore restano visibili sul periodo, non si perdono.
- **DL-223, compenso registrato: invariante (RN-130; 28/12).** Compenso detratto nel mese = costo reale che quel mese
  mostra per quella persona sui conti scelti, storni compresi. Fonte: registrazioni per mese di controllo e quote, più le
  righe di storno senza registrazione contabile.

| Caso (mercato 6.000, 2.000 registrati al mese, ottobre chiuso) | Reale di novembre | Figurativo di novembre |
|---|---|---|
| Registrazione di ottobre riportata a bozza e riconfermata uguale | 2.000 | 4.000 |
| Riconfermata a 3.000 | 3.000 | 3.000 |
| Riportata a bozza e non riconfermata | 0 | 6.000 |
| Registrata in ritardo, dopo la chiusura | 4.000 | 2.000 |
| Con competenza ottobre-dicembre (6.000), riconfermata uguale | 2.000 | 4.000 |
| Nota di credito di 2.000 su ottobre, datata novembre | 0 | 6.000 |

  Limite: una registrazione mai classificata (in coda) non ha riga di storno; la coda la segnala.
- **RN-131:** anche una riga di magazzino o produzione rifiuta una natura figurativa scritta a mano.
- **RN-132:** «Nature da neutralizzare» si registra e non cambia ancora i totali: la schermata lo dice.
- **RN-133:** i conti del compenso sono solo conti di costo; su un conto di debito il registrato sarebbe sempre 0.

## Lotto D — profili, perimetri, multi-azienda (FS-0111, 21/12)

Base: passaggio del software-architect (AD-151…AD-158), letto dal codice; volumi non misurati su dati veri.

**DL-111 — Perimetro: D1 adesso, D2 dopo.** D1: sei profili, perimetro del Responsabile di centro e del Project
manager, messaggi del §11, blocchi fra aziende, Direzione in sola lettura, test della valuta. AC-01…AC-10 (AC-08 senza
«misura richiesta a lui», che è FS-0104 del Lotto E) e AC-12. D2, subito dopo D1: infragruppo con controparte
(AC-13) e nature di gruppo con la loro impostazione (AC-11).
· Scartata: un solo lotto. D2 tocca la riga analitica e il modello delle nature, non la sicurezza: si prova a parte.
· Perché: D1 è il rischio vero (regole su model core, ACL di 22 moduli); RF-BAS-034 è Could.

**DL-112 — Sei profili sui gruppi esistenti, in tre catene.** Catena principale: Responsabile di centro
(`group_cmc_responsible`) < Direzione CdG (`group_cmc_direction`, nuovo) < Analista (`group_cmc_user`) < Controller
(`group_cmc_manager`). Contabile CdG (`cmc_account.group_cmc_accountant`) e Project manager CdG
(`cmc_hr_timesheet.group_cmc_project_manager`) su catene a parte, così si sommano a un profilo della prima. Nessuno
xmlid cambia; i collegamenti fra gruppi `noupdate` arrivano con un post-migrate.
· Scartata: sei gruppi nuovi. Le ~400 righe ACL che nominano i gruppi di oggi andrebbero riscritte.
· Perché: AD-151; in v19 il campo profilo della scheda utente è una selezione per catena.

**DL-113 — Perimetro calcolato al momento.** Centri: quelli di cui l'utente è responsabile (`cmc_manager_id`, nuovo
sul centro, anticipato da FS-0103), più i centri dei centri di responsabilità di cui è proprietario, più i sottocentri
se l'impostazione dell'azienda lo dice (default sì). Commesse: i progetti di cui è responsabile. Vale il responsabile
di oggi, con tutto lo storico (AC-04). La cache delle regole si svuota quando cambia un dato che lo forma.
· Scartata: un perimetro memorizzato o datato. Lo storico dei responsabili non è richiesto, e un dato memorizzato va
  tenuto allineato.
· Perché: AD-152, AD-157.

**DL-114 — Regole di perimetro anche sulle righe analitiche e sui centri del core.** Riga analitica: (senza centro e
senza commessa) oppure centro nel perimetro; per il PM, lo stesso ramo neutro oppure commessa nel perimetro. Conto
analitico: non è un centro, oppure è nel perimetro. Una riga con due centri si attribuisce al primo, come nel
drill-down (RN-003). Responsabile e PM vedono l'unione dei due perimetri. Il Responsabile vede le righe degli stipendi
una per una, come dice la spec, finché il cliente non risponde (§15).
· Scartata: regole solo sui model della suite. Il link diretto a una riga di VER resterebbe aperto (AC-03).
· Perché: AD-153. Conseguenza, domanda aperta 2: un Responsabile che fa anche il contabile vede in Contabilità solo
  il suo perimetro.

**DL-115 — Per Responsabile e PM, chiuso tutto ciò che non ha una regola.** ACL solo sui model con regola di
perimetro: le 14 di oggi, righe analitiche e centri in lettura, misure manuali in lettura e scrittura, risultati e
registro solo confermati. Gli altri model di risultato restano chiusi finché un lotto non li apre.
· Scartata: aprire tutto in lettura con regole. Un model con ACL e senza regola lascerebbe passare tutto.
· Perché: AD-154.

**DL-116 — Messaggi del §11 dall'errore d'accesso.** Quando fallisce una regola di perimetro CdG, il messaggio dice
«Non hai accesso ai dati del centro {codice}» o «…della commessa {codice}»; altrimenti resta quello del core. Nelle
liste la regola filtra in silenzio. I blocchi fra aziende sono vincoli con «Il centro appartiene a un'altra azienda»
e analoghi, accanto al controllo d'azienda del core.
· Scartata: il messaggio generico del core. AC-03 e AC-08 chiedono il codice del centro.
· Perché: AD-155.

**DL-117 — Direzione e Contabile.** Direzione: lettura su ogni model che l'Analista legge, nessuna modifica; i
pulsanti Calcola e Riporta in bozza sono dell'Analista, Conferma e Riapri del Controller (AC-07). Contabile: la stessa
lettura della Direzione, più la mappatura dei conti (proposta), la coda e le forzature. Da qui DL-047 si chiude:
l'Analista non fa più da Contabile, ma conserva i suoi diritti.
· Scartata: matrice alla lettera per il Contabile (niente misure ed elaborazioni). Servirebbe un secondo gruppo di
  lettura e dividere ~211 ACL fra modello e dati.
· Perché: AD-156; un solo gruppo di lettura.

**DL-118 — Precisazioni al contratto D1 (dal test-writer, 21/12).**
- **AC-10.** Il messaggio è la frase intera «Il centro appartiene a un'altra azienda» e deve uscire prima del controllo
  d'azienda del core, che ha un messaggio suo simile: un frammento corto darebbe un verde falso.
- **La Direzione non ha perimetro.** Vede tutti i centri e tutte le righe della sua azienda: ha una regola propria
  senza limiti sulle righe analitiche e sui conti analitici, perché eredita le regole del Responsabile.
- **La Direzione vede solo le elaborazioni confermate** (§3: «risultati confermati»; AC-07), come il Responsabile, ma
  senza perimetro. Non scrive misure.
- **Il Contabile legge almeno quello che legge la Direzione**, senza perimetro.
- **Commessa di una riga** = `project_id`; il suo codice nei messaggi è il nome del progetto.
- **Un Responsabile che non è PM** non vede le righe con commessa e senza centro: il ramo neutro è «senza centro e
  senza commessa».
- **Pulsanti delle elaborazioni**: Calcola e Riporta in bozza con `groups="cmc_base.group_cmc_user"`; l'Analista
  continua a vederli.
- **Modelli di risultato per il Responsabile**: in D1 si aprono solo registro e fotografie, confermati. Gli altri
  restano chiusi (DL-115).
· Perché: sono le scelte che fissano i 60 test di D1 (57 rossi, 3 verdi di guardia: AC-09, AC-12, cifre della commessa).

**DL-119 — Piano D1 del dev-lead: correzioni e scelte (21/12).**
- **Corregge DL-114.** Un Responsabile che è anche contabile del core vede in Contabilità tutte le righe: il gruppo
  contabile del core ha già una regola «tutto» sulle righe analitiche, e le regole di gruppo si sommano. La domanda
  aperta sul contabile-responsabile decade.
- **Catena dei gruppi.** Direzione implica Responsabile; Analista implica Direzione (non più Responsabile
  direttamente); Contabile implica Direzione; Project manager da solo. La Direzione non implica la contabilità
  analitica del core, che scrive i conti analitici. Migrazione `cmc_base` 19.0.1.14.0 per i gruppi `noupdate`.
- **Ramo neutro unico.** Un campo di ricerca sulla riga analitica («nessun centro» in `cmc_base`, «e nessuna commessa»
  in `cmc_hr_timesheet`), usato da tutte le regole di perimetro: il ramo è identico per costruzione.
- **La Direzione ha una regola «tutto» su righe e conti analitici per ogni operazione**: con la sola lettura,
  l'Analista (che la eredita) non potrebbe più scrivere righe fuori dal perimetro del Responsabile.
- **ACL della Direzione**: copiate dalle letture dell'Analista sui model persistenti, non sui wizard (un wizard leggibile
  renderebbe raggiungibile il suo menu). L'impostazione «sottocentri» sta nella scheda azienda: `cmc_base` non ha una
  pagina d'impostazioni.
- **Rinviato a D2**: le 14 regole di oggi basate sul proprietario del centro di responsabilità (report, budget, KPI)
  non seguono ancora `cmc_manager_id`. Un responsabile di centro che non possiede un centro di responsabilità vede le
  righe del suo centro ma non i suoi report e budget finché D2 non le allinea.
- **Contabile**: crea mappature come oggi (confermate); l'approvazione delle esclusioni resta al Controller.
- **Project manager**: nessuna regola sui centri; vede i nomi dei centri, non i loro importi.
· Scartata: allineare subito le 14 regole. D1 cambia già la sicurezza di 22 moduli; quelle regole si provano con i loro
  report.
· Perché: sono le scelte raccomandate dal piano; il resto del piano è in `d1_plan.md` nello scratchpad della sessione.

**DL-120 — Sviluppo D1: scostamenti e una conseguenza da dichiarare (21/12).**
- **Analista e Direzione vedono tutte le righe analitiche dell'azienda**, comprese le ore dei fogli ore di tutti: è la
  regola «tutto» della Direzione (DL-119), che l'Analista eredita. Prima un Analista con il solo foglio ore «proprie»
  non vedeva le ore degli altri, e il drill-down TS-008 contava righe nascoste. La matrice §3 dà «L» all'Analista e alla
  Direzione sulle righe analitiche della suite, quindi si adotta; il test TS-008 si aggiorna. Si porta nella domanda
  aperta sulla riservatezza delle righe di stipendio (§15).
- **Blocco fra aziende (AC-10) prima della scrittura**, in `create`/`write` della regola e della ripartizione, non come
  vincolo: deve uscire prima del controllo d'azienda del core e lasciare il dato com'era.
- **Migrazioni anche in `cmc_kpi` e `cmc_budget`** (1.4.0): un file di dati ricaricato aggiunge gruppi ma non li toglie,
  quindi sui db aggiornati le regole spostate alla Direzione resterebbero anche sull'Analista.
- **Menu «Controlli dei dati»** riservato all'Analista: la Direzione non lancia procedure guidate.
- **Il perimetro è sulla scheda utente completa**, non sulla finestra rapida di creazione.
· Scartata per le righe: escludere le ore dei fogli ore dalla regola della Direzione. Il costo della manodopera è un
  numero del controllo di gestione e la Direzione deve vederlo.
· Perché: regola 22, chi lavora vede una cosa diversa; lo dice il close-out.

**DL-121 — Ronin giro 15 su D1: tre correzioni (21/12).**
- **RN-039 (messaggio §11 fuori azienda).** Il messaggio «non hai accesso ai dati del centro X» si dà solo quando
  falliscono soltanto regole di perimetro e il record è di un'azienda dell'utente. Se fallisce anche una regola
  globale (multi-azienda), o il record è di un'azienda che l'utente non ha, resta il messaggio del core, che non nomina
  il record. Il codice di un centro di Beta non esce più. La riga di log del core sui rifiuti resta scritta.
- **RN-040 (approvatore dei fogli ore).** Come per il contabile (DL-119): un Responsabile che è anche approvatore dei
  fogli ore o amministratore dei progetti vede tutte le righe dei fogli ore, per le regole del core che si sommano.
  Si accetta in D1, si fissa con un test e si dichiara nel close-out. Va nella domanda aperta sulla riservatezza (§15).
· Scartata: una regola globale che restringa il perimetro a ogni Responsabile non Direzione. Cambierebbe cosa vedono
  gli approvatori nelle app del core (Fogli ore, Progetti) e va decisa con il cliente.
- **RN-041 (wizard leggibili dalla Direzione).** Tolte le letture della Direzione sui model transitori, tranne il
  prospetto di riconciliazione: la Direzione lo apre e lo calcola, perché §3 le dà «L» su «Riconciliazione, controlli»
  e il prospetto non scrive niente. Il calcolo del prospetto non è un'elaborazione di AC-07.
· Perché: RN-039 contraddice AC-09 con una prova; RN-041 è una funzione promessa che la Direzione non poteva usare.

**DL-122 — La Direzione legge i saldi di contabilità generale (21/12).**
Il cancello di lettura della contabilità generale per il CdG (`_cmc_reader_scope`) passa dall'Analista alla Direzione,
che l'Analista eredita. Serve al prospetto di riconciliazione (DL-121), e vale per tutti i lettori: redditività, ricavi,
fotografia del mese. La Direzione resta senza scritture: i model che questi lettori riempiono le danno solo lettura, e
le elaborazioni le chiudono i pulsanti e il controllo di scrittura (AC-07). Il prospetto ha le righe con cancellazione
per la Direzione, perché il ricalcolo le rigenera.
· Scartata: un cancello solo per il prospetto. Due cancelli sulla stessa lettura divergono, e §3 dà «L» alla Direzione
  su tutti i report che ne dipendono.
· Perché: la Direzione legge i numeri del CdG per definizione del profilo.

**DL-123 — Scheda del centro apribile senza diritti di contabilità (21/12).**
Il core di Odoo aggiunge alla scheda di un conto analitico i contatori «Fatture clienti» e «Fatture fornitori», che
leggono i movimenti contabili: un profilo CdG senza diritti di contabilità (Responsabile, Direzione, Analista,
Controller) riceveva un errore d'accesso aprendo un centro. Segnalato dalla prova a schermo del Lotto E; c'era già
prima di D1, ma D1 manda i Responsabili e la Direzione su quella scheda. I due contatori si mostrano solo a chi ha
accesso alla contabilità (`cmc_account`).
· Scartata: dare ai profili CdG la lettura della contabilità. Allargherebbe a tutta la contabilità ciò che il perimetro
  restringe.
· Perché: regola 18, è un difetto vero; si corregge dentro D1 perché D1 rende la scheda raggiungibile ai profili nuovi.

**DL-124 — Lotto D2: nature di gruppo, infragruppo, regole dei report sul perimetro (22/12).**
- **Nature di gruppo (AC-11).** Catalogo `cmc.group.nature` (codice, nome, classe economica) comune a tutte le aziende;
  lo crea il Controller, Analista e Direzione lo leggono, il Responsabile no. Impostazione per azienda («Nature di
  gruppo», spenta di default). Con l'impostazione accesa una natura dell'azienda senza collegamento si rifiuta al
  salvataggio («Collega la natura a una natura di gruppo»); quelle già presenti non si toccano finché non si salvano.
  Il report per natura di gruppo è la tabella pivot delle righe analitiche raggruppata per la natura di gruppo,
  sulle aziende aperte dall'utente.
  · Scartata: impedire di accendere l'impostazione se esistono nature senza collegamento. La specifica mette il blocco
    sul salvataggio della natura, e il Controller deve poter accendere e poi collegare.
- **Piano di partenza con le nature di gruppo accese**: si rifiuta con «Carica il piano di partenza prima di attivare
  le nature di gruppo». Il piano crea nature senza collegamento, che il blocco rifiuterebbe una per una.
- **Infragruppo (AC-13).** Una riga analitica è infragruppo quando il partner commerciale della riga è il partner di
  un'altra azienda del database; la controparte è quell'azienda. È un fatto del partner: segue il ricontabilizzo e il
  cambio di partner, resta con la classificazione manuale. Campo memorizzato e calcolato: l'aggiornamento marca anche
  le righe di prima. La marcatura vale anche se chi registra non ha accesso all'azienda controparte.
  · Scartata: solo le aziende sotto la stessa capogruppo. Nel database stanno le aziende del gruppo; una capogruppo
    non è sempre configurata.
- **Regole dei report (rinvio da DL-119).** Le 5 regole del Responsabile su report dei centri, righe e confronti di
  budget, KPI e valori dei KPI accettano anche i centri del perimetro di D1. Centro di responsabilità, capitale ed
  eccezioni restano del solo proprietario. Le righe senza centro (budget e KPI d'area) restano del proprietario del
  centro di responsabilità. Le regole erano 8 basate sul proprietario, non 14 (il conto comprendeva le regole «tutto»).
· Perché: sono le letture raccomandate dal test-writer sulla specifica (§7, §8.2, §11).

**DL-125 — D2: il proprietario di un centro padre vede anche la riga propria del sottocentro (22/12).**
Con le regole dei report sul perimetro (DL-124), il proprietario di un centro di responsabilità che contiene un centro
padre vede del sottocentro anche la riga del report a livello del sottocentro, oltre a quella sommata nel padre. È la
conseguenza dei sottocentri nel perimetro (impostazione dell'azienda, accesa di default). Il test WP01 si aggiorna.
· Scartata: restringere la regola del report alle sole righe sommate nel padre. Avrebbe due perimetri diversi per righe
  analitiche e report.
· Perché: un solo perimetro; chi non vuole i sottocentri spegne l'impostazione dell'azienda.

**DL-126 — Ronin giro 16 su D2 (22/12).**
- **RN-042**: il codice della natura di gruppo è univoco. Due «G.PER» darebbero due righe nel consolidato senza errori.
- **RN-043**: una natura si collega solo a una natura di gruppo della stessa classe economica (se la natura ha la
  classe). Altrimenti il consolidato per classe non torna con la somma dei report delle aziende.
  · Scartata: ammettere mappature fra classi diverse. Nessun requisito le chiede.
- **RN-044**: l'infragruppo riconosce il partner dell'azienda, non i suoi doppioni (un fornitore «Beta Servizi Srl»
  registrato prima di creare l'azienda Beta resta esterno). Come lo standard inter-company di Odoo. Non si cerca per
  partita IVA nel calcolo: lo si dichiara nel close-out e nella nota per il cliente, con la correzione (usare il
  partner dell'azienda nelle fatture fra aziende del gruppo).
  · Scartata ora: un controllo nel quadro dei controlli dei dati che elenchi i doppioni. Utile, ma è un lavoro a sé
    (domanda aperta).

## Merge dei lotti D ed E (28/12)

**DL-224 — Unione di D1/D2 con E1…E8.**
- **Migrazioni in una versione nuova.** I due lotti usavano 19.0.1.14.0 e 19.0.1.15.0 di `cmc_base` per passi diversi: un
  database aggiornato con un lotto avrebbe saltato i passi dell'altro. Tutti i passi stanno in `cmc_base` 19.0.1.20.0, e
  chi li ha già eseguiti non cambia niente. Il riempimento dei ricavi (DL-220) passa a `cmc_account` 19.0.1.15.0: ora gira
  da solo, senza il lancio a mano.
  · Scartata: rinumerare solo le migrazioni di un lotto. Resterebbe scoperto il database dell'altro.
- **Il perimetro segue le assegnazioni datate.** Creare, chiudere o cancellare un'assegnazione, la procedura giornaliera e
  la tipologia del centro aggiornano il perimetro del Responsabile. Senza, chi perde un centro continuava a vederlo.
  Vale l'assegnazione di oggi, con tutto lo storico, come in DL-113.
- **La Direzione legge i model nuovi del Lotto E** (assegnazioni, tipi di oggetto, storico misure, comportamenti,
  osservazioni, anomalie, costi figurativi, letture dei trasferimenti) e le origini delle anomalie di magazzino e
  produzione, in sola lettura (DL-117).
- **Il Responsabile legge i driver.** Il promemoria della misura mancante arriva al responsabile del centro e si apre sul
  driver; il driver non porta importi. Eccezione dichiarata a DL-115.
- **Nature di gruppo e `N.FIG.03`.** Con le nature di gruppo accese il piano iniziale non si ricarica (DL-124): la natura
  del compenso figurativo si crea a mano e si collega.

**DL-225 — Ronin sul merge (RN-134…136): che cosa è «neutro», che cosa è infragruppo (28/12).**
- **RN-134, invariante del perimetro.** Una riga è neutra, quindi visibile a ogni Responsabile e Project manager, solo se
  non porta né un centro né una commessa. Porta una commessa quando ha un progetto, quando uno dei suoi conti analitici è
  il conto di un progetto (anche archiviato), oppure quando l'ha registrata il sistema come consumo o trasferimento.

| Riga | Responsabile di un altro centro | PM di C-101 | PM di C-102 |
|---|---|---|---|
| Prelievo di 5.000 su C-102 | no | no | sì |
| Gamba di manodopera su C-102 | no | no | sì |
| Ricavo distribuito su C-102 | no | no | sì |
| Prelievo su un conto commessa senza progetto | no | no | no |
| Costo su un conto generico, senza centro né progetto | sì | sì | sì |

  Il centro di ricavo dell'azienda deve essere un centro di costo.
  · Scartata: riconoscere la commessa dal solo progetto sulla riga (com'era). I moduli del Lotto E registrano sul conto.
- **RN-135.** Il responsabile di un centro apre il driver e la misura del suo centro, storico compreso, e ha un menu per le
  misure. Modifica solo misure manuali: quelle automatiche restano al sistema e all'Analista (DL-115).
- **RN-136a.** Il consolidato è la voce «Costi per natura di gruppo» (Analisi e decisioni), solo sulla base dei costi: fuori
  figurativi e doppioni (AD-207). Le «Voci di costo» restano un elenco completo.
  · Scartata: un filtro nelle «Voci di costo». Il browser ignora il dominio di un filtro che raggruppa.
- **RN-136b.** Un consumo di magazzino non è mai infragruppo: la specifica guarda il partner della riga d'origine, e quel
  costo è stato pagato a un fornitore esterno. La vendita all'azienda del gruppo resta infragruppo.
  · Scartata: marcare anche il costo del venduto. Eliminandolo sparirebbe dal consolidato un costo vero.
- **TDABC.** La Direzione legge il campo da cui dipende la scheda; senza, la scheda può andare in errore.
- **RN-137, regola dichiarata: una commessa è protetta se ha un progetto.** Un conto analitico senza progetto e senza ruolo di
  centro è generico: una fattura registrata lì la leggono tutti i Responsabili e i Project manager, anche se il magazzino lo
  usa come commessa per i prelievi (i prelievi restano nascosti).
  · Scartata: dedurre la commessa dal piano analitico. Nello stesso piano stanno anche conti generici.
  · Lo stesso vale per le paghe registrate su un conto generico: vanno su un centro.
- **RN-138.** Un centro di ricavo in uso non può perdere il ruolo di centro, e l'aggiornamento segnala nel log le aziende che
  instradano su un conto generico. Lo stesso controllo vale per il centro dei costi figurativi. In un commit a parte, dopo
  l'unione.
- **RN-139.** Il controllo di RN-138 vale anche per i costi figurativi archiviati: le loro righe restano sul centro.

**DL-226 — Risposte alle domande aperte del Lotto E (28/12, approvate da Giulia).** Stato: le decisioni 1, 4, 5 e 6 valgono
da ora; 2a e 2b sono **da confermare col commercialista**, 3 **col cliente**. Nessuna modifica al codice.
- **1. Scadenza delle misure manuali: 5° giorno lavorativo**, per ottobre 2026 venerdì 06/11. Il 07/11 della specifica
  (FS-0103) è un esempio sbagliato: è un sabato. Il codice fa già così.
- **2a. Patrimonio netto di riferimento (da confermare):** saldo a inizio esercizio, compresi gli utili precedenti non chiusi,
  tolti i dividendi deliberati. Il codice include già gli utili (DL-223); un dividendo deliberato e non registrato si toglie
  usando la fonte manuale.
  · Perché: l'interesse di computo remunera il capitale proprio (Cinquini, Cost Management vol. I, p. 172); gli utili a nuovo
  sono patrimonio netto (OIC 28, letto solo nei riassunti di ricerca).
  · Scartata: i soli conti di patrimonio. Con capitale 500.000, utile 100.000 e tasso 4% darebbe 1.666,67 al mese, non 2.000.
- **2b. Affitto figurativo su un immobile dell'azienda (da confermare): non si attiva.** Cinquini (p. 172) lo prevede per i beni
  che l'imprenditore mette a disposizione. L'interesse sul capitale proprio remunera già i mezzi propri investiti
  nell'immobile (deduzione nostra, non dei manuali).
  · Se il cliente lo vuole: da neutralizzare ammortamento, IMU e manutenzioni straordinarie. Oggi la scelta si registra ma non
  cambia i totali (RN-132): serve uno sviluppo.
- **3. Chiusure di fine anno sui conti di ricavo (da confermare): non si registrano in Odoo**, che calcola da sé il risultato.
  Una chiusura registrata verrebbe instradata e azzererebbe i ricavi in analitica. Prima di chiedere si controllano i dati del
  cliente. I manuali non ne parlano.
- **4. Righe di sistema nei mesi chiusi: regola unica in `cmc_base`** (proposta di DL-212): mai riscrivere, la differenza entra nel
  primo mese aperto; se è grande, si riapre il mese con un motivo. Lavoro a parte, da quotare.
  · Perché: prassi già seguita dai ponti. I manuali non ne parlano; OIC 29 segue una logica simile per gli errori non rilevanti.
- **5. `odoo-dev-lead` non girato nel Lotto E: accettato.** Dal prossimo lotto si usa ogni volta che si tocca più di un livello.
- **6. Tasso degli interessi figurativi:** tasso di mercato senza rischio, non il costo del debito. Per Cinquini (p. 173) il premio
  per il rischio è il profitto che resta dopo gli oneri figurativi.

**DL-227 — FS-0112, regola unica per le righe di sistema nei mesi chiusi (28/12).** Specifica:
`docs/functional-specs_fase2-01-mesi-chiusi.md`, con invariante e tabella dei casi.
- **Perimetro:** magazzino e produzione. Fogli ore (DL-216), documenti contabili (DL-008/021) ed elaborazioni restano com'erano.
  · Scartata: una regola anche per i fogli ore. Sposterebbe la data del dipendente.
- **Non è solo pulizia:** la lettura del codice mostra casi in cui l'operatore viene fermato o il costo non segue il documento
  (AC-04…AC-11). Si correggono qui, perché la regola unica deve valere per tutte le fonti.
- **I materiali corretti dopo la fine dell'ordine cambiano il costo anche a mese aperto** (AC-06). Cambia per chi lavora: va nel
  close-out.
- **Limite di tempo (regola 10):** due giri di ronin. Se l'invariante non regge, si tiene il comportamento attuale e si propone
  il ridisegno.
- **`software-architect` non gira:** nessun modulo né dipendenza nuovi. `odoo-dev-lead` sì (DL-226).
- **Dai test (28/12), specifica v0.2:**
  - la voce chiusa di un materiale già riconosciuto da Odoo resta senza natura (AC-07): un mese chiuso non cambia nemmeno nella
    classificazione. · Scartata: classificarla lo stesso;
  - la voce del progetto non è una voce del centro di lavoro. Con il giroconto dei centri resta fuori dalla base come oggi:
    farla rientrare sposterebbe i mesi passati (AC-09b);
  - aggiunti smontaggio, eliminazione e ordine concluso dopo la chiusura (AC-16…AC-18).

**DL-228 — FS-0112: una sola funzione in `cmc_base`, senza eccezione per gli ordini di lavoro (28/12).** Modifica AD-204, DL-213 e
DL-215 nella parte sui mesi chiusi.
- La differenza si calcola solo in `cmc_base`; magazzino e produzione passano voci registrate, valore voluto e quantità. Chi scrive
  per un documento lo dichiara con un contesto non falsificabile da fuori, che non autorizza mai a scrivere un mese chiuso.
- Le righe del core sostituite dalla coppia seguono la stessa regola. · Scartata: tenere l'eccezione di AD-204. Era un secondo
  comportamento da mantenere, e il difetto della riga del progetto ci passava dentro.
- Centro cambiato a mano dopo la conclusione: il costo e le correzioni restano sul centro originale. · Scartata: differenza sul
  centro nuovo (oggi): lascia il costo vecchio su un centro e la sua correzione su un altro.
- Aggiunti AC-19…AC-22 e i limiti dichiarati al §12.

**DL-229 — FS-0112: ordine concluso dopo la chiusura delle sue ore (AC-18; 28/12).** Nel primo mese aperto entrano due voci: una
opposta, dentro la base dei costi, e una sostitutiva legata all'ordine e fuori dalla base, perché la sostituisce la coppia.
· Scartata: solo la voce opposta. Gli scostamenti di costo standard leggono le ore dalle voci dell'ordine e le perderebbero (AC-22).
· Migrazione solo sulle tabelle di collegamento, una volta sola: nessuna voce analitica cambia, da provare confrontando la base dei
costi per azienda, mese e conto prima e dopo.
· Aggiunto AC-23: annullando un ordine di lavoro con il cronometro acceso, oggi il costo si registra di nuovo dopo la cancellazione
(misurato: 150,00 restano su un ordine annullato, anche a mese aperto).

**DL-250 — FS-0112: ronin, RN-141…143 (28/12).** Due giri; nel secondo nessuna obiezione. (DL-230…249 sono del Lotto F.)
- **RN-141:** l'ordine di produzione ricorda il centro della prima registrazione dei materiali; correzioni e smontaggi tornano lì.
  Per gli ordini di prima vale il centro della prima voce registrata. · Scartata: dichiararlo come limite; un costo di 620 diventava
  1.240.
- **RN-142:** l'eliminazione di un ordine di lavoro ferma il cronometro prima di cancellare le righe, come l'annullamento.
- **RN-143:** la voce già registrata vince sulla configurazione di oggi (conto, natura, fonte, partner). Effetto anche a mese
  aperto: un reso segue il conto della consegna originale.
- **Fuori da FS-0112, corretto qui:** `cmc_mrp` senza `hr_timesheet` andava in errore alla conclusione di un ordine con la coppia
  dei centri. Trovato installando i due bridge da soli su Community.
- Correggere un materiale di un ordine concluso riallinea **tutti** i materiali di quell'ordine: va detto al cliente.

## Lotto F — quello che restava della specifica 01 (DL-230…, 28/12)

**DL-230 — Canale di vendita: modulo ponte `cmc_sale`, installato anche dall'aggiornamento.** Il team della fattura (`team_id`) arriva dal
modulo Vendite, quindi il campo sta in un ponte e non in `cmc_account`. La nota di credito prende il canale della riga
originale; un risconto quello delle fatture che rinvia, se concordano. Quello che la riga ha già vince sul dato di oggi.
  · Scartata: `cmc_account` che dipende da Vendite. Lo imporrebbe a chi non lo usa.
  · All'installazione il canale si riempie anche sulle righe dei mesi chiusi: dato descrittivo, importi e date non cambiano (DL-220).
- **Un team usato da una riga non si cancella, si archivia** (`ondelete="restrict"`). Cancellarlo toglierebbe il canale ai mesi chiusi.
  · Scartata: svuotare il campo alla cancellazione. Un mese chiuso cambierebbe (I1).

**DL-231 — Famiglia di prodotto: il campo standard `product_category`.** È già sulla riga analitica ed è vivo: spostare un
prodotto di categoria sposta anche il passato.
  · Scartata: un campo nostro fotografato. Doppione di uno standard, e la specifica non chiede la storia.

**DL-232 — Riepilogo per configurazione di costo: calcolato all'apertura, non salvato.** Pieno, figurativo, economico-tecnico.
Lo vedono Direzione, Analista e Controller, non il Responsabile né il Project manager: è un totale d'azienda. Le nature da
neutralizzare non si sottraggono e la schermata lo dice.

**DL-233 — Il prospetto resta sul periodo in Excel, alla chiusura.** Un solo costruttore per l'esportazione e per la copia.
Se la copia non si riesce a creare la chiusura si ferma. Riaprire e richiudere aggiunge un file, il precedente resta.
  · Scartata: allegare il PDF. Serve wkhtmltopdf, lento, e un suo guasto fermerebbe la chiusura.
- **Le righe del prospetto seguono le date.** Cambiando periodo si ricalcolano: stampa ed esportazione non possono portare le
  date nuove con le righe vecchie.

**DL-234 — Le funzioni di costo si dichiarano dove si usano.** Varianze standard, forecast e analisi del punto di pareggio
elencano le funzioni usate e i mesi fuori intervallo. I numeri non cambiano. Le analisi esistenti le mostrano al primo ricalcolo.

**DL-235 — Comportamenti precaricati solo per le nature appena create,** validi dal 1° gennaio dell'anno in corso, e solo se il
driver esiste. Nessun comportamento nasce da un aggiornamento.
  · Scartata: completare anche le nature esistenti. Cambierebbe costi già letti senza che nessuno l'abbia chiesto.

**DL-236 — Revisione per nuovi prodotti: soglia 10%, modificabile, mai bloccante.** Conta il ricavo del mese sui prodotti venduti
per la prima volta dopo l'ultima revisione. Senza data di revisione non fa niente.

**DL-237 — Regole di classificazione da e verso file: basta lo standard di Odoo.** Un test prova andata e ritorno, ripartizioni
comprese. Nessun codice.

**DL-238 — Unione con il ramo del Lotto E, FS-0112 compresa (28/12, approvata da Giulia).** Undici file in conflitto, tutte aggiunte
da entrambe le parti: si tengono tutte e due. Versioni sopra le due di partenza: cmc_base 19.0.1.23.0, cmc_stock 19.0.1.3.0,
cmc_account 19.0.1.17.0. Il passo 19.0.1.15.0 di cmc_account si sposta nella 19.0.1.17.0: un database fermo a una delle due
versioni intermedie lo salterebbe. È ripetibile senza effetti.

**DL-239 — Ronin sul Lotto F (RN-144…146, 28/12).**
- **RN-144.** Un modulo ponte si installa da solo solo quando si installa una delle sue dipendenze: aggiornare CMC dove Vendite c'è
  già lo lasciava fuori. L'aggiornamento di `cmc_account` installa i ponti mancanti, `cmc_sale` e `cmc_account_asset`.
  · Scartata: il solo comando `-i cmc_sale` nella guida. Chi lo dimentica resta senza canale e senza avviso.
- **RN-145.** Il prospetto conservato alla chiusura si apre dal periodo, con data e scaricamento.
- **RN-146.** «Completa la specifica 01» non era vero: mancavano tre raccolte (movimenti di magazzino, ordini di vendita, quantità
  vendute) e i materiali di produzione in «Consumi di magazzino». Entrano in questo lotto. La quantità venduta si legge dalle
  fatture, come i ricavi, e le note di credito la riducono nel loro mese.


**DL-240 — Correzioni dopo la prova nel browser (28/12).** «Vai alle righe» apre l'elenco dei costi, con gli importi. Il riepilogo per
configurazione apre le righe dalla scheda, che salva le date. Cambiare periodo svuota le righe del prospetto fino al ricalcolo.
La copia conservata porta data e ora della chiusura nel nome. La scheda di un conto analitico si apre anche per chi non legge i dati
del controllo di gestione, senza le parti che non può leggere.
  · Scartata: riga con pulsante nel riepilogo. Con le date non salvate chiede solo di salvare.

**DL-241 — Secondo giro di ronin (RN-147…149, 28/12), tutti accolti.**
- **RN-147.** Gli ordini di vendita si contano sul cliente commerciale, come le righe di fattura: un ordine fatto da un contatto
  vale per la sua azienda.
  · Scartata: contare per contatto. In redditività il contatto comparirebbe con costi e senza ricavi.
- **RN-148.** «Ordini di vendita» e «Movimenti di magazzino» sono misure statistiche: le guide non promettono più che ripartiscono costi.
- **RN-149.** FS-0110 AC-07 e l'apertura delle righe di contabilità (A, B, C, F, QC-01, QC-06, QC-15, QC-16) chiedono **anche i diritti
  di contabilità**, oltre al profilo del controllo di gestione. Senza, il messaggio dice a chi rivolgersi. Coerente con DL-123.
  · Scartata: aprirle in sudo. Darebbe a tutti i profili la lettura dei movimenti contabili.

**DL-242 — Il costo si somma anche nei gruppi (28/12).** Negli elenchi di costo raggruppati la riga del gruppo mostra il totale. La somma è
l'opposto di quella dell'importo, senza colonne nuove nel database. «Costo» compare anche fra le misure dei pivot, spenta.
  · Scartata: salvare la colonna. Un doppione dell'importo da tenere allineato.

## Specifica 02 — centri di costo e full costing (DL-250…, 29/12)

Scelte prese in autonomia (mandato del 29/12). Piano: `plans/2026-12-29-fase2-02-full-costing.md`.

**DL-250 — Un solo motore di chiusura.** Localizzazione, chiusura e ripartizioni già esistenti passano dallo stesso calcolo, che salva
matrice e quote. · Scartata: un secondo motore per le regole nuove. Due motori darebbero due numeri per lo stesso centro.

**DL-251 — La regola datata prevale sulle prestazioni digitate** nella chiusura; dove non c'è una regola valgono quelle, come prima.
Un costo senza centro blocca il calcolo solo se l'azienda ha almeno una regola di localizzazione.
  · Scartata: bloccare sempre. Fermerebbe chi oggi chiude e non ha configurato niente.

**DL-252 — Metodo a gradini di serie per le aziende nuove, diretto per quelle esistenti.** · Scartata: cambiarlo a tutti. Sposterebbe costi già letti.

**DL-253 — Ordine dei gradini: per quota di servizi ceduti,** modificabile a mano. A parità, vale il codice del centro.
  · Scartata: solo ordine manuale. Il primo calcolo chiederebbe un dato che il sistema sa già.

**DL-254 — Arrotondamenti al centesimo con il metodo dei resti più grandi;** a parità di resto vince la quota maggiore, poi l'ordine
d'inserimento. La somma delle quote è sempre il costo ripartito.

**DL-255 — Le chiusure su una versione (budget, standard) non toccano i calcoli del consuntivo.** Full costing e trasferimento della
manodopera leggono solo quelle a consuntivo.

**DL-256 — I centri di periodo hanno la loro colonna nel Quadro Analisi Costi.** · Scartata: ometterli. Il totale non tornerebbe con la contabilità.

**DL-257 — Doppia tariffa:** le prenotazioni sono per mese; i centri a tariffa o a listino escono dal metodo di ribaltamento e la
differenza resta sul centro fornitore. Sei criteri di prezzo; la capacità del listino conta i mesi del periodo.

**DL-258 — «Pool di costo» è una base nuova del full costing.** Le elaborazioni esistenti («multipla», e «unica» con righe digitate) tengono
il motore di prima e i loro numeri. Le nuove partono dai pool. · Scartata: convertire le vecchie. Una elaborazione confermata cambierebbe.

**DL-259 — La capacità mensile può stare sul pool,** quando manca l'analisi della capacità del centro.
  · Scartata: più analisi di capacità per centro. Oggi è una per centro e periodo, e la leggono altri moduli.

**DL-260 — I costi unitari non si arrotondano.** Schermo e stampa mostrano 4 decimali. Un caso della specifica (P1 industriale +
commerciale 58,0440) è la somma di due valori già arrotondati: il calcolo dà 58,0441. Vale il calcolo.

**DL-261 — Una natura di periodo in un livello industriale chiede una conferma,** una spunta scritta nella cronologia con l'autore.
Un costo variabile senza volume va nella capacità inutilizzata, non si divide per zero.

**DL-262 — Ore passate da un centro non finale direttamente a commesse o ordini: i pool rifiutano il periodo** e dicono quale centro. Sui
centri finali sono ammesse: il pool le conta alla tariffa del periodo e il trasferimento non si somma. · Scartata: rifiutare tutto. Chi usa gli
ordini di lavoro con un centro non avrebbe mai potuto calcolare i pool.

**DL-263 — Il confronto fra metodi usa sempre il volume effettivo.** Così cambia solo la base, non la capacità.

**DL-264 — Tre ponti che si installano da soli:** produzione, valorizzazione di magazzino, vendite. L'aggiornamento di `cmc_full_costing`
installa quelli mancanti (come RN-144). · Scartata: dipendenze fisse. Chi non ha Produzione o Vendite se le troverebbe installate.

**DL-265 — Costo orario del centro di lavoro: proposta, poi approvazione del Controller.** Il messaggio di conferma non porta i due importi:
stanno nella scheda, sopra il pulsante. Lo stesso vale per il costo standard.

**DL-266 — Valorizzazione delle rimanenze.** Le iniziali vengono dalla valorizzazione del periodo prima, allo stesso livello di costo; a mano
solo la prima volta. Venduto più del disponibile: rimanenza zero e avviso. · Scartata: bloccare. Fermerebbe chi vende merce comprata.

**DL-267 — Il conto economico gestionale si calcola all'apertura;** la valorizzazione congela i costi letti dall'elaborazione. Un costo
registrato dopo compare come differenza e blocca la stampa, anche dall'indirizzo diretto.
  · Scartata: ricalcolare tutto dal vivo. Un costo arrivato tardi entrerebbe in silenzio.

**DL-268 — Costo di prodotto o di periodo: nessun campo nuovo.** Il centro ha già «centro di periodo», la natura ha già la sua competenza.
Un costo di natura «di periodo» registrato su un centro produttivo segue il centro.

**DL-269 — Margine interno nelle rimanenze eliminato in proporzione:** guadagno dei servizi interni × quota dei centri rimasta in magazzino.
Si rilascia il periodo dopo. · Scartata: il solo avviso. Il risultato conterrebbe un guadagno interno non realizzato.

**DL-270 — Schema predefinito: a margini;** il costo pieno per prodotto è a un clic. Impostazione per azienda.

**DL-271 — Aggiornamento del costo standard:** solo prodotti a costo standard, sopra soglia (2%), con full costing confermato. Scrive il
costo del prodotto e la rivalutazione la fa Odoo, con le sue scritture: il conto di contropartita è quello della categoria.
Se il costo in Odoo è cambiato dopo la proposta, l'approvazione si ferma.

**DL-272 — Verifica offerta: avvisa, non blocca la conferma.** Profilo nuovo «Offer Check: Outcome Only» da dare ai venditori: esito e
messaggio senza importi, nemmeno la perdita del rosso, che rivelerebbe il costo. Cambiare quantità o prezzo cancella l'esito.
  · Scartata: dare la verifica a tutti i venditori. È una scelta del cliente.

**DL-273 — Le righe di uno stesso preventivo si sommano sulla capacità libera.** Un prodotto senza scheda confermata ferma la verifica;
i servizi si saltano.

**DL-274 — Collegamento all'analisi dell'ordine speciale:** modulo nuovo `cmc_full_costing_decision`. L'analisi esiste già in
`cmc_direct_costing`; la verifica la apre con quantità, prezzo, costo variabile, costo pieno, capacità pratica e volume impegnato già scritti.
  · Scartata: aspettare la specifica 03. Era la prima scelta, basata su una premessa falsa: ronin ha trovato l'analisi già pronta.

**DL-275 — Prezzo cost-plus su una scheda a capacità effettiva:** avviso e prezzo ricalcolato accanto sulla capacità richiesta dalla politica.
Nessun listino di Odoo cambia.

### Dopo ronin e la revisione di sicurezza (29/12/2026)

**DL-276 — RN-150, accolta: un costo primo preso dal costo standard non diventa una proposta di costo standard.** Senza il blocco lo standard
crescerebbe dei costi dei centri a ogni approvazione (50,00 → 78,47 → 106,94), e il magazzino con lui. La valorizzazione nomina i prodotti senza costi
diretti nel periodo. · Scartata: il solo avviso. La cifra arriva alla contabilità di magazzino.

**DL-277 — RN-151, accolta: le rimanenze iniziali vengono dal periodo prima a qualunque livello di costo;** i tre livelli sono già congelati.
Se manca il periodo prima, la valorizzazione lo scrive invece di partire da zero in silenzio. Corregge DL-266.

**DL-278 — RN-152, accolta: ogni riga aggiunta, cambiata o tolta cancella l'esito del preventivo,** come il cambio di listino o valuta.
Si verifica solo un preventivo non confermato, e solo da chi lo può modificare.

**DL-279 — Esiti, livelli e proposte li scrive solo il motore.** Nessun profilo, nemmeno il Controller, li cambia via RPC: cifre e stato di una
proposta di costo standard o di costo orario seguono solo «Proponi», «Approva», «Rifiuta».

**DL-280 — Prezzo interno a criterio di mercato: il prezzo esterno lo cambia solo il Controller.** Con gli altri criteri il centro lo può proporre.
  · Scartata: una seconda approvazione come per il prezzo negoziato. Più passaggi per lo stesso risultato.

**DL-281 — Rischio accettato: provando più prezzi, un venditore con il profilo può ricavare il costo.** Sta nella funzione stessa: un esito
a soglia rivela la soglia. Va detto al cliente prima di dare il profilo. · Scartata: un limite di verifiche al giorno. Ostacola chi lavora
e rallenta soltanto chi vuole scoprirlo.

**DL-282 — Due strade per il costo standard, tenute tutte e due:** versione standard annuale (`cmc_standard_cost`) e proposta dalla valorizzazione.
Chi usa la prima non usi la seconda: l'ultima approvata vince. Scritto nella guida di `cmc_full_costing_stock`.

**DL-283 — Consolidamento proposto da ronin, non fatto qui:** ritiro del motore vecchio per le elaborazioni nuove, una sola verifica di prezzo, un
solo punto che scrive il costo standard. Da quotare a parte.

**DL-284 — Secondo giro di ronin (RN-153…155, 29/12), tutte accolte.**
- RN-153: un prodotto non proponibile non ferma più gli altri. «Proponi costi standard» lo salta e dice perché: costo primo preso dallo standard, oppure
  nessuna produzione nel periodo.
- RN-154: l'ordine speciale riceve capacità pratica e volume impegnato, non solo le ore libere. Con un centro saturo la capacità libera valeva zero e
  l'analisi non si calcolava.
- RN-155: dopo la conferma dell'ordine l'esito resta com'era, anche se una fattura d'acconto aggiunge righe. Precisa DL-278.
- Simulatore dei costi: il Responsabile non legge più la capacità di un centro altrui.

## Specifica 03 — direct costing, costi-volumi-risultati, decisioni (DL-285…, 29/12)

Mandato di autonomia del 29/12: ogni scelta è la raccomandata, presa senza chiedere. Piano: `docs/plans/2026-12-29-fase2-03-direct-costing.md`.

### Conto a margini (FS-0301) e raccordo (FS-0302)

**DL-285 — Il conto a margini è un'elaborazione nuova con le cifre congelate** (`cmc.margin.run`); il prospetto digitato resta, come «Direct costing
manuale». · Scartata: riscrivere il prospetto esistente. Chi lo usa conserva dati e cifre.

**DL-286 — Il confronto con il budget sta in un ponte** (`cmc_direct_costing_budget`), che si installa da solo se ci sono i due moduli. · Scartata:
dipendenza fissa dal budget. Chi non fa budget non se lo trova.

**DL-287 — Costo variabile senza destinazione = industriale; livello che lo schema non ha = costo comune; costo non classificato = riga a parte che
abbassa il risultato.** · Scartata: ignorarlo con un avviso. Il risultato deve quadrare con i costi letti.

**DL-288 — Il partner di una fattura d'acquisto è un fornitore, mai la chiave «cliente».** · Scartata: leggere il partner com'è. Il costo finirebbe su
un cliente inesistente.

**DL-289 — Costi di famiglia: campo famiglia sulla registrazione, facoltativo.** · Scartata: un prodotto fittizio per famiglia.

**DL-290 — Il Responsabile vede i fatti dei suoi centri, mai i costi comuni né il risultato aziendale** (AC-12).

**DL-291 — Raccordo: risultato direct = conto a margini + variazione delle rimanenze a costo variabile.** I due risultati vengono da due motori
indipendenti e la differenza non spiegata resta visibile. · Scartata: ricavare uno dall'altro, che quadra sempre e non dimostra niente.

**DL-292 — La capacità inutilizzata nel raccordo è una riga informativa, fuori dalla somma.** Con capacità 12.500 del caso Beta 10.000 + 16.000 = 26.000
è già il risultato a costo pieno: sommarla la conterebbe due volte. Diverge dal testo della specifica: è fra le domande aperte.

**DL-293 — Il margine interno nelle rimanenze ha la sua riga nel raccordo.** · Scartata: lasciarlo nella differenza non spiegata.

### Costi-volumi-risultati (FS-0303…0305)

**DL-294 — Si estende l'analisi esistente, non nasce un modello nuovo.** Le quantità arrotondate per eccesso stanno in campi nuovi; quelle esatte
restano. · Scartata: arrotondare i campi attuali, che cambia le cifre delle analisi già fatte.

**DL-295 — Correggere un valore letto dalla contabilità chiede un motivo e lascia traccia** con il valore della fonte. Vale per prezzo, costo
variabile, costi fissi e quantità, non per range e quote di mix.

**DL-296 — I gradini dei costi fissi valgono per scenari, sensitività e ricerca obiettivo;** tabella della leva e grafico restano lineari.

**DL-297 — Range di validità assente = nessun limite, con avviso.** La specifica lo dà obbligatorio. · Scartata: bloccare, che ferma le analisi esistenti.

**DL-298 — Mix: base proposta dall'azienda (fatturato); i multiprodotto esistenti restano su quantità.**

### Documento di decisione e tipi (FS-0306…0311)

**DL-299 — Il percorso di approvazione è separato dallo stato di calcolo.** · Scartata: un solo stato. Una decisione calcolata non è approvata.

**DL-300 — Nuovo profilo «Approva decisioni», che nessun altro profilo porta con sé.** All'aggiornamento va agli utenti Direzione che non sono Analisti.
Chi prepara non approva; senza un approvatore l'invio è rifiutato.

**DL-301 — Seconda approvazione, di un'altra persona, sopra 100.000 di differenziale in valore assoluto.** Soglia nelle Impostazioni.

**DL-302 — Mix ottimo con più vincoli, motore scritto in casa.** Supera AD-118. · Scartata: una libreria esterna, da installare su ogni server.

**DL-303 — Quantità intere: ricerca con un limite.** Oltre il limite il documento dichiara lo scarto massimo. Misurato: 200 prodotti e 5 vincoli in
19 secondi con scarto sotto 0,006%; prima del limite 193 secondi.

**DL-304 — Orizzonti diversi nella sostituzione: avviso, non blocco,** come dice §7.2.

**DL-305 — La quantità di indifferenza conta il costo opportunità,** anche se la formula del §11 non lo cita. · Scartata: la formula alla lettera, che nel
caso AC-05 dà 6.667 e consiglia di produrre mentre il confronto dei costi consiglia di comprare; con il costo opportunità è 11.667 e concordano.

**DL-306 — Eliminazione: un costo comune entra solo con una riga scritta a mano e motivata.**

**DL-307 — Quota di ordini sotto il costo pieno:** ordini accettati nel mese diviso ricavi del periodo, digitati. La soglia (10%) va superata, non raggiunta.

### Redditività a strati (FS-0312)

**DL-308 — Il costo di canale resta al canale, non si spalma sui clienti.** Le elaborazioni già calcolate conservano le loro cifre.

**DL-309 — Senza fonte dei costi di servizio il calcolo è bloccato;** si passa solo dichiarando «Senza costi di servizio».

**DL-310 — Il costo variabile si conta una volta sola:** se la contabilità ne ha, vale il contabilizzato e la differenza con lo standard ha la sua riga.

**DL-311 — Redditività e conto a margini restano indipendenti;** il costo orario per attività ha solo il punto di aggancio.

**DL-312 — Difetto precedente corretto: ogni stampa ha il suo nome interno.** Quattro azioni usavano lo stesso e Odoo prende la prima.

### Integrazione e controlli (29/12)

**DL-313 — L'elaborazione di redditività può alimentare la decisione di eliminazione,** in alternativa al conto a margini, mai insieme. · Scartata: tutte
e due, che conterebbero due volte gli stessi costi.

**DL-314 — Eliminazione di un canale: entrano solo i costi specifici del canale.** Quelli dei suoi clienti restano ai clienti.

**DL-315 — Elaborazioni allegabili a una decisione: elenco chiuso nel codice.** · Scartata: un riferimento libero a qualsiasi modello, che aprirebbe dati non previsti.

**DL-316 — Riconciliazione direct/full: il costo variabile di centro senza prodotto spiega in proporzione gli scarti dei prodotti.** Serve solo a dire su
quali prodotti cade una differenza: lo scarto totale non cambia e blocca il calcolo come prima. Limite: con più prodotti la ripartizione è una stima, oggi
scritta solo qui. Le versioni di budget sono rifiutate.

**DL-317 — La capacità inutilizzata resta fuori dai costi di servizio presi dall'ABC.** Un cliente non paga ciò che nessuno usa.

**DL-318 — Mix: nessun avviso di campo di validità sulle funzioni di costo di centro.** Le unità del mix non sono quelle del driver del centro. Le
correzioni motivate restano quando cambia un prodotto.

**DL-319 — Sostituzione: con un tasso, il «Vantaggio» è il valore attuale.** È la cifra su cui si basa l'esito. · Scartata: l'importo non attualizzato, che
nel caso della specifica al 15% dava «mantieni, vantaggio 120.000».

**DL-320 — Il simulatore non salva nulla per la Direzione;** lo scenario lo salva l'Analista.

**DL-321 — Termini italiani:** «Conto a margini», «1°/2°/3° MC», «Situazione attuale» per l'alternativa di partenza. Menu nuovo «Decisioni da approvare».

**DL-322 — Il Responsabile legge la fotografia delle elaborazioni confermate solo per i suoi centri.** Corregge DL-115 e vale anche per le elaborazioni già
fatte; totale e scostamento del registro solo alla Direzione. · Scartata: tutto visibile, che contraddice DL-290.

**DL-323 — Chi ha modificato una decisione non la approva,** oltre a chi l'ha creata e inviata. Vale anche per chi ha preparato la versione che si rivede.

**DL-324 — Perimetro di clienti, canali e aree legato all'azienda.** Una responsabilità nell'azienda A non apre i dati dell'azienda B.

**DL-325 — I dati d'ingresso dichiarati da più moduli si uniscono,** come già fatto per i risultati. · Scartata: la sovrascrittura, che dipende dall'ordine
di caricamento.

### Dopo ronin (RN-156…158, 29/12): tutte accolte

**DL-326 — I ponti nuovi si installano anche su chi aggiorna.** `auto_install` agisce solo quando si installa una dipendenza: ora lo fa la migrazione di
`cmc_direct_costing`, con uno strumento comune in `cmc_base` (era la terza volta). Provato su due copie: tutti e due installati.

**DL-327 — Una cifra proposta non sopravvive al cambio della sua fonte.** Cambiato il prodotto si svuotano anche le cifre digitate: erano dell'altro
prodotto. Cambiata l'elaborazione o l'analisi di capacità, si svuotano solo le proposte. Uno zero digitato è un valore. · Scartata: «il valore presente non si
tocca», che teneva il costo variabile del prodotto di prima e poteva rovesciare l'esito.

**DL-328 — Mesi della fonte diversi dall'orizzonte: avviso, non riporto automatico.** Solo nell'eliminazione, che legge importi di
periodo; l'ordine speciale è una tantum e usa costi unitari. A schermo, in stampa e nel documento firmato. La soglia della seconda
firma guarda il maggiore fra il differenziale e lo stesso riportato all'orizzonte. · Scartata: moltiplicare le cifre, che presume mesi tutti uguali.

**DL-329 — Mix: la soglia della seconda firma guarda il margine totale del mix,** perché il suo differenziale è sempre zero.

**DL-330 — Se servono due firme e gli approvatori sono meno di due, l'invio è rifiutato** con i numeri.

**DL-331 — Il cambio dei dati dopo la conferma si riconosce riga per riga,** non dal totale: un costo spostato da un prodotto a un altro avvisa.

**DL-332 — Conto a margini anche per centro di responsabilità (RF-DC-004).** I costi fissi comuni ai prodotti, se registrati su un centro, sono costi di quel
centro. Un ricavo senza centro sta nella colonna «Non indicato»; un costo fisso senza centro sta solo nel totale.

**DL-333 — Il Responsabile legge le decisioni del suo centro ma non le propone.** Più stretto della specifica (§3 di FS-0307). · Scartata per ora: la bozza
aperta al Responsabile, che gli mostrerebbe i costi proposti di altri centri.

**DL-334 — Consolidamento proposto da ronin, da quotare a parte:** due motori di decisione (a righe e a voci) e tre conti a margini. Finché convivono, per il
risultato del periodo fa fede l'elaborazione direct costing confermata.

### Dopo il secondo giro di ronin (RN-159…161)

**DL-335 — Una cifra svuotata non entra mai in un risultato.** Dopo un cambio di fonte ogni cifra è digitata, letta dalla fonte attuale o svuotata; Calcola si
ferma ed elenca tutte le svuotate che servono. Uno zero vero si conferma con un pulsante. · Scartata: chiedere solo i costi, che lasciava la quantità
impegnata a zero e poteva rovesciare l'esito di un ordine speciale.

**DL-336 — Costi interni del make or buy: si rileggono dalla scheda a ogni calcolo se nessuno li ha modificati.** Quelli modificati restano, con un avviso.

**DL-337 — Verifica a posteriori:** l'eliminazione si misura sui mesi della fonte, l'ordine speciale sull'importo intero.

**DL-338 — L'avviso «dati cambiati» si calcola sulle righe già classificate,** come le legge il motore: niente falsi allarmi su attributi che il calcolo scarta, e si
vede anche il cambio di classificazione su una natura.

### Dopo la prova da utente (29/12)

**DL-339 — Dal conto a margini le righe si aprono in una lista propria,** con il prodotto e una colonna il cui totale è la cifra cliccata. · Scartata: cambiare la
lista dei costi, che serve altre schermate.

**DL-340 — Il direct costing funziona anche senza Contabilità.** Il prodotto sulla registrazione arriva con quel modulo: se manca, si legge dall'oggetto di costo. ·
Scartata: la dipendenza da `account`, che lo installerebbe da chi non lo usa.

**DL-341 — Un costo digitato senza natura e che scende in un'alternativa è proposto «Costo cessante».** Con una natura decide la natura, come dice la specifica. Un
importo non ancora scritto non vale zero. · Scartata: «Irrilevante» per tutti, che impediva di salvare la voce più comune.

**DL-342 — Una decisione con voci proposte non si stampa e non mostra il confronto finché non è calcolata.** · Scartata: un avviso sopra le cifre vecchie.

**DL-343 — Mix, preventivo e investimento: la seconda alternativa la crea il calcolo** («Adottare il mix migliore», «Presentare l'offerta», «Investire»). Prima non
si potevano inviare in valutazione: servono due alternative e la maschera non permette di scriverle.

**DL-344 — Ipotesi, orizzonte, centro e oggetto si completano anche dopo il calcolo.** Non cambiano le cifre; l'avviso sui mesi si aggiorna.

### Dopo il terzo giro di ronin (RN-162…164)

**DL-345 — Se la scheda di costo non dà più un costo proposto, il make or buy si ferma e nomina la riga.** Un costo nuovo sulla scheda e assente dalla decisione è
segnalato. · Scartata: togliere la riga, che poteva rovesciare l'esito senza dirlo.

**DL-346 — Niente verifica a posteriori per mix e investimento; il preventivo si misura sull'importo intero.** Il differenziale di un mix è sempre zero e quello di un
investimento è un valore attuale: confrontarli con il margine di un periodo darebbe quasi sempre «favorevole». · Scartata: un atteso calcolato ora, senza aver deciso
con il controller quale periodo copre.

**DL-347 — Cambiata l'analisi di capacità, se cambia l'unità di misura la capacità per pezzo si richiede.**

**DL-348 — Centro, oggetto, orizzonte e ipotesi non sono dati di calcolo della decisione:** descrivono il documento. Completa DL-344 rispettando il contratto comune
delle elaborazioni.

**DL-349 — Un'alternativa a cui manca un importo ferma Calcola,** se quel costo o ricavo oggi esiste: il messaggio elenca le voci, e lo zero si scrive. Vale anche per una
sostituzione senza flussi. Con più alternative l'esito porta il nome della migliore. · Scartata: leggere zero, che faceva vincere l'alternativa ancora vuota.

**DL-350 — Preventivo: l'esito parla di offerta** («Presentare l'offerta», «Sotto il margine obiettivo: 6,7% contro 15,0%», «Sotto il costo pieno») e il confronto va dal
prezzo al margine. · Scartata: «Accetta / Rifiuta ordine», che accanto a un margine positivo non diceva perché.

**DL-351 — Mix: un prodotto nuovo nasce senza limite di domanda; con una sola risorsa il consumo si scrive una volta sola.** · Scartata: massimo zero, che dava un mix
vuoto senza avviso.

**DL-352 — Il Responsabile legge una nota quando la vista non può ricevere i costi fissi dei suoi centri** (cliente, canale). · Scartata: mostrarli in una riga in più, che
si confonderebbe con i costi comuni.

### Dopo il quarto giro di ronin (RN-165…167)

**DL-353 — Mix: il consumo passa dalla riga alla risorsa solo se qualcuno l'ha scritto; quello di un prodotto aggiunto dopo si chiede.** Corregge DL-351: il valore 1
proposto dal sistema stava in una colonna nascosta e poteva scegliere il mix sbagliato. Chi consuma davvero 1 lo scrive nei consumi. · Scartata: tenere visibili tutte e
due le tabelle, cioè due posti per la stessa cifra.

**DL-354 — La capacità per pezzo appartiene all'unità di misura dell'analisi con cui è stata scritta.** Togliere l'analisi la azzera, come cambiarla con una di misura
diversa; un'altra analisi nella stessa misura la conserva. Completa DL-347.

**DL-355 — Una voce che ha un importo in un'alternativa lo chiede in tutte, compresa la situazione attuale;** lo zero si scrive. Lo stesso per i flussi di una
sostituzione. Completa DL-349. · Scartata: controllare solo le voci di oggi, che lasciava a zero i costi nuovi.

**DL-356 — Un preventivo a margine zero dice «Pari al costo pieno, nessun margine»,** non «Sotto il costo pieno».

**DL-357 — Una quantità negativa nel budget è rifiutata:** falserebbe prezzo e pareggio. Resi e storni previsti si scrivono come minore quantità. · Scartata: accettarla
con un avviso.

### Dopo la terza prova da utente

**DL-358 — Calcola senza voci si ferma.** Un make or buy legge da solo la scheda di costo, e se non la trova chiede i costi interni; generica, sostituzione e
preventivo chiedono costi e ricavi. · Scartata: calcolare con zero, che dava «Produci» con costo interno nullo.

**DL-359 — Tipo e livelli di uno schema usato da un'elaborazione calcolata non cambiano;** il nome sì. Il messaggio elenca le elaborazioni. · Scartata: copiare lo schema
dentro ogni elaborazione, cioè una seconda copia della stessa configurazione.

**DL-360 — Cambiando prodotto, prezzo di acquisto e volume restano.** Sono scritti da chi prepara la decisione e stanno accanto al prodotto; si azzera solo ciò che veniva
da una fonte del prodotto di prima. · Scartata: azzerare anche questi.

**DL-361 — Negli elenchi di redditività le percentuali non si aggregano:** la media delle percentuali non è la percentuale del gruppo.

### Dopo il sesto giro di ronin (RN-169…171)

**DL-362 — Ogni cifra che entra nell'esito è scritta, letta da una fonte o confermata a zero.** Una regola sola al posto dei controlli caso per caso: prezzo di acquisto,
prezzo offerto, costo variabile, volume impegnato e margine perso non scritti si chiedono; lo zero vero si conferma con il pulsante. Nel mix un prodotto senza costo
variabile dà un avviso, perché un servizio può non averne. · Scartata: campi obbligatori nella maschera, che uno zero soddisfa.

**DL-363 — Anche il modo di leggere un oggetto di costo** (piano, attributo) **non cambia se lo leggono elaborazioni di direct costing calcolate.** Completa DL-359.

**DL-364 — Nel pareggio il costo fisso negativo è rifiutato solo se scritto a mano;** quello ricavato dalle righe di un centro può avere più storni che costi.

**DL-365 — Un ordine speciale più grande dell'intera capacità pratica esce con un avviso:** rinunciare a tutte le altre vendite non basta. · Scartata: il rifiuto,
perché la capacità in più si può comprare e allora se ne scrivono i costi.

## Specifica 04 — ABC, ABM e Time-Driven ABC (29/12/2026)

**DL-366 — Le regole nuove della specifica 04 valgono dentro una versione del modello ABC.** Livello obbligatorio, blocchi e approvazione scattano su attività, risorse ed
elaborazioni con «Versione del modello» compilata; chi non usa le versioni tiene cifre, controlli e schermate di oggi. Le voci nuove nascono dentro la versione in bozza. ·
Scartata: creare d'ufficio un «Model 0» a tutti, che avrebbe bloccato elaborazioni già in uso per dati mai chiesti prima.

**DL-367 — `cmc_tdabc` resta un modulo e diventa un'estensione di `cmc_abc`.** Equazioni di tempo e tempi misurati lavorano dentro l'elaborazione ABC (modello ibrido); la
vecchia elaborazione autonoma resta leggibile e calcolabile, e un pulsante porta risorse e attività in una versione del modello. · Scartata: assorbire il modulo e
disinstallarlo, che cancella i dati dei clienti per un guadagno solo interno.

**DL-368 — Un solo lettore di documenti, generico, con un elenco chiuso di tipi.** Conteggi dei driver, equazioni di tempo e storia dei documenti leggono ordini, consegne,
fatture e ordini di lavoro senza un modulo ponte per tipo; un tipo compare quando il suo modulo è installato. · Scartata: sei moduli ponte. Scartato anche l'elenco aperto a
qualunque tabella: farebbe leggere dati riservati a chi configura un driver.

**DL-369 — Il confronto tradizionale/ABC è un modulo ponte nuovo, `cmc_abc_comparison`,** che si installa da solo dove ci sono ABC e full costing. · Scartata: far dipendere
`cmc_abc` dal full costing.

**DL-370 — «Il salvataggio richiede conferma» = casella «Confermo comunque» accanto all'avviso.** Finché è spenta il salvataggio si ferma con il testo dell'avviso; accesa,
resta scritto che qualcuno ha confermato. · Scartata: una finestra di conferma, che non lascia traccia e non vale per importazioni.

### Lotto A1 — versione del modello e dizionario

**DL-371 — Valore aggiunto: quattro classi nuove (VA1…VA4) accanto alle tre di prima.** Le vecchie VA, BVA e NVA restano leggibili, così le elaborazioni passate non cambiano;
lo spreco somma VA3, VA4 e NVA. · Scartata: convertire le attività già classificate, che richiederebbe un giudizio del Controller su ognuna.

**DL-372 — Le bande di efficienza della specifica sono un attributo nuovo, «Margine di miglioramento» (classi 1-5).** La scala fornita oggi va al contrario (E1 = efficienza
molto bassa): rinominarla avrebbe rovesciato i giudizi già dati. · Scartata: rietichettare E1…E5.

**DL-373 — La macro-attività è una scheda a sé, non un'attività padre,** così non si confonde con un nodo che porta costo. · Scartata: riusare la gerarchia processo/attività.

**DL-374 — Centro, processo e driver mancanti si controllano all'approvazione della versione, non al salvataggio.** · Scartata: obbligatori subito, che impedisce di
scrivere il dizionario per gradi.

**DL-375 — La materialità si misura sul costo del centro;** il 5% esatto non è segnalato e un'attività raggruppata conta con il peso della macro-attività.

**DL-376 — Le ore e i costi già marcati con un'attività seguono la versione nuova.** Una riga marcata con l'attività del Model 0 entra in un'elaborazione del Model 1 tramite
l'attività di origine. · Scartata: rimarcare le righe a ogni versione.

**DL-377 — Solo il Controller approva, archivia e copia una versione; l'Analista modifica solo le bozze.** Un modello approvato e non ancora usato da elaborazioni confermate
resta modificabile, come dice la specifica.

**DL-400 — Le attività di un'altra versione non entrano in un'elaborazione:** il costo marcato su di loro resta «non assegnato», mai perso. · Scartata: ignorarlo, che rompe
la conservazione.

**DL-401 — Una copia di versione porta con sé ipotesi e storia dei giudizi, con autore e data;** cancellando una bozza la catena delle origini si ricuce.

**DL-402 — Un solo modello approvato per periodo e azienda, di qualunque tipo.**

**DL-403 — I giudizi di una campagna li scrive il Responsabile del centro o il Controller;** Direzione e Analista leggono.

**DL-411 — «Attributi da assegnare» sta sotto Performance → Contabilità per responsabilità,** dove il Responsabile di centro arriva; la sezione ABC per quel ruolo è chiusa.
Mostra solo le campagne aperte; il costo compare solo se la campagna non è alla cieca.

### Lotto A2 — risorse e questionari dei tempi

**DL-378 — L'attività di una riga di ore resta un campo solo.** Un piano analitico «Attività», se il Controller lo crea, compila quel campo; un'attività scritta a mano vince. ·
Scartata: il motore che legge anche la colonna del piano (due fonti, conto doppio) e il piano precaricato, che aggiunge una colonna a tutti.

**DL-379 — Dentro una versione le righe di ore non portano costo:** il personale è già sul centro. · Scartata: sommare il valore del timesheet, cioè contarlo due volte.

**DL-380 — Copertura dei timesheet.** Sopra la soglia (90%) le ore registrate prendono tutto il costo; sotto, il costo si divide per le ore pagate e il resto è «non assegnato».
Le ore pagate sono una misura del centro; se mancano non si giudica la copertura.

**DL-381 — Questionario dei tempi:** l'80% esatto è rifiutato, come dice il messaggio della specifica; un questionario compilato si riapre per cambiarlo; le quote scritte a mano
sull'elaborazione lo sostituiscono. Centro senza responsabile: il questionario va al Controller che apre la campagna.

**DL-382 — Il superfringe va a tutti i gruppi di personale in base agli addetti.** · Scartata: scegliere i gruppi uno per uno.

**DL-383 — Il gruppo di chi registra ore su un progetto è il centro del dipendente,** letto con un punto di estensione in `cmc_base` che `cmc_hr_timesheet` compila. · Scartata:
un controllo «il campo esiste» dentro `cmc_abc`.

**DL-433 — È «riga di ore» solo una riga in unità di tempo che non viene da un documento contabile.** Una fattura di consulenza a ore resta un costo. · Scartata: ogni riga in ore.

**DL-434 — Un questionario vale solo se copre tutto il periodo dell'elaborazione;** a parità vince l'inizio più recente.

**DL-435 — La campagna dei questionari crea un'attività in agenda, senza e-mail** per ogni gruppo.

**DL-436 — L'Analista prepara le versioni in bozza** (ipotesi, risorse, attività); approvazione, copia e archiviazione restano al Controller. Completa la DL-377.

### Lotto A3 — driver e conteggi dai documenti

**DL-384 — Le regole di conteggio sono schede del driver e si sommano** (fatture più note di credito). Ogni regola ha una sola destinazione: un ordine va ai prodotti o al
cliente, mai a entrambi. · Scartata: campi sul driver.

**DL-385 — L'indice di complessità riusa i componenti pesati già presenti.** · Scartata: un secondo elenco valore/peso.

**DL-386 — Livello del driver diverso da quello dell'attività:** dentro una versione si può confermare; fuori resta rifiutato come oggi. Anche il blocco per quantità zero
vale solo dentro una versione.

**DL-387 — Le quantità lette da un'elaborazione confermata non si cambiano, non si cancellano e non si ricontano,** né dall'Analista né dal Controller; il conteggio notturno
salta quei mesi.

**DL-388 — I documenti di origine si riaprono dalla regola, al momento.** Se un documento è annullato dopo la conferma l'elenco può differire dalla quantità, che resta quella
confermata. · Scartata: salvare l'elenco dei documenti di ogni quantità, per il volume.

**DL-389 — I documenti senza oggetto di costo non si contano, e la finestra dice quanti sono.** · Scartata: saltarli in silenzio.

**DL-390 — Un oggetto di costo intermedio è una scheda sua** (nome, driver di ribaltamento), agganciata al registro degli oggetti.

**DL-412 — L'oggetto di costo può avere un oggetto padre, solo per raggruppare;** nessun motore lo legge, quindi un'elaborazione calcolata non cambia se la gerarchia cambia.
Modifica la regola della Fase 1 (AD-106: «nessuna gerarchia sull'oggetto»). · Scartata: gerarchie solo come attributi, che la specifica §5.3 non accetta.

**DL-413 — Il blocco delle quantità vale per mese, azienda e driver, anche per righe nuove:** aggiungere una riga cambia la quantità quanto modificarla.

**DL-414 — Una quantità scritta a mano o importata non è mai sostituita dal conteggio.**

**DL-415 — La nota di miglioramento sui driver di durata è un consiglio, non un obbligo.** La specifica la dà obbligatoria, ma bloccherebbe i driver già in uso.

**DL-443 — Le quote dei documenti condivisi si arrotondano sul totale di driver e mese,** non documento per documento. · Scartata: documento per documento, che dà sempre il centesimo allo stesso oggetto (100 volte 5 minuti farebbero 8,00 ore invece di 8,33).

**DL-444 — «Conta dal gestionale» si apre sul mese corrente;** da un'elaborazione prende il suo periodo. I driver precaricati restano archiviati e si trovano con il filtro «In archivio».

### Lotto A4 — elaborazione multistadio e capacità

**DL-391 — Un controllo di conservazione rosso non solleva un errore: l'elaborazione resta in bozza, senza cifre, con il controllo rosso in vista.** · Scartata: fermarsi con
un errore, che annullerebbe anche la riga del controllo.

**DL-392 — Senza scheda di capacità la tariffa usa la quantità effettiva;** si ferma solo una scheda con capacità pratica zero. · Scartata: capacità obbligatoria ovunque.

**DL-393 — Varianze con segno, positivo = favorevole.** Entrano nel controllo: risorse = oggetti + struttura + inutilizzata + non assegnato − varianze di spesa e di volume.

**DL-394 — Oltre il 100% di utilizzo tutto il costo fornito va agli oggetti, con un avviso.** Fuori da una versione resta l'errore di oggi. · Scartata: volume × tariffa, che
creerebbe costo mai speso.

**DL-395 — Volume sopra il budget ma dentro la capacità:** la capacità inutilizzata è tutta prevista, mai un'imprevista negativa.

**DL-396 — La capacità di picco non usata va ai beneficiari in parti uguali, il resto al titolare.** La capacità di picco la imposta il Controller.

**DL-397 — Un'attività secondaria che nessuno usa resta a livello struttura.**

**DL-398 — Per periodo chiuso ed elaborazione già usata restano i messaggi comuni della suite,** più precisi di quelli della specifica (nominano mese ed elaborazione).

**DL-399 — Il mese di picco è proposto con un avviso sugli straordinari:** nei dati non c'è un segno che li distingua.

**DL-437 — L'elaborazione usa le schede di capacità delle attività;** quelle delle risorse si calcolano e si mostrano, e le legge il Time-Driven ABC. La riga scritta a mano
sull'elaborazione prevale sulla scheda.

**DL-438 — Con una spesa di budget la tariffa è budget ÷ capacità; senza, il costo fisso va a capacità pratica e il variabile segue il volume.** Con tariffa di budget o storica
tutta la differenza è varianza di volume, come chiede FS-0405 AC-09.

**DL-439 — Prodotti e ordini non possono essere beneficiari della capacità di picco:** la capacità non usata non arriva mai a un prodotto.

**DL-440 — La distinta delle attività si salva al calcolo.** Le elaborazioni calcolate prima dell'aggiornamento non l'hanno: vanno ricalcolate per vederla. · Scartata:
ricostruirla all'apertura, che per un'elaborazione confermata darebbe cifre di oggi.

**DL-441 — Il Responsabile di centro vede le elaborazioni con versione, limitate ai suoi centri,** tranne durante una campagna alla cieca aperta.

**DL-442 — Il metodo reciproco è sempre attivo fra attività che si servono a vicenda.** Prima il calcolo si fermava con un errore. · Scartata: un'opzione da accendere.

**DL-459 — Il Responsabile legge i costi delle attività dei suoi centri, ma non quelli delle risorse né i risultati.** FS-0402 (il questionario non mostra importi) e FS-0404 (il Responsabile apre i suoi pool) si toccano: il questionario resta senza importi, i pool del suo centro si aprono, e durante una campagna alla cieca si chiudono.

**DL-460 — Una riga della matrice sotto il 100% conta come completa se lo scarto vale meno della tolleranza dell'azienda (1,00).** Sopra, l'elaborazione resta in bozza con il controllo rosso.

### Lotto A6 — confronto tradizionale / ABC

**DL-404 — Il confronto rapido già presente nell'elaborazione ABC resta com'è;** il modulo nuovo confronta due elaborazioni confermate e non lo legge né lo scrive.

**DL-405 — Ricavi e prezzi vengono dall'elaborazione di full costing, congelati.** · Scartata: rileggere le fatture, che muoverebbe un confronto confermato.

**DL-406 — Il costo tradizionale è il costo complessivo;** il costo di periodo che non arriva a un prodotto è una riga della riconciliazione.

**DL-407 — Causa della differenza:** la quota tradizionale si abbina all'attività con lo stesso driver, le altre attività valgono zero dal lato tradizionale. · Scartata:
spalmare il costo tradizionale su tutte le attività.

**DL-408 — Matrice volume/complessità:** la complessità è il costo per unità di lotto e di prodotto; a parità di soglia il volume è basso e la complessità alta. La soglia
di evidenza riusa quella già presente (10%).

**DL-409 — «Differenza zero» si controlla sui totali delle due elaborazioni,** non sulla somma dei prodotti; un prodotto presente in un solo metodo è dichiarato e non evidenziato.

**DL-410 — Esempio Trimake:** la specifica non stampa la ripartizione per prodotto dei driver. I test usano una ripartizione che riproduce tutti i totali della specifica, e un
secondo caso con quella del libro. Da confermare con chi ha scritto la specifica.

**DL-416 — Nel confronto ogni totale nasce dalla sua elaborazione;** niente cifre a quadratura, che nasconderebbero uno scarto fra i due metodi. Il costo che un prodotto passa a
un altro si toglie dal primo; un ordine su un prodotto assente da una delle due elaborazioni è rifiutato.

**DL-445 — Le ore dei fogli ore trasferite alle commesse sono una riga a sé nella riconciliazione.** Senza schede di costo il full costing legge i centri dopo il trasferimento, l'ABC no: senza la riga la differenza sembrerebbe inspiegata.

**DL-446 — La matrice dei quadranti è un kanban a quattro colonne.** · Scartata: una tabella 2×2 su misura, codice in più per la stessa lettura.

**DL-447 — Le soglie dei quadranti stanno nelle Impostazioni e su ogni confronto, senza una voce di menu propria.** Diverso dalla specifica (§6): salvare le Impostazioni richiede un amministratore, quindi la voce non servirebbe al Controller, che cambia le soglie sul confronto.

**DL-448 — Il Responsabile vede i prodotti dei confronti in «Prodotti: tradizionale e ABC»,** senza i pulsanti verso le due elaborazioni, a cui non ha accesso.

**DL-461 — Il questionario dei tempi si può scrivere anche dal Responsabile, ma solo nelle risposte:** ogni altro campo gli viene rifiutato dal server. · Scartata: la sola lettura sul questionario, che bloccava il salvataggio delle quote.

**DL-462 — L'Analista non duplica versioni e non cancella né versioni né risorse;** non può spostare attività o risorse in una versione approvata.

**DL-463 — «Ore da classificare»: l'Analista le vede, ma l'attività delle ore altrui la cambia chi ha i diritti sui fogli ore di tutti.** È la regola standard di Odoo e non viene aggirata. Resta fra le domande aperte.

**DL-464 — Le assegnazioni delle risorse si leggono nell'elaborazione, senza una voce di menu propria.** Diverso dalla specifica (FS-0402 §6): fuori dall'elaborazione quelle righe non hanno un periodo.


### Lotto A5 — costo per oggetto, whale curve, prezzi

**DL-417 — Il conto economico del cliente ha due metodi: «a strati» (quello di oggi, predefinito) e «ABC»,** scelto a mano o imposto quando l'elaborazione ABC usa una versione
del modello. · Scartata: dedurlo sempre dalla versione.

**DL-418 — Base delle percentuali:** la curva dei clienti usa l'utile dei clienti (646), quella dei prodotti il risultato operativo (4.000.000). Sono le basi che la specifica
stampa nei suoi esempi. · Scartata: una base unica, che contraddice uno dei due.

**DL-419 — Tutto il costo ABC di un prodotto va sulle unità vendute;** un prodotto non venduto tiene la sua riga. · Scartata: costo unitario × quantità, che lascia uno scarto.

**DL-420 — La redditività per ordine legge gli ordini di vendita presenti nell'elaborazione ABC;** il ricavo è l'imponibile dell'ordine. · Scartata: usare le fatture come ordini.

**DL-421 — Soglie dei quadranti:** predefinite sull'azienda, valori sull'elaborazione, modificabili dal Controller anche dopo la conferma. Spostano la matrice, mai una cifra.

**DL-422 — Un ricavo senza cliente è un avviso, non un errore.**

**DL-423 — L'onere sul capitale per linea usa la media fra capitale iniziale e finale.**

**DL-465 — Un conto economico che non quadra con l'elaborazione ABC ferma il calcolo con un errore,** come chiede FS-0408 §11. · Scartata: una riga di controllo rossa.

**DL-466 — Il costo ABC su oggetti che nessuno strato nomina (per esempio le commesse) va nella riga cliente senza nome.** Niente si perde e il totale resta quello dell'elaborazione.

**DL-467 — Un prodotto ordinato ma mai venduto si valorizza allo standard del mese dell'ordine.** · Scartata: zero, che darebbe margini falsi.

**DL-468 — Con l'ABC, un cliente con ricavo zero o negativo sta in «Senza ricavi».** Una percentuale su un ricavo negativo non dice niente.

**DL-469 — Il tasso di capacità inutilizzata è costo inutilizzato ÷ costo ABC degli oggetti.** · Scartata: sul costo totale delle attività.

**DL-470 — Un'elaborazione usata da una simulazione di prezzo non si cancella.**

**DL-471 — Con tariffa di budget o storica le varianze di spesa e di volume finiscono nel costo non attribuito del conto economico.** Una riga propria non è nella specifica.

**DL-472 — Il Responsabile ha due voci in Performance → Contabilità per responsabilità: «Costi delle mie attività» e «Capacità delle mie attività».** Vede solo i suoi centri. · Scartata: aprirgli la scheda dell'elaborazione, che contiene i risultati di tutti.

**DL-473 — Un'elaborazione rifiutata si riconosce da un avviso rosso e dalla scheda «Controlli» in prima posizione;** resta in bozza e senza cifre.

**DL-474 — «Capacità inutilizzata» si raggruppa per elaborazione e poi per responsabile,** così periodi diversi non si sommano. · Scartata: solo per responsabile.

**DL-475 — I beneficiari del picco non si mostrano al Responsabile:** non ha diritti sugli oggetti di costo, e la scheda gli dava errore.


### Lotto A7 — Time-Driven ABC e tempi misurati

**DL-424 — I centesimi di arrotondamento si distribuiscono da gruppo ad attività a documento.** · Scartata: la quadratura sul documento più grande, come scrive la specifica:
nel suo esempio lo scarto è 37,68 € e darebbe a un documento un costo di −30,10 €.

**DL-425 — Oltre il 100% nel Time-Driven ABC i documenti tengono la tariffa standard** e l'eccedenza è una varianza di volume favorevole. Diverso dalla DL-394, ma è quello che
chiede FS-0406 (il costo di un documento non dipende da quanti altri ce ne sono).

**DL-426 — I minuti teorici sono la media mensile del calendario** nella validità della versione. · Scartata: i giorni esatti del mese, che muoverebbe la tariffa ogni mese.

**DL-427 — Le equazioni di tempo hanno versioni proprie dentro la versione del modello;** un documento usa quella valida alla sua data. Una letta da un'elaborazione confermata
non si modifica, si crea la versione successiva.

**DL-428 — Riservatezza:** l'utente si legge durante la rilevazione e non si salva da nessuna parte. Responsabile e Direzione vedono solo aggregati e conteggi per motivo, non
le singole osservazioni. · Scartata: osservazioni senza nome, che con una sola addetta restano un controllo sulla persona.

**DL-429 — Gruppi, equazioni e misure li scrive il Controller;** l'Analista calcola e rileva, il Responsabile convalida e commenta.

**DL-430 — «Due periodi consecutivi» = periodi adiacenti.** Un periodo entro soglia o non misurato fa ripartire il conto.

**DL-431 — Un documento annullato si esclude dalla media, ma chiude l'intervallo di quello dopo.** Le varianti di percorso ignorano la «Bozza» iniziale.

**DL-432 — Il passaggio dal vecchio TDABC crea un gruppo per risorsa;** le caratteristiche diventano termini dell'equazione e i codici già presenti nella versione non si toccano.

**DL-476 — La Direzione non legge le singole osservazioni dei tempi,** benché legga ogni altro dato dell'Analista (DL-117): con una sola addetta un'osservazione è un controllo sulla persona (DL-428).

**DL-477 — Il tempo di attraversamento conta anche gli eventi sotto un minuto.** Zero minuti lavorativi (documento inviato e confermato di domenica) è un risultato vero. · Scartata: la soglia minima delle misure.

**DL-478 — I minuti non si arrotondano nei calcoli, solo i costi.** Arrotondare per documento cambierebbe la capacità usata.

**DL-479 — Una risorsa di un gruppo di tempo non può stare anche nelle righe dei driver, e un'attività con un'equazione non può avere quantità verso gli oggetti:** l'elaborazione si ferma con un messaggio, perché il costo verrebbe contato due volte.

**DL-480 — Un gruppo di tempo senza risorse blocca l'approvazione della versione.**

**DL-481 — `cmc_tdabc` ora dipende da `cmc_abc`, `mail` e `resource`.** L'aggiornamento le installa da solo e i dati del vecchio Time-Driven ABC non cambiano: si riportano con una procedura guidata.


### Lotto A8 — Report ABM, simulazione, prototipo e aggiornamento

**DL-449 — Costo ABC nella varianza = costo unitario dell'elaborazione di riferimento × volume effettivo.** Senza riferimento la varianza è la sola capacità inutilizzata. La soglia (15%) è in valore assoluto e scatta solo sopra.

**DL-450 — Le azioni strategiche le approva la Direzione o il Controller, quelle operative solo il Controller.** L'Analista non approva mai.

**DL-451 — Alla scadenza il questionario si chiude con le quote precedenti,** comprese le risposte lasciate a metà. Il giorno della scadenza vale ancora. · Scartata: lasciarlo aperto, e l'elaborazione non lo troverebbe.

**DL-452 — Il prototipo calcola i costi da addetti × retribuzione annua, in proporzione al periodo.** Scrivere il risultato nella versione è un pulsante a parte, del Controller.

**DL-453 — Il ricavo perso per un'eliminazione si scrive a mano:** `cmc_abc` non conosce i ricavi.

**DL-454 — Responsabile, evidenza e conferma dell'eliminazione sono obbligatori solo se l'elaborazione di partenza ha una versione.** Le iniziative esistenti non hanno un responsabile e non si bloccano.

**DL-455 — I costi delle filiali sono un'estrapolazione fuori dal controllo di conservazione.** · Scartata: ripartire sulle filiali il costo dell'elaborazione, che cambierebbe i totali.

**DL-456 — L'invecchiamento del modello ha una riga per centro.** Un centro mai studiato conta come vecchio; la varianza guarda gli ultimi 6 mesi.

**DL-457 — Le soglie dell'aggiornamento stanno sulla versione del modello, quella della varianza sull'azienda.** Una versione nuova eredita quelle di partenza.

**DL-458 — Il tempo reale di attraversamento arriva dal Time-Driven ABC con un punto di estensione;** senza quel modulo la colonna resta vuota. Lo stesso vale per l'organico, senza dipendere da `hr`.

**DL-482 — Nessuno script di migrazione per i report ABM:** le iniziative esistenti nascono «Proposta»; le elaborazioni già calcolate non hanno righe di processo e filiale finché non si ricalcolano. · Scartata: ricostruirle, che toccherebbe elaborazioni confermate.

**DL-483 — Una simulazione impedisce di riportare in bozza la sua elaborazione, un report di varianza no:** la prima documenta una decisione, il secondo si ricalcola.

**DL-484 — In una simulazione non possono stare insieme un'attività e un oggetto che la usa:** il risparmio verrebbe contato due volte.

**DL-485 — La sensibilità propaga la variazione lungo i flussi già calcolati;** l'elaborazione non si ricalcola e non si tocca.

**DL-486 — Alla scadenza, un questionario senza quote precedenti valide resta aperto con quello che è stato scritto.** Precisa la DL-451. · Scartata: azzerarlo e chiuderlo, che cancellerebbe il lavoro fatto.

**DL-487 — I fatti delle misure di prestazione si sommano lungo la catena delle versioni,** come le etichette analitiche (DL-376).

**DL-488 — Sensibilità e invecchiamento sono calcoli al volo, riservati ad Analista e Controller.** Dodici mesi esatti non sono ancora «vecchio».

**DL-489 — Una campagna di attributi aperta non blocca l'approvazione della versione.** Le risposte si scrivono finché un'elaborazione confermata non blocca la versione. · Scartata: il blocco, che lascerebbe l'approvazione in mano a chi non ha ancora risposto.

**DL-490 — Il campo «Conto economico» compare solo se c'è un'elaborazione ABC collegata,** e lo stesso vale per le soglie dei quadranti: le elaborazioni a strati restano come prima.

**DL-491 — La curva della balena dei clienti si legge in «% dell'utile dei clienti»,** la base della DL-418. · Scartata: «% del risultato operativo».

**DL-492 — Una riga di simulazione di prezzo propone solo attività dell'elaborazione collegata:** le omonime di un'altra versione darebbero tariffa zero.

**DL-493 — Accanto al costo di un processo si legge la mediana del suo tempo di attraversamento nel periodo dell'elaborazione.** Con più misure sullo stesso processo vale la più lunga, cioè il passaggio più ampio. · Scartata: sommarle o mescolarle, perché i passaggi possono sovrapporsi.

**DL-494 — La nuova versione di un'equazione chiede la data in una finestra.** · Scartata: la data di oggi, che darebbe la validità sbagliata senza dirlo.

**DL-495 — La Direzione vede tempi di attraversamento e varianti di processo, non le rilevazioni né le proposte;** il Responsabile trova le sue sotto Performance.

**DL-496 — Le righe di osservazione non mostrano il nome del documento, solo gli orari e «Apri documento».** Il nome può contenere quello di una persona. Diverso dall'esempio della specifica.

**DL-497 — «Prova su un documento» e il filtro dei documenti li usa solo chi può scrivere l'equazione;** agli altri il filtro darebbe «dominio non valido».

**DL-498 — Con una campagna alla cieca aperta, il Responsabile non legge nessun costo ABC della sua azienda, di qualunque versione.** I costi della versione precedente sono quasi uguali. · Scartata: chiudere solo la versione in campagna.

**DL-499 — I totali aziendali di un'elaborazione li legge dalla Direzione in su,** con o senza campagna.

**DL-500 — Un tempo non si lega mai a una persona:** misure, varianti ed equazioni rifiutano percorsi e filtri che passano da utenti o dipendenti. Precisa DL-428 e DL-476. I conteggi di quantità tengono i loro filtri. · Scartata: avvisare soltanto.

**DL-501 — Sotto 3 osservazioni valide una rilevazione non mostra media né mediana:** con una sola osservazione la media è l'osservazione stessa. L'Analista legge comunque le osservazioni.

**DL-502 — Il piano d'azione resta sul menu «Iniziative di miglioramento»,** che gli utenti conoscono già; il Responsabile trova «Le mie azioni» sotto Performance, senza elaborazioni né costi.

**DL-503 — Prototipo, aggiornamento, invecchiamento e sensibilità sono menu di Analista e Controller.** La Direzione legge versioni e confronto, come dice la specifica.

**DL-504 — Il prototipo lo apre il Controller e lo compila l'Analista.** I gruppi di clienti profilati li scrive solo «Genera»: cancellarne uno sposterebbe il costo su altri clienti.

**DL-505 — Il costo della qualità mostra conformità e non conformità, con le percentuali nella scheda dell'elaborazione;** il potenziale di miglioramento mostra accanto la ripartizione per centro.

**DL-506 — Con la regola della DL-500 cadono anche i filtri su messaggi, follower e attività dei documenti,** e i campi che copiano un dato di una persona.

**DL-507 — Il Responsabile commenta una proposta di aggiornamento dei tempi senza vederne l'effetto in euro;** legge i gruppi di tempo dei suoi centri senza costo né tariffa, e non apre le varianti di processo.

**DL-508 — Una rilevazione che ha già le cifre non cambia misura né periodo:** se ne crea un'altra.

**DL-509 — Il processo è un livello del dizionario attività, non un'anagrafica a parte:** stessa gerarchia, stessi attributi, un solo posto dove cercarlo. · Scartata: una nuova entità «Processo», come scrive la FS-0401 §5.2, che duplicherebbe codice, centro e versione.

**DL-510 — «Tipo» e «Uso» di una versione (FS-0412 §5.1) sono due campi:** il primo dice prototipo, strategico o operativo; il secondo, «Stadio», dice base ripetibile o sistema integrato, e nel prototipo non compare.

**DL-511 — L'avviso «durate molto diverse» compare sulla rilevazione dei tempi,** quando la dispersione supera la soglia della misura (50% di partenza, modificabile) e l'attività ha un driver di transazione.

**DL-512 — Nel confronto il Responsabile vede solo le attività dei suoi centri;** un'attività senza centro non la vede, e l'attività principale della riga è per la Direzione. · Scartata: mostrarle, perché sono costi di altri.

**DL-513 — Con una campagna aperta sulla versione, i quattro giudizi li scrive direttamente solo il Controller;** gli altri passano dalla campagna. Precisa la DL-403.

**DL-514 — Il titolare di un'azione legge obiettivi e scadenze, non il costo dell'attività né i risparmi calcolati.** Durante una campagna alla cieca si chiudono anche le attività dietro i suoi clienti; i margini restano.

**DL-515 — Le cifre di un calcolo non si possono scrivere alla creazione di un'elaborazione,** in tutta la suite: prima erano rifiutate solo in modifica.

**DL-516 — Le date di un'equazione di tempo sono vuote finché non esiste una seconda versione dell'equazione.** Servono solo a separare due versioni della stessa equazione: l'anno appartiene alla versione del modello. Copiato il modello e spostata la validità, i tempi continuano a valere. · Scartata: date copiate dal modello, perché nell'anno nuovo nessun documento veniva misurato e tutto il costo finiva in capacità inutilizzata; e date che seguono il modello, perché rompevano il confronto fra versioni sullo stesso periodo.

**DL-517 — Un'elaborazione fuori dalla validità della sua versione si calcola con un avviso, ma non si conferma.** · Scartata: blocco al calcolo, che impedirebbe il confronto di FS-0412 US-02.

**DL-518 — I centri con costi e senza una risorsa nel modello compaiono nei controlli in giallo, con nomi e importo.** Non fermano il calcolo: un centro può restare fuori apposta.

**DL-519 — In una simulazione due attività collegate, anche attraverso altre, si simulano una alla volta;** lo stesso vale per un'attività e un oggetto che la riceve attraverso altre. Il costo della prima è già dentro la seconda: sommarle prometterebbe un risparmio più alto della spesa. Estende la DL-484.

**DL-520 — «Meno esecuzioni» su un'attività a tempo conta i documenti, non i minuti:** il minutaggio medio per documento resta quello dell'elaborazione.

**DL-521 — La misura senza un termine scelto si confronta con l'equazione intera, e la proposta sposta solo la base della differenza.** I termini restano. Se la base diventasse negativa non nasce una proposta: il messaggio dice di misurare i termini. · Scartata: durata del documento al posto della base, che contava due volte i termini.

**DL-522 — I giorni senza una versione valida dell'equazione si segnalano nell'elaborazione,** e l'eliminazione dell'ultima versione restituisce il periodo alla precedente.

**DL-523 — I report ABC e ABM si aprono sull'ultima elaborazione confermata dell'azienda,** o sull'ultima calcolata se nessuna è confermata. Il filtro si può togliere. · Scartata: somma di tutte le elaborazioni, che mostrava 2.117.400 € per un'elaborazione da 322.200.

**DL-524 — Tariffe, percentuali e quantità di driver diversi non hanno un totale.**

**DL-525 — «Calcola» su una versione del modello senza archi inseriti prende le quantità dai fatti del periodo.** Se il driver non ha quantità, il messaggio dice mese e menu. Le elaborazioni senza versione non cambiano.

**DL-526 — Ogni elaborazione confermata porta il nastro «Confermata»; la riporta in bozza solo il Controller,** con un avviso che nomina la perdita dei risultati confermati. Vale per tutta la suite.

**DL-527 — Compilatore del questionario: responsabile del centro, poi titolare del centro di responsabilità, poi il Controller.** Cambiando il compilatore si sposta il da-fare.

**DL-528 — La vecchia scala di valore aggiunto (VA, BVA, NVA) resta leggibile sulle attività senza versione e non si propone più nelle campagne.** I giudizi sono campi separati nella scheda attività.

**DL-529 — Per il Responsabile i link a schede che non può aprire sono testo semplice.**

**DL-530 — Un confronto fra elaborazioni legge unità del driver quando una sola delle due misura l'attività in minuti;** se sono tutte e due in minuti resta in minuti.
Vale per iniziative, scostamenti ABM, confronto fra unità e calibrazione del budget. · Scartata: minuti contro documenti, che davano risparmi e scostamenti falsi.

**DL-531 — La tariffa pubblicata è sempre per una unità del driver.** Vale anche per il costo unitario di processo, che conta i documenti veri del cliente: con la quantità media
ogni cliente avrebbe avuto il costo medio dell'azienda. Prezzi e servizio completo contano invece un documento medio.

**DL-532 — Nel cruscotto la capacità inutilizzata viene dall'elaborazione ABC del periodo se contiene tempi;** il vecchio TDABC autonomo resta per chi non usa il modello ibrido.

**DL-533 — «Elimina prodotto, cliente o canale» è un solo tipo di decisione;** lo sconto negativo si legge «Maggiorazione sul listino».

**DL-534 — Il nome della versione accanto all'attività compare solo dove si sceglie fra copie;** documenti di più tipi per lo stesso cliente aprono l'elenco dei costi per documento.

**DL-535 — L'unità della quantità usata la decide il motore una volta sola e la salva sulla riga di costo dell'attività** (`in_minutes`, `driver_unit_qty`); chi legge non la deduce.
Nasce da RN-176, seconda obiezione sullo stesso punto. · Scartata: un'altra correzione lettore per lettore.

| Attività | Driver | Quantità usata | In unità del driver | Tariffa pubblicata |
|---|---|---|---|---|
| Senza equazione, o secondaria con equazione | qualsiasi | unità del driver | la stessa | per unità del driver |
| Primaria con equazione | nessuno | minuti | documenti | nessuna (manca il driver) |
| Primaria con equazione | transazione, quantità del driver nel periodo **uguale** al numero dei documenti cronometrati | minuti | documenti | per documento medio |
| Primaria con equazione | transazione, quantità del driver **diversa** (conta righe, importi, o solo una parte dei documenti) | minuti | non esiste | nessuna, con avviso e i due numeri |
| Primaria con equazione | transazione, nessuna quantità e nessuna regola | minuti | documenti, per ipotesi: a schermo si legge «documenti» e non si confronta | per documento medio |
| Primaria con equazione | durata, in un'unità di tempo | minuti | minuti convertiti (ore) | per ora |
| Primaria con equazione | durata senza unità di tempo, o intensità | minuti | non esiste | nessuna, con avviso |

«Non esiste» non è zero: iniziative, scostamenti ABM, costo di processo e calibrazione del budget non danno la cifra e lo dicono (RN-180).

**DL-536 — La distinta del budget prende anche le attività a tempo,** in unità del driver; quelle senza unità le nomina in un avviso. · Scartata: solo gli archi, che perdeva in silenzio
il costo delle attività a tempo.

**DL-537 — Gli archi letti dalle quantità sono segnati «Dalle quantità» e «Calcola» li rilegge ogni volta. Se l'utente ne aggiunge, cambia o elimina uno, tutti gli archi di quell'attività
diventano suoi** e perdono il segno. Se li elimina tutti, l'attività torna senza scelta e «Calcola» la riempie di nuovo. «Calcola» riempie ogni attività rimasta senza archi.
Precisa la DL-525 (RN-177, RN-181). · Scartata: riempirli solo la prima volta, che lasciava cifre vecchie senza dirlo.

**DL-538 — «Ultimo calcolo» è una sola elaborazione per ogni azienda attiva, uguale per tutti i profili** (Responsabile compreso, che ne vede solo le sue righe). Precisa la DL-523 (RN-178, RN-179).

| Elaborazioni dell'azienda | Quella di riferimento |
|---|---|
| Almeno una confermata con costi | la confermata con la data di fine più recente |
| Nessuna confermata | la calcolata con la data di fine più recente |
| Senza date | dopo tutte quelle con date |
| Senza costi (report ABC), o senza righe del report (redditività) | mai: aprirebbe vuoto il report |

Scartata: un avviso sopra ogni report.

**DL-539 — Le quantità dei driver non hanno più il totale in elenco,** e la schermata ha lo stesso nome del menu. · Scartata: tenere un totale che somma unità diverse.

**DL-540 — Registrare il beneficio di un'iniziativa mette la data di oggi se manca.** · Scartata: renderla obbligatoria, che blocca il salvataggio per un dato quasi sempre uguale a oggi.

**DL-541 — Anche i report di redditività si aprono sull'ultimo calcolo** (stessa regola della DL-538, un solo punto di codice in `cmc_base`). · Scartata: togliere i totali, che servono.

**DL-542 — «Costo per processo» mostra le quantità nell'unità del driver, con l'unità scritta accanto;** i minuti solo quando il driver non ha un'unità di tempo.
· Scartata: minuti ovunque, che accanto al nome del driver si leggevano come documenti.

**DL-543 — Sconto e maggiorazione: importo fatturato meno listino.** Positivo = maggiorazione, negativo = sconto. Corregge la DL-533, che aveva le etichette al contrario. I valori salvati non cambiano.

**DL-544 — La versione di un gruppo di tempo si cambia solo quando non ha risorse (anche archiviate), equazioni né attività a percentuale;** altrimenti il campo è bloccato e il salvataggio rifiutato.
· Scartata: togliere da sole le risorse dell'altra versione, che al salvataggio le cancellava dal database (RN-182).

**DL-545 — Invariante delle unità: una quantità in unità del driver esiste solo se coincide con la quantità del driver nel periodo.** Vale allo stesso modo per
quantità inserite e contate; «Calcola» aggiorna prima quelle contate, e nei mesi bloccati da un'elaborazione confermata e mai caricati applica le regole del driver. Se tornano
ma qualche documento non ha un oggetto di costo, la tariffa è per documento, su tutti i documenti, e non si confronta (RN-187, RN-188). I documenti senza oggetto di costo non entrano nel confronto, perché il driver non li conta. Completa la DL-535 (RN-183, RN-186).
· Scartata: confrontare il tipo di documento della regola, che dava per uguali 20 consegne urgenti e 100 consegne.

**DL-546 — I costi di un ordine di produzione hanno il giorno dell'azienda, non quello di chi lo chiude.** Fuso: quello del calendario di lavoro dell'azienda, che si vede
e si corregge a schermo; senza calendario, quello del suo indirizzo; altrimenti UTC. Vale per materiali, lavorazioni, anomalie senza centro e componenti resi da uno smontaggio, anche sulle righe create da Odoo stesso (RN-002, RN-004). Le righe già registrate
tengono la loro data.
· Scartata: il fuso dell'utente, come fa `cmc_stock`: lo stesso ordine cambierebbe mese secondo chi lo chiude, e un lavoro pianificato userebbe UTC.
· Scartata: riscrivere le righe vecchie con l'aggiornamento: possono stare in mesi già chiusi o consegnati.

**DL-547 — Un solo giorno per tutta la suite: quello dell'azienda.** La regola della DL-546 passa in `cmc_base` (`company_tz`, `company_day`, `company_bounds` in
`cmc_utils.py`) e vale per ogni data e ora che diventa un giorno o un mese: raccolte per mese, documenti contati e misurati a tempo, puntualità, righe di magazzino,
scostamenti standard, avanzamento commesse, margine per ordine, giorno di firma delle decisioni, lavori notturni di raccolta, promemoria e centri di responsabilità.
Una riga di magazzino con data contabile forzata tiene quella. Le date scritte da una persona («oggi» in una schermata) restano nel fuso di chi le scrive.
· Scartata: il fuso di chi lancia. Lo stesso ordine cambiava mese secondo l'utente, e con un lavoro pianificato si usava UTC.
· Scartata: il fuso dell'indirizzo, usato finora dalla puntualità: non si vede in nessuna schermata.

**DL-548 — `cmc_base` dipende da `resource`** (modulo base di Odoo; i suoi menu stanno in Impostazioni → Funzioni tecniche, visibili solo in modalità sviluppatore). Dà a ogni azienda un calendario, dove il fuso si legge e si corregge. Un aggiornamento lo
installa da solo se manca. · Scartata: usare il calendario solo se c'è: installare le Risorse umane dopo cambierebbe i mesi senza dirlo.

**DL-549 — Niente si riscrive con l'aggiornamento.** Mesi chiusi, elaborazioni confermate, righe registrate e puntualità già calcolata restano come sono. Il lavoro notturno
corregge da solo il mese scorso e quello corrente; i mesi aperti più vecchi vanno raccolti di nuovo, altrimenti un documento a cavallo conta in due mesi (RN-002). Due strumenti:
`scripts/count_company_day_shift.sql` li elenca prima, `scripts/refresh_company_day_months.py` li raccoglie dopo. Accanto a un mese chiuso o a un'elaborazione confermata il doppione resta.
· Scartata: ricalcolare tutto con una migrazione: cambierebbe numeri già consegnati.

**DL-550 — Il confronto con le giacenze di Odoo si ferma alla mezzanotte dell'azienda** (`cmc_full_costing_stock`, RN-001). Una data semplice Odoo la chiude alla mezzanotte UTC: un
pezzo entrato all'una di notte del mese dopo dava una differenza che non esiste. · Scartata: tenere il taglio UTC per restare uguali al report di Odoo: quel report può avere una riga in più, il nostro confronto no.

**DL-551 — Senza ordini di lavoro, i materiali di un ordine di produzione hanno il giorno della chiusura, non la fine prevista.** Odoo scrive la chiusura solo dopo aver
scaricato i materiali: il costo prendeva la data pianificata, passata o futura. Ora sta nello stesso giorno della quantità prodotta. Le righe già registrate tengono la loro data.
Scelta dell'utente il 30/12; chiude la domanda 17 dell'area 04.
· Ribalta la scelta di prima, che usava la fine prevista per non spostare al mese dopo un ordine registrato in ritardo: Odoo non chiede quando la produzione è finita davvero, e la data
pianificata non lo dice. Una produzione finita a novembre ma chiusa in Odoo a dicembre conta quindi a dicembre: per averla a novembre va chiusa entro il mese.
· Gli ordini **con** ordini di lavoro non cambiano: materiali e trasferimento restano al giorno in cui finisce l'ultima lavorazione. Portarli alla chiusura li allinea alla quantità
prodotta, ma stacca il trasferimento dalla riga che Odoo registra sul centro di lavoro (RN-001 di ronin): è la domanda 19.
· Limite, già presente prima (RN-003): Odoo aggiorna la data solo dall'ultimo ordine di lavoro della lista. Se è annullato resta la fine prevista, anche futura; se le lavorazioni finiscono
fuori ordine vale la fine sbagliata. Domanda 20.
· Scartata: spostare le righe vecchie con l'aggiornamento. Possono stare in mesi già chiusi o consegnati; `scripts/count_mrp_cost_days.sql` le conta.

**DL-552 — Con ordini di lavoro, i costi hanno il giorno dell'ultima lavorazione conclusa; se non ce n'è nessuna, quello della chiusura.** Una sola regola per materiali, trasferimenti
e anomalia «centro mancante», mai oltre la chiusura: il calendario può spostare nel futuro una lavorazione già conclusa (RN-005). Odoo aggiorna la data dell'ordine solo dall'ultima lavorazione della lista: se era annullata restava la fine prevista, anche futura; se le lavorazioni
finivano fuori ordine valeva la fine sbagliata. Negli ordini normali non cambia niente. Un componente aggiunto dopo la chiusura va ora con gli altri materiali. Le righe già registrate
tengono la loro data. Scelta dell'utente il 30/12; chiude la domanda 20 dell'area 04 e il limite di DL-551.
· Scartata: usare la chiusura per tutti. Stacca il trasferimento dalla riga che Odoo registra sul centro di lavoro (domanda 19).
