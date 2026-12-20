# CMC – Activity-Based Costing (cmc_abc)

Modulo capillare della suite CMC. Dipende da `cmc_base` e `product`.

## Obiettivo

Costeggiare i prodotti con l'**ABC classico a due stadi**:

- **Stadio 1** – i costi delle risorse confluiscono nei **pool di attività** tramite il
  tag `Attività ABC` sulle righe analitiche.
- **Stadio 2** – ogni pool di attività si ribalta sugli **oggetti di costo** (prodotti)
  in proporzione alle **quantità di driver** consumate, con conservazione dei totali
  (`largest_remainder`).

![Elenco ABC](static/description/abc.png)

## Configurazione (step-by-step)

1. Installa `cmc_abc` (richiede `cmc_base`).
2. Vai in **Configurazione › ABC e ABM › Attività ABC** e crea le **attività**
   (es. *Attrezzaggio*, *Collaudo*) con codice e (opzionale) driver di default.
3. **Tagga i costi**: nelle righe analitiche di costo (*Rilevazione costi › Base di costo › Registrazioni di costo*) valorizza il campo **Attività ABC** per far confluire quel costo nel pool
   dell'attività (stadio 1).

## Utilizzo (step-by-step)

1. **Calcolo costi › Activity-Based Costing › Calcolo ABC** → **Nuovo**.

   ![Form ABC](static/description/abc_form.png)

2. (Opzionale) imposta il periodo *Date From / Date To* per delimitare i pool.
3. Nel tab **Driver attività** aggiungi le righe *attività × prodotto × quantità driver*
   (quanto ogni prodotto consuma di ciascuna attività).
4. Premi **Calcola**. Il tab **Risultati** mostra il costo ABC per prodotto.

   ![Risultati ABC](static/description/abc_form_risultati.png)

## Note

- I pool sono aggregati direttamente sulla colonna-tag (`_read_group`), non plan-aware:
  il tag attività è un'unica colonna sulla riga analitica.
- Il pool è il **costo netto** delle righe con l'**Attività ABC**: i costi si registrano
  in negativo e il sistema ne inverte il segno, quindi un costo di 1.000 con uno storno di
  200 produce un pool di 800. Non è un valore assoluto: gli storni riducono il pool.
- Ricalcolo idempotente (lock `FOR UPDATE`, unlink+create).
- Per l'evoluzione **Time-Driven ABC** (capacità, tariffa €/min, time equations, capacità
  inutilizzata) vedi il modulo `cmc_tdabc`.
