"""Lot E6, decisions of DL-216: labour source, centre without personnel cost, the wizard (the hours: test_e6_dl217)."""

from datetime import date

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, tagged

from .e6_common import NOV, NOV_END, OCT, OCT_END, E6Mixin

NOV_2 = date(2026, 11, 2)


@tagged("post_install", "-at_install")
class TestE6Dl216(E6Mixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e6_setup("Dl216")
        cls.rossi = cls._employee("M. Rossi")
        cls.early = cls._log(cls.rossi, cls.c101, 100.0)

    def test_operator_source_refuses_the_transfer_and_keeps_done_runs(self):
        # FS-0107 (lotto E6) DL-216
        done = self._run()
        legs = done.posted_line_ids
        self.company.cmc_labour_source = "operator"
        run = self.env["cmc.labour.transfer"].with_user(self.analyst).create(
            {"name": "Novembre", "company_id": self.company.id, "date_from": NOV, "date_to": NOV_END}
        )
        with self.assertRaises(UserError) as caught:
            run.action_compute()
        self.assertEqual(
            caught.exception.args[0],
            "The labour hours of %s come from the production operators: choose Timesheets as the source to transfer the "
            "timesheet hours" % self.company.display_name,
        )
        self.assertEqual((done.state, done.posted_line_ids), ("done", legs))

    # ---- proposal and wizard --------------------------------------------------------------------------------------------

    def _capacity(self, center):
        driver = self.env["cmc.cost.driver"].create({"name": "E6 DL216 %s" % center.id, "code": "D216%s" % center.id, "company_id": self.company.id})
        Capacity = self.env["cmc.capacity.analysis"]
        Capacity.create({
            "company_id": self.company.id, "center_id": center.id, "driver_id": driver.id, "date_from": OCT, "date_to": OCT_END,
            "practical_method": "manual", "capacity_theoretical": 1500.0, "capacity_practical": 1200.0,
        })

    def _wizard(self, user):
        return self.env["cmc.labour.rate.propose"].with_user(user).create({"month": OCT})

    def test_centre_without_personnel_cost_gets_no_rate(self):
        # FS-0107 (lotto E6) DL-216
        self.company.cmc_labour_rate_base = "actual"
        empty = self.env["account.analytic.account"].create(
            {"name": "Vuoto", "code": "VUO", "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": self.company.id}
        )
        self._capacity(empty)
        kept = self.env["cmc.labour.rate"].create(
            {"center_id": empty.id, "date": OCT, "company_id": self.company.id, "personnel_cost": 1000.0, "practical_hours": 100.0}
        )
        self._capacity(self.mon)
        rates, warnings = self.env["cmc.labour.rate"].with_user(self.analyst)._cmc_propose_rates(self.company, OCT)
        self.assertEqual(rates.center_id, self.mon)
        self.assertEqual(warnings, ["VUO has no personnel cost for October 2026: no labour rate proposed."])
        self.assertRecordValues(kept, [{"personnel_cost": 1000.0, "practical_hours": 100.0, "state": "proposed"}])

    def test_wizard_opens_the_rates_of_the_month(self):
        # FS-0107 (lotto E6) DL-216
        self.company.cmc_labour_rate_base = "actual"
        self._capacity(self.mon)
        action = self._wizard(self.analyst).action_propose()
        self.assertEqual(action["res_model"], "cmc.labour.rate")
        rates = self.env["cmc.labour.rate"].with_user(self.analyst).search(action["domain"])
        self.assertRecordValues(rates, [{"center_id": self.mon.id, "hourly_rate": 37.5}])

    def test_wizard_reopens_with_the_warnings(self):
        # FS-0107 (lotto E6) DL-216
        self.company.cmc_labour_rate_base = "actual"
        wizard = self._wizard(self.analyst)
        action = wizard.action_propose()
        self.assertEqual((action["res_model"], action["res_id"]), (wizard._name, wizard.id))
        self.assertEqual(wizard.warning, "MON has no practical capacity for October 2026: no labour rate proposed.")

    def test_wizard_default_month_is_the_first_open_one(self):
        # FS-0107 (lotto E6) DL-216
        Period = self.env["cmc.control.period"]
        Wizard = self.env["cmc.labour.rate.propose"].with_user(self.analyst)
        expected = Period._cmc_first_open_date(self.company, date.today())
        self.assertEqual(Wizard.default_get(["month", "company_id"]), {"month": expected, "company_id": self.company.id})

    def test_wizard_is_refused_without_cdg_group(self):
        # FS-0107 (lotto E6) DL-216
        with self.assertRaises(AccessError):
            self._wizard(self.outsider)
