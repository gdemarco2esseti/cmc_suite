# Close-out — FS-0112, regola unica per i mesi chiusi — 28/12/2026

Ramo `claude/specs-2026-12-fase2-01-lotto-e-c1eaed`. Specifica: `docs/functional-specs_fase2-01-mesi-chiusi.md` (v0.4).
Decisioni: DL-227, 228, 229, 250. Il ramo sarà unito in locale nel Lotto F da un'altra sessione.

## Cosa fa ora
- Il costo di un documento di magazzino o produzione segue sempre il suo valore. Un mese chiuso non cambia: la differenza entra nel
  primo mese aperto, con la data di competenza originale. Chi lavora non viene fermato.
- Il calcolo della differenza sta in un solo punto (`cmc_base`); prima era scritto tre volte.
- Filtro «Competenza di un altro mese» in Controllo di gestione → Rilevazione costi → Registrazioni di costo.

## Cosa cambia per chi lavora (regola 22)
- **Produzione, anche a mese aperto:** correggere o aggiungere un materiale dopo la fine dell'ordine cambia il suo costo, e riallinea
  tutti i materiali di quell'ordine. Un ordine concluso senza centro prende il costo alla prima correzione dopo averlo impostato.
- **Produzione:** annullare o eliminare un ordine di lavoro con il cronometro acceso non lascia più costi.
- **Centro cambiato dopo la conclusione:** costi, correzioni e smontaggi restano sul centro originale.
- **Magazzino, anche a mese aperto:** correzioni e resi seguono il conto della voce originale, non la configurazione di oggi.
- **Analista e Controller:** vedono in un mese aperto differenze che riguardano mesi chiusi.

## Rilascio
| Modulo | Versione | Script |
|---|---|---|
| cmc_base | 19.0.1.22.0 | nessuno |
| cmc_stock | 19.0.1.2.0 | nessuno |
| cmc_mrp | 19.0.1.8.0 | `migrations/19.0.1.8.0/post-migrate.py`: solo tabelle di collegamento, una volta sola |

Serve `-u` dei tre moduli. Nessuna voce analitica viene scritta dallo script.
**Unione con il Lotto F:** un database già a queste versioni salterebbe gli script del Lotto F con numeri più bassi. I passi dei due
lotti vanno portati in una versione più alta di entrambe, come in DL-224.

## Verifiche
- **Regressione completa** su `cmc_f2_e01`: 4504 test su 4504, 58 nuovi per FS-0112.
- **Moduli da soli, solo Community:** cmc_mrp 137 test, cmc_stock 80, verdi (24 saltati: servono moduli non installati).
  Qui è emerso un difetto precedente, corretto: senza fogli ore, concludere un ordine con il giroconto dei centri dava errore.
- **Aggiornamento:** tre partenze su copie, stesse righe e stessi totali (prima delle correzioni di ronin). Sul codice finale, una
  copia con ordini creati dal codice precedente: base dei costi per azienda, mese e conto identica.
- **A schermo,** su quella copia con il mese segnato chiuso direttamente nel database: un Operatore smonta un ordine vecchio con il
  centro cambiato, nessun errore, voce sul centro originale nel mese dopo. Un Analista la trova con il filtro.
- **Ronin:** due giri. RN-141…143 corrette, ciascuna con il test che prima falliva. Nel secondo giro nessuna obiezione.

## Limiti dichiarati
- §12 della specifica: rivalutazione a mano, stime di trasferimenti annullati, scostamento materiali in AC-07, fogli ore, costo dei
  dipendenti sugli ordini di lavoro (Enterprise), eliminazione di un ordine di lavoro concluso con giroconto.
- Le voci di progetto di ordini vecchi, già nella base accanto al giroconto, ci restano: toglierle cambierebbe i mesi passati.
- Impatto sui dati reali del cliente non misurato. Lint del repo non eseguito. Nessun video-guida (regola 28).

## Segnalato, non corretto
- Un Analista senza diritti di produzione non può calcolare gli scostamenti di costo standard: errore di accesso sullo smontaggio.
