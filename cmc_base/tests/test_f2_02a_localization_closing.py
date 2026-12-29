"""Acceptance FS-0201, FS-0202, FS-0203: localization rules, cost analysis sheet, closing rules (spec 02, lot G1)."""

from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user, tagged

from .meccanica_common import JAN27, MeccanicaMixin

FEB27 = {"date_from": date(2027, 2, 1), "date_to": date(2027, 2, 28)}


class G1Common(MeccanicaMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company, cls.plan, cls.centers = cls._meccanica_setup("G1")
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        cls.env.user.company_ids += cls.company
        groups = {"controller": "manager", "analyst": "user", "responsible": "responsible"}
        cls.users = {
            name: new_test_user(cls.env, "g1_%s" % name, "base.group_user,cmc_base.group_cmc_%s" % group, company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)])
            for name, group in groups.items()
        }
        cls.controller = cls.users["controller"]
        cls.sqm = cls._driver("Occupied m2", "G1SQM")
        cls.hours = cls.env["cmc.cost.driver"].search([("code", "=", "MECMAN"), ("company_id", "=", cls.company.id)])
        cls.moves = cls.env["cmc.cost.driver"].search([("code", "=", "MECLOG"), ("company_id", "=", cls.company.id)])
        cls.rent = cls._element("Building rent", "G1RENT")
        for code in ("AMM", "COM"):
            cls.centers[code] = cls.env["account.analytic.account"].create(
                {"name": "G1 %s" % code, "code": code, "plan_id": cls.plan.id, "cmc_is_period": True, "company_id": cls.company.id})
        for code in ("TAG", "MON", "MAN", "LOG"):
            cls.centers[code].code = code

    @classmethod
    def _driver(cls, name, code):
        return cls.env["cmc.cost.driver"].create({"name": name, "code": code, "company_id": cls.company.id})

    @classmethod
    def _element(cls, name, code):
        return cls.env["cmc.cost.element"].create({"name": name, "code": code, "company_id": cls.company.id})

    @classmethod
    def _uncentered(cls, element, amount, day=date(2027, 1, 15), **vals):
        return cls.env["account.analytic.line"].create({
            "name": "G1 uncentered", "amount": -amount, "date": day, "company_id": cls.company.id, "cmc_cost_element_id": element.id,
            "cmc_directness": "indirect", "cmc_behavior": "fixed", **vals,
        })

    def _localization(self, element, values, **vals):
        return self.env["cmc.localization.rule"].with_user(self.controller).create({
            "name": "Rent on m2", "element_ids": [(6, 0, element.ids)], "driver_id": self.sqm.id, "value_source": "fixed", "company_id": self.company.id,
            "criterion": "cause_effect", "rationale": "The rent grows with the occupied surface.", "date_from": date(2027, 1, 1),
            "line_ids": [(0, 0, {"center_id": self.centers[code].id, "value": value}) for code, value in values.items()], **vals,
        })

    def _closing_rule(self, code, driver, values, **vals):
        return self.env["cmc.closing.rule"].with_user(self.controller).create({
            "name": "Closing %s" % code, "provider_id": self.centers[code].id, "driver_id": driver.id, "company_id": self.company.id,
            "criterion": "cause_effect", "rationale": "The hours measure the service given.", "date_from": date(2027, 1, 1),
            "service_ids": [(0, 0, {"receiver_id": self.centers[receiver].id, "quantity": value}) for receiver, value in values.items()], **vals,
        })

    def _run(self, method="reciprocal", compute=True, **vals):
        run = self.env["cmc.closing.run"].with_user(self.controller).create(
            {"name": "G1 closing", **JAN27, "company_id": self.company.id, "method": method, **vals})
        if compute:
            run.action_compute()
        return run

    def _received(self, run, code, kind="closing"):
        return {q.provider_id.code: q.amount for q in run.quota_ids if q.receiver_id == self.centers[code] and q.kind == kind}


