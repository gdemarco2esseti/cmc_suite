"""Lot F, piece F4 - FS-0102 §8.3 / AC-09: a CVR analysis declares the cost functions behind its fixed cost.

CONTRACT: docs/plans/2026-12-28-lotto-F-contract.md, F4: ``cmc.cvr.analysis.assumptions``, stored readonly Text not copied, one
text of ``_cmc_split_semi_variable`` per line, refreshed with the derivation of the fixed cost (create, change of mode, center or
period, ``action_recompute``), False when no function feeds the analysis. The numbers do not change.

Center S: 1,000 fixed in January; energy (semi-variable) 900 at 100 h in January and 1,500 at 200 h in February; function K 300
v 5, range 50-150 -> fixed part 400 + 500; February is outside the range. Fixed cost Jan-Feb = 1,900, January = 1,400.
Center T: energy 700 at 100 h in January, function v 2 -> 500.
"""

from contextlib import contextmanager
from datetime import date

from odoo import Command
from odoo.tests import Form
from odoo.tests.common import TransactionCase, new_test_user, tagged

JAN, JAN_END, FEB, FEB_END = date(2026, 1, 1), date(2026, 1, 31), date(2026, 2, 1), date(2026, 2, 28)


@tagged("post_install", "-at_install")
class TestF4CvrAssumptions(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "F4 CVR"})
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.analyst = new_test_user(
            cls.env, login="f4_cvr_analyst", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )
        cls.energy = cls.env["cmc.cost.element"].create({"name": "F4 energy", "code": "F4CVRENE", "company_id": cls.company.id})
        cls.hours = cls.env["cmc.cost.driver"].create({"name": "F4 machine hours", "code": "F4CVRMH", "company_id": cls.company.id})
        cls.s, cls.fn_s = cls._center("F4 S", rate=5.0, months=[(JAN, 900.0, 100.0), (FEB, 1500.0, 200.0)])
        cls.t, cls.fn_t = cls._center("F4 T", rate=2.0, months=[(JAN, 700.0, 100.0)])
        cls._line(cls.s, 1000.0, JAN, "fixed")

    @classmethod
    def _line(cls, center, cost, month, behavior):
        cls.env["account.analytic.line"].create({
            "name": "F4 cost", "account_id": center.id, "amount": -cost, "date": month.replace(day=10), "company_id": cls.company.id,
            "cmc_behavior": behavior, "cmc_cost_element_id": cls.energy.id,
        })

    @classmethod
    def _center(cls, name, rate, months):
        """A center with its semi-variable energy, its measures and its approved function."""
        center = cls.env["account.analytic.account"].create({
            "name": name, "plan_id": cls.plan.id, "cmc_center_type": "final", "company_id": cls.company.id,
        })
        for month, cost, quantity in months:
            cls._line(center, cost, month, "semi_variable")
            cls.env["cmc.measure.quantity"].create({
                "driver_id": cls.hours.id, "center_id": center.id, "company_id": cls.company.id, "date": month, "quantity": quantity,
            })
        function = cls.env["cmc.cost.function"].create({
            "name": "%s energy" % name, "company_id": cls.company.id, "center_id": center.id, "element_id": cls.energy.id,
            "driver_id": cls.hours.id, "behavior": "semi_variable", "fixed_amount": 300.0, "variable_rate": rate,
            "range_min": 50.0, "range_max": 150.0,
        })
        function.action_approve()
        return center, function

    def _vals(self, center=None, date_to=FEB_END, **vals):
        return {
            "name": "F4 CVR", "company_id": self.company.id, "center_id": (center or self.s).id, "date_from": JAN, "date_to": date_to,
            "price_unit": 10.0, "variable_unit": 4.0, "volume": 1000.0, **vals,
        }

    def _cvr(self, *args, **vals):
        return self.env["cmc.cvr.analysis"].with_user(self.analyst).create(self._vals(*args, **vals))

    def _february(self):
        warning = self.fn_s._cmc_out_of_range_text(self.energy, self.s, 200.0)
        self.assertTrue(warning, "precondition: 200 is outside 50-150")
        return warning

    def _assertDeclares(self, cvr, *texts):
        self.assertIn("assumptions", cvr._fields, "cmc.cvr.analysis.assumptions is missing")
        self.assertEqual(sorted((cvr.assumptions or "").splitlines()), sorted(texts))

    def test_numbers_do_not_change(self):
        """Contract F4: fixed cost and break-even are the ones of today."""
        cvr = self._cvr()
        self.assertAlmostEqual(cvr.fixed_cost, 1900.0)
        self.assertAlmostEqual(cvr.bep_qty, 1900.0 / 6.0, places=2)

    def test_function_and_month_out_of_range_declared(self):
        """AC-09: the function that split the energy and the month whose hours are outside its range."""
        self._assertDeclares(self._cvr(), self.fn_s._cmc_assumption_text(), self._february())

    def test_follows_the_derivation(self):
        """Contract F4: January only, the warning of February leaves; the other center, its function; simulation, nothing."""
        cvr = self._cvr()
        cvr.date_to = JAN_END
        self._assertDeclares(cvr, self.fn_s._cmc_assumption_text())
        cvr.center_id = self.t
        self._assertDeclares(cvr, self.fn_t._cmc_assumption_text())
        cvr.mode = "simulazione"
        self._assertDeclares(cvr)

    def test_recompute_refreshes_and_a_volume_does_not_erase(self):
        """A measure corrected after the creation: Recompute declares the month; a new volume leaves the declaration there."""
        cvr = self._cvr(date_to=JAN_END)
        self._assertDeclares(cvr, self.fn_s._cmc_assumption_text())
        self.env["cmc.measure.quantity"].search([("center_id", "=", self.s.id), ("date", "=", JAN)]).quantity = 20.0
        cvr.action_recompute()
        expected = [self.fn_s._cmc_assumption_text(), self.fn_s._cmc_out_of_range_text(self.energy, self.s, 20.0)]
        self.assertTrue(all(expected), "precondition: 20 is outside 50-150")
        self._assertDeclares(cvr, *expected)
        cvr.volume = 1200.0
        self._assertDeclares(cvr, *expected)

    def test_each_analysis_declares_its_own_center(self):
        """Two analyses derived together: neither declares the function of the other's center."""
        cvr_s, cvr_t = self.env["cmc.cvr.analysis"].with_user(self.analyst).create([self._vals(), self._vals(center=self.t)])
        self._assertDeclares(cvr_s, self.fn_s._cmc_assumption_text(), self._february())
        self._assertDeclares(cvr_t, self.fn_t._cmc_assumption_text())

    def test_from_the_screen(self):
        """The form saves the fixed cost its onchange derived: the declaration must not get lost there, and it is on the form."""
        form = Form(self.env["cmc.cvr.analysis"].with_user(self.analyst))
        form.name = "F4 screen"
        form.date_from, form.date_to = JAN, FEB_END
        form.center_id = self.s
        form.price_unit, form.variable_unit = 10.0, 4.0
        self.assertAlmostEqual(form.fixed_cost, 1900.0, msg="precondition: derived by the onchange")
        cvr = form.save()
        self._assertDeclares(cvr, self.fn_s._cmc_assumption_text(), self._february())
        with Form(cvr) as screen:
            self.assertEqual(screen.assumptions, cvr.assumptions)
            with self.assertRaises(AssertionError, msg="the declaration is written by the derivation only"):
                screen.assumptions = "typed"

    def test_query_count_independent_of_analyses(self):
        """Cost of access: one derivation per company and period, whatever the analyses. Before F4 it is not so: the write of each
        derived fixed cost runs ``_refresh_range_warning`` again, with its own reads; declaring there would double the cost."""
        Analysis = self.env["cmc.cvr.analysis"].with_user(self.analyst)
        centers = [self._center("F4 Q%s" % i, rate=1.0, months=[(JAN, 100.0, 200.0)])[0] for i in range(14)]
        few = Analysis.create([self._vals(center=center) for center in centers[:2]])
        many = Analysis.create([self._vals(center=center) for center in centers[2:]])
        counts = []
        for analyses in (few, many):
            self.env.invalidate_all()
            queries = []
            with contextmanager(self._patchExecute)(queries, flush=True):
                analyses.action_recompute()
            # why these tables only: the writes of the results are a query per analysis, the reads behind them must not be
            counts.append(len([
                query for query in map(str, queries)
                if "SELECT" in query and any('FROM "%s"' % table in query for table in ("cmc_cost_function", "cmc_measure_quantity", "account_analytic_line"))
            ]))
        self.assertTrue(counts[0], "precondition: the reads are captured")
        self.assertEqual(counts[1], counts[0], "12 analyses must cost the reads of 2: %s" % counts)
        self.assertTrue(all("outside the relevant range" in (cvr.assumptions or "") for cvr in many))
