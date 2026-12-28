# Specifiche Funzionali — CMC suite, righe di sistema nei mesi chiusi (Odoo 19)

> Documento: Functional Specifications · Stato: DRAFT · Versione: 0.4 · Autore: Giulia De Marco · 28/12/2026
> Fonti: FS-0105 (periodi di controllo), FS-0108 (fonti operative), DL-007, DL-008, DL-021, DL-028, AD-206, DL-212, DL-215,
> DL-216, DL-226 punto 4.

## Tracciabilità requisiti → spec
| Requisito | Decisione scouting | Spec | Modulo base |
|---|---|---|---|
| RF-BAS-026 (periodi di controllo), FS-0108 (fonti operative), DL-226 punto 4 | CUSTOM: né Odoo né OCA hanno mesi chiusi per la sola contabilità analitica (scouting di FS-0105) | FS-0112 | moduli della suite |

---

## FS-0112 — Regola unica per le righe di sistema nei mesi chiusi

### 1. Metadati
| Campo | Valore |
|---|---|
| Titolo feature | Una sola regola per i costi scritti da magazzino e produzione quando il loro mese è già chiuso |
| Requisiti coperti | RF-BAS-026, completamento di FS-0108; chiude la domanda aperta di FS-0105 §15 «registrazioni arrivate dopo la chiusura» |
| Decisione scouting | CUSTOM |
| Autore / Data | Giulia De Marco · 28/12/2026 |
| Versione doc / Stato | 0.4 · Draft (sviluppata e provata, 28/12) |
| Modulo target (proposto) | cmc_base, con adeguamento di cmc_stock e cmc_mrp |
| Versione Odoo / Tipo | 19.0 · Modulo custom |

