"""FS-0111 US-01 / §3 «Resp. centro vede ... KPI dei propri centri» - DL-119 deferred to lot D2: the KPI rules follow
the D1 perimeter.

Rules today (D1): ``cmc_kpi.cmc_kpi_responsible_rule`` and ``cmc_kpi.cmc_kpi_value_responsible_rule`` =
``responsibility_id.owner_id``. D2: also a KPI whose ``center_id`` is in ``user.cmc_perimeter_center_ids`` (and its
values, through ``kpi_id.center_id``); a KPI of a responsibility center without center stays with its owner. A direct
access to the KPI of another center says "You have no access to the data of center VER" (DL-116).

Fixture: the D1 fixture of ``cmc_base`` plus three KPIs of «F2KK Alfa Meccanica» on one statistical measure: one on
MON, one on VER, one on the area RESP-PROD without center; an October run computed by the Analyst.
"""

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_base.tests.f2_01k_common import CENTER_MSG, MANAGER_FIELD, OCT_FROM, F201kMixin


@tagged("post_install", "-at_install")
class TestF201lOwnerRulesKpi(F201kMixin, TransactionCase):
    """DL-119: the center manager sees the KPIs of his center and their values."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f2k_setup("F2KK")
        cls.units = cls.env["cmc.cost.driver"].create(
            {"name": "F2KK units", "code": "F2KKU", "company_id": cls.company.id, "measure_kind": "statistical"}
        )
        cls.env["cmc.measure.quantity"].create(
            {"driver_id": cls.units.id, "date": OCT_FROM, "quantity": 100.0, "company_id": cls.company.id, "center_id": cls.mon.id}
        )
        Kpi = cls.env["cmc.kpi"]
        common = {"source_type": "measure", "driver_id": cls.units.id, "company_id": cls.company.id}
        cls.kpi_mon = Kpi.create({**common, "name": "F2KK output MON", "code": "f2kk_mon", "center_id": cls.mon.id})
        cls.kpi_ver = Kpi.create({**common, "name": "F2KK output VER", "code": "f2kk_ver", "center_id": cls.ver.id})
        cls.kpi_area = Kpi.create({**common, "name": "F2KK output area", "code": "f2kk_area", "responsibility_id": cls.resp_prod.id})
        cls.kpis = cls.kpi_mon | cls.kpi_ver | cls.kpi_area
        cls.kpi_run = cls.env["cmc.kpi.run"].with_user(cls.analyst).create({
            "name": "F2KK October", "company_id": cls.company.id, "date_from": OCT_FROM, "date_to": OCT_FROM,
            "kpi_ids": [Command.set(cls.kpis.ids)],
        })
        cls.kpi_run.with_user(cls.analyst).action_compute()

    def _kpis(self, user):
        self.env.invalidate_all()
        return self.env["cmc.kpi"].with_user(user).search([("id", "in", self.kpis.ids)])

    def _values(self, user):
        self.env.invalidate_all()
        return self.env["cmc.kpi.value"].with_user(user).search([("run_id", "=", self.kpi_run.id)])

    def test_center_manager_sees_the_kpi_of_his_center(self):
        # §3 / DL-119: M. Bianchi, manager of MON without a responsibility center, sees the KPI of MON
        self._f2k_require(MANAGER_FIELD)
        self.assertEqual(self._kpis(self.bianchi), self.kpi_mon)

    def test_center_manager_cannot_open_the_kpi_of_another_center(self):
        # AC-03 on the KPI: the KPI of VER is refused with the code of the center (DL-116)
        self._f2k_require(MANAGER_FIELD)
        self.env.invalidate_all()
        with self.assertRaisesRegex(AccessError, CENTER_MSG % "VER"):
            self.kpi_ver.with_user(self.bianchi).read(["name"])

    def test_center_manager_sees_the_kpi_values_of_his_center(self):
        # §3 / DL-119: the measured values follow the KPI - Bianchi reads the October value of MON
        self._f2k_require(MANAGER_FIELD)
        self.assertEqual(self.kpi_run.value_ids.kpi_id, self.kpis, "precondition: one value per KPI")
        self.assertEqual(self._values(self.bianchi).kpi_id, self.kpi_mon)

    def test_center_manager_does_not_see_the_kpi_values_of_another_center(self):
        # AC-03 on the values: the October value of VER is hidden from Bianchi (guard)
        ver_value = self.kpi_run.value_ids.filtered(lambda value: value.kpi_id == self.kpi_ver)
        self.assertTrue(ver_value, "precondition: VER has a value")
        self.env.invalidate_all()
        with self.assertRaises(AccessError):
            ver_value.with_user(self.bianchi).read(["value"])

    def test_area_kpi_stays_with_the_area_owner(self):
        # DL-119: the KPI of RESP-PROD without center belongs to its owner Gialli, who also sees his four centers' KPIs
        self._f2k_require(MANAGER_FIELD)
        self.assertEqual(self._kpis(self.gialli), self.kpis)
        self.assertNotIn(self.kpi_area, self._kpis(self.bianchi))
