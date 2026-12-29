def migrate(cr, version):
    # FS-0305: a multi-product analysis saved before has no declared mix, its shares are the ones of the quantities
    cr.execute("""
        UPDATE cmc_cvr_analysis
           SET mix_basis = CASE WHEN is_multiproduct THEN 'quantity' ELSE 'revenue' END
         WHERE mix_basis IS NULL
    """)
