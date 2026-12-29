from odoo.tools.sql import column_exists


def migrate(cr, version):
    if not version or not column_exists(cr, "cmc_plan_version", "cmc_superseded"):
        return
    # why: cmc_superseded becomes a related of `superseded` (DL-024); the old flag of a superseded baseline moves
    # to the lineage flag first, the column is then dead
    cr.execute(
        "UPDATE cmc_plan_version SET superseded = TRUE, is_reference = FALSE, status = 'superseded' "
        "WHERE cmc_superseded AND state = 'done' AND NOT COALESCE(superseded, FALSE)"
    )
    cr.execute("ALTER TABLE cmc_plan_version DROP COLUMN cmc_superseded")
