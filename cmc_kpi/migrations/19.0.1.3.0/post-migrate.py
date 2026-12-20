import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    # why no recompute: a computed run is a certified snapshot (AD-002) and a draft run has no result rows, so
    # nothing is rewritten; the computed runs keep the old 100 + gap score until a user resets and recomputes them
    cr.execute("SELECT count(*) FROM cmc_kpi_run WHERE state = 'done'")
    if count := cr.fetchone()[0]:
        _logger.warning(
            "cmc_kpi 19.0.1.3.0: %s computed KPI run(s) keep the scores of the previous rule (100 + gap, cap 150); "
            "reset to draft and compute them again to get the FS-0803 scores (value / target, cap 120).", count,
        )
