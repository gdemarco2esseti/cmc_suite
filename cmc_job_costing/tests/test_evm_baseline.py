"""WP-15 / PRJ-02 - time-phased cost baseline by task and month, risk register (EMV), reserves, BAC.

CONTRACT: see ``evm_common`` (baseline version, ``cmc.evm.baseline.line``, ``cmc.evm.risk``, reserves).
"""

from datetime import date

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import tagged

from .evm_common import APR, FEB, JAN, MAR, MAY, EvmCase


@tagged("post_install", "-at_install")
class TestEvmBaseline(EvmCase):
    def test_prj02_approve_builds_time_phased_baseline(self):
        # PRJ-02 / AD-105: approval phases each task's expected cost over its months (PV per task per month)
        # C6 / M64 / AD-127 (changed on purpose): by the days of the phase in each month, no longer evenly
        version = self._baseline(risks=False)
        self.assertEqual(version.state, "done")
        rows = version.baseline_line_ids.sorted(lambda r: (r.task_id.id, r.date))
        self.assertRecordValues(rows, [
            {"task_id": self.t1.id, "date": JAN, "planned_value": 2758.47},
            {"task_id": self.t1.id, "date": FEB, "planned_value": 2491.53},
            {"task_id": self.t2.id, "date": FEB, "planned_value": 7267.41},
            {"task_id": self.t2.id, "date": MAR, "planned_value": 8046.07},
            {"task_id": self.t2.id, "date": APR, "planned_value": 7786.52},
            {"task_id": self.t3.id, "date": APR, "planned_value": 1893.44},
            {"task_id": self.t3.id, "date": MAY, "planned_value": 1956.56},
        ])
        self.assertAlmostEqual(version.bac, 32200.0, places=2)

    def test_prj02_phasing_conserves_the_task_total(self):
        # PRJ-02: 100.00 over three months re-sums to 100.00 (no cent lost or created)
        # C6 / M64 (changed on purpose): 31 / 28 / 31 days -> 34.45 / 31.11 / 34.44
        version = self._baseline(risks=False, rate_card=(), estimates=[
            {"name": "Permits", "task_id": self.t1.id, "hours_optimistic": 0, "hours_most_likely": 0, "hours_pessimistic": 0,
             "material_cost": 100.0, "date_start": JAN, "date_end": date(2026, 3, 31)},
        ])
        values = version.baseline_line_ids.mapped("planned_value")
        self.assertEqual(len(values), 3)
        self.assertAlmostEqual(sum(values), 100.0, places=2)
        self.assertEqual(sorted(round(v, 2) for v in values), [31.11, 34.44, 34.45])

    def test_prj02_two_lines_of_a_task_in_the_same_month_are_summed(self):
        # PRJ-02: the baseline grain is task x month, not estimate line x month
        estimates = self._estimate_vals()[:1]
        estimates.append({"name": "Design licence", "task_id": self.t1.id, "hours_optimistic": 0, "hours_most_likely": 0,
                          "hours_pessimistic": 0, "material_cost": 400.0, "date_start": FEB, "date_end": date(2026, 2, 28)})
        version = self._baseline(risks=False, estimates=estimates)
        self.assertRecordValues(version.baseline_line_ids.sorted("date"), [
            # C6 / M64 (changed on purpose): Design by days 2758.47 / 2491.53, + the 400 licence in February
            {"task_id": self.t1.id, "date": JAN, "planned_value": 2758.47},
            {"task_id": self.t1.id, "date": FEB, "planned_value": 2891.53},
        ])

    def test_prj02_plan_replaces_the_baseline_lines(self):
        # PRJ-02: re-planning a draft never appends a second copy of the PV
        version = self._baseline(approve=False, risks=False)
        version.action_cmc_evm_plan()
        version.action_cmc_evm_plan()
        self.assertEqual(len(version.baseline_line_ids), 7)
        self.assertAlmostEqual(version.bac, 32200.0, places=2)

    def test_prj02_risk_register_emv_and_ranking(self):
        # PRJ-02: EMV = P x I, opportunities negative; the register is ranked by EMV
        version = self._baseline()
        self.assertRecordValues(version.risk_ids, [
            {"name": "Supplier delay", "emv": 2000.0},
            {"name": "Rework", "emv": 1000.0},
            {"name": "Cheaper steel", "emv": -600.0},
        ])

    def test_prj02_reserves_and_project_budget(self):
        # PRJ-02 (PCM Ch7): CR = sum EMV; MR % outside the baseline; budget = baseline + MR.
        # E12 / FS-0605 §1 (changed on purpose): the contingency of a risk with a work package is INSIDE the BAC
        # (estimates 32200 + CR 2400 = 34600 = cost baseline); was BAC 32200 with the CR only in cost_baseline.
        # The three risks carry a task here, so the case does not depend on the (open) rule for unassigned risks.
        version = self._baseline(approve=False, risks=False)
        self.env["cmc.evm.risk"].create([
            {"version_id": version.id, "name": "Supplier delay", "task_id": self.t2.id, "probability": 40.0, "impact": 5000.0},
            {"version_id": version.id, "name": "Rework", "task_id": self.t1.id, "probability": 25.0, "impact": 4000.0},
            {"version_id": version.id, "name": "Cheaper steel", "task_id": self.t3.id, "probability": 50.0, "impact": -1200.0},
        ])
        version.action_approve()
        self.assertRecordValues(version, [{
            "bac": 34600.0, "contingency_reserve": 2400.0, "cost_baseline": 34600.0,
            "management_reserve": 3460.0, "project_budget": 38060.0,
        }])
        # the 2000 EMV of Supplier delay is in T2's budget: 23100 + 2000
        self.assertAlmostEqual(sum(version.baseline_line_ids.filtered(lambda r: r.task_id == self.t2).mapped("planned_value")), 25100.0, places=2)

    def test_prj02_probability_is_a_percent(self):
        # PRJ-02: a probability lies in 0..100 %
        version = self._baseline(approve=False, risks=False)
        for probability in (120.0, -5.0):
            with self.subTest(probability=probability), self.assertRaises(ValidationError):
                self.env["cmc.evm.risk"].create({"version_id": version.id, "name": "Bad", "probability": probability, "impact": 100.0})

    def test_prj02_baseline_needs_a_project(self):
        # PRJ-02: a baseline is the plan of ONE project
        with self.assertRaises(ValidationError):
            self._baseline(approve=False, project_id=False, estimates=[], risks=False, rate_card=())

    def test_prj02_approve_without_estimate_refused(self):
        # PRJ-02: an empty baseline would be BAC 0 and every index meaningless
        version = self._baseline(approve=False, estimates=[], risks=False, rate_card=())
        with self.assertRaises(UserError):
            version.action_approve()
        self.assertEqual(version.state, "draft")

    def test_prj02_approved_baseline_is_locked(self):
        # PRJ-02 / AD-104: the approved baseline is the reference: no estimate, risk or plan change
        version = self._baseline()
        with self.assertRaises(UserError):
            version.estimate_line_ids[:1].material_cost = 999.0
        with self.assertRaises(UserError):
            self.env["cmc.evm.risk"].create({"version_id": version.id, "name": "Late", "probability": 10.0, "impact": 100.0})
        with self.assertRaises(UserError):
            version.risk_ids[:1].unlink()
        with self.assertRaises(UserError):
            version.action_cmc_evm_plan()

    def test_prj02_reset_and_reapprove_is_idempotent(self):
        # PRJ-02: reopening (no EVM run reads it) and approving again yields the same baseline
        version = self._baseline(risks=False)
        version.action_reset_to_draft()
        version.action_approve()
        self.assertEqual(len(version.baseline_line_ids), 7)
        self.assertAlmostEqual(version.bac, 32200.0, places=2)

    def test_prj02_other_version_types_need_no_project(self):
        # AD-104: the project rule is the baseline's own; a budget version is unaffected
        budget = self.env["cmc.plan.version"].create(
            {"name": "WP15 budget", "company_id": self.company_a.id, "date_from": JAN, "date_to": date(2026, 12, 31)}
        )
        self.assertEqual(budget.version_type, "budget")
        self.assertFalse(budget.project_id)