### 2. Obiettivo
- **Problema.** Magazzino e produzione scrivono costi da soli, anche su un mese che il Controller ha già chiuso. La regola
  decisa è una (il mese chiuso non cambia, la differenza va nel primo mese aperto, l'operatore non viene mai fermato), ma ogni
  modulo la applica per conto suo e non in tutti i casi. Misurato con i test il 28/12, salvo dove indicato:

| Caso | Oggi |
|---|---|
| Prelievo, vendita, scarto, rettifica di inventario | Regola applicata |
| Ore di un centro di lavoro | Regola applicata |
| Ordine di lavoro annullato, costo in un mese chiuso | Il costo resta e nessuna riga lo compensa |
| Materiali di un ordine di produzione, mese di fine chiuso | L'operatore viene fermato da un errore |
| Materiali corretti dopo la fine dell'ordine | Il costo non segue la correzione, nemmeno a mese aperto |
| Costo delle ore sul progetto dell'ordine di produzione | L'operatore viene fermato da un errore; la voce del progetto è trattata come una voce del centro di lavoro |
| Prelievo per un progetto di un prodotto senza natura di consumo | Il magazziniere viene fermato da un errore |
| Prelievo per un progetto portato a zero | Il magazziniere viene fermato da un errore |
| Smontaggio in un mese chiuso | L'operatore viene fermato da un errore |
| Ordine di lavoro eliminato, costo in un mese chiuso | Il costo resta e nessuna riga lo compensa |
| Ore in un mese chiuso, ordine concluso dopo con il giroconto dei centri (dal codice, non misurato) | Il costo delle ore esce dal mese già chiuso |

- **Soluzione proposta.** Una sola regola, scritta in un solo punto e usata da tutte le fonti operative.
- **Valore atteso.** I mesi chiusi non cambiano, chi lavora in magazzino o in produzione non incontra errori del controllo di
  gestione, e ogni nuova fonte eredita la regola senza riscriverla.

### 3. Ruoli e permessi
| Ruolo (business) | Livello | Cosa può fare | Profilo nuovo? |
|---|---|---|---|
| Magazziniere, Operatore di produzione | operativo | Lavora come sempre; non vede costi né errori del controllo | no |
| Analista CdG | operativo | Vede le differenze e il mese a cui si riferiscono | no |
| Controller | configurazione | Come l'Analista; chiude e riapre i mesi | no |
| Responsabile, Direzione | consultazione | Vedono le differenze del proprio perimetro, come ogni altro costo | no |

### 4. User story
- **US-01** — Come Controller, voglio che un mese chiuso non cambi per effetto di magazzino e produzione, in modo da poter usare i
  numeri pubblicati.
- **US-02** — Come Magazziniere o Operatore, voglio correggere un documento anche se il suo mese è chiuso, in modo da non dover
  chiedere niente al controllo di gestione.
- **US-03** — Come Analista, voglio che il costo totale di un documento segua il suo valore attuale, in modo da non avere costi
  mancanti o doppi.
- **US-04** — Come Analista, voglio trovare i costi che riguardano un altro mese, in modo da spiegare il mese corrente.

### 5. Informazioni gestite
Nessuna entità nuova. Si usano due informazioni già presenti sulla voce di costo:
| Informazione | Tipo | Dove appare | Descrizione | Compilata da |
|---|---|---|---|---|
| Data | data | voce di costo | Primo giorno del primo mese aperto, per una differenza | sistema |
| Data di competenza | data | voce di costo | Data originale del costo; vuota se la voce è nel suo mese | sistema |

### 6. Configurazione
- **Menu operativo:** Controllo di gestione → Rilevazione costi → Registrazioni di costo, con il nuovo filtro «Competenza di un
  altro mese».
- **Parametri:** nessuno. La regola vale per tutte le aziende.

### 7. Flussi funzionali

#### 7.0 Invariante
Per ogni documento operativo, conto analitico e natura:
1. la **somma delle voci di costo è uguale al valore attuale del documento**, su tutti i mesi;
2. una voce di un mese chiuso **non cambia e non si cancella**;
3. la differenza entra nel **primo mese aperto dopo quello del costo**, con la data di competenza originale;
4. l'operatore **non riceve mai un errore** per un mese chiuso.

**Ordini di lavoro con giroconto dei centri.** Le voci scritte da Odoo che il giroconto sostituisce (quella del centro di lavoro e
quella del progetto) seguono la stessa regola e restano fuori dalla base dei costi. Nessuna eccezione.

#### 7.1 Happy path
| # | Passo utente | Evento | Comportamento atteso |
|---|---|---|---|
| 1 | Il Magazziniere preleva 10 pezzi a 30,00 per MAN il 15/10 | alla conferma del prelievo | Costo di 300,00 su MAN, 15/10 |
| 2 | Il Controller chiude ottobre | alla chiusura | Ottobre è fermo a 300,00 |
| 3 | Il 04/11 il prelievo si corregge a 1 pezzo | al salvataggio | Ottobre resta 300,00; a novembre entra −270,00 con competenza 15/10 |
| 4 | L'Analista apre le voci di costo di novembre con il filtro «Competenza di un altro mese» | all'apertura | Vede la voce di −270,00 e la sua competenza |

#### 7.2 Percorsi alternativi / errori
| Scenario | Evento | Comportamento |
|---|---|---|
| Correzione con il mese ancora aperto | al salvataggio | Come oggi per ogni fonte: il totale segue il documento, nel mese del costo |
| Seconda correzione dopo la chiusura | al salvataggio | Entra solo la nuova differenza, calcolata su tutte le voci del documento |
| Anche il mese della prima differenza è chiuso | al salvataggio | La seconda differenza va nel primo mese aperto successivo |
| Correzione che non cambia il valore | al salvataggio | Nessuna voce nuova |
| Documento annullato o portato a zero | all'annullamento | La voce del mese chiuso resta; una voce opposta entra nel primo mese aperto |
| Odoo ricalcola il costo su un altro conto (cambio di progetto) | al salvataggio | Voce opposta sul conto vecchio e voce piena sul nuovo, nel primo mese aperto |
| Centro di costo cambiato a mano su un prelievo o un ordine già concluso | al salvataggio | Il costo resta sul centro originale, e le correzioni successive lo seguono |
| Mese riaperto | alla riapertura | Le differenze già scritte restano dove sono; le correzioni nuove seguono la regola del mese aperto |
| Voce inserita a mano in un mese chiuso | al salvataggio | Rifiutata, come oggi (DL-007) |

### 8. Impatto su documenti e movimenti ⭐
Solo voci di costo analitiche. **Nessuna scrittura di contabilità generale, nessun movimento di magazzino cambia.**

#### 8.1 Ordine di produzione finito il 20/10, materiali 500,00 sul centro MON, ottobre chiuso
| Mese | Voce | Importo | Competenza |
|---|---|---|---|
| Ottobre | Materiali | 500,00 | — |

#### 8.2 Dopo la correzione dei materiali a 620,00 il 05/11
| Mese | Voce | Importo | Competenza |
|---|---|---|---|
| Ottobre | Materiali | 500,00 | — |
| Novembre | Materiali, differenza | 120,00 | 20/10 |

#### 8.3 Collegamenti automatici
- Ogni differenza resta collegata allo stesso documento della voce originale, con lo stesso conto e la stessa natura.
- La riconciliazione fra contabilità generale e analitica legge la differenza nel mese in cui entra, come oggi per il magazzino.

### 9. Fatturazione elettronica / SDI
Non applicabile.

### 10. Acceptance criteria (DATO / QUANDO / ALLORA) ⭐

**AC-01** *(da US-01, US-02)* — correzione di un prelievo
- **DATO CHE** un prelievo di 300,00 su MAN è in ottobre e ottobre è chiuso
- **QUANDO** il Magazziniere lo corregge a 30,00
- **ALLORA** non riceve errori, ottobre resta 300,00 e nel primo mese aperto c'è −270,00 con competenza ottobre

**AC-02** *(da US-03)* — seconda correzione
- **DATO CHE** l'AC-01 è avvenuto
- **QUANDO** il prelievo si corregge a 60,00
- **ALLORA** entra solo +30,00 e il totale del documento è 60,00

**AC-03** *(da US-03)* — seconda correzione dopo un'altra chiusura
- **DATO CHE** l'AC-01 è avvenuto e anche il mese della differenza è chiuso
- **QUANDO** il prelievo si corregge a 60,00
- **ALLORA** +30,00 entra nel mese aperto successivo e i due mesi chiusi non cambiano

**AC-04** *(da US-02)* — materiali di un ordine finito in un mese chiuso
- **DATO CHE** ottobre è chiuso e un ordine di produzione su MON risulta finito il 20/10 con materiali per 500,00
- **QUANDO** l'Operatore di produzione lo conclude
- **ALLORA** non riceve errori e 500,00 entra nel primo mese aperto con competenza 20/10

**AC-05** *(da US-01, US-03)* — materiali corretti dopo la chiusura
- **DATO CHE** i materiali di 500,00 sono in ottobre e ottobre è chiuso
- **QUANDO** la quantità consumata cambia e il valore diventa 620,00
- **ALLORA** ottobre resta 500,00 e nel primo mese aperto entra 120,00

**AC-06** *(da US-03)* — materiali corretti a mese aperto
- **DATO CHE** i materiali di 500,00 sono in un mese aperto
- **QUANDO** il valore diventa 620,00
- **ALLORA** il costo totale dell'ordine per materiali è 620,00, nel suo mese

**AC-07** *(da US-03)* — materiali già riconosciuti da Odoo sul centro
- **DATO CHE** Odoo ha già scritto il costo del materiale sul centro dell'ordine, in un mese poi chiuso
- **QUANDO** l'ordine si conclude
- **ALLORA** l'Operatore non riceve errori, il costo non si conta due volte e la voce del mese chiuso resta com'è, anche nella
  classificazione

**AC-08** *(da US-01, US-03)* — ordine di lavoro annullato
- **DATO CHE** un ordine di lavoro ha 100,00 di costo in ottobre, chiuso
- **QUANDO** l'Operatore annulla l'ordine
- **ALLORA** ottobre resta 100,00 e nel primo mese aperto entra −100,00

**AC-09** *(da US-02, US-03)* — ore sul progetto dell'ordine di produzione
- **DATO CHE** un ordine di produzione è legato a un progetto e le sue ore costano 100,00 in ottobre, chiuso
- **QUANDO** l'Operatore porta le ore da 60 a 90 minuti
- **ALLORA** non riceve errori; sul progetto ottobre resta 100,00 e nel primo mese aperto entra 50,00

**AC-10** *(da US-02)* — prodotto senza natura di consumo
- **DATO CHE** il mese corrente è chiuso e il prodotto non ha una natura di consumo
- **QUANDO** il Magazziniere conferma un prelievo per un progetto
- **ALLORA** non riceve errori e il costo entra nel primo mese aperto con la competenza originale

**AC-11** *(da US-02, US-03)* — movimento portato a zero
- **DATO CHE** un prelievo per un progetto vale 400,00 in ottobre, chiuso
- **QUANDO** la quantità diventa zero
- **ALLORA** il Magazziniere non riceve errori, ottobre resta 400,00 e nel primo mese aperto entra −400,00

**AC-12** *(da US-01)* — voci a mano
- **DATO CHE** ottobre è chiuso
- **QUANDO** l'Analista inserisce, modifica o cancella a mano una voce di costo di ottobre
- **ALLORA** riceve il messaggio del periodo chiuso, come oggi

**AC-13** *(da US-04)* — filtro
- **DATO CHE** novembre contiene costi propri e una differenza di ottobre
- **QUANDO** l'Analista applica «Competenza di un altro mese»
- **ALLORA** vede solo la differenza

**AC-14** *(da US-01)* — azienda per azienda
- **DATO CHE** ottobre è chiuso nell'azienda A e aperto nell'azienda B
- **QUANDO** si correggono documenti di ottobre di entrambe
- **ALLORA** in A la differenza va nel primo mese aperto, in B il costo resta in ottobre

**AC-15** *(da US-03)* — riapertura
- **DATO CHE** l'AC-01 è avvenuto e ottobre viene riaperto
- **QUANDO** il prelievo si corregge a 90,00
- **ALLORA** il totale del documento è 90,00 e la differenza già entrata non si sposta

**AC-09b** *(da US-01)* — ore sul progetto, con giroconto dei centri
- **DATO CHE** l'ordine dell'AC-09 è concluso con il giroconto dei centri e il mese è chiuso
- **QUANDO** l'Operatore cambia le ore
- **ALLORA** non riceve errori, nessuna voce del mese chiuso cambia e la base dei costi di quel mese resta uguale

**AC-16** *(da US-02, US-03)* — smontaggio
- **DATO CHE** ottobre è chiuso e ha materiali per 500,00 di un ordine di produzione
- **QUANDO** l'Operatore smonta il prodotto con data ottobre
- **ALLORA** non riceve errori, ottobre non cambia e nel primo mese aperto entra −500,00

**AC-17** *(da US-01, US-03)* — ordine di lavoro eliminato
- **DATO CHE** un ordine di lavoro ha 100,00 di costo in ottobre, chiuso
- **QUANDO** l'ordine di lavoro viene eliminato
- **ALLORA** ottobre resta 100,00 e nel primo mese aperto entra −100,00

**AC-18** *(da US-01, US-03)* — ore in un mese chiuso, ordine concluso dopo
- **DATO CHE** un ordine di lavoro ha 100,00 di costo in ottobre, chiuso, e l'ordine non è concluso
- **QUANDO** l'ordine si conclude a novembre e nasce il giroconto dei centri
- **ALLORA** la base dei costi di ottobre resta 100,00 e quella di novembre contiene −100,00 insieme al giroconto

**AC-19** *(da US-03)* — correzione due mesi dopo
- **DATO CHE** un prelievo è in ottobre, ottobre è chiuso e novembre è aperto
- **QUANDO** si corregge a dicembre
- **ALLORA** la differenza entra a novembre, il primo mese aperto dopo quello del costo

**AC-20** *(da US-03)* — riapertura, prelievo per un progetto
- **DATO CHE** un prelievo per un progetto ha 400,00 in ottobre e −100,00 a novembre, e ottobre viene riaperto
- **QUANDO** il valore si corregge di nuovo
- **ALLORA** il totale segue il documento e nessuna delle due voci si sposta o si cancella

**AC-21** *(da US-02)* — centro assegnato all'ordine di produzione dopo la chiusura
- **DATO CHE** un ordine di produzione ha costi in un mese chiuso
- **QUANDO** l'Analista gli assegna un centro di costo (l'Operatore non vede il campo)
- **ALLORA** non riceve errori e le voci del mese chiuso non cambiano

