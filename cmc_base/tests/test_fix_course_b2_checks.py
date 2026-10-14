"""Fix pre-corso, corsia B2 - inter-center services with validity and data checks (M04, M05, K10).

CONTRACT (DISPATCH_fix.md par. 1, K10)
- ``cmc.center.service``: optional ``date_from`` / ``date_to`` (empty = always valid).
  ``_cmc_period_domain(date_from, date_to) -> Domain`` (api.model): services valid in at least part of the span.
  The SQL uniqueness on (provider, receiver, driver, company) becomes "no overlapping validity" (Python constraint,
  ValidationError); two services with the same key on disjoint spans coexist.
- ``cmc.data.check._cmc_check_driver_volumes`` sums the services valid in the span only (D11).
- ``cmc.data.check.wizard._cmc_check_lines() -> list[dict]``: line values; ``action_run`` writes them (extended
  with ``super()`` by the lanes, ``check_type`` via ``selection_add``).
- M05: ``cmc.data.check.wizard.line.change_not_computable`` (Boolean): prior 0 -> True, the change is "n.c.".

Hand-computed (2031): facts Jan 70 + Feb 60 = 130; services valid in Jan-Feb: always-valid 60 + Jan-Feb 60 = 120;
a 2030 service of 1000 on the same key as the Jan-Feb one must not count (before M04: typed 1120).
Prior period March vs February: X 400 -> 1000 (+150 %), Z 0 -> 300 (n.c.).
"""

from datetime import date
from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger


