"""Acceptance FS-0203 AC-14, FS-0204, FS-0205: planned closing, dual rate, reserved capacity, internal prices (spec 02, lot G2)."""

from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user, tagged

from odoo.addons.cmc_base.tests.meccanica_common import JAN27, MeccanicaMixin

JANUARY = date(2027, 1, 1)


class G2Common(MeccanicaMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company, cls.plan, cls.centers = cls._meccanica_setup("G2")
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        cls.env.user.company_ids += cls.company
        cls.users = {
            name: new_test_user(
                cls.env, "g2_%s" % name, "base.group_user,cmc_base.group_cmc_%s" % group, company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)])
            for name, group in (("controller", "manager"), ("direction", "direction"), ("tag", "responsible"), ("man", "responsible"))
        }
        cls.controller = cls.users["controller"]
        for code, center in cls.centers.items():
            center.code = code
        cls.man = cls.centers["MAN"]
        cls.centers["TAG"].cmc_manager_id = cls.users["tag"]
        cls.man.cmc_manager_id = cls.users["man"]
        cls.man.cmc_monthly_practical_capacity = 520
        cls.hours = cls.env["cmc.cost.driver"].search([("code", "=", "MECMAN"), ("company_id", "=", cls.company.id)])
        cls.version = cls._version("Budget 2027", 24000, 4800)
        cls.version.with_user(cls.controller).action_approve()

    @classmethod
    def _version(cls, name, fixed, variable):
        version = cls.env["cmc.plan.version"].create({
            "name": name, "version_type": "budget", "company_id": cls.company.id, "date_from": JANUARY, "date_to": date(2027, 12, 31)})
        cls.env["cmc.budget.line"].create([
            {"version_id": version.id, "date": JANUARY, "center_id": cls.man.id, "figure": figure, "behavior": behavior}
            for figure, behavior in ((fixed, "fixed"), (variable, "variable")) if figure
        ])
        return version

    def _bookings(self, approve=True, **quantities):
        bookings = self.env["cmc.capacity.booking"].with_user(self.controller).create([
            {"version_id": self.version.id, "provider_id": self.man.id, "user_id": self.centers[code].id, "quantity": quantity, **JAN27}
            for code, quantity in (quantities or {"TAG": 260, "MON": 160, "LOG": 80}).items()
        ])
        if approve:
            bookings.action_approve()
        return bookings

    def _rule(self, method, mon=150, **vals):
        return self.env["cmc.closing.rule"].with_user(self.controller).create({
            "name": "MAN", "provider_id": self.man.id, "driver_id": self.hours.id, "company_id": self.company.id, "criterion": "cause_effect",
            "rationale": "The hours measure the service given.", "date_from": JANUARY, "charge_method": method,
            "charge_version_id": self.version.id if method in ("dual_rate", "reserved") else False,
            "service_ids": [(0, 0, {"receiver_id": self.centers[code].id, "quantity": value}) for code, value in (("TAG", 250), ("MON", mon), ("LOG", 100))], **vals,
        })

    def _price(self, criterion="full", **vals):
        price = self.env["cmc.internal.price"].with_user(self.controller).create({
            "provider_id": self.man.id, "driver_id": self.hours.id, "company_id": self.company.id, "date_from": JANUARY, "date_to": date(2027, 12, 31),
            "version_id": self.version.id, "criterion": criterion, **vals})
        price.action_compute_price()
        return price

    def _run(self, method="direct", **vals):
        run = self.env["cmc.closing.run"].with_user(self.controller).create({"name": "G2", **JAN27, "company_id": self.company.id, "method": method, **vals})
        run.action_compute()
        return run

    def _charges(self, run):
        return {quota.receiver_id.code: quota.amount for quota in run.quota_ids if quota.provider_id == self.man}


