def migrate(cr, version):
    # the ORM adds origin / practical_method as NOT NULL: the installed rows get their value first (idempotent: only the empty ones)
    cr.execute("ALTER TABLE cmc_measure_quantity ADD COLUMN IF NOT EXISTS origin varchar")
    cr.execute("UPDATE cmc_measure_quantity SET origin = CASE WHEN feeder_key IS NULL OR feeder_key = '' THEN 'manual' ELSE 'automatic' END WHERE origin IS NULL")
    # an installed capacity keeps the practical figure somebody typed: the percent method must not recompute it
    cr.execute("ALTER TABLE cmc_capacity_analysis ADD COLUMN IF NOT EXISTS practical_method varchar")
    cr.execute("UPDATE cmc_capacity_analysis SET practical_method = 'manual' WHERE practical_method IS NULL")
    # the bounds are a Python check now (the message names the figures): the SQL ones would fire first
    cr.execute("ALTER TABLE cmc_capacity_analysis DROP CONSTRAINT IF EXISTS cmc_capacity_analysis_practical_le_theoretical")
    cr.execute("ALTER TABLE cmc_capacity_analysis DROP CONSTRAINT IF EXISTS cmc_capacity_analysis_levels_bounded")
