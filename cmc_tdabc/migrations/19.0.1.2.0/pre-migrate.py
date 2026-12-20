def migrate(cr, version):
    # M135: the new CHECK refuses a utilization above 100 %
    cr.execute("UPDATE cmc_tdabc_resource SET util_factor = 100 WHERE util_factor > 100")
    cr.execute("ALTER TABLE cmc_tdabc_resource DROP CONSTRAINT IF EXISTS cmc_tdabc_resource_util_factor_positive")
    # M139: the activity code becomes unique per company; a duplicate keeps its oldest record and gets the id as suffix
    cr.execute(
        """UPDATE cmc_tdabc_activity act
              SET code = act.code || '-' || act.id
             FROM (SELECT id, ROW_NUMBER() OVER (PARTITION BY code, company_id ORDER BY id) AS rank
                     FROM cmc_tdabc_activity) dup
            WHERE dup.id = act.id AND dup.rank > 1"""
    )
