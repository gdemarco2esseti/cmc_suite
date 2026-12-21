# Close-out — Area 01, ridisegno «fotografia salvata alla chiusura» (21/12/2026)

Branch `feat/specs-2026-12-fase2-01`, sopra il Lotto B1 (3eaa5b6). Decisione di Giulia del 21/12: «sì, prima di B2».
Decisioni da DL-076 a DL-085.

## Cosa è cambiato
- **Modello nuovo `cmc.gl.month.balance`.** Alla chiusura di un mese Actual salva il saldo contabile per azienda, mese,
  conto e data di riferimento (`photo`, `baseline`, `carried`). Nasce dall'invariante di DL-076. Non ha interfaccia: gli
  utenti CMC lo leggono, nessuno lo scrive dal client.
- **Lettore `_cmc_window_balances`.**
  - Un mese chiuso legge la sua fotografia.
  - Un mese aperto legge il vivo più le differenze dei mesi chiusi che arrivano in lui. La chiave è il primo giorno del
    mese chiuso, quindi vale la mappatura del mese chiuso (DL-079).
  - Il costo è di 5 query costanti (DL-081/082).
- **Riapertura.** Le differenze ancora in sospeso diventano `carried` sul mese in cui erano arrivate. Il mese riaperto
  legge ancora la sua fotografia, poi il vivo.
- **Riregistrazione.** Una riga riregistrata prende sempre il primo mese aperto dalla sua data (DL-080). Riga analitica
  del motore, voce di coda e `cmc_month` hanno un solo mese di riferimento (DL-083/084).
- **Tolta la guardia DL-070.** Riregistrare con numeri diversi una fattura di un mese chiuso non è più rifiutato. La
  differenza va al primo mese aperto (DL-077).
- **RN-020, RN-021 chiusi; RN-018 ridotto.** All'installazione e all'aggiornamento (migrazione 19.0.1.11.0) si
  fotografano i mesi già chiusi.
- `cmc_account` passa da 19.0.1.10.0 a 19.0.1.11.0.

## Catalogo
- **(a) test.**
  - `cmc_account`: 354 test, 0 falliti.
  - Regressione a 22 moduli: 3.543 test, 0 falliti (21/12, 11:43).
  - Test nuovi:
    - `test_f2_01c_photograph.py`: 24 test, con I1 (un mese chiuso non si muove), I2 (AC-15 = 0 in ogni mese) e I3
      (la somma dei mesi è uguale al vivo);
    - `test_f2_01d_reference_month.py`: tabella di 21 casi, 3 stati × 7 eventi.
- **(b) ronin.** Tre giri (8, 9, 10).
  - RN-022…026: corrette, con i numeri.
  - RN-027: dichiarata (DL-085).
  - Verdetto del giro 10: CONSOLIDA.
- **(c) prova sui dati.**
  - Copia di `cmc_demo` aggiornata alla 19.0.1.11.0, senza errori.
  - Chiusura di un mese su tre aziende: la fotografia è uguale al vivo al centesimo. Per esempio Delta Servizi marzo
    2026: −269.220,00. La prova è stata annullata con un rollback.
- **(d) i18n.** Modello e campi tradotti in `cmc_account/i18n/it.po`; `msgfmt -c` passa.
- **(e) non fatto.**
  - pre-commit e pylint-odoo non girati.
  - Nessuna prova a schermo: il modello non ha interfaccia, e le videate di quadratura sono le stesse del Lotto B1.
  - `cmc_corso` non misurato.

## Cosa cambia per chi lavora (regola 22)
- **Contabile.**
  - Può rimettere in bozza e riregistrare con numeri diversi una fattura di un mese di controllo chiuso: il
    messaggio «The period of … is closed» non c'è più.
  - Il mese chiuso non cambia. La differenza appare nel primo mese aperto, con i suoi storni.
- **Controller.**
  - I mesi chiusi restano fermi anche dopo annullamenti e cancellazioni di fatture.
  - Caso dichiarato (RN-027): con un mese riaperto che contiene righe riregistrate più avanti, non approvare
    esclusioni che partono dopo quel mese prima di averlo richiuso. Se lo fai, la quadratura del mese riaperto mostra la
    differenza, da correggere prima di chiuderlo.
- **Installazione e aggiornamento.** Il `-u cmc_account` fotografa i mesi già chiusi dal vivo, una volta sola.

## Chi deve agire dopo
- **Giulia:** decide la corsia di consolidamento (domanda 1), prima di B2.
- **Rilascio:** nessuno, finché la PR non viene rivista. Il codice è solo sul branch; non è su stage né in produzione.

## Domande aperte
1. **Corsia di consolidamento «un mese di riferimento»** (DL-085, 1-1,5 giorni). Chiude RN-027 e la famiglia di
   obiezioni su chi scrive e chi legge.
   - **(a, raccomandata)** farla prima di B2;
   - **(b)** andare avanti con B2 e lasciare RN-027 dichiarato.
2. Le domande 2-6 del Lotto B1 e le 8 del Lotto A restano quelle elencate in `CLOSEOUT_fase2-01-lotto-B1.md` e
   `CLOSEOUT_fase2-01-lotto-A.md`.