@tagged("post_install", "-at_install")
class TestDualRate(G2Common):
    def test_dual_rate(self):
        self._bookings()
        rule = self._rule("dual_rate")
        self.assertEqual((rule.budget_fixed, round(rule.budget_variable_rate, 4)), (24000.0, 9.6))
        for method in ("direct", "step_down"):
            with self.subTest(method=method):
                run = self._run(method)
                self.assertEqual(self._charges(run), {"TAG": 14880.0, "MON": 9120.0, "LOG": 4800.0})
                fixed = {quota.receiver_id.code: quota.amount_fixed for quota in run.quota_ids if quota.provider_id == self.man}
                self.assertEqual(fixed, {"TAG": 12480.0, "MON": 7680.0, "LOG": 3840.0})
                row = run.tariff_ids
                self.assertAlmostEqual(row.charged + row.retained, row.spent_fixed + row.spent_variable, 2)
        run = self._run("direct")
        self.assertRecordValues(run.tariff_ids, [{"charged": 28800.0, "retained": 20.0, "variance_fixed": 100.0, "variance_variable": -80.0}])
        run.action_cmc_confirm()

    def test_reciprocal_keeps_the_center_out_of_the_equations(self):
        self._bookings()
        self._rule("dual_rate")
        run = self._run("reciprocal")
        self.assertEqual(self._charges(run), {"TAG": 14880.0, "MON": 9120.0, "LOG": 4800.0})
        self.assertEqual(self._mec_line(run, self.centers["LOG"]).cost_residual, 0.0)
        # LOG closes 18.010 + 4.800 = 22.810, a tenth of it on MAN, where it stays
        self.assertEqual(run.tariff_ids.retained, 2301.0)

    def test_stress_leaves_the_other_users_alone(self):
        self.env["account.analytic.line"].search([("account_id", "=", self.man.id), ("cmc_behavior", "=", "variable")]).amount = -3840
        self._bookings()
        rule = self._rule("dual_rate", mon=50)
        run = self._run()
        self.assertEqual(self._charges(run), {"TAG": 14880.0, "MON": 8160.0, "LOG": 4800.0})
        self.assertEqual(run.tariff_ids.retained, 100.0)
        rule.charge_method = "actual"
        # with the actual cost the direct method leaves LOG out: the single rate shows on the whole base in the step-down
        self.assertEqual(self._charges(self._run("step_down", step_order="service_share"))["TAG"], 17462.5)

    def test_reserved_capacity(self):
        self._bookings()
        self._rule("reserved")
        run = self._run()
        self.assertEqual(self._charges(run), {"TAG": 14400.0, "MON": 8824.61, "LOG": 4652.31})
        self.assertRecordValues(run.tariff_ids, [{"unbooked_quantity": 20.0, "unbooked_amount": 923.08, "retained": 943.08}])

    def test_bookings_over_the_capacity(self):
        bookings = self._bookings(approve=False, TAG=280, MON=180, LOG=80)
        with self.assertRaisesRegex(UserError, r"The bookings \(540\) exceed the practical capacity of MAN \(520\)"):
            bookings.action_approve()

    def test_version_without_the_split(self):
        self.version = self._version("Only fixed", 24000, 0)
        self.version.with_user(self.controller).action_approve()
        with self.assertRaisesRegex(ValidationError, "costs of MAN split into fixed and variable"):
            self._rule("dual_rate")

    def test_actual_use_without_a_plan(self):
        self._bookings(TAG=260, MON=160)
        self._rule("dual_rate")
        run = self._run()
        self.assertIn("The center LOG has 100", run.warning_text)
        log = run.quota_ids.filtered(lambda quota: quota.provider_id == self.man and quota.receiver_id == self.centers["LOG"])
        self.assertEqual((log.amount_fixed, log.amount > 0), (0.0, True))

    def test_responsible_books_for_the_own_center_only(self):
        Booking = self.env["cmc.capacity.booking"].with_user(self.users["tag"])
        vals = {"version_id": self.version.id, "provider_id": self.man.id, "quantity": 10, **JAN27}
        booking = Booking.create({**vals, "user_id": self.centers["TAG"].id})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            Booking.create({**vals, "user_id": self.centers["MON"].id})
        with self.assertRaises(AccessError):
            booking.action_approve()
        booking.with_user(self.controller).action_approve()
        with self.assertRaisesRegex(UserError, "approved"):
            booking.quantity = 20

    def test_planned_closing_gives_the_rate(self):
        self.env["cmc.center.service"].search([("company_id", "=", self.company.id)]).unlink()
        self._rule("actual", service_ids=[(0, 0, {"receiver_id": self.centers["TAG"].id, "quantity": 500})])
        run = self._run(version_id=self.version.id)
        self.assertEqual(self._charges(run), {"TAG": 28800.0})
        rates = self.env["cmc.rate"].search([("origin_model", "=", "cmc.closing.run"), ("origin_id", "=", run.id)])
        self.assertEqual({rate.component: round(rate.value, 4) for rate in rates}, {"total": 57.6, "variable": 9.6, "fixed": 48.0})
        self.assertEqual(rates.plan_version_id, self.version)


