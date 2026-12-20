"""FS-0111 RF-BAS-031 / AC-09 (DL-003) - a subsidiary reads the model of its parent, never its figures.

CONTRACT (docs/plans/2026-12-20-fase2-01-lotto-A.md §2.1)
- Configuration models keep ``['|', ('company_id', '=', False), ('company_id', 'parent_of', company_ids)]``.
- Data models (runs and their rows, versions, measures, rates, usages, periods, register...) use
  ``('company_id', 'in', company_ids)``: no ``parent_of`` in their rules.
"""

from datetime import date

from odoo.tests.common import TransactionCase, new_test_user, tagged

# Plan §2.1, data models named explicitly; the models of the run mixins are added from the registry.
DATA_MODELS = (
    "cmc.plan.version",
    "cmc.plan.version.assumption",
    "cmc.measure.quantity",
    "cmc.rate",
    "cmc.run.usage",
    "cmc.closing.run",
    "cmc.closing.line",
    "cmc.closing.step",
    "cmc.responsibility.capital",
    "cmc.center.cost.report",
    "cmc.cost.analysis.line",
    "cmc.coge.reconciliation",
    "cmc.control.period",
    "cmc.control.period.log",
    "cmc.run.register",
    "cmc.run.snapshot",
)
NEW_MODELS = ("cmc.control.period", "cmc.control.period.log", "cmc.run.register", "cmc.run.snapshot")
RUN_MIXINS = ("cmc.run.mixin", "cmc.run.line.mixin", "cmc.run.result.mixin")
OCT_SPAN = {"date_from": date(2026, 10, 1), "date_to": date(2026, 10, 31)}


