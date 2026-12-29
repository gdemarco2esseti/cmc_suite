"""Lot E1 - FS-0103 centres: typology x level, product/period cost, output unit, validity, delete guard, grouping, QC-13.

CONTRACT: docs/plans/2026-12-21-lotto-E1-contract.md §1 (DL-200, AD-210). The centre manager is Lot D (DL-201): not
tested here.

Numbers of the spec (FS-0103 §8.2): MON Montaggio productive / final / product cost / direct labour hours; COM
Commerciale functional / final / period cost; MAN, MAG auxiliary / intermediate; SG Servizi generali common /
intermediate; MAG valid until 31/10/2026.
"""

from datetime import date

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase, tagged
from odoo.tools import mute_logger

from .f2_01_common import NOV, NOV_DAY, OCT_DAY, F201Mixin

OCT_END = date(2026, 10, 31)
NOV_10 = date(2026, 11, 10)
NOV_15 = date(2026, 11, 15)
NOV_20 = date(2026, 11, 20)
FINAL_NEEDS_DESTINATION = r"Indicate whether the costs of the final center are product costs or period costs\."
OUTPUT_UNIT_NEEDED = r"Indicate the output unit of the center \(e\.g\. direct labour hours, machine hours\)\."


@tagged("post_install", "-at_install")
class TestE1Centers(F201Mixin, TransactionCase):
    """FS-0103 US-01..03: a centre says what it is, where its costs go and from when to when it receives them."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f201_setup("E1C")
        cls.Center = cls.env["account.analytic.account"]

    def _center(self, code, user=None, **vals):
        return self.Center.with_user(user or self.manager).create({
            "name": "E1C %s" % code, "code": code, "plan_id": self.plan.id, "company_id": self.company.id, **vals,
        })

    def _mon(self, **vals):
        return self._center("MON", cmc_center_typology="productive", cmc_center_level="final",
                            cmc_cost_destination="product", cmc_output_driver_id=self.driver.id, **vals)

    # ---- AC-01 / §8.2: the new fields and the allocation role they imply ------------------------------------------

    def test_ac01_productive_final_product_center(self):
        """FS-0103 AC-01 / §8.2: MON productive, final, product cost, output unit; it is a final centre of the allocation."""
        mon = self._mon()
        self.assertRecordValues(mon, [{
            "cmc_center_typology": "productive", "cmc_center_level": "final", "cmc_cost_destination": "product",
            "cmc_output_driver_id": self.driver.id, "cmc_center_type": "final", "cmc_is_period": False,
        }])

    def test_ac01_selections(self):
        """FS-0103 §5.1: typology, level and product/period values."""
        fields_ = self.Center._fields
        self.assertEqual(set(dict(fields_["cmc_center_typology"].selection)),
                         {"productive", "auxiliary", "common", "functional", "mixed", "virtual"})
        self.assertEqual(set(dict(fields_["cmc_center_level"].selection)), {"intermediate", "final"})
        self.assertEqual(set(dict(fields_["cmc_cost_destination"].selection)), {"product", "period"})

    def test_ac01_functional_final_period_is_a_period_center(self):
        """FS-0103 §8.2: COM functional, final, period cost -> the old «period centre» (no allocation type)."""
        com = self._center("COM", cmc_center_typology="functional", cmc_center_level="final", cmc_cost_destination="period")
        self.assertRecordValues(com, [{"cmc_center_type": False, "cmc_is_period": True}])

    def test_ac01_auxiliary_and_common_intermediate(self):
        """FS-0103 §8.2: MAN auxiliary -> auxiliary; SG common intermediate -> intermediate (no output unit needed)."""
        man = self._center("MAN", cmc_center_typology="auxiliary", cmc_center_level="intermediate",
                           cmc_output_driver_id=self.driver.id)
        sg = self._center("SG", cmc_center_typology="common", cmc_center_level="intermediate")
        self.assertRecordValues(man | sg, [
            {"cmc_center_type": "auxiliary", "cmc_is_period": False},
            {"cmc_center_type": "intermediate", "cmc_is_period": False},
        ])

    def test_old_writers_of_the_center_type_keep_working(self):
        """FS-0103 migration contract: a centre written with the old cmc_center_type only stays as it was."""
        old = self._center("OLD", cmc_center_type="final")
        self.assertRecordValues(old, [{"cmc_center_type": "final", "cmc_center_typology": False, "cmc_center_level": False}])

    # ---- AC-02 / AC-03 ----------------------------------------------------------------------------------------------

    def test_ac02_final_center_needs_product_or_period(self):
        """FS-0103 AC-02: COM functional, final, without product/period -> blocked."""
        with self.assertRaisesRegex(ValidationError, FINAL_NEEDS_DESTINATION), self.env.cr.savepoint():
            self._center("COM", cmc_center_typology="functional", cmc_center_level="final")
        self.assertFalse(self.Center.search([("code", "=", "COM"), ("company_id", "=", self.company.id)]))

    def test_rn100_typed_center_needs_a_level(self):
        """RN-100 / FS-0103 §5.1: «Livello» is mandatory for a typed centre, otherwise it gets no role and leaves the closing."""
        with self.assertRaisesRegex(ValidationError, r"Indicate whether the center is intermediate or final\."), self.env.cr.savepoint():
            self.env["account.analytic.account"].create({
                "name": "Canteen", "code": "MENSA", "plan_id": self.plan.id, "cmc_center_typology": "common",
            })
        self.assertFalse(self.env["account.analytic.account"].search([("code", "=", "MENSA")]))

    def test_ac02_intermediate_center_needs_no_destination(self):
        """FS-0103 §11: product/period is required only on final centres."""
        sg = self._center("SG", cmc_center_typology="common", cmc_center_level="intermediate")
        self.assertFalse(sg.cmc_cost_destination)

    def test_ac02_removing_the_destination_later_is_blocked(self):
        """FS-0103 AC-02: the rule holds on write too."""
        mon = self._mon()
        with self.assertRaisesRegex(ValidationError, FINAL_NEEDS_DESTINATION), self.env.cr.savepoint():
            mon.with_user(self.manager).write({"cmc_cost_destination": False})

    def test_ac03_auxiliary_center_needs_output_unit(self):
        """FS-0103 AC-03: MAN auxiliary without output unit -> blocked."""
        with self.assertRaisesRegex(ValidationError, OUTPUT_UNIT_NEEDED), self.env.cr.savepoint():
            self._center("MAN", cmc_center_typology="auxiliary", cmc_center_level="intermediate")

    def test_ac03_productive_center_needs_output_unit(self):
        """FS-0103 §11: productive or auxiliary -> output unit required."""
        with self.assertRaisesRegex(ValidationError, OUTPUT_UNIT_NEEDED), self.env.cr.savepoint():
            self._center("VER", cmc_center_typology="productive", cmc_center_level="final", cmc_cost_destination="product")

    def test_ac03_functional_center_needs_no_output_unit(self):
        """FS-0103 §5.1: the output unit is required only for productive and auxiliary centres."""
        amm = self._center("AMM", cmc_center_typology="functional", cmc_center_level="final", cmc_cost_destination="period")
        self.assertFalse(amm.cmc_output_driver_id)

    def test_output_driver_of_another_company_refused(self):
        """FS-0103 / DL-003: the output unit belongs to the company of the centre (check_company)."""
        other = self.env["res.company"].create({"name": "E1C other"})
        driver = self.env["cmc.cost.driver"].create({"name": "E1C foreign hours", "code": "E1CFOR", "company_id": other.id})
        with self.assertRaises(UserError):
            self._center("MAN", cmc_center_typology="auxiliary", cmc_center_level="intermediate", cmc_output_driver_id=driver.id)

    # ---- §11 code unique per company -----------------------------------------------------------------------------------

    def test_code_unique_per_company(self):
        """FS-0103 §11: «Il codice {codice} è già usato da un altro centro»."""
        self._mon()
        with self.assertRaisesRegex(ValidationError, r"The code MON is already used by another center\."), self.env.cr.savepoint():
            self._center("MON", cmc_center_typology="functional", cmc_center_level="final", cmc_cost_destination="period")

    def test_same_code_in_another_company_allowed(self):
        """FS-0103 §11: the code is unique per company."""
        self._mon()
        other = self.env["res.company"].create({"name": "E1C other code"})
        twin = self.Center.create({
            "name": "E1C other MON", "code": "MON", "plan_id": self.plan.id, "company_id": other.id,
            "cmc_center_typology": "functional", "cmc_center_level": "final", "cmc_cost_destination": "period",
        })
        self.assertTrue(twin)

    # ---- AC-07 validity -------------------------------------------------------------------------------------------------

    def test_ac07_validity_dates(self):
        """FS-0103 AC-07 / §5.1: «Valido dal / al»."""
        mag = self._center("MAG", cmc_center_typology="auxiliary", cmc_center_level="intermediate",
                           cmc_output_driver_id=self.driver.id, cmc_date_from=date(2024, 1, 1), cmc_date_to=OCT_END)
        self.assertRecordValues(mag, [{"cmc_date_from": date(2024, 1, 1), "cmc_date_to": OCT_END}])

    def test_ac07_end_before_start_refused(self):
        """FS-0103 AC-07: an end date before the start date is refused."""
        with self.assertRaisesRegex(ValidationError, r"The end date of the center cannot be before its start date\."), self.env.cr.savepoint():
            self._center("MAG", cmc_date_from=NOV, cmc_date_to=OCT_END)

    # ---- §11 delete guard -------------------------------------------------------------------------------------------------

    def test_center_with_movements_cannot_be_deleted(self):
        """FS-0103 §11: «Un centro con movimenti non si cancella, si chiude»."""
        mag = self._center("MAG", cmc_center_type="auxiliary")
        self._f201_cost(100.0, OCT_DAY, center=mag)
        with mute_logger("odoo.sql_db"), self.assertRaisesRegex(
            UserError, r"The center MAG has movements: set an end date instead of deleting it\."
        ):
            mag.with_user(self.manager).unlink()
        self.assertTrue(mag.exists())

    def test_center_without_movements_can_be_deleted(self):
        """FS-0103 §11: the guard concerns only centres with movements."""
        mag = self._center("MAG", cmc_center_type="auxiliary")
        mag.with_user(self.manager).unlink()
        self.assertFalse(mag.exists())

    # ---- AC-06 grouping ------------------------------------------------------------------------------------------------------

    def test_ac06_grouping_flag(self):
        """FS-0103 §5.1 «Raggruppamento»: an explicit summary-only centre, with no typology."""
        plant = self._center("PLANT", cmc_is_grouping=True)
        self.assertRecordValues(plant, [{"cmc_is_grouping": True, "cmc_center_type": False, "cmc_is_period": False}])


@tagged("post_install", "-at_install")
class TestE1CentersQualityCheck(F201Mixin, TransactionCase):
    """FS-0103 AC-07 / FS-0110 QC-13: a line dated after the end date of its centre is a blocking anomaly."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f201_setup("E1Q")

    def _center(self, code, **vals):
        return self.env["account.analytic.account"].create({
            "name": "E1Q %s" % code, "code": code, "plan_id": self.plan.id, "company_id": self.company.id,
            "cmc_center_type": "auxiliary", **vals,
        })

    def _qc13(self, month=NOV):
        period = self._f201_period(month)
        period.with_user(self.analyst).action_cmc_run_quality_checks()
        result = period.quality_result_ids.filtered(lambda r: r.code == "QC-13")
        self.assertEqual(len(result), 1, "one QC-13 result")
        return result

    def test_ac07_qc13_counts_lines_after_the_end_date(self):
        """FS-0103 AC-07: MAG closed on 15/11: the 400.00 of 20/11 are an anomaly, the 300.00 of 10/11 are not."""
        mag = self._center("MAG", cmc_date_to=NOV_15)
        self._f201_cost(300.0, NOV_10, center=mag)
        self._f201_cost(400.0, NOV_20, center=mag)
        self.assertRecordValues(self._qc13(), [{"state": "blocking", "amount": 400.0, "count": 1}])

    def test_ac07_qc13_line_on_the_end_date_is_fine(self):
        """FS-0103 AC-07: «dopo la data di fine»: the end date itself still receives costs."""
        mag = self._center("MAG", cmc_date_to=NOV_15)
        self._f201_cost(300.0, NOV_15, center=mag)
        self.assertEqual(self._qc13().state, "passed")

    def test_ac07_qc13_month_before_the_closure_passes(self):
        """FS-0103 AC-07 / I1: a centre closed in November does not touch October."""
        mag = self._center("MAG", cmc_date_to=NOV_15)
        self._f201_cost(300.0, OCT_DAY, center=mag)
        self.assertEqual(self._qc13(month=date(2026, 10, 1)).state, "passed")

    def test_ac06_qc13_counts_explicit_grouping_center(self):
        """FS-0103 AC-06: a grouping centre receives no cost, even without children yet."""
        plant = self.env["account.analytic.account"].create({
            "name": "E1Q PLANT", "code": "PLANT", "plan_id": self.plan.id, "company_id": self.company.id,
            "cmc_is_grouping": True,
        })
        self._f201_cost(250.0, NOV_DAY, center=plant)
        self.assertRecordValues(self._qc13(), [{"state": "blocking", "amount": 250.0}])

    def test_qc13_queries_do_not_grow_with_lines(self):
        """FS-0103 AC-07 cost of access: the dated closure is read per line in batch, not line by line (1 vs 31 lines)."""
        mag = self._center("MAG", cmc_date_to=NOV_15)
        self._f201_cost(400.0, NOV_20, center=mag)
        period = self._f201_period(NOV)
        Check = self.env["cmc.quality.check"]
        Check._cmc_qc_13(period)  # warm-up
        self.env.invalidate_all()
        with self._f201_capture_queries() as small:
            Check._cmc_qc_13(period)
        for index in range(30):
            self._f201_cost(10.0, NOV_20 if index % 2 else NOV_10, center=self._center("V%02d" % index, cmc_date_to=NOV_15))
        self.env.invalidate_all()
        with self._f201_capture_queries() as large:
            outcome = Check._cmc_qc_13(period)
        self.assertEqual(len(large), len(small), "QC-13 must not read the centres line by line")
        self.assertAlmostEqual(outcome["amount"], 550.0, places=2)
