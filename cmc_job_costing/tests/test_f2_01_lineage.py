"""DL-024 (SIMPLIFY after ronin, 20/12/2026) - one «superseded» flag for the versions.

CONTRACT (docs/decisioni.md DL-024)
- ``cmc.plan.version.cmc_superseded`` (cmc_job_costing) becomes a field related to ``superseded`` (cmc_base): same
  column of truth, so the two can never diverge.
- The re-baseline uses the lineage of cmc_base: approving it supersedes the previous baseline, resetting it to draft
  makes the previous approved baseline the reference again, and the status report offers it again.
"""

from ast import literal_eval
from datetime import date

from odoo.tests.common import tagged

from .evm_common import EvmCase


@tagged("post_install", "-at_install")
class TestF201Lineage(EvmCase):
    def _rebaseline(self, baseline):
        cr = self.env["cmc.evm.change.request"].create({
            "name": "CR-DL024 extra welding", "baseline_id": baseline.id, "task_id": self.t2.id,
            "date": date(2026, 4, 10), "cost_impact": 1500.0,
        })
        cr.action_approve()
        return cr.new_baseline_id

    def _offered_baselines(self):
        # the domain the status report puts on its baseline field (cmc_evm_run.baseline_id)
        domain = literal_eval(self.env["cmc.evm.run"]._fields["baseline_id"].domain)
        return self.env["cmc.plan.version"].search(domain + [("project_id", "=", self.prj.id)])

    def test_dl024_superseded_is_one_flag(self):
        # DL-024: cmc_superseded is the cmc_base flag, not a second stored copy
        field = self.env["cmc.plan.version"]._fields["cmc_superseded"]
        self.assertEqual(field.related, "superseded")

    def test_dl024_approved_rebaseline_supersedes_previous(self):
        # DL-024: approving the re-baseline supersedes B0 in both readings, with the same value
        baseline = self._baseline(risks=False)
        new = self._rebaseline(baseline)
        new.action_approve()
        self.assertRecordValues(baseline, [{"superseded": True, "cmc_superseded": True, "is_reference": False}])
        self.assertRecordValues(new, [{"superseded": False, "cmc_superseded": False, "is_reference": True}])
        offered = self._offered_baselines()
        self.assertIn(new, offered)
        self.assertNotIn(baseline, offered)

    def test_dl024_reset_rebaseline_restores_previous(self):
        # DL-024 / DL-019: the re-baseline back to draft -> B0 is the reference again and the status report offers it
        baseline = self._baseline(risks=False)
        new = self._rebaseline(baseline)
        new.action_approve()
        new.action_reset_to_draft()
        self.assertEqual(new.state, "draft")
        baseline.invalidate_recordset()
        self.assertRecordValues(baseline, [{"superseded": False, "cmc_superseded": False, "is_reference": True}])
        self.assertIn(baseline, self._offered_baselines())

    def test_dl024_draft_rebaseline_does_not_hide_previous(self):
        # DL-024: a re-baseline still in draft supersedes nothing (the case where the two flags diverged)
        baseline = self._baseline(risks=False)
        self._rebaseline(baseline)
        self.assertRecordValues(baseline, [{"superseded": False, "cmc_superseded": False}])
        self.assertIn(baseline, self._offered_baselines())