**AC-22** *(da US-03)* — scostamenti dopo l'AC-18
- **DATO CHE** l'AC-18 è avvenuto
- **QUANDO** l'Analista calcola gli scostamenti di costo standard dell'ordine
- **ALLORA** ore e costo del lavoro sono quelli dell'ordine, una volta sola

**AC-23** *(da US-03)* — ordine di lavoro annullato con il cronometro acceso
- **DATO CHE** un ordine di lavoro ha 60 minuti registrati e il cronometro acceso
- **QUANDO** viene annullato o eliminato
- **ALLORA** il suo costo totale è zero, a mese aperto e a mese chiuso

**AC-24** *(da US-03)* — centro cambiato, poi smontaggio o correzione
- **DATO CHE** un ordine di produzione è concluso con 500,00 di materiali su MON e il suo centro diventa PRD
- **QUANDO** l'Operatore smonta il prodotto o corregge un materiale
- **ALLORA** la voce entra su MON e su PRD non entra niente, a mese aperto e a mese chiuso

**AC-25** *(da US-03)* — configurazione dei consumi cambiata
- **DATO CHE** una consegna di 300,00 è registrata e la categoria del prodotto cambia momento o natura di consumo
- **QUANDO** la consegna si corregge a 30,00
- **ALLORA** −270,00 entra sul conto e sulla natura originali