@tagged("post_install", "-at_install")
class TestF201MultiCompany(TransactionCase):
    """AC-09 (FS-0111): a user of the subsidiary only sees no figure of the parent company."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.parent = cls.env["res.company"].create({"name": "F201 Alfa Holding"})
        cls.child = cls.env["res.company"].create({"name": "F201 Alfa Filiale", "parent_id": cls.parent.id})
        cls.child_user = new_test_user(
            cls.env, login="f201_child_analyst", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.child.id, company_ids=[(6, 0, cls.child.ids)],
        )
        plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.parent_center = cls.env["account.analytic.account"].create(
            {"name": "F201 Holding MON", "plan_id": plan.id, "cmc_center_type": "final", "company_id": cls.parent.id}
        )
        cls.env["account.analytic.line"].create({
            "name": "F201 holding cost", "account_id": cls.parent_center.id, "amount": -1000.0,
            "date": date(2026, 10, 15), "company_id": cls.parent.id, "cmc_behavior": "fixed",
        })
        # configuration of the parent
        cls.parent_element = cls.env["cmc.cost.element"].create(
            {"name": "F201 Holding element", "code": "F201HE", "company_id": cls.parent.id}
        )
        cls.parent_driver = cls.env["cmc.cost.driver"].create(
            {"name": "F201 Holding driver", "code": "F201HD", "company_id": cls.parent.id}
        )
        # figures of the parent
        cls.parent_version = cls.env["cmc.plan.version"].create(
            {"name": "F201 Holding budget", "company_id": cls.parent.id, **OCT_SPAN}
        )
        cls.parent_measure = cls.env["cmc.measure.quantity"].create({
            "driver_id": cls.parent_driver.id, "date": date(2026, 10, 1), "company_id": cls.parent.id, "quantity": 5.0,
        })
        cls.parent_rate = cls.env["cmc.rate"].create({
            "holder_model": "account.analytic.account", "holder_id": cls.parent_center.id,
            "origin_model": "cmc.plan.version", "origin_id": cls.parent_version.id,
            "date": date(2026, 10, 1), "company_id": cls.parent.id, "value": 10.0,
        })
        cls.parent_closing = cls.env["cmc.closing.run"].create(
            {"name": "F201 Holding closing", "company_id": cls.parent.id, "method": "direct", **OCT_SPAN}
        )

    def _child_sees(self, records):
        return records.with_user(self.child_user).with_context(allowed_company_ids=self.child.ids).search(
            [("id", "in", records.ids)]
        )

    # ---- configuration stays shared ------------------------------------------------------

    def test_child_reads_parent_configuration(self):
        # DL-003: a subsidiary keeps reading the model of the parent (elements, drivers)
        self.assertEqual(self._child_sees(self.parent_element), self.parent_element)
        self.assertEqual(self._child_sees(self.parent_driver), self.parent_driver)

    # ---- figures are isolated --------------------------------------------------------------

    def test_child_does_not_see_parent_version(self):
        # AC-09: no plan version of the parent
        self.assertFalse(self._child_sees(self.parent_version))

    def test_child_does_not_see_parent_measure(self):
        # AC-09: no measure of the parent
        self.assertFalse(self._child_sees(self.parent_measure))

    def test_child_does_not_see_parent_rate(self):
        # AC-09: no rate of the parent
        self.assertFalse(self._child_sees(self.parent_rate))

    def test_child_does_not_see_parent_run_or_results(self):
        # AC-09: no run of the parent, computed or not, nor its result rows
        self.parent_closing.action_compute()
        self.assertTrue(self.parent_closing.line_ids)
        self.assertFalse(self._child_sees(self.parent_closing))
        self.assertFalse(self._child_sees(self.parent_closing.line_ids))
        self.assertFalse(self._child_sees(self.parent_closing.cost_analysis_ids))

    def test_child_does_not_see_parent_period(self):
        # AC-09: no control period of the parent
        period = self.env["cmc.control.period"].create({"company_id": self.parent.id, "date": date(2026, 10, 1)})
        self.assertFalse(self._child_sees(period))

    def test_child_does_not_see_parent_register(self):
        # AC-09: no register row nor snapshot of the parent
        self.parent_closing.action_compute()
        register = self.env["cmc.run.register"].search(
            [("res_model", "=", "cmc.closing.run"), ("res_id", "=", self.parent_closing.id)]
        )
        self.assertTrue(register)
        self.assertFalse(self._child_sees(register))
        self.assertTrue(register.snapshot_ids)
        self.assertFalse(self._child_sees(register.snapshot_ids))

    def test_child_sees_its_own_figures(self):
        # AC-09 control: the rule isolates, it does not hide the subsidiary's own data
        own = self.env["cmc.plan.version"].create({"name": "F201 Filiale budget", "company_id": self.child.id, **OCT_SPAN})
        self.assertEqual(self._child_sees(own), own)

    # ---- the rules themselves --------------------------------------------------------------------

    def _data_models(self):
        mixins = [type(self.env[name]) for name in RUN_MIXINS]
        names = set(DATA_MODELS)
        for name in self.env.registry:
            model = self.env[name]
            if model._abstract or model._transient or not name.startswith("cmc."):
                continue
            if any(issubclass(type(model), mixin) for mixin in mixins):
                names.add(name)
        return sorted(name for name in names if name in self.env)

    def test_data_model_rules_never_use_parent_of(self):
        # RF-BAS-031 / DL-003: the company rule of a data model is `in company_ids`, never `parent_of`
        models = self._data_models()
        self.assertIn("cmc.closing.run", models, "the registry scan of the run mixins found nothing")
        missing = [name for name in NEW_MODELS if name not in models]
        Rule = self.env["ir.rule"].sudo()
        offenders = []
        unruled = []
        for name in models:
            rules = Rule.search([("model_id.model", "=", name)])
            if "parent_of" in " ".join(rules.mapped("domain_force")):
                offenders.append(name)
            field = self.env[name]._fields.get("company_id")
            if field and field.store and not rules.filtered(lambda rule: rule["global"] and "company_ids" in (rule.domain_force or "")):
                unruled.append(name)
        self.assertEqual(
            {"missing": missing, "parent_of": offenders, "no company rule": unruled},
            {"missing": [], "parent_of": [], "no company rule": []},
            "new models not installed / data models still sharing figures with the parent / data models without rule",
        )
