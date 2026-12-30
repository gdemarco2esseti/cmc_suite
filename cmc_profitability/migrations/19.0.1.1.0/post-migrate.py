def migrate(cr, version):
    # why: a missing source now blocks Compute; work in progress is not to be blocked by the upgrade
    cr.execute("UPDATE cmc_profit_run SET without_service_costs = TRUE WHERE state = 'draft' AND abc_run_id IS NULL")
    # the stored figures stay; only the new columns are derived from them
    cr.execute("""
        UPDATE cmc_profit_run
           SET distribution_cost_total = 0, service_cost_total = cost_to_serve_total, booked_variable_cost = 0,
               reconciled_profit = contribution_total + ledger_cost,
               supplier_activity_total = contribution_total + ledger_cost - operating_profit - unassigned_cost
         WHERE state = 'done'
    """)
    cr.execute("""
        UPDATE cmc_profit_customer
           SET distribution_cost = 0, distribution_margin = product_margin, service_cost = cost_to_serve,
               customer_margin_pct = CASE WHEN revenue != 0 THEN customer_profit / revenue * 100 ELSE 0 END,
               caution_label = 'none'
    """)