### 11. Regole e vincoli
| Regola | Quando | Effetto per l'utente |
|---|---|---|
| Differenza calcolata su tutte le voci del documento, non sull'ultima | a ogni correzione | nessun doppio conteggio |
| Differenza zero in importo e quantità | a ogni correzione | nessuna voce |
| Conto e natura della differenza | alla nascita | quelli della voce originale, anche se la configurazione è cambiata |
| Costo di elaborazione | sempre | la suite non aggiunge letture per ogni documento oltre a quelle che Odoo fa già una alla volta |

### 12. Out of scope
- **Fogli ore:** restano come da DL-216. La data è del dipendente: le ore tardive si segnano e i controlli le riportano.
- **Documenti contabili:** seguono già DL-008 e DL-021.
- **Risultati delle elaborazioni** (ribaltamenti, trasferimento della manodopera, costi figurativi): cambiano solo ricalcolando.
- **Costo dei dipendenti sugli ordini di lavoro** (funzione Enterprise): la suite è per Community. Va dichiarato in consegna.
- **Rivalutazione a mano di un movimento già concluso**, senza cambio di quantità: Odoo non riallinea il costo analitico.
- **Stime di un trasferimento annullato:** Odoo le lascia, anche a mese aperto. Restano fuori dal costo dei consumi (RN-107).
- **Scostamento dei materiali nel caso AC-07:** la voce del mese chiuso non si collega all'ordine, quindi lo scostamento non la
  conta. Collegarla cambierebbe il mese chiuso.
- **Eliminazione di un ordine di lavoro concluso con giroconto dei centri:** è rifiutata, come prima, anche a mese aperto.
- **Riapertura automatica** quando la differenza è grande: la decide il Controller.
- **Correzione dei dati già scritti:** la regola vale dalle modifiche successive all'aggiornamento.

### 13. Mockup / UX attesa
Nessuna schermata nuova. Un filtro in più nelle voci di costo.

### 14. Dipendenze
cmc_base, cmc_stock, cmc_mrp. Nessun modulo nuovo.

### 15. Domande aperte
- [ ] Nessuna bloccante. Da comunicare al cliente: i materiali corretti o aggiunti dopo la fine dell'ordine ora cambiano il costo
  (AC-06).

### Checklist di consegna
- [x] Impatto sui documenti verificato: nessuna scrittura contabile o fiscale
- [x] Acceptance criteria, uno per caso di prova
- [x] Mockup: non necessari
- [x] Dipendenze verificate
- [x] Out of scope dichiarato
