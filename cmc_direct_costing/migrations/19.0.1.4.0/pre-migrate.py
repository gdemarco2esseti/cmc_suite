def migrate(cr, version):
    # E11 / FS-0310: the full-cost quote becomes its own type; "special_order" is now the differential analysis.
    # Plain column update: figures and verdicts of runs already computed stay as they are.
    cr.execute("UPDATE cmc_decision SET decision_type = 'quote' WHERE decision_type = 'special_order'")