@tagged("post_install", "-at_install")
class TestFixCourseB2Services(TransactionCase):
    """M04 / AD-127: a service agreement has a validity; checks and closings read the services of the period."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.AA = cls.env["account.analytic.account"]
        cls.company = cls.env["res.company"].create({"name": "B2 Services Co"})
        cls.env.user.company_ids = [(4, cls.company.id)]
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.aux = cls._center("B2 M04 aux", "auxiliary")
        cls.final_1 = cls._center("B2 M04 F1", "final")
        cls.final_2 = cls._center("B2 M04 F2", "final")
        cls.driver = cls.env["cmc.cost.driver"].create({"name": "B2 M04 hours", "code": "B2M04_H", "company_id": cls.company.id})
        cls.Service = cls.env["cmc.center.service"].with_company(cls.company)
        Fact = cls.env["cmc.measure.quantity"].with_company(cls.company)
        for month, qty in ((1, 70.0), (2, 60.0)):
            Fact.create({"driver_id": cls.driver.id, "date": date(2031, month, 1), "quantity": qty, "company_id": cls.company.id})
        cls.cmc_user = new_test_user(
            cls.env, login="b2_m04_user", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
        )

    @classmethod
    def _center(cls, name, ctype):
        return cls.AA.create({"name": name, "plan_id": cls.plan.id, "cmc_center_type": ctype, "company_id": cls.company.id})

    def _service(self, receiver, quantity, date_from=False, date_to=False):
        return self.Service.create({
            "company_id": self.company.id, "provider_id": self.aux.id, "receiver_id": receiver.id,
            "driver_id": self.driver.id, "quantity": quantity, "date_from": date_from, "date_to": date_to,
        })

    def test_m04_service_validity_fields_are_optional(self):
        # M04: an agreement without dates is always valid (existing data keeps working)
        for fname in ("date_from", "date_to"):
            field = self.Service._fields.get(fname)
            self.assertTrue(field, "cmc.center.service.%s is missing" % fname)
            self.assertEqual(field.type, "date")
            self.assertFalse(field.required)

    def test_m04_period_domain_keeps_services_valid_in_the_span(self):
        # M04 / K10: valid in at least part of the span; open bounds are unbounded
        always = self._service(self.final_1, 60.0)
        jan_feb = self._service(self.final_2, 60.0, date(2031, 1, 1), date(2031, 2, 28))
        old = self._service(self.final_2, 1000.0, date(2030, 1, 1), date(2030, 12, 31))
        receiver_3 = self._center("B2 M04 F3", "final")
        from_mid_feb = self._service(receiver_3, 5.0, date(2031, 2, 15), False)
        receiver_4 = self._center("B2 M04 F4", "final")
        until_jan = self._service(receiver_4, 5.0, False, date(2031, 1, 31))
        domain = self.Service._cmc_period_domain(date(2031, 2, 1), date(2031, 2, 28))
        self.assertIsInstance(domain, Domain)
        found = self.Service.search(domain & Domain("company_id", "=", self.company.id))
        self.assertEqual(set(found.ids), set((always | jan_feb | from_mid_feb).ids))
        self.assertNotIn(old, found)
        self.assertNotIn(until_jan, found)

    def test_m04_same_key_on_disjoint_spans_coexist(self):
        # M04: the agreement of 2030 and the one of 2031 between the same centers are two records
        old = self._service(self.final_2, 1000.0, date(2030, 1, 1), date(2030, 12, 31))
        new = self._service(self.final_2, 60.0, date(2031, 1, 1), date(2031, 2, 28))
        self.assertTrue(old.exists() and new.exists())

    def test_m04_overlapping_validity_on_same_key_raises(self):
        # M04: two agreements valid on the same day for the same key double the service
        self._service(self.final_2, 60.0, date(2031, 1, 1), date(2031, 2, 28))
        with self.assertRaises(ValidationError), mute_logger("odoo.sql_db"), self.env.cr.savepoint():
            self._service(self.final_2, 30.0, date(2031, 2, 1), date(2031, 6, 30))
        with self.assertRaises(ValidationError), mute_logger("odoo.sql_db"), self.env.cr.savepoint():
            # an always-valid agreement overlaps every dated one
            self._service(self.final_2, 30.0)

    def test_m04_overlap_checked_on_write(self):
        # M04: moving a validity onto another agreement is refused as well
        self._service(self.final_2, 60.0, date(2031, 1, 1), date(2031, 2, 28))
        old = self._service(self.final_2, 1000.0, date(2030, 1, 1), date(2030, 12, 31))
        with self.assertRaises(ValidationError), mute_logger("odoo.sql_db"), self.env.cr.savepoint():
            old.write({"date_to": date(2031, 1, 15)})

    def test_m04_driver_volume_uses_services_of_the_period(self):
        # M04 / D11: the typed volume of Jan-Feb 2031 ignores the 2030 agreement
        self._service(self.final_1, 60.0)
        self._service(self.final_2, 60.0, date(2031, 1, 1), date(2031, 2, 28))
        self._service(self.final_2, 1000.0, date(2030, 1, 1), date(2030, 12, 31))
        warnings = self.env["cmc.data.check"].with_user(self.cmc_user)._cmc_check_driver_volumes(
            self.company, date(2031, 1, 1), date(2031, 2, 28)
        )
        mine = [w for w in warnings if w["driver"] == self.driver]
        self.assertEqual(len(mine), 1)
        self.assertAlmostEqual(mine[0]["typed"], 120.0)
        self.assertAlmostEqual(mine[0]["system"], 130.0)


@tagged("post_install", "-at_install")
class TestFixCourseB2DataCheckWizard(TransactionCase):
    """M05 / K10: the data check wizard builds its lines through one extensible hook; a prior 0 is "n.c."."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.AA = cls.env["account.analytic.account"]
        cls.AL = cls.env["account.analytic.line"]
        cls.company = cls.env["res.company"].create({"name": "B2 Wizard Co"})
        cls.env.user.company_ids = [(4, cls.company.id)]
        plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.center_x = cls.AA.create({"name": "B2 M05 X", "plan_id": plan.id, "cmc_center_type": "final", "company_id": cls.company.id})
        cls.center_z = cls.AA.create({"name": "B2 M05 Z", "plan_id": plan.id, "cmc_center_type": "final", "company_id": cls.company.id})
        for center, feb, mar in ((cls.center_x, 400.0, 1000.0), (cls.center_z, 0.0, 300.0)):
            for day, amount in ((date(2031, 2, 10), feb), (date(2031, 3, 10), mar)):
                if amount:
                    cls.AL.with_company(cls.company).create({
                        "name": "cost", "account_id": center.id, "amount": -amount, "date": day,
                        "company_id": cls.company.id, "cmc_behavior": "fixed",
                    })
        cls.cmc_user = new_test_user(
            cls.env, login="b2_m05_user", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
        )

    def _wizard(self, user=None):
        Wizard = self.env["cmc.data.check.wizard"].with_company(self.company)
        if user:
            Wizard = Wizard.with_user(user)
        return Wizard.create({"company_id": self.company.id, "date_from": date(2031, 3, 1), "date_to": date(2031, 3, 31)})

    def test_m05_prior_zero_is_not_computable(self):
        # M05 / D12: a center with no cost in the prior period shows "n.c.", not a 0 % change
        wizard = self._wizard(self.cmc_user)
        wizard.action_run()
        lines = wizard.line_ids.filtered(lambda line: line.check_type == "prior_period")
        line_z = lines.filtered(lambda line: line.center_id == self.center_z)
        line_x = lines.filtered(lambda line: line.center_id == self.center_x)
        self.assertEqual(len(line_z), 1)
        self.assertRecordValues(line_z, [{"change_not_computable": True, "value_reference": 0.0, "value_current": 300.0}])
        self.assertRecordValues(line_x, [{"change_not_computable": False}])
        self.assertAlmostEqual(line_x.change_pct, 150.0)

    def test_k10_check_lines_returns_the_line_values(self):
        # K10: the hook returns the values, action_run writes exactly those
        wizard = self._wizard(self.cmc_user)
        values = wizard._cmc_check_lines()
        self.assertIsInstance(values, list)
        self.assertTrue(all(isinstance(vals, dict) and vals.get("check_type") for vals in values))
        self.assertIn("prior_period", {vals["check_type"] for vals in values})
        self.assertIn("allocated_share", {vals["check_type"] for vals in values})
        wizard.action_run()
        self.assertEqual(sorted(wizard.line_ids.mapped("check_type")), sorted(vals["check_type"] for vals in values))

    def test_k10_action_run_writes_lines_added_by_an_override(self):
        # K10 / H11: a lane extends the checks with super() (e.g. C5 zero-cost hours); action_run shows its lines
        Wizard = type(self.env["cmc.data.check.wizard"])
        original = Wizard._cmc_check_lines

        def extended(wizard):
            return original(wizard) + [{"check_type": "allocated_share", "warning": True, "message": "B2 K10 probe"}]

        wizard = self._wizard()
        with patch.object(Wizard, "_cmc_check_lines", extended):
            wizard.action_run()
        self.assertIn("B2 K10 probe", wizard.line_ids.mapped("message"))
