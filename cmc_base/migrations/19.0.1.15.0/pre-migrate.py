def migrate(cr, version):
    # why: a stored related added on a big table recomputes every line; no nature is linked yet, so the empty column is the right value
    cr.execute("ALTER TABLE account_analytic_line ADD COLUMN IF NOT EXISTS cmc_group_nature_id integer")
