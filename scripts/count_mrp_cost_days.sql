-- Read-only, to run after the update (it needs cmc_workorder_id). Production cost lines whose day is not the right one, in the
-- timezone of the company (DL-546): the last end among the work orders done, never past the closing, or the closing of an order without any (DL-551,
-- DL-552), or the day it was taken apart. Usage: psql -d <database> -f scripts/count_mrp_cost_days.sql
-- cause: "after midnight" = the UTC day was booked; "other date" = any other day, mostly the planned end of the order, booked
-- before cmc_mrp 19.0.1.9.4. A work order counts two lines (its pair), so its cost is counted twice in the amount.
-- Read the first table first: where the timezone is UTC or wrong the other two prove nothing, a zero included.
-- The third table counts the lines core books for a work center without a pair: their right day is the one they were
-- recorded on. The lines of core on a project or, in Enterprise, on an employee are not counted.
-- Correction lines are left out: they carry the date of the line they correct.
SELECT c.id AS company_id, c.name AS company, COALESCE(rc.tz, p.tz, 'UTC') AS timezone
  FROM res_company c
  JOIN res_partner p ON p.id = c.partner_id
  LEFT JOIN resource_calendar rc ON rc.id = c.resource_calendar_id
 ORDER BY c.id;

WITH booked AS (
    SELECT l.id, l.amount, l.company_id, COALESCE(l.cmc_competence_date, l.date) AS booked_day,
           CASE WHEN m.unbuild_id IS NOT NULL THEN m.date
                ELSE LEAST((SELECT max(o.date_finished) FROM mrp_workorder o WHERE o.production_id = mo.id AND o.state = 'done'),
                              mo.date_finished) END AS closed_at
      FROM account_analytic_line l
      LEFT JOIN stock_move m ON m.id = l.cmc_mrp_move_id
      LEFT JOIN mrp_workorder wo ON wo.id = l.cmc_workorder_id
      LEFT JOIN mrp_unbuild u ON u.id = m.unbuild_id
      JOIN mrp_production mo ON mo.id = COALESCE(wo.production_id, u.mo_id, m.raw_material_production_id)
     WHERE mo.state = 'done'
       AND l.id IN (SELECT min(id) FROM account_analytic_line
                     WHERE cmc_mrp_move_id IS NOT NULL OR cmc_workorder_id IS NOT NULL
                     GROUP BY cmc_mrp_move_id, cmc_workorder_id, account_id)
), days AS (
    SELECT b.*, b.closed_at::date AS utc_day,
           (b.closed_at AT TIME ZONE 'UTC' AT TIME ZONE COALESCE(rc.tz, p.tz, 'UTC'))::date AS company_day
      FROM booked b
      JOIN res_company c ON c.id = b.company_id
      JOIN res_partner p ON p.id = c.partner_id
      LEFT JOIN resource_calendar rc ON rc.id = c.resource_calendar_id
)
SELECT company_id,
       CASE WHEN booked_day = utc_day THEN 'after midnight' ELSE 'other date' END AS cause,
       count(*) AS lines,
       count(*) FILTER (WHERE date_trunc('month', booked_day) <> date_trunc('month', company_day)) AS lines_in_another_month,
       sum(abs(amount)) FILTER (WHERE date_trunc('month', booked_day) <> date_trunc('month', company_day)) AS amount_in_another_month
  FROM days
 WHERE booked_day <> company_day
 GROUP BY 1, 2
 ORDER BY 1, 2;

SELECT l.company_id, 'work center, no pair' AS cause, count(*) AS lines,
       count(*) FILTER (WHERE date_trunc('month', l.date) <> date_trunc('month', d.company_day)) AS lines_in_another_month,
       sum(abs(l.amount)) FILTER (WHERE date_trunc('month', l.date) <> date_trunc('month', d.company_day)) AS amount_in_another_month
  FROM account_analytic_line l
  JOIN res_company c ON c.id = l.company_id
  JOIN res_partner p ON p.id = c.partner_id
  LEFT JOIN resource_calendar rc ON rc.id = c.resource_calendar_id
 CROSS JOIN LATERAL (
       SELECT (l.create_date AT TIME ZONE 'UTC' AT TIME ZONE COALESCE(rc.tz, p.tz, 'UTC'))::date AS company_day) d
 WHERE l.cmc_competence_date IS NULL AND l.date <> d.company_day
   AND l.id IN (SELECT r.account_analytic_line_id FROM mrp_workorder_wc_analytic_rel r
                  JOIN mrp_workorder wo ON wo.id = r.mrp_workorder_id WHERE wo.cmc_has_pair IS NOT TRUE)
 GROUP BY 1
 ORDER BY 1;
