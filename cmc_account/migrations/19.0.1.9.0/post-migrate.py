def migrate(cr, version):
    # DL-033: the old global field of the account becomes one confirmed mapping per company of the account
    cr.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_name = 'account_account' AND column_name = 'cmc_cost_element_id'"
    )
    if cr.fetchone():
        cr.execute(
            """
            INSERT INTO cmc_account_mapping
                   (company_id, account_id, outcome, element_id, date_from, state, approved, active,
                    create_uid, write_uid, create_date, write_date)
            SELECT rel.res_company_id, account.id, 'mapped', account.cmc_cost_element_id, DATE '2000-01-01', 'confirmed',
                   FALSE, TRUE, 1, 1, NOW() AT TIME ZONE 'UTC', NOW() AT TIME ZONE 'UTC'
              FROM account_account account
              JOIN account_account_res_company_rel rel ON rel.account_account_id = account.id
              JOIN cmc_cost_element element ON element.id = account.cmc_cost_element_id
             WHERE (element.company_id IS NULL OR element.company_id = rel.res_company_id)
               AND NOT EXISTS (SELECT 1 FROM cmc_account_mapping m
                                WHERE m.account_id = account.id AND m.company_id = rel.res_company_id)
            """
        )
    # the lines that already came from a journal item were born from its distribution
    cr.execute("UPDATE account_analytic_line SET cmc_origin = 'distribution' WHERE move_line_id IS NOT NULL AND cmc_origin IS NULL")
    cr.execute("UPDATE cmc_manual_classification SET active = TRUE WHERE active IS NULL")
    cr.execute(
        """
        UPDATE res_company company
           SET cmc_mapping_count = (SELECT COUNT(*) FROM cmc_account_mapping m
                                     WHERE m.company_id = company.id AND m.active AND m.state = 'confirmed')
        """
    )
