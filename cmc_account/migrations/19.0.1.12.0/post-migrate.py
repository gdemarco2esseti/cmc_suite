import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """DL-107: the analytic lines of a revenue under an approved exclusion were never flagged out of the cost base: flag them now.

    RN-038: as the runtime does, the mapping is read at the reference date of the journal item (its date in its own month, else the first day of
    `cmc_month`, DL-086) and a line whose
    month is closed in the Actual is left alone (I1: a closed month reads its photograph and never moves)."""
    cr.execute(
        """
        UPDATE account_analytic_line aal
           SET cmc_excluded = TRUE, cmc_exclusion_reason = m.exclusion_reason, cmc_origin = 'excluded'
          FROM account_move_line aml
          JOIN account_account acc ON acc.id = aml.account_id
          JOIN cmc_account_mapping m ON m.account_id = aml.account_id AND m.company_id = aml.company_id
         WHERE aal.move_line_id = aml.id
           AND acc.account_type IN ('income', 'income_other')
           AND m.active AND m.state = 'confirmed' AND m.outcome = 'excluded' AND m.approved
           AND GREATEST(aml.date, aml.cmc_month) >= m.date_from AND (m.date_to IS NULL OR GREATEST(aml.date, aml.cmc_month) <= m.date_to)
           AND NOT aal.cmc_excluded
           AND NOT EXISTS (
                SELECT 1 FROM cmc_control_period p
                 WHERE p.company_id = aml.company_id AND p.version_id IS NULL AND p.state = 'closed'
                   AND p.date = date_trunc('month', COALESCE(aml.cmc_month, aml.date))::date
           )
        """
    )
    _logger.info("DL-107: %s analytic lines of excluded revenue flagged out of the cost base", cr.rowcount)
    # DL-220: the revenue lines distributed before the routing get their dimensions
    api.Environment(cr, SUPERUSER_ID, {})["account.move.line"]._cmc_fill_revenue_dims()