@tagged("post_install", "-at_install")
class TestLocalization(G1Common):
    VALUES = {"TAG": 400, "MON": 300, "MAN": 100, "LOG": 150, "AMM": 30, "COM": 20}

    def test_rent_on_square_meters(self):
        self._uncentered(self.rent, 20000)
        self._localization(self.rent, self.VALUES)
        run = self._run()
        quotas = {q.receiver_id.code: q.amount for q in run.quota_ids if q.kind == "localization"}
        self.assertEqual(quotas, {"TAG": 8000.0, "MON": 6000.0, "MAN": 2000.0, "LOG": 3000.0, "AMM": 600.0, "COM": 400.0})
        quota = run.quota_ids.filtered(lambda q: q.receiver_id == self.centers["MON"] and q.kind == "localization")
        self.assertEqual((quota.base_value, quota.base_total, quota.coefficient, quota.criterion), (300.0, 1000.0, 20.0, "cause_effect"))
        self.assertEqual(self._mec_line(run, self.centers["TAG"]).cost_initial, 53200.0)
        self.assertEqual(self._mec_line(run, self.centers["AMM"]).cost_residual, 600.0)

    def test_missing_rule_blocks(self):
        phone = self._element("Telephone", "G1TEL")
        self._uncentered(self.rent, 20000)
        self._localization(self.rent, self.VALUES)
        for _index in range(12):
            self._uncentered(phone, 1250 / 12)
        with self.assertRaisesRegex(UserError, "12 lines of the nature «Telephone»"):
            self._run()

    def test_without_rules_only_warns(self):
        self._uncentered(self.rent, 20000)
        self.assertIn("have no center", self._run().warning_text)

    def test_zero_parameter_blocks(self):
        self._uncentered(self.rent, 20000)
        self._localization(self.rent, dict.fromkeys(self.VALUES, 0))
        with self.assertRaisesRegex(UserError, "The parameter «Occupied m2» is 0 for all the centers"):
            self._run()

    def test_missing_measure_uses_the_reference_value(self):
        self._uncentered(self.rent, 1000)
        rule = self._localization(self.rent, {"TAG": 400, "MON": 100}, value_source="measure")
        self.env["cmc.measure.quantity"].create({
            "driver_id": self.sqm.id, "center_id": self.centers["TAG"].id, "date": date(2027, 1, 1), "quantity": 300, "company_id": self.company.id, "note": "survey"})
        quotas = self._run().quota_ids.filtered(lambda q: q.kind == "localization")
        self.assertEqual({q.receiver_id.code: q.amount for q in quotas}, {"TAG": 750.0, "MON": 250.0})
        note = quotas.filtered(lambda q: q.receiver_id == self.centers["MON"]).value_note
        self.assertIn(self.controller.name, note)
        self.assertEqual(rule.line_ids[0].value_author_id, self.controller)

    def test_reason_is_required(self):
        with self.assertRaisesRegex(ValidationError, "criterion and the rationale of the localization rule"):
            self._localization(self.rent, self.VALUES, rationale=False)

    def test_percentages_make_a_hundred(self):
        with self.assertRaisesRegex(ValidationError, "add up to 98%"):
            self._localization(self.rent, {"TAG": 60, "MON": 38}, value_source="percent")

    def test_same_nature_same_priority_is_refused(self):
        self._localization(self.rent, self.VALUES)
        with self.assertRaisesRegex(ValidationError, "already allocated by the rule «Rent on m2»"):
            self._localization(self.rent, self.VALUES, name="Other")

    def test_new_validity_leaves_the_confirmed_month(self):
        self._uncentered(self.rent, 20000)
        self._uncentered(self.rent, 20000, day=date(2027, 2, 10))
        rule = self._localization(self.rent, self.VALUES)
        january = self._run()
        january.action_cmc_confirm()
        with self.assertRaisesRegex(UserError, "used by confirmed periods"), self.env.cr.savepoint():
            rule.line_ids[0].value = 500
        new = self.env["cmc.localization.rule"].with_user(self.controller).browse(rule.action_new_validity()["res_id"])
        self.assertEqual((rule.date_to, new.date_from), (date(2027, 1, 31), date(2027, 2, 1)))
        new.line_ids.filtered(lambda line: line.center_id == self.centers["TAG"]).value = 500
        february = self._run(**FEB27)
        self.assertEqual(self._received_localized(february, "TAG"), 9090.91)
        self.assertEqual(self._received_localized(january, "TAG"), 8000.0)

    def _received_localized(self, run, code):
        return sum(run.quota_ids.filtered(lambda q: q.kind == "localization" and q.receiver_id == self.centers[code]).mapped("amount"))

    def test_sub_centers_and_common_cost(self):
        tag = self.centers["TAG"]
        for code in ("TAG-1", "TAG-2"):
            self.centers[code] = tag.copy({"name": code, "code": code, "cmc_parent_id": tag.id})
        tag.cmc_keeps_common_cost = True
        self.assertFalse(tag._cmc_is_summary_only())
        energy, supervision = self._element("Energy", "G1EN"), self._element("Supervision", "G1SUP")
        self._uncentered(energy, 7200)
        self._uncentered(supervision, 2000)
        self._localization(energy, {"TAG-1": 20000, "TAG-2": 10000}, name="Energy")
        self._localization(supervision, {"TAG": 1}, name="Supervision")
        run = self._run()
        got = {code: self._received_localized(run, code) for code in ("TAG-1", "TAG-2", "TAG")}
        self.assertEqual(got, {"TAG-1": 4800.0, "TAG-2": 2400.0, "TAG": 2000.0})
        sheet = self.env["cmc.closing.run"].with_user(self.controller).cmc_qac_data(run.id, columns="root")
        first = next(row for row in sheet["rows"] if row["key"] == "first")
        self.assertEqual(first["values"]["c:%s" % tag.id], 45200.0 + 9200.0)

    def test_cents_go_to_the_first_of_the_list(self):
        self._uncentered(self.rent, 100)
        self._localization(self.rent, {"MON": 1, "TAG": 1, "LOG": 1})
        run = self._run()
        self.assertEqual([self._received_localized(run, code) for code in ("MON", "TAG", "LOG")], [33.34, 33.33, 33.33])

    def test_analyst_cannot_write_rules(self):
        rule = self._localization(self.rent, self.VALUES)
        with self.assertRaises(AccessError):
            rule.with_user(self.users["analyst"]).name = "x"


