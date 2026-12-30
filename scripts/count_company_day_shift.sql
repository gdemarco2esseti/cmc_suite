-- Read-only (one temporary table), to run before the update. Documents whose month changes with the day of the company (DL-547): dated in the
-- first hours of a month where the company works, still the month before in UTC. Usage: psql -d <database> -f scripts/count_company_day_shift.sql
-- They were counted in utc_month by the scheduled actions. The daily action corrects the previous and the current month only: an older
-- document counts in both months, also when both are open, until utc_month is collected again (scripts/refresh_company_day_months.py).
-- Read the first table first: where the timezone is UTC or wrong, correct it on the working calendar of the company and run again.
-- one_closed = documents with only one of the two months closed: the closed month keeps its figures, so the document can count
-- in both months (utc_month closed) or in none (company_month closed).
-- confirmed_runs = confirmed calculations on either month: they keep their figures, so the same can happen between two of them.
SELECT c.id AS company_id, c.name AS company, COALESCE(rc.tz, p.tz, 'UTC') AS timezone
  FROM res_company c
  JOIN res_partner p ON p.id = c.partner_id
  LEFT JOIN resource_calendar rc ON rc.id = c.resource_calendar_id
 ORDER BY c.id;

CREATE TEMP TABLE cmc_day_source (kind text, company_id int, moment timestamp);
SELECT to_regclass('public.sale_order') IS NOT NULL AS has_sale, to_regclass('public.stock_move') IS NOT NULL AS has_stock,
       to_regclass('public.mrp_production') IS NOT NULL AS has_mrp, to_regclass('public.purchase_order') IS NOT NULL AS has_purchase \gset
\if :has_sale
INSERT INTO cmc_day_source SELECT 'sales orders', company_id, date_order FROM sale_order WHERE state = 'sale';
\endif
\if :has_stock
INSERT INTO cmc_day_source SELECT 'stock moves', company_id, date FROM stock_move WHERE state = 'done';
INSERT INTO cmc_day_source SELECT 'transfers', company_id, date_done FROM stock_picking WHERE state = 'done';
INSERT INTO cmc_day_source SELECT 'scraps', company_id, date_done FROM stock_scrap WHERE state = 'done';
\endif
\if :has_mrp
INSERT INTO cmc_day_source SELECT 'manufacturing orders', company_id, date_finished FROM mrp_production WHERE state = 'done';
INSERT INTO cmc_day_source SELECT 'work orders', p.company_id, w.date_finished FROM mrp_workorder w JOIN mrp_production p ON p.id = w.production_id
    WHERE w.state = 'done';
\endif
\if :has_purchase
INSERT INTO cmc_day_source SELECT 'purchase orders', company_id, date_approve FROM purchase_order WHERE state = 'purchase';
\endif

WITH months AS (
    SELECT s.kind, s.company_id, date_trunc('month', s.moment)::date AS utc_month,
           date_trunc('month', s.moment AT TIME ZONE 'UTC' AT TIME ZONE COALESCE(rc.tz, p.tz, 'UTC'))::date AS company_month
      FROM cmc_day_source s
      JOIN res_company c ON c.id = s.company_id
      JOIN res_partner p ON p.id = c.partner_id
      LEFT JOIN resource_calendar rc ON rc.id = c.resource_calendar_id
)
SELECT m.kind, m.company_id, m.utc_month, m.company_month, count(*) AS documents,
       count(*) FILTER (WHERE (old.id IS NULL) <> (new.id IS NULL)) AS one_closed,
       (SELECT count(*) FROM cmc_run_register r
         WHERE r.company_id = m.company_id AND r.version_id IS NULL AND r.confirmed_on IS NOT NULL
           AND r.date_from < m.company_month + interval '1 month' AND r.date_to >= m.utc_month) AS confirmed_runs
  FROM months m
  LEFT JOIN cmc_control_period old ON old.company_id = m.company_id AND old.date = m.utc_month AND old.version_id IS NULL AND old.state = 'closed'
  LEFT JOIN cmc_control_period new ON new.company_id = m.company_id AND new.date = m.company_month AND new.version_id IS NULL AND new.state = 'closed'
 WHERE m.utc_month <> m.company_month
 GROUP BY 1, 2, 3, 4
 ORDER BY 1, 2, 3;
