from odoo.tools import sql


def migrate(cr, version):
    # the code is now unique per model version: two partial indexes replace the company-wide constraints
    for table in ("cmc_abc_activity", "cmc_abc_resource"):
        sql.drop_constraint(cr, table, "%s_code_uniq" % table)
