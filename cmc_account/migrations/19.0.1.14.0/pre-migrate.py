def migrate(cr, version):
    # why: a stored compute added on a big table recomputes every line; one UPDATE marks only the lines of a group company
    cr.execute("ALTER TABLE account_analytic_line ADD COLUMN IF NOT EXISTS cmc_intragroup boolean")
    cr.execute("ALTER TABLE account_analytic_line ADD COLUMN IF NOT EXISTS cmc_counterpart_company_id integer")
    cr.execute(
        """
        UPDATE account_analytic_line l
           SET cmc_intragroup = TRUE, cmc_counterpart_company_id = c.id
          FROM res_partner p
          JOIN res_company c ON c.partner_id = p.commercial_partner_id
         WHERE p.id = l.partner_id AND c.id <> l.company_id
        """
    )
