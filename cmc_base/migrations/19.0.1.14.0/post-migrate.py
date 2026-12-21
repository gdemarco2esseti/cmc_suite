import logging

_logger = logging.getLogger(__name__)

def migrate(cr, version):
    # the inverse of the stored compute of cmc_center_type / cmc_is_period; only where the typology is empty, so a second
    # run changes nothing; no driver is set, the constraints are not re-run on old data
    cr.execute(
        """
        UPDATE account_analytic_account SET
               cmc_center_typology = CASE cmc_center_type
                   WHEN 'auxiliary' THEN 'auxiliary' WHEN 'intermediate' THEN 'productive' WHEN 'final' THEN 'productive'
                   ELSE 'functional' END,
               cmc_center_level = CASE cmc_center_type WHEN 'auxiliary' THEN 'intermediate' WHEN 'intermediate' THEN 'intermediate'
                   ELSE 'final' END,
               cmc_cost_destination = CASE WHEN cmc_center_type = 'final' THEN 'product'
                   WHEN cmc_center_type IS NULL THEN 'period' END
         WHERE cmc_center_typology IS NULL AND (cmc_center_type IS NOT NULL OR cmc_is_period)
        """
    )
    # an undated link is an assignment since ever; every link of the old N:M is kept
    cr.execute(
        """
        INSERT INTO cmc_responsibility_assignment
               (responsibility_id, center_id, date_from, company_id, create_uid, create_date, write_uid, write_date)
        SELECT rel.responsibility_id, rel.center_id, DATE '1900-01-01', resp.company_id, 1, NOW() AT TIME ZONE 'UTC', 1, NOW() AT TIME ZONE 'UTC'
          FROM cmc_responsibility_center_account_rel rel
          JOIN cmc_responsibility_center resp ON resp.id = rel.responsibility_id
         WHERE NOT EXISTS (
               SELECT 1 FROM cmc_responsibility_assignment a
                WHERE a.responsibility_id = rel.responsibility_id AND a.center_id = rel.center_id)
        """
    )
    cr.execute(
        "SELECT center_id FROM cmc_responsibility_center_account_rel GROUP BY center_id HAVING COUNT(*) > 1"
    )
    if shared := [row[0] for row in cr.fetchall()]:
        _logger.warning("Cost centers %s belong to several responsibility centers: all links kept, fix the overlap by hand.", shared)