@tagged("post_install", "-at_install")
class TestClosingRules(G1Common):
    def _legacy_off(self):
        self.env["cmc.center.service"].search([("company_id", "=", self.company.id)]).unlink()

    def _rules(self):
        self._legacy_off()
        return (
            self._closing_rule("MAN", self.hours, {"TAG": 250, "MON": 150, "LOG": 100}),
            self._closing_rule("LOG", self.moves, {"TAG": 600, "MON": 300, "MAN": 100}, sequence=5),
        )

    def test_methods(self):
        self._rules()
        expected = {
            ("direct", "service_share"): (30019.17, 16810.83), ("step_down", "service_share"): (30259.33, 16570.67),
            ("step_down", "manual"): (29944.13, 16885.87), ("reciprocal", "service_share"): (30178.47, 16651.53),
        }
        for (method, order), (tag, mon) in expected.items():
            with self.subTest(method=method, order=order):
                run = self._run(method, step_order=order)
                self.assertEqual(self._mec_line(run, self.centers["TAG"]).cost_received, tag)
                self.assertEqual(self._mec_line(run, self.centers["MON"]).cost_received, mon)

    def test_reciprocal_shares_to_the_cent(self):
        self._rules()
        run = self._run()
        self.assertEqual(self._received(run, "TAG"), {"MAN": 15622.96, "LOG": 14555.51})
        self.assertEqual(self._received(run, "MON"), {"MAN": 9373.78, "LOG": 7277.75})
        self.assertEqual(self._received(run, "MAN"), {"LOG": 2425.92})
        self.assertEqual(self._received(run, "LOG"), {"MAN": 6249.18})

    def test_compare_methods_writes_nothing(self):
        self._rules()
        run = self._run(compute=False, method="step_down")
        analyst_run = run.with_user(self.users["analyst"])
        wizard = self.env["cmc.closing.compare"].with_user(self.users["analyst"]).browse(analyst_run.action_compare_methods()["res_id"])
        line = wizard.line_ids.filtered(lambda row: row.center_id == self.centers["TAG"])
        self.assertEqual((line.direct, line.auto, line.manual, line.reciprocal), (30019.17, 30259.33, 29944.13, 30178.47))
        self.assertAlmostEqual(line.max_deviation, 315.20, 2)
        self.assertEqual((run.state, run.method, len(run.line_ids)), ("draft", "step_down", 0))
        wizard.method = "reciprocal"
        wizard.action_use_method()
        self.assertEqual(run.method, "reciprocal")

    def test_centers_serving_only_each_other(self):
        self._legacy_off()
        self._closing_rule("MAN", self.hours, {"LOG": 1})
        self._closing_rule("LOG", self.moves, {"MAN": 1})
        with self.assertRaisesRegex(ValidationError, "only serve each other"):
            self._run()

    def test_zero_base_and_missing_rule(self):
        self._legacy_off()
        self._closing_rule("LOG", self.moves, {"TAG": 1})
        with self.assertRaisesRegex(ValidationError, "MAN has no closing rule valid for"):
            self._run()
        self._closing_rule("MAN", self.hours, {"TAG": 0, "MON": 0})
        with self.assertRaisesRegex(ValidationError, "is 0 in the period: the center MAN cannot be closed"):
            self._run()

    def test_two_stages_on_the_products(self):
        test = self.env["account.analytic.account"].create(
            {"name": "Testing", "code": "COL", "plan_id": self.plan.id, "cmc_center_type": "auxiliary", "company_id": self.company.id})
        self.centers["COL"] = test
        self._mec_cost(test, 6000, "fixed")
        products = self.env["product.product"].create([{"name": "P1"}, {"name": "P2"}])
        self._closing_rule("COL", self.sqm, {}, structure="products", product_line_ids=[
            (0, 0, {"product_id": products[0].id, "quantity": 40}), (0, 0, {"product_id": products[1].id, "quantity": 80})])
        run = self._run()
        self.assertEqual({q.product_id: q.amount for q in run.quota_ids if q.product_id}, {products[0]: 2000.0, products[1]: 4000.0})
        self.assertEqual(self._mec_line(run, test).cost_residual, 0.0)
        self.assertNotIn("COL", self._received(run, "TAG"))

    def test_products_rule_refuses_centers(self):
        with self.assertRaisesRegex(ValidationError, "remove the centers from the receivers"):
            self._closing_rule("MAN", self.hours, {"TAG": 1}, structure="products")

    def test_structure_center_on_the_productive_ones(self):
        self._mec_cost(self.centers["AMM"], 21472, "fixed")
        self._mec_cost(self.centers["COM"], 21248, "fixed")
        self._closing_rule("AMM", self.sqm, {"TAG": 10, "MON": 12}, criterion="ability_to_bear")
        run = self._run()
        self.assertEqual(self._received(run, "TAG")["AMM"], 9760.0)
        self.assertEqual(self._received(run, "MON")["AMM"], 11712.0)
        self.assertEqual(self._mec_line(run, self.centers["AMM"]).cost_residual, 0.0)
        self.assertEqual(self._mec_line(run, self.centers["COM"]).cost_residual, 21248.0)
        self.assertEqual(run.quota_ids.filtered(lambda q: q.provider_id == self.centers["AMM"])[0].criterion, "ability_to_bear")

    def test_responsible_reads_only_the_charges_of_the_center(self):
        self._rules()
        user = self.users["responsible"]
        self.centers["TAG"].cmc_manager_id = user
        run = self._run()
        run.action_cmc_confirm()
        quotas = self.env["cmc.closing.quota"].with_user(user).search([("run_id", "=", run.id)])
        self.assertEqual(quotas.receiver_id, self.centers["TAG"])
        man = quotas.filtered(lambda q: q.provider_id == self.centers["MAN"])
        self.assertEqual((man.amount, man.base_value, man.base_total, man.share, man.criterion), (15622.96, 250.0, 500.0, 50.0, "cause_effect"))

    def test_non_insulating_base(self):
        self._legacy_off()
        profit = self._driver("Profit", "G1PROFIT")
        self.env["account.analytic.line"].search([("company_id", "=", self.company.id)]).unlink()
        self._mec_cost(self.centers["LOG"], 1000, "fixed")
        with self.assertRaisesRegex(ValidationError, "tick the confirmation"), self.env.cr.savepoint():
            self._closing_rule("LOG", profit, {"TAG": 8000, "MON": 2000}, base_type="results")
        self._closing_rule("LOG", profit, {"TAG": 8000, "MON": 2000}, base_type="results", non_insulating_confirmed=True, alternative_driver_id=self.sqm.id)
        for code, value in (("TAG", 60), ("MON", 40)):
            self.env["cmc.measure.quantity"].create({
                "driver_id": self.sqm.id, "center_id": self.centers[code].id, "date": date(2027, 1, 1), "quantity": value,
                "company_id": self.company.id, "note": "survey"})
        run = self._run()
        self.assertEqual(self._received(run, "TAG"), {"LOG": 800.0})
        self.assertIn("The non-insulating base moves", run.warning_text)
        self.assertRegex(run.warning_text, r"200[.,]00")

    def test_self_service_is_left_out(self):
        self._legacy_off()
        self._closing_rule("LOG", self.moves, {"TAG": 1})
        self._closing_rule("MAN", self.hours, {"TAG": 0, "MON": 0}, value_source="measure")
        for code, value in (("TAG", 300), ("MON", 100), ("MAN", 50)):
            self.env["cmc.measure.quantity"].create({
                "driver_id": self.hours.id, "center_id": self.centers[code].id, "date": date(2027, 1, 1), "quantity": value,
                "company_id": self.company.id, "note": "reports"})
        run = self._run()
        self.assertEqual(self._received(run, "TAG")["MAN"], 21615.0)
        self.assertIn("on itself are left out of the base", run.warning_text)

    def test_rule_comes_before_the_typed_services(self):
        self._closing_rule("MAN", self.hours, {"TAG": 1})
        self.assertEqual(self._received(self._run("direct"), "TAG")["MAN"], 28820.0)


