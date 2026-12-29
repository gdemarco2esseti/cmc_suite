"""Acceptance FS-0107 (E4, lot L3): hours of the timesheets become direct labour with a transfer from the
employee's center. RF-INT-009 / RF-INT-010 / RF-INT-012; spec ``docs/specifiche-2026-12/01_fondamenta_integrazione.md``
FS-0107 §7.1, §8.1-8.3, §10 (AC-01..AC-06, AC-08, AC-11); case guide §A.5 (Alfa Meccanica, October 2026, MON personnel
45.000,00). Manual: [02-costi-decisioni-calcolo §15, cinquini r.6649-6702] (center labour rate = center cost / hours).

Defect (gap_01 RF-INT-009 DIFFORME): the ``timesheet_mod`` profile classifies the hours as MOD on the job and nothing
relieves the employee's center: with the payroll already on the center, labour is counted twice.

CONTRACT (ADR AD-134..AD-139, confirmed by the architect; user decisions: default ``employee``, no legacy switch,
capacity on the gross cost)
- ``res.company.cmc_labour_rate_mode``: Selection ``employee`` (sum of the core timesheet amounts, AD-138) / ``center``
  (approved center labour rate). Required, default ``employee`` (AD-139).
- ``hr.employee.cmc_center_id``: Many2one ``account.analytic.account``, the center relieved by the transfer (FS §5.4).
- ``project.project.cmc_timesheet_usage``: Selection ``job`` / ``internal`` / ``excluded`` (FS §5.3), default ``job``;
  only ``job`` hours are transferred. V8: a ``job`` project whose ``account_id`` is a CMC center -> ValidationError.
- ``cmc.labour.rate`` (``cmc.month.mixin``): ``center_id``, ``date`` (month), ``company_id``, ``personnel_cost``,
  ``practical_hours``, ``hourly_rate`` = personnel_cost / practical_hours, ``state`` ``proposed`` -> ``approved``
  (``action_approve()``, ``cmc_base.group_cmc_manager`` only -> AccessError otherwise). Unique (company, center,
  month). Created/edited by ``group_cmc_user``; an approved rate is locked (UserError/ValidationError on write).
- ``cmc.labour.transfer`` (``cmc.run.mixin``): ``name``, ``company_id``, ``date_from``, ``date_to``, ``posted_line_ids``
  (lines linked by ``account.analytic.line.cmc_labour_transfer_id``); run by ``group_cmc_user``, deleted by
  ``group_cmc_manager`` only; record rule ``company_id in company_ids`` (V10). Re-run = reset + compute (AC-11).
  V7: two ``done`` transfers of the same company on overlapping periods -> refused.
  Posted lines (V1-V4): every one is a relocation (``cmc_is_relocation``), written only by compute/reset (the link
  field joins ``_cmc_relocation_link_fields``); none carries ``project_id``, ``task_id`` or ``employee_id``; grain
  object x employee center x month, dated at the end of the month; they sum to 0.
  * MOD leg: analytic amount -(hours x rate), on the job's analytic account (never on a center column), object =
    project, element ``cmc_base.cmc_element_mod``, ``direct``, ``variable``;
  * counter leg on ``employee.cmc_center_id``: +same, element ``cmc_hr_timesheet.cmc_element_absorbed_labour``
    («Manodopera assorbita», PROPOSED xmlid), split fixed/variable pro rata of the center's GROSS cost of the period
    (without the transfer legs, AD-136); a center without positive cost -> all fixed + anomaly; relief above the
    gross cost -> anomaly, not a block.
- AD-135: core timesheet lines (``project_id`` set) are out of ``_cmc_cost_base_domain`` (override in this module).
- AD-137: one predicate «lines of the labour transfer», PROPOSED ``account.analytic.line._cmc_labour_transfer_domain()``;
  job costing ignores the legs; the core project panel (``_get_items_from_aal``) ignores them.
- R1 (user decision): ``cmc.capacity.analysis`` reads the center's GROSS cost. Hook added by lot L2 in cmc_base:
  ``account.analytic.line._cmc_capacity_excluded_domain()`` (a Domain, base ``Domain.FALSE``); this module overrides
  it to add ``_cmc_labour_transfer_domain()``.
- RF-INT-012: feeder key ``timesheet_hours`` of ``cmc.measure.quantity._cmc_feeder_profiles``.
- Cost of the transfer independent of the number of timesheet lines (a period's hours grow with usage).

Fixture: a dedicated company (no demo data), October 2026. MON employees log 400 h on C-101, 200 h on C-102 and 550 h
on internal projects (FS §7.1 step 1); every employee costs 32,00 EUR/h (AC-02), the MON rate is 45.000,00 / 1.200 h =
37,50 EUR/h (AC-01/AC-03). Spec figures are costs (positive); analytic amounts carry the Odoo cost sign (negative).
"""

import importlib.util
import os
from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.modules import get_module_path
from odoo.tests.common import TransactionCase, new_test_user, tagged

OCT_FROM, OCT_TO = date(2026, 10, 1), date(2026, 10, 31)
HOURLY_COST = 32.0
# employee -> [(project key, hours)]: C-101 400 h, C-102 200 h, internal 550 h (MON 1.150 h)
HOURS = {
    "Anna": [("c101", 200.0), ("int1", 150.0)],
    "Bruno": [("c101", 200.0), ("c102", 100.0), ("int2", 200.0)],
    "Carla": [("c102", 100.0), ("int1", 200.0)],
}
CHUNK = 50.0
# L3-RN-001: the migration that sets the usage of the existing projects (pre-migrate SQL)
L3_MIGRATION_VERSION = "19.0.1.6.0"


