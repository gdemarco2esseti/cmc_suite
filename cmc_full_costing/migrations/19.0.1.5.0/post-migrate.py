import logging

_logger = logging.getLogger("cmc_full_costing_post_migrate_1_5_0")


def migrate(cr, version):
    # why: E1 (AD-131) takes the stamped direct lines out of the pool in standard mode too. Done runs are
    # certified and are NOT rewritten (their quotas keep a NULL driver, the new pool table starts empty): the log
    # tells who must reset and recompute them to get the new number
    cr.execute(
        """
        SELECT run.id, run.name
          FROM cmc_costing_run run
         WHERE run.state = 'done'
           AND run.prime_cost_source = 'standard'
           AND EXISTS (
                SELECT 1
                  FROM account_analytic_line line
                  JOIN cmc_cost_object obj ON obj.id = line.cmc_cost_object_id
                 WHERE line.cmc_directness = 'direct'
                   AND NOT COALESCE(line.cmc_excluded, false)
                   AND obj.res_model = 'product.product'
                   AND obj.company_id = run.company_id
                   AND (line.company_id IS NULL OR line.company_id = run.company_id)
                   AND line.date BETWEEN run.date_from AND run.date_to)
        """
    )
    for run_id, name in cr.fetchall():
        _logger.warning(
            "Costing run %s (%s) is done in standard mode with stamped direct lines in its period: its overhead was "
            "computed with the direct cost still in the pool. Reset and compute it again to apply AD-131.",
            run_id, name,
        )