@tagged("post_install", "-at_install")
class TestCostAnalysisSheet(G1Common):
    def _sheet(self, user, run, *args, **kwargs):
        return self.env["cmc.closing.run"].with_user(user).cmc_qac_data(run.id, *args, **kwargs)

    def _row(self, sheet, key):
        return next(row for row in sheet["rows"] if row["key"] == key)

    def _column(self, code):
        return "c:%s" % self.centers[code].id

    def test_second_total(self):
        self._mec_cost(self.centers["AMM"], 21472, "fixed")
        self._mec_cost(self.centers["COM"], 21248, "fixed")
        run = self._run()
        sheet = self._sheet(self.users["analyst"], run)
        second = self._row(sheet, "second")
        expected = {"TAG": 75378.47, "MON": 43901.53, "MAN": 0.0, "LOG": 0.0, "AMM": 21472.0, "COM": 21248.0}
        self.assertEqual({code: second["values"][self._column(code)] for code in expected}, expected)
        self.assertEqual((second["total"], sheet["balance"]), (162000.0, 0.0))
        man = self._row(sheet, "p:%s" % self.centers["MAN"].id)
        self.assertEqual((man["values"][self._column("MAN")], man["total"]), (-31245.92, 0.0))

    def test_every_grouping_balances(self):
        run = self._run()
        for rows in ("nature", "group", "behavior"):
            for columns in ("center", "root", "typology", "responsibility"):
                with self.subTest(rows=rows, columns=columns):
                    sheet = self._sheet(self.controller, run, rows=rows, columns=columns)
                    plain = sum(row["total"] for row in sheet["rows"] if row["kind"] == "plain")
                    self.assertAlmostEqual(plain, self._row(sheet, "first")["total"], 2)

    def test_cell_opens_the_charge_and_its_lines(self):
        self._uncentered(self.rent, 20000)
        self._localization(self.rent, TestLocalization.VALUES)
        run = self._run()
        Sheet = self.env["cmc.closing.run"].with_user(self.users["analyst"])
        action = Sheet.cmc_qac_open_cell(run.id, "e:%s" % self.rent.id, self._column("MON"))
        quota = self.env["cmc.closing.quota"].with_user(self.users["analyst"]).search(action["domain"])
        self.assertEqual((quota.rule_name, quota.base_value, quota.amount), ("Rent on m2", 300.0, 6000.0))
        origin = quota.action_open_origin()
        self.assertEqual(sum(self.env["account.analytic.line"].search(origin["domain"]).mapped("amount")), -20000.0)
        action = Sheet.cmc_qac_open_cell(run.id, "p:%s" % self.centers["LOG"].id, self._column("TAG"))
        self.assertEqual(self.env["cmc.closing.quota"].search(action["domain"]).receiver_id, self.centers["TAG"])

    def test_unbalanced_matrix_blocks(self):
        run = self._run(compute=False)
        with self.assertRaisesRegex(UserError, "The cost analysis does not balance"):
            run._cmc_check_balance(162000.0, 161998.5)
        run._cmc_check_balance(162000.0, 161999.99)

    def test_responsible_sees_only_the_own_column(self):
        user = self.users["responsible"]
        self.centers["TAG"].cmc_manager_id = user
        run = self._run()
        sheet = self._sheet(user, run)
        self.assertEqual([column["key"] for column in sheet["columns"]], [self._column("TAG")])
        self.assertEqual(self._row(sheet, "second")["values"], {self._column("TAG"): 75378.47})
        self.assertEqual(self._row(sheet, "first")["values"], {self._column("TAG"): 45200.0})
        self.assertIsNone(sheet["balance"])
        self.assertIsNone(self._row(sheet, "second")["total"])

    def test_comparison_and_export(self):
        run, other = self._run(), self._run("direct")
        sheet = self._sheet(self.controller, run, other.id)
        second = self._row(sheet, "second")
        self.assertEqual(second["compare"][self._column("TAG")], 75219.17)
        self.assertEqual(second["difference"][self._column("TAG")], 159.30)
        self.assertTrue(self.env["cmc.closing.run"].with_user(self.controller).cmc_qac_export(run.id, other.id)["content"])

    def test_plain_user_is_refused(self):
        run = self._run()
        plain = new_test_user(self.env, "g1_plain", "base.group_user", company_id=self.company.id, company_ids=[(6, 0, self.company.ids)])
        with self.assertRaises(AccessError):
            self._sheet(plain, run)

    def test_direct_labour_through_a_center(self):
        labour = self._element("Direct labour", "G1MOD")
        labour.cmc_economic_class = "personnel"
        self.centers["MON"].cmc_output_driver_id = self.sqm
        self._mec_cost(self.centers["MON"], 25000, "variable", cmc_cost_element_id=labour.id, cmc_directness="direct")
        self.assertIn("Direct labour", self._run().warning_text)
