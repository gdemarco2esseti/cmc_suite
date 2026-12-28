"""DL-229: the project lines of a work order are no work-center lines. Relation tables only, the cost base does not move."""

import logging

_logger = logging.getLogger(__name__)

# why run once: after the clean step the keep step would match the lines of healthy orders
MARKER = "cmc_mrp.fs0112_links_done"


def migrate(cr, version):
    if not version:
        return
    cr.execute("SELECT 1 FROM ir_config_parameter WHERE key = %s", (MARKER,))
    if cr.fetchone():
        return
    # 1. keep: project lines never linked as work-center lines were in the base, although their order has a pair
    cr.execute(
        """
        INSERT INTO mrp_workorder_cmc_kept_analytic_rel (mrp_workorder_id, account_analytic_line_id)
             SELECT mo.mrp_workorder_id, mo.account_analytic_line_id
               FROM mrp_workorder_mo_analytic_rel mo
               JOIN mrp_workorder wo ON wo.id = mo.mrp_workorder_id AND wo.cmc_has_pair
              WHERE NOT EXISTS (
                    SELECT 1 FROM mrp_workorder_wc_analytic_rel wc
                     WHERE wc.account_analytic_line_id = mo.account_analytic_line_id)
        ON CONFLICT DO NOTHING
        """
    )
    _logger.info("CMC: %s project lines of paired work orders stay in the cost base", cr.rowcount)
    # 2. clean: a project line is no work-center line
    cr.execute(
        """
        DELETE FROM mrp_workorder_wc_analytic_rel wc
              USING mrp_workorder_mo_analytic_rel mo
              WHERE mo.account_analytic_line_id = wc.account_analytic_line_id
        """
    )
    _logger.info("CMC: %s project lines removed from the work-center lines", cr.rowcount)
    cr.execute(
        "INSERT INTO ir_config_parameter (key, value, create_date, write_date) VALUES (%s, '1', now(), now())", (MARKER,)
    )