@tagged("post_install", "-at_install")
class TestInternalPrice(G2Common):
    EXPECTED = {
        "full": (57.6, 14400.0, 20.0), "full_practical": (55.7538, 13938.46, 943.08), "variable": (9.6, 2400.0, 24020.0),
        "cost_plus": (63.36, 15840.0, -2860.0), "market": (55.0, 13750.0, 1320.0), "negotiated": (56.0, 14000.0, 820.0),
    }

    def test_six_criteria(self):
        self._bookings()
        self._rule("price_list")
        price = self._price(markup_percent=10, market_price=55, market_source="Workshop, offer 12/2026", negotiated_price=56)
        price.action_approve_negotiated()
        for criterion, (value, tag, retained) in self.EXPECTED.items():
            with self.subTest(criterion=criterion):
                price.criterion = criterion
                self.assertAlmostEqual(price.price, value, 4)
                run = self._run()
                self.assertEqual(self._charges(run)["TAG"], tag)
                self.assertEqual(run.tariff_ids.retained, retained)
        wizard = self.env["cmc.internal.price.compare"].browse(price.with_user(self.users["direction"]).action_compare_criteria()["res_id"])
        line = wizard.line_ids.filtered(lambda row: row.center_id == self.centers["TAG"])
        self.assertEqual([line[name] for name in self.EXPECTED], [tag for _value, tag, _retained in self.EXPECTED.values()])

    def test_external_comparison(self):
        self._bookings()
        price = self._price(market_price=55, market_source="Workshop")
        self.assertAlmostEqual(price.difference, 2.6, 4)
        self.assertAlmostEqual(price.difference_percent, 4.73, 2)
        self.assertEqual(price.difference_total, 1300.0)
        self.assertFalse(price.price_warning)
        self.company.cmc_internal_price_threshold = 4
        self.assertIn("exceeds the external price", price.price_warning)

    def test_market_needs_its_price(self):
        self._bookings()
        with self.assertRaisesRegex(ValidationError, "indicate the market price and its source"):
            self._price("market")

    def test_negotiated_price_needs_the_approval(self):
        self._bookings()
        self._rule("price_list")
        price = self._price("negotiated", negotiated_price=50)
        price.action_approve_negotiated()
        price.with_user(self.users["man"]).negotiated_price = 56
        self.assertFalse(price.negotiated_approved_by_id)
        with self.assertRaisesRegex(UserError, "The negotiated price of MAN .* is not approved"):
            self._run()

    def test_the_center_proposes_two_prices_only(self):
        self._bookings()
        price = self._price()
        with self.assertRaises(AccessError):
            price.with_user(self.users["man"]).criterion = "variable"
        with self.assertRaises(AccessError):
            price.with_user(self.users["tag"]).market_price = 1
        self.assertAlmostEqual(price.with_user(self.users["tag"]).price, 57.6, 4)

    def test_market_criterion_is_of_the_controller(self):
        self._bookings()
        price = self._price("market", market_price=55, market_source="Workshop")
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            price.with_user(self.users["man"]).market_price = 90
        price.with_user(self.users["controller"]).market_price = 56
        self.assertEqual(price.price, 56)

    def test_responsible_reads_the_charge(self):
        self._bookings()
        self._rule("price_list")
        self._price()
        run = self._run()
        quota = self.env["cmc.closing.quota"].with_user(self.users["tag"]).search([("run_id", "=", run.id), ("provider_id", "=", self.man.id)])
        self.assertEqual((quota.base_value, quota.unit_price, quota.amount), (250.0, 57.6, 14400.0))
        self.assertEqual(self.env["cmc.closing.tariff"].with_user(self.users["man"]).search([("run_id", "=", run.id)]).retained, 20.0)
