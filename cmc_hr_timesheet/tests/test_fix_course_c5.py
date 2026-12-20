"""Fix anomalie pre-corso, corsia C5, on ``cmc_hr_timesheet`` (ADR_fix: M59 via K10, M60 via K12, M61).

CONTRACT
- M60 (K12): a timesheet line is direct labour (MOD, ``cmc_directness = "direct"``) when
  ``account.analytic.line._cmc_is_direct_labour()`` holds: cost object set (the project, AD-106) AND center of type
  ``intermediate`` or ``final`` (today only ``final``). Hours on an auxiliary center stay indirect.
- M61: the bridge stamps the project object only on an EMPTY object or on an object of type ``project``; a cost object
  of another type set by hand (e.g. a product) is kept, at create and when the project changes.
- M59 (K10): ``cmc.data.check.wizard._cmc_check_lines()`` gains ``check_type = "zero_cost_hours"`` ("Zero-cost
  hours"): timesheet hours (project + employee, hours > 0) with a zero amount in the period and company of the wizard,
  ``center_id`` = their center, ``value_current`` = the hours, ``warning = True``. Costed hours raise nothing. The read
  is grouped (analytic lines grow with usage): the query count does not depend on the number of lines.
"""

from datetime import timedelta

from odoo import Command, fields
from odoo.tests.common import TransactionCase, new_test_user, tagged

ZERO = "zero_cost_hours"


class C5TimesheetCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.AL = cls.env["account.analytic.line"]
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.final = cls._center("C5 TS finale", "final")
        cls.intermediate = cls._center("C5 TS intermedio", "intermediate")
        cls.auxiliary = cls._center("C5 TS ausiliario", "auxiliary")
        cls.emp = cls.env["hr.employee"].create({"name": "C5 Mario", "hourly_cost": 30.0})
        cls.unpaid = cls.env["hr.employee"].create({"name": "C5 Senza costo", "hourly_cost": 0.0})
        cls.mod = cls.env.ref("cmc_base.cmc_element_mod")

    @classmethod
    def _center(cls, name, center_type):
        return cls.env["account.analytic.account"].create({"name": name, "plan_id": cls.plan.id, "cmc_center_type": center_type})

    def _project(self, center, name=None):
        return self.env["project.project"].create({"name": name or "C5 %s" % center.name, "account_id": center.id})

    def _ts(self, project, employee=None, hours=2.0, **kw):
        return self.AL.create({
            "name": "work", "project_id": project.id, "employee_id": (employee or self.emp).id, "unit_amount": hours, **kw,
        })


@tagged("post_install", "-at_install")
class TestFixCourseC5TimesheetLabour(C5TimesheetCase):
    def test_m60_hours_on_intermediate_center_are_direct(self):
        # M60 / K12: a productive intermediate department with a project object books direct labour
        line = self._ts(self._project(self.intermediate))
        self.assertTrue(line.cmc_cost_object_id, "precondition: the project is stamped as cost object")
        self.assertEqual(line.cmc_directness, "direct")
        self.assertEqual(line.cmc_cost_element_id, self.mod)

    def test_m60_hours_on_final_center_are_direct(self):
        # M60 / K12 (guard): final center + project object = direct
        line = self._ts(self._project(self.final))
        self.assertEqual(line.cmc_directness, "direct")

    def test_m60_hours_on_auxiliary_center_are_indirect(self):
        # M60 / K12: an auxiliary center never gets direct labour
        line = self._ts(self._project(self.auxiliary))
        self.assertEqual(line.cmc_directness, "indirect")


@tagged("post_install", "-at_install")
class TestFixCourseC5TimesheetObject(C5TimesheetCase):
    def _product_object(self):
        product = self.env["product.product"].create({"name": "C5 TS product"})
        return self.env["cmc.cost.object"]._cmc_ensure_objects(product, company=self.env.company)

    def test_m61_manual_object_of_other_type_kept_at_create(self):
        # M61: an object of another type typed on the line is not overwritten by the project
        obj = self._product_object()
        line = self._ts(self._project(self.final), cmc_cost_object_id=obj.id)
        self.assertEqual(line.cmc_cost_object_id, obj)

    def test_m61_manual_object_of_other_type_kept_on_project_change(self):
        # M61: moving the hours to another project keeps a manual product object
        line = self._ts(self._project(self.final))
        obj = self._product_object()
        line.cmc_cost_object_id = obj
        line.write({"project_id": self._project(self.final, "C5 altro progetto").id})
        self.assertEqual(line.cmc_cost_object_id, obj)

    def test_m61_project_object_follows_the_project(self):
        # M61 (guard): an object of type project is the bridge's own and follows the project
        line = self._ts(self._project(self.final))
        other = self._project(self.final, "C5 progetto 2")
        line.write({"project_id": other.id})
        self.assertRecordValues(line.cmc_cost_object_id, [{"object_type": "project", "res_id": other.id}])


@tagged("post_install", "-at_install")
class TestFixCourseC5ZeroCostHours(C5TimesheetCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.controller = new_test_user(
            cls.env, login="c5_ts_controller", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.env.company.id, company_ids=[Command.set(cls.env.company.ids)],
        )
        cls.today = fields.Date.context_today(cls.env.user)

    def _wizard(self, user=None):
        env = self.env(user=user) if user else self.env
        return env["cmc.data.check.wizard"].create({
            "company_id": self.env.company.id,
            "date_from": self.today.replace(day=1) - timedelta(days=1),
            "date_to": self.today + timedelta(days=1),
        })

    @staticmethod
    def _zero_lines(lines, center):
        return [vals for vals in lines if vals.get("check_type") == ZERO and vals.get("center_id") == center.id]

    def test_m59_zero_cost_hours_flagged_to_the_controller(self):
        # M59: hours of an employee without hourly cost are a data-check warning, seen by the controller
        line = self._ts(self._project(self.final), employee=self.unpaid, hours=5.0)
        self.assertEqual(line.amount, 0.0, "precondition: hours without cost")
        wizard = self._wizard(self.controller)
        wizard.action_run()
        flagged = wizard.line_ids.filtered(lambda row: row.check_type == ZERO and row.center_id == self.final)
        self.assertTrue(flagged, "M59: a zero_cost_hours row for the center")
        self.assertTrue(all(flagged.mapped("warning")))
        self.assertAlmostEqual(sum(flagged.mapped("value_current")), 5.0)

    def test_m59_costed_hours_not_flagged(self):
        # M59 (guard): hours with a cost raise nothing
        self._ts(self._project(self.final), hours=5.0)
        self.assertFalse(self._zero_lines(self._wizard()._cmc_check_lines(), self.final))

    def test_m59_selection_declared(self):
        # M59 / K10: the check type is added with selection_add
        selection = dict(self.env["cmc.data.check.wizard.line"]._fields["check_type"].selection)
        self.assertIn(ZERO, selection)

    def test_m59_check_cost_constant_in_line_count(self):
        # M59 / costo d'accesso: the check reads analytic lines grouped, never one query per line
        project = self._project(self.final)

        def queries(count):
            for _i in range(count):
                self._ts(project, employee=self.unpaid, hours=1.0)
            wizard = self._wizard()
            self.env.invalidate_all()
            before = self.env.cr.sql_log_count
            wizard._cmc_check_lines()
            return self.env.cr.sql_log_count - before

        queries(1)  # why: warm the registry caches before measuring
        small = queries(3)
        large = queries(40)
        self.assertEqual(large, small, "zero_cost_hours check must be grouped (N+1 on analytic lines)")
