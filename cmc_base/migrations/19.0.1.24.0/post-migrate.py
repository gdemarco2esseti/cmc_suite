def migrate(cr, version):
    # why: the company setting is new and proposes the step-down; who already closes with the direct method keeps it
    cr.execute("UPDATE res_company SET cmc_closing_method = 'direct'")
