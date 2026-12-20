"""RN-002 L5 (ronin, E12 / FS-0605 §5.2): a risk without a work package is refused, never moved in silence.

Source: docs/specifiche-2026-12/06_commesse_evm_process_joint.md, FS-0605 §5.2 (risk register: «Work package»
mandatory, it is where the contingency goes) and §1 (contingency «assegnata ai work package»). Today
``cmc.plan.version._cmc_evm_add_contingency`` puts the EMV of a risk without ``task_id``, or on a task without
estimate lines, on the work package with the largest estimate, with no message.

CONTRACT (binding for the developer; decided with the user 17/12/2026, "tutte e tre")
- Planning the baseline (``_cmc_evm_plan``: run by ``action_approve``, ``action_cmc_evm_plan`` and the
  re-baseline of an approved change request) raises ``UserError`` BEFORE writing any baseline line when a risk of
  the version with EMV != 0:
  (a) has no work package (``task_id`` empty), or
  (b) has a work package with no estimate line in the version.
  The message names every such risk (``name``), so the PM knows which rows to fix. The version stays draft.
- No silent reassignment: the "largest work package" fallback is removed.
- A risk with EMV 0 (probability 0 or impact 0) carries no contingency: it does not block, with or without a
  work package (decision of the test writer: the engine adds 0 for it, so there is nothing to place).
- Fixture amended (``evm_common._baseline``, "changed on purpose: RN-002 L5"): "Rework" and "Cheaper steel" now
  name T2, the work package the fallback picked, so every existing number stays the same.

Hand numbers (evm_common estimates: T1 Design 5250, T2 Build 23100, T3 Test 3850 -> 32200):
  Supplier delay 40 % x 5000 = 2000 on T2, Rework 25 % x 4000 = 1000 on T1 -> T1 6250, T2 25100, BAC 35200.
"""

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .evm_common import EvmCase


@tagged("post_install", "-at_install")
class TestRnL5RiskWorkPackage(EvmCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # a work package of the job with no estimate line in the baseline
        cls.t4 = cls.su["project.task"].create({"name": "Commissioning", "project_id": cls.prj.id})

    def _draft(self, risks):
        version = self._baseline(approve=False, risks=False)
        self.env["cmc.evm.risk"].create([{"version_id": version.id, **vals} for vals in risks])
        return version

    def _task_bac(self, version, task):
        return sum(version.baseline_line_ids.filtered(lambda row: row.task_id == task).mapped("planned_value"))

    def test_rn002_risk_without_work_package_refused(self):
        # RN-002 L5 / FS-0605 §5.2: no work package = nowhere to put the contingency -> UserError naming the risk
        version = self._draft([
            {"name": "Supplier delay", "task_id": self.t2.id, "probability": 40.0, "impact": 5000.0},
            {"name": "Crane breakdown", "probability": 25.0, "impact": 4000.0},
        ])
        with self.assertRaisesRegex(UserError, "Crane breakdown"):
            version.action_approve()
        self.assertEqual(version.state, "draft")
        self.assertFalse(version.baseline_line_ids, "nothing written before the check")

    def test_rn002_risk_on_work_package_without_estimate_refused(self):
        # RN-002 L5 / FS-0605 §5.2: a work package with no estimate has no months to phase the EMV on: refused, not
        # moved to the largest work package
        version = self._draft([{"name": "Late permit", "task_id": self.t4.id, "probability": 50.0, "impact": 2000.0}])
        with self.assertRaisesRegex(UserError, "Late permit"):
            version.action_approve()
        self.assertEqual(version.state, "draft")

    def test_rn002_message_names_every_unassigned_risk(self):
        # RN-002 L5: one message lists every risk to fix, not only the first one
        version = self._draft([
            {"name": "Crane breakdown", "probability": 25.0, "impact": 4000.0},
            {"name": "Late permit", "task_id": self.t4.id, "probability": 50.0, "impact": 2000.0},
        ])
        with self.assertRaises(UserError) as caught:
            version.action_approve()
        message = str(caught.exception)
        self.assertIn("Crane breakdown", message)
        self.assertIn("Late permit", message)

    def test_rn002_replan_refused_too(self):
        # RN-002 L5: the same check guards the manual re-plan of a draft baseline (same engine, same rule)
        version = self._draft([{"name": "Crane breakdown", "probability": 25.0, "impact": 4000.0}])
        with self.assertRaisesRegex(UserError, "Crane breakdown"):
            version.action_cmc_evm_plan()
        self.assertFalse(version.baseline_line_ids)

    def test_rn002_assigned_risks_approve_on_their_work_package(self):
        # RN-002 L5 / FS-0605 §8 (green today, guard): every risk on its WP -> approved, each EMV on its own WP
        version = self._draft([
            {"name": "Supplier delay", "task_id": self.t2.id, "probability": 40.0, "impact": 5000.0},
            {"name": "Rework", "task_id": self.t1.id, "probability": 25.0, "impact": 4000.0},
        ])
        version.action_approve()
        self.assertEqual(version.state, "done")
        self.assertAlmostEqual(self._task_bac(version, self.t1), 6250.0, places=2)
        self.assertAlmostEqual(self._task_bac(version, self.t2), 25100.0, places=2)
        self.assertAlmostEqual(self._task_bac(version, self.t3), 3850.0, places=2)
        self.assertAlmostEqual(version.bac, 35200.0, places=2)

    def test_rn002_zero_emv_risk_without_work_package_does_not_block(self):
        # RN-002 L5: a risk at probability 0 (closed) carries no contingency: it never blocks the approval
        version = self._draft([
            {"name": "Supplier delay", "task_id": self.t2.id, "probability": 40.0, "impact": 5000.0},
            {"name": "Closed risk", "probability": 0.0, "impact": 9000.0},
        ])
        version.action_approve()
        self.assertEqual(version.state, "done")
        self.assertAlmostEqual(version.bac, 34200.0, places=2)
