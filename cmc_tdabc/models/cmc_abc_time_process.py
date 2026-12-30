"""FS-0410 AC-05: the lead time of a process beside its cost."""
import statistics

from odoo import models

from .cmc_abc_time_measure import MIN_OBSERVATIONS


class CmcAbcRun(models.Model):
    _inherit = "cmc.abc.run"

    def _cmc_process_elapsed(self):
        """The median of the lead times detected inside the period; of several measures of one process the widest step (DL-493)."""
        self.ensure_one()
        if not (self.model_id and self.date_from and self.date_to):
            return super()._cmc_process_elapsed()
        # why sudo: single observations are closed to who reads the median (DL-428); only the aggregate leaves this method
        groups = self.env["cmc.abc.time.observation"].sudo()._read_group([
            ("status", "=", "valid"), ("detection_id.result_type", "=", "lead"), ("detection_id.measure_id.model_id", "=", self.model_id.id),
            ("detection_id.measure_id.process_id", "!=", False), ("detection_id.date_from", ">=", self.date_from), ("detection_id.date_to", "<=", self.date_to),
        ], ["detection_id"], ["minutes:array_agg"])
        minutes = {}
        for detection, values in groups:
            minutes.setdefault(detection.measure_id, []).extend(values)
        elapsed = dict(super()._cmc_process_elapsed())
        for measure, values in minutes.items():
            if len(values) < MIN_OBSERVATIONS:
                continue
            hours = statistics.median(values) / 60.0
            elapsed[measure.process_id.id] = max(hours, elapsed.get(measure.process_id.id, 0.0))
        return elapsed