@tagged("post_install", "-at_install")
class TestAccFs0107LabourTransfer(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.mod = cls.env.ref("cmc_base.cmc_element_mod")
        cls.company = cls.env["res.company"].create({"name": "Alfa Meccanica FS0107"})
        cls.env.user.company_ids = [(4, cls.company.id)]
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        Account = cls.env["account.analytic.account"]
        cls.mon = Account.create({"name": "MON FS0107", "plan_id": cls.plan.id, "cmc_center_type": "final", "company_id": cls.company.id})
        cls.acc_c101 = Account.create({"name": "C-101 FS0107", "plan_id": cls.plan.id, "company_id": cls.company.id})
        cls.acc_c102 = Account.create({"name": "C-102 FS0107", "plan_id": cls.plan.id, "company_id": cls.company.id})
        cls.projects = {
            "c101": cls._project("C-101", cls.acc_c101, "job"),
            "c102": cls._project("C-102", cls.acc_c102, "job"),
            # internal projects of the department (setups, cleaning, training) live on MON itself
            "int1": cls._project("MON attrezzaggi", cls.mon, "internal"),
            "int2": cls._project("MON formazione", cls.mon, "internal"),
        }
        objects = cls.env["cmc.cost.object"]._cmc_ensure_objects(
            cls.projects["c101"] | cls.projects["c102"], company=cls.company, object_type="project"
        )
        cls.obj_c101, cls.obj_c102 = objects[0], objects[1]
        cls.employees = cls.env["hr.employee"]
        for name in HOURS:
            cls.employees |= cls.env["hr.employee"].create({"name": name, "hourly_cost": HOURLY_COST, "company_id": cls.company.id})
        Line = cls.env["account.analytic.line"]
        # FS §8.1: payroll of MON from the general ledger, consulting directly on C-101 (FS-0106)
        Line.create({
            "name": "Personale MON ottobre", "date": OCT_TO, "company_id": cls.company.id, "amount": -45000.0,
            "account_id": cls.mon.id, "cmc_behavior": "fixed",
        })
        Line.create({
            "name": "Consulenza C-101", "date": OCT_TO, "company_id": cls.company.id, "amount": -3000.0,
            "account_id": cls.acc_c101.id, "cmc_cost_object_id": cls.obj_c101.id,
            "cmc_behavior": "variable", "cmc_directness": "direct",
        })
        # the real producer of the hours: hr_timesheet values each line at the employee hourly cost
        vals = []
        for employee in cls.employees:
            for key, hours in HOURS[employee.name]:
                for i in range(int(hours // CHUNK)):
                    vals.append({
                        "name": "ore", "project_id": cls.projects[key].id, "employee_id": employee.id,
                        "unit_amount": CHUNK, "date": date(2026, 10, 1 + (i % 28)),
                    })
        cls.timesheets = Line.create(vals)

    # ---- helpers ------------------------------------------------------------

    @classmethod
    def _project(cls, name, account, usage, company=None):
        vals = {"name": name, "account_id": account.id, "company_id": (company or cls.company).id}
        # why conditional: until the field exists the fixture must load, so that the tests fail on the contract
        # (``_require_contract``) and not in setUpClass; once it exists, V8 refuses a default ``job`` on MON
        if "cmc_timesheet_usage" in cls.env["project.project"]._fields:
            vals["cmc_timesheet_usage"] = usage
        return cls.env["project.project"].create(vals)

    def _require_contract(self):
        """The new API of the contract: missing pieces fail here as assertions, not as setup errors."""
        for model, fnames in (
            ("res.company", ["cmc_labour_rate_mode"]),
            ("hr.employee", ["cmc_center_id"]),
            ("project.project", ["cmc_timesheet_usage"]),
            ("account.analytic.line", ["cmc_labour_transfer_id"]),
            ("cmc.labour.rate", ["center_id", "date", "personnel_cost", "practical_hours", "hourly_rate", "state"]),
            ("cmc.labour.transfer", ["company_id", "date_from", "date_to", "posted_line_ids", "state"]),
        ):
            self.assertTrue(model in self.env.registry, "FS-0107 contract: model %s is missing" % model)
            missing = [fname for fname in fnames if fname not in self.env[model]._fields]
            self.assertFalse(missing, "FS-0107 contract: %s lacks %s" % (model, missing))

    def _rate(self, center, month, cost, hours, approve=True):
        rate = self.env["cmc.labour.rate"].create({
            "center_id": center.id, "date": month, "company_id": center.company_id.id,
            "personnel_cost": cost, "practical_hours": hours,
        })
        if approve:
            rate.action_approve()
        return rate

    def _configure(self, mode, rate=True):
        self._require_contract()
        self.company.cmc_labour_rate_mode = mode
        self.employees.cmc_center_id = self.mon
        (self.projects["c101"] | self.projects["c102"]).cmc_timesheet_usage = "job"
        (self.projects["int1"] | self.projects["int2"]).cmc_timesheet_usage = "internal"
        if mode == "center" and rate:
            self._rate(self.mon, OCT_FROM, 45000.0, 1200.0)

    def _transfer(self, company=None, user=None, date_from=OCT_FROM, date_to=OCT_TO):
        company = company or self.company
        Transfer = self.env["cmc.labour.transfer"]
        if user:
            Transfer = Transfer.with_user(user)
        return Transfer.with_company(company).create({
            "name": "Manodopera da fogli ore", "company_id": company.id, "date_from": date_from, "date_to": date_to,
        })

    def _center_cost(self, center, company=None):
        return center._cmc_cost_groups(OCT_FROM, OCT_TO, company=company or self.company).get(center.id, 0.0)

    def _object_cost(self, obj, extra=None):
        """Cost (positive) of the cost-base lines referred to the object in October."""
        Line = self.env["account.analytic.line"].sudo()
        domain = (
            Domain(Line._cmc_cost_base_domain()) & Domain("cmc_cost_object_id", "=", obj.id)
            & Domain("company_id", "=", obj.company_id.id) & Domain("date", ">=", OCT_FROM) & Domain("date", "<=", OCT_TO)
        )
        return Line._cmc_cost_read_group(domain & (extra or Domain.TRUE))[0][0]

    def _company_cost(self, company=None):
        Line = self.env["account.analytic.line"].sudo()
        domain = (
            Domain(Line._cmc_cost_base_domain()) & Domain("company_id", "=", (company or self.company).id)
            & Domain("date", ">=", OCT_FROM) & Domain("date", "<=", OCT_TO)
        )
        return Line._cmc_cost_read_group(domain)[0][0]

    def _posted_mod(self, run, obj):
        return -sum(run.posted_line_ids.filtered(lambda line: line.cmc_cost_object_id == obj and line.amount < 0).mapped("amount"))

    def _posted_on(self, run, center):
        return sum(run.posted_line_ids.filtered(lambda line: line.account_id == center).mapped("amount"))

    # ---- AC-05: core timesheet amounts out of the suite totals -------------

    def test_ac05_core_timesheet_amount_not_in_cost_base(self):
        """FS-0107 AC-05 / §8.1 / RF-INT-009: before the transfer MON 45.000 + C-101 3.000 + C-102 0 = 48.000; the
        1.150 h valued by hr_timesheet (36.800,00 at 32 EUR/h) are not cost of the suite (they would double the payroll)."""
        # no new API needed: this one is red on the figures today
        self.assertAlmostEqual(sum(self.timesheets.mapped("amount")), -36800.0, 2, msg="precondition: core values the hours")
        self.assertAlmostEqual(self._center_cost(self.mon), 45000.0, 2)
        self.assertAlmostEqual(self._object_cost(self.obj_c101), 3000.0, 2)
        self.assertAlmostEqual(self._object_cost(self.obj_c102), 0.0, 2)
        self.assertAlmostEqual(self._company_cost(), 48000.0, 2)

    # ---- AC-01 / AC-02: the transfer, per rate mode ------------------------

    def test_ac01_center_rate_transfer(self):
        """FS-0107 AC-01 / §8.2: MON rate 37,50 EUR/h -> C-101 + 15.000,00 (400 h), C-102 + 7.500,00 (200 h),
        MON - 22.500,00 of absorbed labour; the 550 internal hours are not transferred."""
        self._configure("center")
        run = self._transfer()
        run.action_compute()
        self.assertEqual(run.state, "done")
        self.assertAlmostEqual(self._posted_mod(run, self.obj_c101), 15000.0, 2)
        self.assertAlmostEqual(self._posted_mod(run, self.obj_c102), 7500.0, 2)
        self.assertAlmostEqual(self._posted_on(run, self.mon), 22500.0, 2, msg="MON relieved by -22.500 of cost (+ analytic)")
        # FS §7.1 steps 4-5: the job shows consulting + labour, the center its residual
        self.assertAlmostEqual(self._object_cost(self.obj_c101), 18000.0, 2)
        self.assertAlmostEqual(self._object_cost(self.obj_c102), 7500.0, 2)
        self.assertAlmostEqual(self._center_cost(self.mon), 22500.0, 2)

    def test_ac02_employee_cost_transfer(self):
        """FS-0107 AC-02 / §8.3: every MON employee at 32,00 EUR/h -> C-101 12.800,00, C-102 6.400,00, MON -19.200,00
        (residual 25.800,00)."""
        self._configure("employee")
        run = self._transfer()
        run.action_compute()
        self.assertAlmostEqual(self._posted_mod(run, self.obj_c101), 12800.0, 2)
        self.assertAlmostEqual(self._posted_mod(run, self.obj_c102), 6400.0, 2)
        self.assertAlmostEqual(self._posted_on(run, self.mon), 19200.0, 2)
        self.assertAlmostEqual(self._center_cost(self.mon), 25800.0, 2)

    def test_ac01_posted_lines_are_classified_relocations(self):
        """FS-0107 §8 / AD-134 V1-V4: the transfer posts relocation lines only; the MOD leg is on the job's account and
        object (direct, variable, never on a center column); the counter leg on MON is «Manodopera assorbita», fixed
        like MON's only cost (AD-136); no posted line carries project, task or employee; grain object x center x
        month, dated 31/10."""
        self._configure("center")
        run = self._transfer()
        run.action_compute()
        posted = run.posted_line_ids
        self.assertTrue(posted, "the transfer posted nothing")
        Line = self.env["account.analytic.line"]
        self.assertEqual(posted.filtered_domain(Line._cmc_relocation_domain()), posted, "V1: every posted line is a relocation")
        # V2: a posted line with project_id/employee_id would be read as a timesheet (hours counted twice)
        self.assertFalse(posted.project_id, "V2: no posted line carries project_id")
        self.assertFalse(posted.task_id, "V2: no posted line carries task_id")
        self.assertFalse(posted.employee_id, "V2: no posted line carries employee_id")
        self.assertEqual(set(posted.mapped("date")), {OCT_TO}, "V4: dated at the end of the month")
        # V3: MOD leg
        mod_lines = posted.filtered(lambda line: line.amount < 0)
        self.assertEqual(len(mod_lines), 2, "V4: one MOD leg per object x center x month (C-101/MON, C-102/MON)")
        self.assertEqual(mod_lines.cmc_cost_object_id, self.obj_c101 | self.obj_c102)
        self.assertEqual(mod_lines.account_id, self.acc_c101 | self.acc_c102, "V3: MOD on the job's analytic account")
        self.assertFalse(mod_lines.cmc_center_id, "V3: the MOD leg never sits on a center column")
        self.assertEqual(set(mod_lines.mapped("cmc_cost_element_id.id")), {self.mod.id})
        self.assertEqual(set(mod_lines.mapped("cmc_directness")), {"direct"})
        self.assertEqual(set(mod_lines.mapped("cmc_behavior")), {"variable"})
        # counter leg
        absorbed = self.env.ref("cmc_hr_timesheet.cmc_element_absorbed_labour", raise_if_not_found=False)
        self.assertTrue(absorbed, "missing element «Manodopera assorbita» (xmlid cmc_hr_timesheet.cmc_element_absorbed_labour)")
        counter = posted.filtered(lambda line: line.amount > 0)
        self.assertEqual(counter.account_id, self.mon)
        self.assertEqual(counter.cmc_cost_element_id, absorbed)
        self.assertEqual(set(counter.mapped("cmc_behavior")), {"fixed"}, "AD-136: MON's gross cost is all fixed")

    # ---- AC-04: conservation ---------------------------------------------

    def test_ac04_conservation_of_totals(self):
        """FS-0107 AC-04 / §8.4: MON + C-101 + C-102 = 48.000,00 before and after the transfer, the transfers of the
        period sum to 0,00 and the company cost base does not move (plan §5 risk 3: total before = after)."""
        self._configure("center")

        def total():
            return self._center_cost(self.mon) + self._object_cost(self.obj_c101) + self._object_cost(self.obj_c102)

        before, company_before = total(), self._company_cost()
        self.assertAlmostEqual(before, 48000.0, 2)
        run = self._transfer()
        run.action_compute()
        self.assertAlmostEqual(sum(run.posted_line_ids.mapped("amount")), 0.0, 2)
        self.assertAlmostEqual(total(), 48000.0, 2)
        self.assertAlmostEqual(self._company_cost(), company_before, 2)

    # ---- AC-03 / RF-INT-010: center rate and its history -------------------

    def test_ac03_center_rate_is_cost_over_practical_hours(self):
        """FS-0107 AC-03 (arithmetic only): 45.000,00 / 1.200 h = 37,50 EUR/h, born Proposed. The proposal from the
        Budget version and the practical capacity (FS-0104) is not covered here."""
        self._require_contract()
        rate = self._rate(self.mon, OCT_FROM, 45000.0, 1200.0, approve=False)
        self.assertAlmostEqual(rate.hourly_rate, 37.5, 4)
        self.assertEqual(rate.state, "proposed")

    def test_rf_int_010_center_rate_of_the_month_of_the_hours(self):
        """RF-INT-010 (history): a later rate (November 50,00 EUR/h, approved) does not revalue October."""
        self._configure("center")
        self._rate(self.mon, date(2026, 11, 1), 60000.0, 1200.0)
        run = self._transfer()
        run.action_compute()
        self.assertAlmostEqual(self._posted_mod(run, self.obj_c101), 15000.0, 2)

    def test_rf_int_010_employee_cost_in_force_when_logged(self):
        """RF-INT-010 (history): Dario logs 10 h on C-101 at 32,00 EUR/h, then gets a raise to 40,00: October keeps
        320,00 for his hours (12.800 + 320 = 13.120)."""
        self._configure("employee")
        dario = self.env["hr.employee"].create({
            "name": "Dario", "hourly_cost": HOURLY_COST, "company_id": self.company.id, "cmc_center_id": self.mon.id,
        })
        self.env["account.analytic.line"].create({
            "name": "ore", "project_id": self.projects["c101"].id, "employee_id": dario.id, "unit_amount": 10.0,
            "date": date(2026, 10, 20),
        })
        dario.hourly_cost = 40.0
        run = self._transfer()
        run.action_compute()
        self.assertAlmostEqual(self._posted_mod(run, self.obj_c101), 13120.0, 2)

    def test_rf_int_010_rate_mode_is_per_company(self):
        """RF-INT-010 / multi-company: Beta uses the employee cost while Alfa uses the center rate; Alfa's run never
        posts on Beta and Beta's run values its hours at the employee cost (10 h x 50,00 = 500,00)."""
        self._configure("center")
        beta = self.env["res.company"].create({"name": "Beta Servizi FS0107"})
        self.env.user.company_ids = [(4, beta.id)]
        env_b = self.env(context=dict(self.env.context, allowed_company_ids=beta.ids))
        center_b = env_b["account.analytic.account"].create(
            {"name": "SRV FS0107", "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": beta.id}
        )
        job_b = env_b["account.analytic.account"].create({"name": "B-001 FS0107", "plan_id": self.plan.id, "company_id": beta.id})
        project_b = env_b["project.project"].create(
            {"name": "B-001", "account_id": job_b.id, "company_id": beta.id, "cmc_timesheet_usage": "job"}
        )
        emp_b = env_b["hr.employee"].create(
            {"name": "Elsa", "hourly_cost": 50.0, "company_id": beta.id, "cmc_center_id": center_b.id}
        )
        env_b["account.analytic.line"].create({
            "name": "ore", "project_id": project_b.id, "employee_id": emp_b.id, "unit_amount": 10.0, "date": date(2026, 10, 5),
        })
        beta.cmc_labour_rate_mode = "employee"
        run_a = self._transfer()
        run_a.action_compute()
        self.assertEqual(run_a.posted_line_ids.company_id, self.company)
        run_b = self.env["cmc.labour.transfer"].with_env(env_b).create(
            {"name": "Beta ottobre", "company_id": beta.id, "date_from": OCT_FROM, "date_to": OCT_TO}
        )
        run_b.action_compute()
        self.assertAlmostEqual(self._posted_on(run_b, center_b), 500.0, 2)
        self.assertAlmostEqual(self._center_cost(center_b, company=beta), -500.0, 2)

    # ---- AC-08 / AC-11 ------------------------------------------------------

    def test_ac08_center_rate_not_approved_blocks(self):
        """FS-0107 AC-08: center mode and MON's October rate only Proposed -> the transfer is refused naming MON."""
        self._configure("center", rate=False)
        self._rate(self.mon, OCT_FROM, 45000.0, 1200.0, approve=False)
        run = self._transfer()
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self.assertIn(self.mon.name, str(caught.exception))

    def test_ac11_rerun_replaces_the_previous_transfer(self):
        """FS-0107 AC-11: 8 more hours on C-101, the period re-run (reset + compute) -> C-101 15.300,00 (408 h x 37,50),
        MON -22.800,00, no line of the previous transfer left."""
        self._configure("center")
        run = self._transfer()
        run.action_compute()
        old = run.posted_line_ids
        self.env["account.analytic.line"].create({
            "name": "ore", "project_id": self.projects["c101"].id, "employee_id": self.employees[0].id,
            "unit_amount": 8.0, "date": date(2026, 10, 30),
        })
        run.action_reset_to_draft()
        run.action_compute()
        self.assertFalse(old.exists(), "the previous transfer lines must be gone")
        self.assertAlmostEqual(self._posted_mod(run, self.obj_c101), 15300.0, 2)
        self.assertAlmostEqual(self._posted_on(run, self.mon), 22800.0, 2)

    # ---- roles --------------------------------------------------------------

    def test_analyst_runs_the_transfer(self):
        """FS-0107 §3: the CMC Analyst (group_cmc_user, no timesheet manager rights) runs the transfer on everybody's
        hours: the figures do not depend on the timesheets they can see."""
        self._configure("center")
        analyst = new_test_user(
            self.env, login="fs0107_analyst", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=self.company.id, company_ids=[(6, 0, self.company.ids)],
        )
        run = self._transfer(user=analyst)
        run.action_compute()
        self.assertEqual(run.state, "done")
        run = run.sudo()
        self.assertAlmostEqual(self._posted_mod(run, self.obj_c101), 15000.0, 2)
        self.assertAlmostEqual(self._posted_on(run, self.mon), 22500.0, 2)

    def test_timesheet_user_cannot_run_the_transfer(self):
        """FS-0107 §3: an employee who only logs hours cannot launch the transfer."""
        self._configure("center")
        employee_user = new_test_user(
            self.env, login="fs0107_ts_user", groups="base.group_user,hr_timesheet.group_hr_timesheet_user",
            company_id=self.company.id, company_ids=[(6, 0, self.company.ids)],
        )
        with self.assertRaises(AccessError):
            self._transfer(user=employee_user).action_compute()

    def test_only_the_controller_approves_a_center_rate(self):
        """FS-0107 §3: the Controller (group_cmc_manager) approves the center rate; the Analyst cannot."""
        self._require_contract()
        rate = self._rate(self.mon, OCT_FROM, 45000.0, 1200.0, approve=False)
        analyst = new_test_user(
            self.env, login="fs0107_analyst2", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=self.company.id, company_ids=[(6, 0, self.company.ids)],
        )
        controller = new_test_user(
            self.env, login="fs0107_controller", groups="base.group_user,cmc_base.group_cmc_manager",
            company_id=self.company.id, company_ids=[(6, 0, self.company.ids)],
        )
        with self.assertRaises(AccessError):
            rate.with_user(analyst).action_approve()
        self.assertEqual(rate.state, "proposed")
        rate.with_user(controller).action_approve()
        self.assertEqual(rate.state, "approved")

    # ---- RF-INT-012: hours as measures ----------------------------------------

    def test_ac06_hours_become_measures(self):
        """FS-0107 AC-06 / RF-INT-012: «Ore - MON» = 1.150 (job + internal hours of MON employees), C-101 400 h,
        C-102 200 h, loaded by the feeder ``timesheet_hours``."""
        self._configure("center")
        Measure = self.env["cmc.measure.quantity"]
        Measure._cmc_refresh_feeders(OCT_FROM, OCT_TO, company=self.company, keys=["timesheet_hours"])
        facts = Measure.search([("feeder_key", "=", "timesheet_hours"), ("company_id", "=", self.company.id)])
        self.assertAlmostEqual(sum(facts.filtered(lambda f: f.center_id == self.mon).mapped("quantity")), 1150.0, 2)
        self.assertAlmostEqual(sum(facts.filtered(lambda f: f.cost_object_id == self.obj_c101).mapped("quantity")), 400.0, 2)
        self.assertAlmostEqual(sum(facts.filtered(lambda f: f.cost_object_id == self.obj_c102).mapped("quantity")), 200.0, 2)

    # ---- cost of access -------------------------------------------------------

    def test_transfer_queries_independent_of_timesheet_volume(self):
        """Plan §5 risk 3 / AD-114: the hours of a period grow with usage; ten times the timesheet lines on the same
        employees and jobs must not cost more queries (no per-line loop, no per-line posting)."""
        self._configure("center")
        run = self._transfer()

        def compute():
            self.env.flush_all()
            before = self.env.cr.sql_log_count
            run.action_compute()
            self.env.flush_all()
            return self.env.cr.sql_log_count - before

        small = compute()
        run.action_reset_to_draft()
        self.env["account.analytic.line"].create([
            {"name": "ore", "project_id": self.projects[key].id, "employee_id": employee.id, "unit_amount": 1.0,
             "date": date(2026, 10, 1 + i)}
            for employee in self.employees for key, _hours in HOURS[employee.name] for i in range(10)
        ])
        large = compute()
        self.assertLessEqual(large, small + 5, "70 more timesheet lines must not cost more queries (%s -> %s)" % (small, large))

    # ---- AD-135: the cost base -------------------------------------------------

    def test_ad135_core_timesheet_lines_out_of_cost_base_domain(self):
        """AD-135 / FS-0107 AC-05: the shared cost-base predicate leaves out every core timesheet line (project set),
        whatever its sign or classification: the hours enter the suite only through the transfer."""
        Line = self.env["account.analytic.line"]
        self.assertFalse(self.timesheets.filtered_domain(Line._cmc_cost_base_domain()))

    # ---- AD-136: fixed/variable split of the counter leg -------------------------

    def _center_with_hours(self, name, costs, hourly_cost, hours, project_key="c101"):
        """A center with its gross costs {behavior: cost} in October and one employee logging hours on a job."""
        center = self.env["account.analytic.account"].create(
            {"name": name, "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": self.company.id}
        )
        for behavior, cost in costs.items():
            self.env["account.analytic.line"].create({
                "name": "costo %s" % behavior, "date": date(2026, 10, 15), "company_id": self.company.id,
                "amount": -cost, "account_id": center.id, "cmc_behavior": behavior,
            })
        employee = self.env["hr.employee"].create({
            "name": "Dip. %s" % name, "hourly_cost": hourly_cost, "company_id": self.company.id, "cmc_center_id": center.id,
        })
        self.env["account.analytic.line"].create({
            "name": "ore", "project_id": self.projects[project_key].id, "employee_id": employee.id,
            "unit_amount": hours, "date": date(2026, 10, 12),
        })
        return center

    def test_ad136_counter_leg_split_pro_rata_fixed_variable(self):
        """AD-136: LAB costs 10.000 fixed + 30.000 variable; its employee's 400 h x 50,00 = 20.000 go to C-101 ->
        the relief is 25% fixed (5.000) and 75% variable (15.000), so LAB keeps 5.000 F + 15.000 V."""
        self._configure("employee")
        lab = self._center_with_hours("LAB FS0107", {"fixed": 10000.0, "variable": 30000.0}, 50.0, 400.0)
        run = self._transfer()
        run.action_compute()
        counter = run.posted_line_ids.filtered(lambda line: line.account_id == lab)
        self.assertAlmostEqual(sum(counter.filtered(lambda line: line.cmc_behavior == "fixed").mapped("amount")), 5000.0, 2)
        self.assertAlmostEqual(sum(counter.filtered(lambda line: line.cmc_behavior == "variable").mapped("amount")), 15000.0, 2)
        self.assertAlmostEqual(sum(counter.mapped("amount")), 20000.0, 2)
        groups = lab._cmc_cost_groups
        self.assertAlmostEqual(groups(OCT_FROM, OCT_TO, behavior="fixed", company=self.company).get(lab.id, 0.0), 5000.0, 2)
        self.assertAlmostEqual(groups(OCT_FROM, OCT_TO, behavior="variable", company=self.company).get(lab.id, 0.0), 15000.0, 2)

    def test_ad136_center_without_cost_relieved_all_fixed_without_block(self):
        """AD-136: a center with no positive gross cost gets its relief all fixed; a relief above the gross cost
        (100 fixed vs 10 h x 40,00 = 400) is an anomaly, not a block: the transfer completes."""
        self._configure("employee")
        empty = self._center_with_hours("VUOTO FS0107", {}, 40.0, 10.0)
        small = self._center_with_hours("PICCOLO FS0107", {"fixed": 100.0}, 40.0, 10.0, project_key="c102")
        run = self._transfer()
        run.action_compute()
        self.assertEqual(run.state, "done")
        for center in (empty, small):
            counter = run.posted_line_ids.filtered(lambda line, center=center: line.account_id == center)
            self.assertAlmostEqual(sum(counter.mapped("amount")), 400.0, 2, msg=center.name)
            self.assertEqual(set(counter.mapped("cmc_behavior")), {"fixed"}, center.name)

    # ---- AD-134 V1 / V7 / V8 ----------------------------------------------------

    def test_v1_posted_lines_change_only_through_the_run(self):
        """AD-134 V1: a posted line is a result of the run; neither an edit nor a hand-made line linked to the
        transfer is accepted outside compute/reset."""
        self._configure("center")
        run = self._transfer()
        run.action_compute()
        with self.assertRaises(UserError):
            run.posted_line_ids[:1].write({"amount": -1.0})
        with self.assertRaises(UserError):
            self.env["account.analytic.line"].create({
                "name": "a mano", "date": OCT_TO, "company_id": self.company.id, "amount": -10.0,
                "account_id": self.acc_c101.id, "cmc_labour_transfer_id": run.id,
            })

    def test_v7_overlapping_done_transfer_refused(self):
        """AD-134 V7: October is already transferred; a second October transfer, or one from 15/10 to 15/11, would
        move the same hours twice -> refused, the first transfer untouched. November alone is accepted."""
        self._configure("center")
        first = self._transfer()
        first.action_compute()
        posted = first.posted_line_ids
        for date_from, date_to in ((OCT_FROM, OCT_TO), (date(2026, 10, 15), date(2026, 11, 15))):
            second = self._transfer(date_from=date_from, date_to=date_to)
            with self.assertRaises(UserError):  # ValidationError is a UserError
                second.action_compute()
            self.assertNotEqual(second.state, "done")
        self.assertEqual(first.posted_line_ids, posted)
        november = self._transfer(date_from=date(2026, 11, 1), date_to=date(2026, 11, 30))
        november.action_compute()
        self.assertEqual(november.state, "done")

    def test_v8_job_project_on_a_center_refused(self):
        """AD-134 V8: a project on MON (a CMC center) is an internal activity of MON; declaring it a job would
        transfer MON's hours from MON to MON -> ValidationError, on create and on write. A job on its own account
        is fine."""
        self._require_contract()
        Project = self.env["project.project"]
        with self.assertRaises(ValidationError):
            Project.create({"name": "MON come commessa", "account_id": self.mon.id, "company_id": self.company.id,
                            "cmc_timesheet_usage": "job"})
        with self.assertRaises(ValidationError):
            self.projects["int1"].cmc_timesheet_usage = "job"
        self.assertEqual(self.projects["int1"].cmc_timesheet_usage, "internal")
        self.projects["c101"].cmc_timesheet_usage = "job"

    # ---- AD-139: default ----------------------------------------------------------

    def test_ad139_new_company_values_hours_at_employee_cost(self):
        """AD-139 (user decision): a company created after the upgrade values the hours at the employee cost."""
        self._require_contract()
        company = self.env["res.company"].create({"name": "Nuova FS0107"})
        self.assertEqual(company.cmc_labour_rate_mode, "employee")

    # ---- AD-137: one predicate, the core project panel ----------------------------

    def test_ad137_one_predicate_for_the_transfer_legs(self):
        """AD-137 / R1: the module's predicate (PROPOSED ``_cmc_labour_transfer_domain``) and the cmc_base capacity
        hook it fills (``_cmc_capacity_excluded_domain``, lot L2) select exactly the transfer's lines."""
        self._configure("center")
        run = self._transfer()
        run.action_compute()
        Line = self.env["account.analytic.line"].sudo()
        scope = Line.search([("company_id", "=", self.company.id)])
        self.assertEqual(scope.filtered_domain(Line._cmc_labour_transfer_domain()), run.posted_line_ids)
        self.assertEqual(scope.filtered_domain(Line._cmc_capacity_excluded_domain()), run.posted_line_ids)

    def test_ad137_core_project_panel_ignores_the_transfer(self):
        """AD-137: the core profitability panel of C-101 shows the same costs before and after the transfer (no
        15.000 of MOD on top of the core hours); the internal project on MON does not show the 22.500 relieved from
        MON as revenue."""
        self._configure("center")
        job, internal = self.projects["c101"], self.projects["int1"]
        before_job = job._get_items_from_aal(with_action=False)
        before_internal = internal._get_items_from_aal(with_action=False)
        self._transfer().action_compute()
        after_job = job._get_items_from_aal(with_action=False)
        after_internal = internal._get_items_from_aal(with_action=False)
        self.assertAlmostEqual(after_job["costs"]["total"]["billed"], before_job["costs"]["total"]["billed"], 2)
        self.assertAlmostEqual(after_job["revenues"]["total"]["invoiced"], before_job["revenues"]["total"]["invoiced"], 2)
        self.assertAlmostEqual(after_internal["revenues"]["total"]["invoiced"], 0.0, 2)
        self.assertAlmostEqual(after_internal["costs"]["total"]["billed"], before_internal["costs"]["total"]["billed"], 2)

    # ---- R1: capacity on the gross cost -------------------------------------------

    def test_r1_capacity_reads_the_gross_cost_of_the_center(self):
        """R1 (user decision): MON 45.000 fixed, practical 1.200 h, 1.150 h used (job hours are used hours). After
        the transfer the capacity analysis still reads 45.000: coefficient 37,50, unused 50 h x 37,50 = 1.875 (not
        937,50 on the 22.500 left after the relief)."""
        self._configure("center")
        self._transfer().action_compute()
        analysis = self.env["cmc.capacity.analysis"].create({
            "center_id": self.mon.id, "company_id": self.company.id, "date_from": OCT_FROM, "date_to": OCT_TO,
            "capacity_theoretical": 1300.0, "capacity_practical": 1200.0, "capacity_actual": 1150.0,
        })
        self.assertRecordValues(analysis, [{
            "fixed_cost": 45000.0, "fixed_cost_coefficient": 37.5, "imputed_fixed_cost": 43125.0,
            "unused_capacity_cost": 1875.0,
        }])
        # the residual reading of the center stays net (FS §7.1 step 5): only the capacity reads the gross
        self.assertAlmostEqual(self._center_cost(self.mon), 22500.0, 2)

    # ---- roles (AD-134 security) ---------------------------------------------------

    def _user(self, login, groups, company=None):
        company = company or self.company
        return new_test_user(
            self.env, login=login, groups=groups, company_id=company.id, company_ids=[(6, 0, company.ids)],
        )

    def test_only_the_controller_deletes_a_transfer(self):
        """AD-134: the Analyst runs the transfer but cannot delete it; the Controller can."""
        self._require_contract()
        analyst = self._user("fs0107_an_del", "base.group_user,cmc_base.group_cmc_user")
        controller = self._user("fs0107_ctl_del", "base.group_user,cmc_base.group_cmc_manager")
        run = self._transfer(user=analyst)
        with self.assertRaises(AccessError):
            run.with_user(analyst).unlink()
        run.with_user(controller).unlink()
        self.assertFalse(run.exists())

    def test_analyst_proposes_a_rate_and_an_approved_rate_is_locked(self):
        """AD-134: the Analyst creates and edits a proposed rate; once the Controller approves it, not even the
        Controller can change its figures (the transfers read it)."""
        self._require_contract()
        analyst = self._user("fs0107_an_rate", "base.group_user,cmc_base.group_cmc_user")
        controller = self._user("fs0107_ctl_rate", "base.group_user,cmc_base.group_cmc_manager")
        rate = self.env["cmc.labour.rate"].with_user(analyst).create({
            "center_id": self.mon.id, "date": OCT_FROM, "company_id": self.company.id,
            "personnel_cost": 40000.0, "practical_hours": 1200.0,
        })
        rate.write({"personnel_cost": 45000.0})
        self.assertAlmostEqual(rate.hourly_rate, 37.5, 4)
        rate.with_user(controller).action_approve()
        with self.assertRaises(UserError):  # ValidationError is a UserError
            rate.with_user(controller).write({"personnel_cost": 50000.0})
        self.assertAlmostEqual(rate.personnel_cost, 45000.0, 2)

    def test_v10_transfer_and_rate_invisible_to_another_company(self):
        """AD-134 V10: a CMC Analyst of Beta only does not see Alfa's transfer nor Alfa's center rate."""
        self._configure("center")
        run = self._transfer()
        beta = self.env["res.company"].create({"name": "Beta V10 FS0107"})
        beta_user = self._user("fs0107_beta", "base.group_user,cmc_base.group_cmc_user", company=beta)
        env_beta = self.env(user=beta_user, context=dict(self.env.context, allowed_company_ids=beta.ids))
        self.assertFalse(env_beta["cmc.labour.transfer"].search([("id", "=", run.id)]))
        self.assertFalse(env_beta["cmc.labour.rate"].search([("center_id", "=", self.mon.id)]))

    # ---- AD-135 side effect: responsibility report ----------------------------------

    def test_ad135_responsibility_center_revenue_ignores_core_timesheets(self):
        """AD-135: once out of the cost base, the core timesheet lines on MON (550 internal hours x 32,00 = 17.600,
        negative, classified, with project) are not revenue of MON either. The responsibility report of MON reads
        revenue 0 and cost 45.000 (gross) before the transfer, 22.500 after it (the counter leg is a relocation that
        nets out), result -45.000 then -22.500."""
        self._configure("center")
        resp = self.env["cmc.responsibility.center"].create({
            "name": "Resp. MON FS0107", "company_id": self.company.id, "responsibility_type": "profit",
            "owner_id": self.env.user.id, "center_ids": [(6, 0, self.mon.ids)],
        })

        def figures():
            row = resp._cmc_responsibility_summary(OCT_FROM, OCT_TO)[resp.id]
            return row["controllable_cost"] + row["non_controllable_cost"], row["revenue"], row["result"]

        cost, revenue, result = figures()
        self.assertAlmostEqual(revenue, 0.0, 2, msg="core timesheet amounts are not revenue of MON")
        self.assertAlmostEqual(cost, 45000.0, 2)
        self.assertAlmostEqual(result, -45000.0, 2)
        self._transfer().action_compute()
        cost, revenue, result = figures()
        self.assertAlmostEqual(revenue, 0.0, 2, msg="neither the core hours nor the counter leg are revenue")
        self.assertAlmostEqual(cost, 22500.0, 2, msg="MON net of the 22.500 of absorbed labour")
        self.assertAlmostEqual(result, -22500.0, 2)

    # ---- security review: C1 separation of duties on the rate, W1 integrity of the CMC fields ----------------------

    def _rate_vals(self, **extra):
        return {
            "center_id": self.mon.id, "date": OCT_FROM, "company_id": self.company.id,
            "personnel_cost": 45000.0, "practical_hours": 1200.0, **extra,
        }

    def test_c1_analyst_cannot_create_an_approved_rate(self):
        """C1 / AD-134: only ``action_approve`` (Controller) approves a rate. An Analyst who sends
        ``state="approved"`` in ``create()`` (RPC, import) is REFUSED with a UserError, the rate is not created.
        Chosen behaviour: refusal, not a silent downgrade to ``proposed`` (a silent rewrite hides the attempt).
        ``assertRaises(UserError)`` also accepts an AccessError, which is a UserError subclass in Odoo."""
        analyst = self._user("fs0107_c1_an_create", "base.group_user,cmc_base.group_cmc_user")
        with self.assertRaises(UserError):
            self.env["cmc.labour.rate"].with_user(analyst).create(self._rate_vals(state="approved"))
        self.assertFalse(
            self.env["cmc.labour.rate"].sudo().search([("center_id", "=", self.mon.id), ("date", "=", OCT_FROM)]),
            "C1: no rate may exist after the refused create",
        )

    def test_c1_analyst_cannot_write_the_approved_state(self):
        """C1 / AD-134: an Analyst cannot approve a proposed rate with ``write({"state": "approved"})`` (the field is
        readonly only in the UI). Chosen behaviour: AccessError, the same error ``action_approve`` raises for a
        non-Controller. The rate stays proposed."""
        analyst = self._user("fs0107_c1_an_write", "base.group_user,cmc_base.group_cmc_user")
        rate = self.env["cmc.labour.rate"].with_user(analyst).create(self._rate_vals())
        self.assertEqual(rate.state, "proposed")
        with self.assertRaises(AccessError):
            rate.with_user(analyst).write({"state": "approved"})
        self.assertEqual(rate.state, "proposed")
        # same refusal when the state rides along with a legitimate edit of the figures
        with self.assertRaises(AccessError):
            rate.with_user(analyst).write({"personnel_cost": 46000.0, "state": "approved"})
        self.assertRecordValues(rate, [{"state": "proposed", "personnel_cost": 45000.0}])

    def test_c1_controller_still_approves_through_action_approve(self):
        """C1 positive control: the fix must not break the legitimate path. The Analyst proposes (state left to its
        default), the Controller approves with ``action_approve``."""
        analyst = self._user("fs0107_c1_an_ok", "base.group_user,cmc_base.group_cmc_user")
        controller = self._user("fs0107_c1_ctl_ok", "base.group_user,cmc_base.group_cmc_manager")
        rate = self.env["cmc.labour.rate"].with_user(analyst).create(self._rate_vals(state="proposed"))
        rate.with_user(analyst).write({"personnel_cost": 46000.0})
        rate.with_user(controller).action_approve()
        self.assertRecordValues(rate, [{"state": "approved", "personnel_cost": 46000.0}])

    def test_w1_project_manager_without_cmc_cannot_write_timesheet_usage(self):
        """W1: ``project.project.cmc_timesheet_usage`` decides which hours become labour of a job (AD-134). The view
        hides it from non-CMC users, but the ORM must refuse it too: a Project Manager with no CMC group gets an
        AccessError on write and the value is unchanged."""
        pm = self._user("fs0107_w1_pm", "base.group_user,project.group_project_manager")
        self.assertFalse(pm.has_group("cmc_base.group_cmc_user"))
        project = self.projects["c101"]
        with self.assertRaises(AccessError):
            project.with_user(pm).write({"cmc_timesheet_usage": "excluded"})
        self.assertEqual(project.cmc_timesheet_usage, "job")

    def test_w1_hr_officer_without_cmc_cannot_write_employee_center(self):
        """W1: ``hr.employee.cmc_center_id`` is the center relieved by the labour transfer (FS §5.4). An HR Officer
        with no CMC group gets an AccessError on write and the center is unchanged."""
        officer = self._user("fs0107_w1_hr", "base.group_user,hr.group_hr_user")
        self.assertFalse(officer.has_group("cmc_base.group_cmc_user"))
        employee = self.employees[0]
        employee.cmc_center_id = self.mon
        other = self.env["account.analytic.account"].create(
            {"name": "OFF W1 FS0107", "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": self.company.id}
        )
        with self.assertRaises(AccessError):
            employee.with_user(officer).write({"cmc_center_id": other.id})
        self.assertEqual(employee.cmc_center_id, self.mon)

    def test_w1_non_cmc_users_keep_their_core_work(self):
        """W1 positive control (green today, must stay green): restricting the two fields must not stop the core
        work of non-CMC users. The Project Manager creates a project and moves it on a center (the stored compute
        still sets the usage, ``internal``); the HR Officer creates and renames an employee."""
        pm = self._user("fs0107_w1_pm_ok", "base.group_user,project.group_project_manager")
        officer = self._user("fs0107_w1_hr_ok", "base.group_user,hr.group_hr_user")
        job_account = self.env["account.analytic.account"].create(
            {"name": "C-103 W1 FS0107", "plan_id": self.plan.id, "company_id": self.company.id}
        )
        project = self.env["project.project"].with_user(pm).create(
            {"name": "C-103 W1", "account_id": job_account.id, "company_id": self.company.id}
        )
        project.with_user(pm).write({"account_id": self.mon.id})
        self.assertEqual(project.sudo().cmc_timesheet_usage, "internal")
        employee = self.env["hr.employee"].with_user(officer).create({"name": "Dario W1", "company_id": self.company.id})
        employee.with_user(officer).write({"name": "Dario W1 bis"})
        self.assertEqual(employee.sudo().name, "Dario W1 bis")

    def test_w1_cmc_users_still_set_the_fields(self):
        """W1 positive control (green today, must stay green): the restriction targets the CMC group, so a Project
        Manager or an HR Officer who is also a CMC Analyst still sets the usage and the center."""
        pm_cmc = self._user("fs0107_w1_pm_cmc", "base.group_user,project.group_project_manager,cmc_base.group_cmc_user")
        hr_cmc = self._user("fs0107_w1_hr_cmc", "base.group_user,hr.group_hr_user,cmc_base.group_cmc_user")
        self.projects["c102"].with_user(pm_cmc).write({"cmc_timesheet_usage": "excluded"})
        self.assertEqual(self.projects["c102"].cmc_timesheet_usage, "excluded")
        self.employees[1].with_user(hr_cmc).write({"cmc_center_id": self.mon.id})
        self.assertEqual(self.employees[1].cmc_center_id, self.mon)

    # ---- ronin L2 / L3 (user decisions of 18/12/2026) ----------------------------------------------------------------

    def _ronin_costing_setup(self, mode="center", hourly_cost=None, before_transfer=None, before_closing=None):
        """The FS-0107 transfer (600 job hours, 22.500 in center mode / 19.200 in employee mode) + a done closing of
        October + the capacity analysis of MON (practical 1.200 h, actual 1.150 h = 550 h on products + 600 h on the
        jobs) on a labour-hours driver linked to that closing. ``hourly_cost`` revalues the job hours of the three
        MON employees through hr_timesheet itself (the real producer of the amounts). ``before_transfer`` /
        ``before_closing``: optional callables run right before the transfer / the closing (ronin L2 round 5)."""
        if "cmc.costing.run" not in self.env:
            self.skipTest("L2-RN-001 needs cmc_full_costing installed with cmc_hr_timesheet")
        self._configure(mode)
        if hourly_cost is not None:
            self.employees.hourly_cost = hourly_cost
            jobs = self.timesheets.filtered(lambda line: line.project_id.cmc_timesheet_usage == "job")
            # why: hr_timesheet recomputes the amount at the current hourly cost when unit_amount is written
            for line in jobs:
                line.unit_amount = line.unit_amount
            self.assertAlmostEqual(-sum(jobs.mapped("amount")), 600.0 * hourly_cost, 2, msg="precondition: job hours revalued")
        if before_transfer:
            before_transfer()
        transfer = self._transfer()
        transfer.action_compute()
        if before_closing:
            before_closing(transfer)
        closing = self.env["cmc.closing.run"].create({
            "name": "Chiusura ottobre FS0107", "method": "direct", "company_id": self.company.id,
            "date_from": OCT_FROM, "date_to": OCT_TO,
        })
        closing.action_compute()
        # L2 limit: a center with transfer hours needs the timesheet-hours driver (feeder_key) as its capacity unit
        hours = self.env["cmc.cost.driver"].create({
            "name": "Ore MON FS0107", "code": "FS0107MONH", "company_id": self.company.id, "feeder_key": "timesheet_hours",
        })
        analysis = self.env["cmc.capacity.analysis"].create({
            "center_id": self.mon.id, "company_id": self.company.id, "date_from": OCT_FROM, "date_to": OCT_TO,
            "driver_id": hours.id, "closing_run_id": closing.id,
            "capacity_theoretical": 1300.0, "capacity_practical": 1200.0, "capacity_actual": 1150.0,
        })
        return transfer, closing, hours, analysis

    def _ronin_costing_run(self, closing, hours):
        """Full costing of October on practical capacity: the 550 product hours of MON, P1 300 h / P2 250 h."""
        p1, p2 = self.env["product.product"].create([{"name": "FS0107 P1"}, {"name": "FS0107 P2"}])
        # why price 0: no produced measure in this fixture, M53 only asks for it with a non-zero standard price
        (p1 | p2).with_company(self.company).standard_price = 0.0
        run = self.env["cmc.costing.run"].create({
            "name": "Full costing ottobre FS0107", "company_id": self.company.id, "closing_run_id": closing.id,
            "date_from": OCT_FROM, "date_to": OCT_TO, "base": "multiple", "product_ids": [(6, 0, (p1 | p2).ids)],
            "line_ids": [
                (0, 0, {"center_id": self.mon.id, "product_id": p1.id, "driver_id": hours.id, "driver_qty": 300.0}),
                (0, 0, {"center_id": self.mon.id, "product_id": p2.id, "driver_id": hours.id, "driver_qty": 250.0}),
            ],
            "prime_cost_source": "standard", "capacity_basis": "practical",
        })
        return run, p1, p2

    def _assert_ronin_conservation(self, run, transfer, closing, analysis, products, jobs):
        """The invariant of the user decision (18/12/2026): rate on the gross 45.000 / 1.200 h, used = product hours +
        job hours (1.150), unused 50 h x 37,50 = 1.875 = the capacity analysis; products + jobs + unused = 45.000;
        FS-0208: Σ indirect + unused = Σ final residual of the closing - Σ stamped directs (0)."""
        self.assertEqual(run.state, "done")
        indirect = {result.product_id: result.cost_indiretto for result in run.result_ids}
        self.assertAlmostEqual(sum(indirect.values()), products, 2, msg="products absorb 45.000 - jobs - unused")
        row = run.capacity_ids.filtered(lambda cap: cap.center_id == self.mon)
        self.assertAlmostEqual(row.fixed_rate, 37.5, 4, msg="rate on the gross 45.000 / 1.200 h")
        self.assertAlmostEqual(row.capacity_used, 1150.0, 2, msg="used hours = 550 on products + 600 on the jobs")
        self.assertAlmostEqual(row.unabsorbed_cost, 1875.0, 2)
        self.assertAlmostEqual(run.unabsorbed_cost, 1875.0, 2)
        self.assertAlmostEqual(run.unabsorbed_cost, analysis.unused_capacity_cost, 2, msg="I3: same unused as the analysis")
        posted_jobs = self._posted_mod(transfer, self.obj_c101) + self._posted_mod(transfer, self.obj_c102)
        self.assertAlmostEqual(posted_jobs, jobs, 2)
        self.assertAlmostEqual(sum(indirect.values()) + posted_jobs + run.unabsorbed_cost, 45000.0, 2, msg="conservation")
        finals = closing.line_ids.filtered(lambda line: line.center_type == "final")
        self.assertAlmostEqual(sum(indirect.values()) + run.unabsorbed_cost, sum(finals.mapped("cost_residual")) - 0.0, 2)
        return indirect

    def test_l2_rn001_full_costing_spreads_the_net_pool_rate_on_the_gross(self):
        """changed on purpose: ronin L2 round 2 RN-001 (job hours are part of used hours).
        L2-RN-001, case 1 (center mode): MON 45.000 of personnel, 600 h moved to the jobs at 37,50 = 22.500, 550 h on the
        products (P1 300 / P2 250), practical 1.200 h, analysis actual 1.150 h. Used = 550 + 600 = 1.150, unused
        50 h x 37,50 = 1.875; products 45.000 - 22.500 - 1.875 = 20.625 (P1 11.250, P2 9.375 = 37,50 x hours).
        Today the run counts only the 550 product hours as used and refuses the analysis's 1.150 h."""
        # pitfalls: assertRaises takes UserError only (no tuple); compare recordsets, not sets; assertRecordValues keys exist
        transfer, closing, hours, analysis = self._ronin_costing_setup()
        mon_line = closing.line_ids.filtered(lambda line: line.center_id == self.mon)
        self.assertAlmostEqual(mon_line.cost_residual, 22500.0, 2, msg="precondition: the closing reads MON net of the transfer")
        self.assertAlmostEqual(analysis.unused_capacity_cost, 1875.0, 2, msg="precondition R1: capacity on the gross cost")
        run, p1, p2 = self._ronin_costing_run(closing, hours)
        run.action_compute()
        indirect = self._assert_ronin_conservation(run, transfer, closing, analysis, products=20625.0, jobs=22500.0)
        self.assertAlmostEqual(indirect[p1], 11250.0, 2)
        self.assertAlmostEqual(indirect[p2], 9375.0, 2)

    def test_l2_rn001_employee_mode_residual_rate_stays_on_products(self):
        """L2-RN-001 round 2, case 2 (employee mode, the default): the 600 job hours leave MON at the employee cost
        32,00 = 19.200. Rate and unused are the same (37,50, 1.875); the 3.300 between center rate and employee cost
        ((37,50 - 32) x 600) stays on the products, no separate line: products 45.000 - 19.200 - 1.875 = 23.925
        (P1 300/550 = 13.050, P2 250/550 = 10.875). Closing residual of MON 25.800 = 23.925 + 1.875."""
        # pitfalls: assertRaises takes UserError only (no tuple); compare recordsets, not sets; assertRecordValues keys exist
        transfer, closing, hours, analysis = self._ronin_costing_setup(mode="employee")
        mon_line = closing.line_ids.filtered(lambda line: line.center_id == self.mon)
        self.assertAlmostEqual(mon_line.cost_residual, 25800.0, 2, msg="precondition: MON net of the 19.200 transferred")
        self.assertAlmostEqual(analysis.unused_capacity_cost, 1875.0, 2, msg="precondition R1: capacity on the gross cost")
        run, p1, p2 = self._ronin_costing_run(closing, hours)
        run.action_compute()
        indirect = self._assert_ronin_conservation(run, transfer, closing, analysis, products=23925.0, jobs=19200.0)
        self.assertAlmostEqual(indirect[p1], 13050.0, 2)
        self.assertAlmostEqual(indirect[p2], 10875.0, 2)
        self.assertEqual(len(run.result_ids), 2, "no separate result line for the rate difference")

    def test_l2_rn001_negative_product_pool_is_refused(self):
        """L2-RN-001 round 2, case 3 (employee mode, expensive employees): the job hours are valued 80,00 EUR/h,
        600 h = 48.000 > 45.000 - 1.875 unused: the products would get 45.000 - 48.000 - 1.875 = -4.875. The run
        refuses with a UserError naming MON and stays draft (no result, no capacity row)."""
        # pitfalls: assertRaises takes UserError only (no tuple); compare recordsets, not sets; assertRecordValues keys exist
        _transfer, closing, hours, _analysis = self._ronin_costing_setup(mode="employee", hourly_cost=80.0)
        run, _p1, _p2 = self._ronin_costing_run(closing, hours)
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        message = str(caught.exception)
        self.assertIn(self.mon.name, message)
        # why: today the same refusal comes from the old used-hours check (550 vs 1.150); the red must be on the new
        # rule (negative pool for the products), not on the hours mismatch the invariant removes
        self.assertNotIn("capacity analysis says", message, "refused for the hours mismatch, not for the negative pool: %s" % message)
        self.assertRecordValues(run, [{"state": "draft"}])
        self.assertFalse(run.result_ids)
        self.assertFalse(run.capacity_ids)

    def _october_closing(self):
        closing = self.env["cmc.closing.run"].create({
            "name": "Chiusura ottobre FS0107 ordine", "method": "direct", "company_id": self.company.id,
            "date_from": OCT_FROM, "date_to": OCT_TO,
        })
        closing.action_compute()
        return closing

    def test_l2_rn001_transfer_refused_under_a_done_closing(self):
        """L2-RN-001 round 2, order (user decision «block on the transfer»): October is closed; computing the October
        transfer afterwards would move MON's gross from 45.000 to 67.500 and the rate from 37,50 to 56,25 -> UserError
        asking to reopen the closing, the transfer stays draft and posts nothing. Once the closing is reset, the
        transfer computes."""
        # pitfalls: assertRaises takes UserError only (no tuple); compare recordsets, not sets; assertRecordValues keys exist
        self._configure("center")
        closing = self._october_closing()
        transfer = self._transfer()
        with self.assertRaises(UserError) as caught:
            transfer.action_compute()
        self.assertIn(closing.name, str(caught.exception), "the message must name the closing to reopen")
        self.assertRecordValues(transfer, [{"state": "draft"}])
        self.assertFalse(transfer.posted_line_ids)
        # green guard: closing reopened -> the transfer is allowed
        closing.action_reset_to_draft()
        transfer.action_compute()
        self.assertEqual(transfer.state, "done")
        self.assertAlmostEqual(self._posted_on(transfer, self.mon), 22500.0, 2)

    def test_l2_rn001_transfer_reset_refused_under_a_done_closing(self):
        """L2-RN-001 round 2, order: transfer done, then the October closing done (it froze MON at 22.500 net); resetting
        the transfer would bring the gross back to 67.500 under the frozen closing -> UserError, the transfer stays done
        with its lines. A closing of another month does not block; resetting the October closing first unblocks it."""
        # pitfalls: assertRaises takes UserError only (no tuple); compare recordsets, not sets; assertRecordValues keys exist
        self._configure("center")
        transfer = self._transfer()
        transfer.action_compute()
        posted = transfer.posted_line_ids
        november = self.env["cmc.closing.run"].create({
            "name": "Chiusura novembre FS0107", "method": "direct", "company_id": self.company.id,
            "date_from": date(2026, 11, 1), "date_to": date(2026, 11, 30),
        })
        november.action_compute()
        closing = self._october_closing()
        with self.assertRaises(UserError) as caught:
            transfer.action_reset_to_draft()
        self.assertIn(closing.name, str(caught.exception), "the message must name the closing to reopen")
        self.assertNotIn(november.name, str(caught.exception), "a closing of another month does not cover October")
        self.assertRecordValues(transfer, [{"state": "done"}])
        self.assertEqual(transfer.posted_line_ids, posted)
        # green guard: closing reopened -> reset (and re-compute) allowed
        closing.action_reset_to_draft()
        transfer.action_reset_to_draft()
        self.assertEqual(transfer.state, "draft")
        self.assertFalse(posted.exists())
        transfer.action_compute()
        self.assertEqual(transfer.state, "done")

    # ---- L2 declared limit (user decision 18/12/2026: limit now, redesign later as a separate lot) -------------------

    def _l2_stamp_variable_on_mon(self, amount=60000.0):
        """MON consumes 60.000 of variable direct cost stamped on a product (as cmc_mrp stamps the material of a
        production): a direct line on MON with the product's cost object. It enters the GROSS that splits the counter
        legs (AD-136) but not the costing pool (stamped directs are prime cost), so the legs get a variable part."""
        material = self.env["product.product"].create({"name": "FS0107 materiale MON"})
        material.with_company(self.company).standard_price = 0.0
        obj = self.env["cmc.cost.object"]._cmc_ensure_objects(material, company=self.company, object_type="product")
        self.env["account.analytic.line"].create({
            "name": "Consumi MRP MON ottobre", "date": date(2026, 10, 20), "company_id": self.company.id, "amount": -amount,
            "account_id": self.mon.id, "cmc_cost_object_id": obj.id, "cmc_directness": "direct", "cmc_behavior": "variable",
        })
        return material

    def _assert_l2_refused(self, run, caught):
        """The refusal names MON, comes from the new limit and not from an older check, and leaves the run untouched."""
        message = str(caught.exception)
        self.assertIn(self.mon.name, message)
        for older in ("capacity analysis says", "no driver line on its capacity unit", "no allocation base", "needs exactly one capacity analysis"):
            self.assertNotIn(older, message, "refused by an older check, not by the L2 limit: %s" % message)
        self.assertRecordValues(run, [{"state": "draft"}])
        self.assertFalse(run.result_ids)
        self.assertFalse(run.capacity_ids)

    def test_l2_limit_practical_refuses_variable_legs_at_employee_cost(self):
        """L2 limit, case 1 (ronin objection 3): MON 45.000 fixed + 60.000 variable stamped on products, 600 job hours
        at 80,00 = 48.000. The counter legs split 48.000 on the gross 105.000 (45/105 fixed = 20.571,43, 60/105 variable
        = 27.428,57) while the costing pool has no variable (the 60.000 are prime cost): the fixed-only check lets
        products 45.000 - 20.571,43 - 1.875 = 22.553,57 through when the true figure is -4.875. The practical basis
        refuses a center whose transfer legs have a variable part, naming it; the run stays draft."""
        # pitfalls: assertRaises takes UserError only (no tuple); compare recordsets, not sets; assertRecordValues keys exist
        self._l2_stamp_variable_on_mon()
        transfer, closing, hours, _analysis = self._ronin_costing_setup(mode="employee", hourly_cost=80.0)
        legs = transfer.posted_line_ids.filtered(lambda line: line.account_id == self.mon)
        self.assertAlmostEqual(sum(legs.mapped("amount")), 48000.0, 2, msg="precondition: 600 h x 80,00 relieved")
        self.assertAlmostEqual(
            sum(legs.filtered(lambda line: line.cmc_behavior == "variable").mapped("amount")), 27428.57, 2,
            msg="precondition: the legs carry a variable part (60/105 of 48.000)",
        )
        run, _p1, _p2 = self._ronin_costing_run(closing, hours)
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self._assert_l2_refused(run, caught)

    def test_l2_limit_practical_refuses_variable_legs_at_center_rate(self):
        """L2 limit, case 2: same MON (45.000 F + 60.000 V stamped), the 600 h leave at the center rate 37,50 = 22.500,
        split 9.642,86 fixed / 12.857,14 variable. Even with a positive product pool the invariant does not hold on a
        center whose legs have a variable part: refused, naming MON."""
        # pitfalls: assertRaises takes UserError only (no tuple); compare recordsets, not sets; assertRecordValues keys exist
        self._l2_stamp_variable_on_mon()
        transfer, closing, hours, _analysis = self._ronin_costing_setup(mode="center")
        legs = transfer.posted_line_ids.filtered(lambda line: line.account_id == self.mon)
        self.assertAlmostEqual(sum(legs.mapped("amount")), 22500.0, 2, msg="precondition: 600 h x 37,50 relieved")
        self.assertAlmostEqual(
            sum(legs.filtered(lambda line: line.cmc_behavior == "variable").mapped("amount")), 12857.14, 2,
            msg="precondition: the legs carry a variable part (60/105 of 22.500)",
        )
        run, _p1, _p2 = self._ronin_costing_run(closing, hours)
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self._assert_l2_refused(run, caught)

    def test_l2_limit_practical_refuses_a_non_timesheet_capacity_driver(self):
        """L2 limit, case 3: MON all fixed (45.000), 600 h transferred at 37,50, but its capacity is measured in machine
        hours (550 on the products). Today used = 550 machine hours + 600 labour hours = 1.150, two units summed. A
        center with transfer hours needs the timesheet-hours driver (feeder_key ``timesheet_hours``) as capacity unit:
        a machine-hours driver (a duration in hours too) is refused, naming MON."""
        # pitfalls: assertRaises takes UserError only (no tuple); compare recordsets, not sets; assertRecordValues keys exist
        _transfer, closing, _hours, analysis = self._ronin_costing_setup(mode="center")
        machine = self.env["cmc.cost.driver"].create({
            "name": "Ore macchina MON FS0107", "code": "FS0107MONM", "company_id": self.company.id,
            "measure_type": "duration", "uom_id": self.env.ref("uom.product_uom_hour").id,
        })
        analysis.driver_id = machine
        run, _p1, _p2 = self._ronin_costing_run(closing, machine)
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self._assert_l2_refused(run, caught)

    def test_l2_limit_actual_basis_refuses_a_negative_net_pool(self):
        """L2 limit, case 4 (actual driver basis): MON all fixed 45.000, 600 h leave at 80,00 = 48.000: the net pool
        45.000 - 48.000 = -3.000 would be spread on P1/P2 as a negative overhead. Refused, naming MON; run draft."""
        # pitfalls: assertRaises takes UserError only (no tuple); compare recordsets, not sets; assertRecordValues keys exist
        _transfer, closing, hours, _analysis = self._ronin_costing_setup(mode="employee", hourly_cost=80.0)
        run, _p1, _p2 = self._ronin_costing_run(closing, hours)
        run.capacity_basis = "actual"
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self._assert_l2_refused(run, caught)

    # ---- L2 declared limit, ronin round 4 (RN-001 variable legs on any basis, RN-002 net pool on both bases) --------

    def _l2_set_mon_personnel(self, amount):
        """The payroll of MON (45.000 in the fixture) set to ``amount``; 0 removes the line (a center with no own cost).
        Called before the transfer: the legs split on the gross read at compute time (AD-136)."""
        payroll = self.env["account.analytic.line"].search([
            ("name", "=", "Personale MON ottobre"), ("account_id", "=", self.mon.id), ("company_id", "=", self.company.id),
        ])
        self.assertEqual(len(payroll), 1, "precondition: the fixture payroll line of MON")
        if amount:
            payroll.amount = -amount
        else:
            payroll.unlink()

    def _l2_mon_legs(self, transfer):
        legs = transfer.posted_line_ids.filtered(lambda line: line.account_id == self.mon)
        return sum(legs.mapped("amount")), sum(legs.filtered(lambda line: line.cmc_behavior == "variable").mapped("amount"))

    def test_l2_limit_actual_basis_refuses_variable_legs(self):
        """L2 limit, ronin RN-001 round 4: the variable-legs rule holds on ANY basis. Actual basis, MON 50.000 fixed +
        60.000 variable stamped on products, 600 job hours at 80,00 = 48.000 split on the gross 110.000: fixed leg
        21.818,18, variable leg 26.181,82. Net pool (50.000 - 21.818,18; 0 - 26.181,82) = (28.181,82; -26.181,82),
        total +2.000: the total-only check lets it through and the products get a negative variable overhead.
        Refused, naming MON; run draft, no lines."""
        # pitfalls: assertRaises takes UserError only (no tuple); compare recordsets, not sets; assertRecordValues keys exist
        self._l2_set_mon_personnel(50000.0)
        self._l2_stamp_variable_on_mon()
        transfer, closing, hours, _analysis = self._ronin_costing_setup(mode="employee", hourly_cost=80.0)
        total, variable = self._l2_mon_legs(transfer)
        self.assertAlmostEqual(total, 48000.0, 2, msg="precondition: 600 h x 80,00 relieved")
        self.assertAlmostEqual(variable, 26181.82, 2, msg="precondition: variable leg 60/110 of 48.000")
        run, _p1, _p2 = self._ronin_costing_run(closing, hours)
        run.capacity_basis = "actual"
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self._assert_l2_refused(run, caught)

    def test_l2_limit_practical_refuses_a_negative_net_pool_with_variable_legs(self):
        """L2 limit, ronin RN-002 round 4: practical basis, MON with no own fixed cost and 60.000 variable stamped on
        products: gross pool (0; 0), so the practical check skips it as «no cost». 600 h at 80,00 = 48.000 leave all
        variable (60/60): net pool (0; -48.000) spread on P1/P2 unchecked. Refused, naming MON; run draft, no lines.
        (Both rules apply here, variable legs and negative net pool: either refusal is right.)"""
        # pitfalls: assertRaises takes UserError only (no tuple); compare recordsets, not sets; assertRecordValues keys exist
        self._l2_set_mon_personnel(0.0)
        self._l2_stamp_variable_on_mon()
        transfer, closing, hours, _analysis = self._ronin_costing_setup(mode="employee", hourly_cost=80.0)
        total, variable = self._l2_mon_legs(transfer)
        self.assertAlmostEqual(total, 48000.0, 2, msg="precondition: 600 h x 80,00 relieved")
        self.assertAlmostEqual(variable, 48000.0, 2, msg="precondition: the legs are all variable (60/60)")
        run, _p1, _p2 = self._ronin_costing_run(closing, hours)
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self._assert_l2_refused(run, caught)

    def _l2_empty_mon_negative_net_pool(self, basis):
        """RN-002 isolated: MON with no cost at all (no payroll, no stamped directs). AD-136 relieves a center without
        cost all fixed: 600 h x 80,00 = 48.000 fixed leg, 0 variable, so the variable-legs rule cannot fire. Net pool
        (-48.000; 0) on a gross pool (0; 0): only the net-pool rule can refuse it."""
        # pitfalls: assertRaises takes UserError only (no tuple); compare recordsets, not sets; assertRecordValues keys exist
        self._l2_set_mon_personnel(0.0)
        transfer, closing, hours, _analysis = self._ronin_costing_setup(mode="employee", hourly_cost=80.0)
        total, variable = self._l2_mon_legs(transfer)
        self.assertAlmostEqual(total, 48000.0, 2, msg="precondition: 600 h x 80,00 relieved")
        self.assertAlmostEqual(variable, 0.0, 2, msg="precondition: a center without cost is relieved all fixed (AD-136)")
        run, _p1, _p2 = self._ronin_costing_run(closing, hours)
        run.capacity_basis = basis
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self._assert_l2_refused(run, caught)

    def test_l2_limit_practical_refuses_a_negative_net_pool_all_fixed_legs(self):
        """L2 limit, ronin RN-002 isolated (practical basis): see ``_l2_empty_mon_negative_net_pool``."""
        self._l2_empty_mon_negative_net_pool("practical")

    def test_l2_limit_actual_refuses_a_negative_net_pool_on_a_center_without_cost(self):
        """L2 limit, ronin RN-002 isolated (actual basis): the gross pool of MON is empty, the net-pool check must still
        see the 48.000 leg (not only the centers that have a gross pool)."""
        self._l2_empty_mon_negative_net_pool("actual")

    def test_l2_limit_variable_legs_message_does_not_suggest_the_actual_basis(self):
        """L2 limit, ronin round 4: the variable-legs rule now refuses on any basis, so its message must not send the
        user to the actual basis (which refuses too). Same fixture as the center-rate case (45.000 F + 60.000 V stamped,
        legs 9.642,86 F / 12.857,14 V); English source forced (the it.po has no translation of it today)."""
        # pitfalls: assertRaises takes UserError only (no tuple); compare recordsets, not sets; assertRecordValues keys exist
        self._l2_stamp_variable_on_mon()
        _transfer, closing, hours, _analysis = self._ronin_costing_setup(mode="center")
        run, _p1, _p2 = self._ronin_costing_run(closing, hours)
        with self.assertRaises(UserError) as caught:
            run.with_context(lang="en_US").action_compute()
        message = str(caught.exception)
        self.assertIn(self.mon.name, message)
        self.assertIn("variable", message.lower(), "the refusal must be the variable-legs one: %s" % message)
        self.assertNotIn("actual", message.lower(), "the message still suggests the actual basis: %s" % message)
        self.assertRecordValues(run, [{"state": "draft"}])

    # ---- L2 declared limit, ronin round 5 (user decision: «covered: final centers, all fixed, on the timesheet-hours
    # driver; refused otherwise») -------------------------------------------------------------------------------------

    def _assert_l2_refused_on(self, run, caught, center):
        """As ``_assert_l2_refused`` for any center: named in the message, not an older check, run untouched."""
        message = str(caught.exception)
        self.assertIn(center.name, message)
        for older in ("capacity analysis says", "no driver line on its capacity unit", "no allocation base", "needs exactly one capacity analysis"):
            self.assertNotIn(older, message, "refused by an older check, not by the L2 limit: %s" % message)
        self.assertRecordValues(run, [{"state": "draft"}])
        self.assertFalse(run.result_ids)
        self.assertFalse(run.capacity_ids)

    def _l2_man_service_center(self):
        """An auxiliary (non-final) center MAN with 30.000 fixed of its own, closed onto MON by a service (direct
        method, the only receiver): the closing rolls MAN's residual onto MON."""
        man = self.env["account.analytic.account"].create({
            "name": "MAN FS0107", "plan_id": self.plan.id, "cmc_center_type": "auxiliary", "company_id": self.company.id,
        })
        self.env["account.analytic.line"].create({
            "name": "Personale MAN ottobre", "date": date(2026, 10, 15), "company_id": self.company.id, "amount": -30000.0,
            "account_id": man.id, "cmc_behavior": "fixed",
        })
        driver = self.env["cmc.cost.driver"].create({"name": "Ore manutenzione FS0107", "code": "FS0107MANS", "company_id": self.company.id})
        self.env["cmc.center.service"].create({
            "company_id": self.company.id, "provider_id": man.id, "receiver_id": self.mon.id, "driver_id": driver.id, "quantity": 100.0,
        })
        return man

    def _l2_rn003_setup(self):
        """RN-003 fixture: the three employees belong to MAN, their 600 job hours at 80,00 = 48.000 relieve MAN
        (30.000 fixed -> legs all fixed). MAN closes at 30.000 - 48.000 = -18.000 onto MON: MON 45.000 - 18.000 = 27.000,
        no legs of its own. Products get 18.000 less than MON's cost and nothing checks it."""
        man = self._l2_man_service_center()

        def move_employees():
            self.employees.cmc_center_id = man

        transfer, closing, hours, analysis = self._ronin_costing_setup(mode="employee", hourly_cost=80.0, before_transfer=move_employees)
        legs = transfer.posted_line_ids.filtered(lambda line: line.account_id == man)
        self.assertAlmostEqual(sum(legs.mapped("amount")), 48000.0, 2, msg="precondition: 600 h x 80,00 relieve MAN")
        self.assertEqual(set(legs.mapped("cmc_behavior")), {"fixed"}, "precondition: MAN all fixed -> legs all fixed")
        self.assertFalse(transfer.posted_line_ids.filtered(lambda line: line.account_id == self.mon), "precondition: MON cedes no hours")
        man_line = closing.line_ids.filtered(lambda line: line.center_id == man)
        mon_line = closing.line_ids.filtered(lambda line: line.center_id == self.mon)
        self.assertAlmostEqual(man_line.cost_initial, -18000.0, 2, msg="precondition: MAN net of the transfer 30.000 - 48.000")
        self.assertAlmostEqual(mon_line.cost_received, -18000.0, 2, msg="precondition: the closing rolls -18.000 onto MON")
        self.assertAlmostEqual(mon_line.cost_residual, 27000.0, 2, msg="precondition: MON 45.000 - 18.000")
        return man, closing, hours, analysis

    def test_l2_limit_refuses_transfer_on_a_non_final_center(self):
        """L2 limit, ronin round 5 RN-003 (actual basis): the limit covers only FINAL centers. An auxiliary MAN (30.000
        fixed) cedes 600 h x 80,00 = 48.000 to the jobs; the closing rolls -18.000 onto MON and the products absorb
        27.000 instead of 45.000, with no check because the legs are read for final centers only. Refused, naming MAN;
        run draft, no lines."""
        # pitfalls: assertRaises takes UserError only (no tuple); compare recordsets, not sets; assertRecordValues keys exist
        man, closing, hours, _analysis = self._l2_rn003_setup()
        run, _p1, _p2 = self._ronin_costing_run(closing, hours)
        run.capacity_basis = "actual"
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self._assert_l2_refused_on(run, caught, man)

    def test_l2_limit_practical_refuses_transfer_on_a_non_final_center(self):
        """L2 limit, ronin round 5 RN-003 (practical basis): same MAN -> MON fixture; MON cedes no hours itself, so its
        analysis counts the 550 product hours only (actual 550, practical 1.200) and no older check fires. The
        transfer on the non-final MAN must still be refused, naming MAN; run draft, no lines."""
        # pitfalls: assertRaises takes UserError only (no tuple); compare recordsets, not sets; assertRecordValues keys exist
        man, closing, hours, analysis = self._l2_rn003_setup()
        analysis.capacity_actual = 550.0
        run, _p1, _p2 = self._ronin_costing_run(closing, hours)
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self._assert_l2_refused_on(run, caught, man)

    def test_l2_limit_refuses_negative_net_fixed_after_late_variable_cost(self):
        """L2 limit, ronin round 5 RN-004 (actual basis): MON is all fixed (45.000) when the transfer is computed, so
        600 h x 80,00 = 48.000 leave all on the fixed leg. AFTER the transfer, 60.000 of variable (not stamped) cost
        dated October land on MON. Gross pool (45.000; 60.000), net pool (-3.000; 60.000): the total +57.000 passes the
        total-only check and the products get a negative fixed overhead. Refused, naming MON; run draft, no lines."""
        # pitfalls: assertRaises takes UserError only (no tuple); compare recordsets, not sets; assertRecordValues keys exist

        def late_variable(transfer):
            total, variable = self._l2_mon_legs(transfer)
            self.assertAlmostEqual(total, 48000.0, 2, msg="precondition: 600 h x 80,00 relieved")
            self.assertAlmostEqual(variable, 0.0, 2, msg="precondition: MON all fixed at transfer time -> legs all fixed")
            self.env["account.analytic.line"].create({
                "name": "Consumi MON tardivi ottobre", "date": date(2026, 10, 25), "company_id": self.company.id,
                "amount": -60000.0, "account_id": self.mon.id, "cmc_behavior": "variable",
            })

        transfer, closing, hours, _analysis = self._ronin_costing_setup(mode="employee", hourly_cost=80.0, before_closing=late_variable)
        total, variable = self._l2_mon_legs(transfer)
        self.assertAlmostEqual(total, 48000.0, 2, msg="precondition: the late cost does not touch the legs")
        self.assertAlmostEqual(variable, 0.0, 2, msg="precondition: the late cost does not touch the legs")
        pools = self.mon._cmc_fixed_variable_pools(OCT_FROM, OCT_TO, self.company, closing_run=closing)
        self.assertAlmostEqual(pools[self.mon.id][0], 45000.0, 2, msg="precondition: gross fixed pool of MON")
        self.assertAlmostEqual(pools[self.mon.id][1], 60000.0, 2, msg="precondition: gross variable pool of MON (late cost)")
        self.assertAlmostEqual(pools[self.mon.id][0] - 48000.0, -3000.0, 2, msg="precondition: net fixed -3.000")
        self.assertAlmostEqual(sum(pools[self.mon.id]) - 48000.0, 57000.0, 2, msg="precondition: net total +57.000")
        run, _p1, _p2 = self._ronin_costing_run(closing, hours)
        run.capacity_basis = "actual"
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self._assert_l2_refused(run, caught)

    def test_l3_rn001_core_internal_project_is_internal(self):
        """L3-RN-001: the core project «Internal» that hr_timesheet creates for every company (its own analytic account,
        not a center) is an internal activity, not a job: ~560 h of August leave must not land on a fake job. A
        project created later on a non-center account stays a job."""
        self._require_contract()
        internal = self.company.internal_project_id
        self.assertTrue(internal, "precondition: hr_timesheet creates the company's internal project")
        self.assertFalse(internal.account_id.cmc_center_type, "precondition: its account is not a center")
        self.assertEqual(internal.cmc_timesheet_usage, "internal")
        other = self.env["res.company"].create({"name": "Gamma FS0107 RN001"})
        self.assertEqual(other.internal_project_id.cmc_timesheet_usage, "internal", "every new company, not only this one")
        account = self.env["account.analytic.account"].create(
            {"name": "C-104 FS0107", "plan_id": self.plan.id, "company_id": self.company.id}
        )
        later = self.env["project.project"].create({"name": "C-104", "account_id": account.id, "company_id": self.company.id})
        self.assertEqual(later.cmc_timesheet_usage, "job")

    def test_l3_rn001_hours_on_the_internal_project_are_not_transferred(self):
        """L3-RN-001: Anna logs 16 h of leave on the core «Internal» project (512,00 at 32 EUR/h): nothing is transferred
        for them, the transfer stays C-101 15.000 + C-102 7.500 = MON relief 22.500 (today +600 on an «Internal» job)."""
        self._configure("center")
        internal = self.company.internal_project_id
        self.env["account.analytic.line"].create({
            "name": "Ferie", "project_id": internal.id, "employee_id": self.employees[0].id, "unit_amount": 16.0,
            "date": date(2026, 10, 12),
        })
        run = self._transfer()
        run.action_compute()
        self.assertEqual(run.posted_line_ids.filtered(lambda line: line.amount < 0).cmc_cost_object_id, self.obj_c101 | self.obj_c102)
        self.assertNotIn(internal.account_id, run.posted_line_ids.account_id)
        self.assertAlmostEqual(self._posted_mod(run, self.obj_c101), 15000.0, 2)
        self.assertAlmostEqual(self._posted_mod(run, self.obj_c102), 7500.0, 2)
        self.assertAlmostEqual(self._posted_on(run, self.mon), 22500.0, 2)

    def test_l3_rn001_migration_sets_the_internal_project_internal(self):
        """L3-RN-001 (migration 19.0.1.6.0, pre-migrate SQL): on an upgraded db the core «Internal» project gets
        ``internal``, a project on a center ``internal``, a job on a plain account ``job``."""
        self._require_contract()
        path = os.path.join(get_module_path("cmc_hr_timesheet"), "migrations", L3_MIGRATION_VERSION, "pre-migrate.py")
        # why: the migrations folder is named after a version, not importable
        spec = importlib.util.spec_from_file_location("cmc_hr_timesheet_pre_migrate_rn001", path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        internal = self.company.internal_project_id
        projects = internal | self.projects["int1"] | self.projects["c101"]
        self.env.flush_all()
        # the state before the upgrade: the column exists (ADD COLUMN IF NOT EXISTS) and is empty
        self.env.cr.execute("UPDATE project_project SET cmc_timesheet_usage = NULL WHERE id IN %s", (tuple(projects.ids),))
        self.env.invalidate_all()
        migration.migrate(self.env.cr, "19.0.1.5.0")
        self.env.invalidate_all()
        self.assertRecordValues(projects, [
            {"cmc_timesheet_usage": "internal"}, {"cmc_timesheet_usage": "internal"}, {"cmc_timesheet_usage": "job"},
        ])

    def test_l3_rn003_zero_cost_hours_are_reported(self):
        """L3-RN-003 (employee mode, the default): L. Ferri has no hourly cost and logs 24 h on C-101; hr_timesheet
        values them 0,00. They are not dropped in silence: the run's warning names L. Ferri with his 24 h, the run is
        done and C-101 still receives 12.800,00 (the other employees' hours)."""
        self._configure("employee")
        ferri = self.env["hr.employee"].create({
            "name": "L. Ferri", "hourly_cost": 0.0, "company_id": self.company.id, "cmc_center_id": self.mon.id,
        })
        line = self.env["account.analytic.line"].create({
            "name": "ore", "project_id": self.projects["c101"].id, "employee_id": ferri.id, "unit_amount": 24.0,
            "date": date(2026, 10, 14),
        })
        self.assertAlmostEqual(line.amount, 0.0, 2, msg="precondition: the core values the hours at 0")
        run = self._transfer()
        run.action_compute()
        self.assertEqual(run.state, "done")
        self.assertAlmostEqual(self._posted_mod(run, self.obj_c101), 12800.0, 2)
        mentions = [text for text in (run.compute_warning or "").splitlines() if "Ferri" in text]
        self.assertTrue(mentions, "the warning must name L. Ferri: %r" % run.compute_warning)
        self.assertIn("24", mentions[0])

    def test_l3_ac10_hours_of_an_employee_without_center_are_reported(self):
        """FS-0107 AC-10: Gino has no cost center and logs 10 h on C-101 (320,00 at 32 EUR/h): they are not
        transferred (C-101 stays 12.800,00, MON relief 19.200,00) and the warning names Gino with his 10 h."""
        self._configure("employee")
        gino = self.env["hr.employee"].create({"name": "Gino Senzacentro", "hourly_cost": HOURLY_COST, "company_id": self.company.id})
        self.env["account.analytic.line"].create({
            "name": "ore", "project_id": self.projects["c101"].id, "employee_id": gino.id, "unit_amount": 10.0,
            "date": date(2026, 10, 15),
        })
        run = self._transfer()
        run.action_compute()
        self.assertEqual(run.state, "done")
        self.assertAlmostEqual(self._posted_mod(run, self.obj_c101), 12800.0, 2)
        self.assertAlmostEqual(self._posted_on(run, self.mon), 19200.0, 2)
        mentions = [text for text in (run.compute_warning or "").splitlines() if "Gino" in text]
        self.assertTrue(mentions, "the warning must name the employee without center: %r" % run.compute_warning)
        # FS-0107 (lotto E6): §7.2 words the anomaly without the hours
        self.assertEqual(mentions[0], "The employee Gino Senzacentro has no cost center: their hours cannot be taken off any center")

    def test_l3_rn002_employee_center_change_is_tracked(self):
        """L3-RN-002 (minimal): M. Rossi moves from MON to VER; the employee's chatter keeps the change of center with
        its date, so a later re-run of an old month can be explained (the relief stays on the center of the run)."""
        self._require_contract()
        ver = self.env["account.analytic.account"].create(
            {"name": "VER FS0107", "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": self.company.id}
        )
        rossi = self.env["hr.employee"].create({
            "name": "M. Rossi", "hourly_cost": HOURLY_COST, "company_id": self.company.id, "cmc_center_id": self.mon.id,
        })
        self.env.flush_all()
        self.env.cr.flush()
        rossi.cmc_center_id = ver
        self.env.flush_all()
        self.env.cr.flush()
        tracked = rossi.message_ids.tracking_value_ids.filtered(lambda value: value.field_id.name == "cmc_center_id")
        self.assertEqual(len(tracked), 1, "the change of cmc_center_id must post one tracking value")
        self.assertRecordValues(tracked, [{"old_value_char": self.mon.display_name, "new_value_char": ver.display_name}])
