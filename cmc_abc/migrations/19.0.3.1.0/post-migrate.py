def migrate(cr, version):
    # F11: before the "Manual amount" flag a typed saving was kept silently; a saving that differs from
    # baseline x reduction was typed, so it stays manual instead of being overwritten by the next recompute
    cr.execute(
        """UPDATE cmc_abm_initiative
              SET manual_saving = ABS(expected_annual_saving - baseline_annual_cost * expected_driver_reduction / 100.0) > 0.005
            WHERE manual_saving IS NULL"""
    )
    # M23: a review without an expected saving cannot be assessed against it
    cr.execute(
        "UPDATE cmc_abm_initiative SET benefit_status = 'not_assessable' WHERE review_run_id IS NOT NULL AND expected_annual_saving <= 0"
    )
