"""Lot E2 - FS-0104 §5.1 driver catalogue: uses, nature of the activity driver, behaviour in the period, responsible.

CONTRACT: docs/plans/2026-12-21-lotto-E2-contract.md §1, §2 (``_cmc_span_quantities``).
"""

from datetime import date

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, tagged

from .e2_common import SEP, E2Mixin
from .f2_01_common import OCT

AC01_MESSAGE = "Indicate whether the activity driver is a transaction, duration or intensity driver."


@tagged("post_install", "-at_install")
class TestE2Drivers(E2Mixin, TransactionCase):
    """FS-0104 US-01: one catalogue of drivers with uses, unit, source and behaviour shared by every method."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._e2_setup("Drv")

    def _driver(self, user=None, **vals):
        return self.env["cmc.cost.driver"].with_user(user or self.manager).with_context(lang="en_US").create({
            "name": "E2 N. attrezzaggi", "company_id": self.company.id, **vals,
        })

    # ---- AC-01 ------------------------------------------------------------------------------------------------------

    def test_ac01_activity_driver_without_nature_blocked(self):
        """AC-01: the Controller saves «N. attrezzaggi» as activity driver without its nature -> blocked."""
        with self.assertRaises(ValidationError) as caught:
            self._driver(use_activity_driver=True)
        self.assertEqual(str(caught.exception), AC01_MESSAGE)

    def test_ac01_nature_required_when_the_use_is_added_later(self):
        """AC-01: the rule holds on write too (an existing driver becomes an activity driver)."""
        driver = self._driver(use_allocation_base=True)
        with self.assertRaises(ValidationError) as caught:
            driver.with_user(self.manager).with_context(lang="en_US").write({"use_activity_driver": True})
        self.assertEqual(str(caught.exception), AC01_MESSAGE)

    def test_ac01_activity_driver_with_nature_saved(self):
        """AC-01: with its nature (transaction) the activity driver is saved, with several uses at once."""
        driver = self._driver(use_activity_driver=True, use_resource_driver=True, measure_type="transaction")
        self.assertRecordValues(driver, [{
            "use_activity_driver": True, "use_resource_driver": True, "use_location": False, "use_allocation_base": False,
            "use_center_output": False, "use_volume_driver": False, "measure_type": "transaction",
        }])

    def test_ac01_other_uses_need_no_nature(self):
        """AC-01: the nature is asked of activity drivers only (a location parameter has none)."""
        driver = self._driver(use_location=True)
        self.assertFalse(driver.measure_type)

    def test_ac01_period_behavior_and_responsible(self):
        """FS-0104 §5.1: behaviour in the period (flow by default, stock for m2) and the responsible of the measure."""
        flow = self._driver(use_allocation_base=True)
        self.assertEqual(flow.period_behavior, "flow")
        stock = self._driver(name="E2 m2 bis", use_location=True, period_behavior="stock", responsible_id=self.neri.id)
        self.assertRecordValues(stock, [{"period_behavior": "stock", "responsible_id": self.neri.id}])

    def test_ac01_import_source(self):
        """FS-0104 §5.1: «Importazione da file» is a source of the catalogue."""
        self.assertEqual(self._driver(use_location=True, source="import").source, "import")

    def test_ac01_analyst_cannot_create_a_driver(self):
        """FS-0104 §3: the driver catalogue is the Controller's configuration; the Analyst reads it."""
        with self.assertRaises(AccessError):
            self._driver(user=self.analyst, use_location=True)
        self.assertIn(self.m2, self.env["cmc.cost.driver"].with_user(self.analyst).search([("id", "=", self.m2.id)]))

    def test_ac01_outsider_cannot_read_drivers(self):
        """FS-0104 §3: an internal user without CdG group does not see the catalogue."""
        with self.assertRaises(AccessError):
            self.env["cmc.cost.driver"].with_user(self.outsider).search([])

    def test_preloaded_manual_drivers(self):
        """FS-0104 §6: floor area, headcount, kWh and asset value are preloaded manual drivers with their behaviour."""
        expected = {
            "cmc_base.cmc_driver_floor_area": "stock",
            "cmc_base.cmc_driver_headcount": "stock",
            "cmc_base.cmc_driver_kwh": "flow",
            "cmc_base.cmc_driver_asset_value": "stock",
        }
        for xmlid, behavior in expected.items():
            driver = self.env.ref(xmlid)
            self.assertEqual((driver.source, driver.period_behavior), ("manual", behavior), xmlid)

    def test_driver_has_activities(self):
        """FS-0104 US-04: the reminders are activities on the driver (it carries mail.activity.mixin)."""
        self.assertIn("activity_ids", self.env["cmc.cost.driver"]._fields)

    # ---- behaviour in the period: how a span is read -----------------------------------------------------------------

    def test_span_quantities_flow_sums_stock_takes_last_month(self):
        """FS-0104 §5.1: a flow measure sums over the months of the span, a stock measure is worth its last month."""
        self._engine_measure(self.hours, self.mon, 100.0, month=SEP)
        self._engine_measure(self.hours, self.mon, 120.0, month=OCT)
        self._engine_measure(self.m2, self.mon, 600.0, month=SEP)
        self._engine_measure(self.m2, self.mon, 650.0, month=OCT)
        self._engine_measure(self.m2, self.ver, 300.0, month=SEP)  # no October value: its last month in the span
        quantities = self.env["cmc.measure.quantity"]._cmc_span_quantities(
            self.company, SEP, date(2026, 10, 31), self.hours | self.m2
        )
        self.assertEqual(quantities[(self.hours.id, self.mon.id)], 220.0)
        self.assertEqual(quantities[(self.m2.id, self.mon.id)], 650.0)
        self.assertEqual(quantities[(self.m2.id, self.ver.id)], 300.0)

    def test_span_quantities_query_count_independent_of_measures(self):
        """NFR / cost of access: the span reader is called by capacity and runs over every centre; 3 or 30 centres x
        12 months cost the same queries."""
        Center = self.env["account.analytic.account"]
        small = Center.create([{"name": "E2 S%s" % i, "plan_id": self.plan.id, "company_id": self.company.id} for i in range(3)])
        large = Center.create([{"name": "E2 L%s" % i, "plan_id": self.plan.id, "company_id": self.company.id} for i in range(30)])
        driver_small = self.env["cmc.cost.driver"].create({"name": "E2 flow small", "company_id": self.company.id})
        driver_large = self.env["cmc.cost.driver"].create({"name": "E2 flow large", "company_id": self.company.id})
        for driver, centers in ((driver_small, small), (driver_large, large)):
            self.env["cmc.measure.quantity"].create([
                {"driver_id": driver.id, "center_id": center.id, "company_id": self.company.id, "date": date(2026, month, 1), "quantity": 1.0}
                for center in centers for month in range(1, 13)
            ])
        Measure = self.env["cmc.measure.quantity"]
        span = (self.company, date(2026, 1, 1), date(2026, 12, 31))
        few = self._count_queries(lambda: Measure._cmc_span_quantities(*span, driver_small))
        many = self._count_queries(lambda: Measure._cmc_span_quantities(*span, driver_large))
        self.assertLessEqual(many, few + 1, "30 centres x 12 months must cost the queries of 3 centres")
        self.assertEqual(Measure._cmc_span_quantities(*span, driver_large)[(driver_large.id, large[0].id)], 12.0)
