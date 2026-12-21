"""FS-0101 RF-BAS-004 (DL-045) - controllability exceptions per responsibility center.

CONTRACT (docs/plans/2026-12-21-fase2-01-lotto-B.md §4.1)
- ``cmc.controllability.exception``: ``responsibility_id`` (required, cascade), ``element_id`` (required),
  ``controllable`` Boolean, ``company_id`` related stored; unique ``(responsibility_id, element_id)``.
- ``cmc.responsibility.center.controllability_exception_ids`` One2many.
- ``_cmc_responsibility_summary`` decides controllable / not per responsibility center: its exception if any,
  else ``element.cmc_controllable``; a line without nature is not controllable. One more ``_read_group`` only.
- ACL: Analyst read, Controller full, responsible read (§5.1).

Numbers of the spec: «Affitto capannone» 10,000.00 on SG in October 2026, RESP-AMM (AC-07); «Materiali di consumo»
non-controllable by default, exception controllable on «Produzione» (AC-08): 1,000.00 on MON (Produzione) and
1,000.00 on SG (RESP-AMM).
"""

from datetime import date

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from .f2_01_common import OCT_DAY, F201Mixin

OCT_SPAN = (date(2026, 10, 1), date(2026, 10, 31))


@tagged("post_install", "-at_install")
class TestF201bControllability(F201Mixin, TransactionCase):
    """AC-07 / AC-08: the same nature can be controllable for one manager and not for another."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f201_setup("CTL")
        Center = cls.env["account.analytic.account"]
        cls.mon = cls.center
        cls.sg = Center.create(
            {"name": "F201 CTL SG", "plan_id": cls.plan.id, "cmc_center_type": "final", "company_id": cls.company.id}
        )
        Element = cls.env["cmc.cost.element"]
        cls.rent = Element.create({
            "name": "Affitto capannone", "code": "F2B.RENT", "company_id": cls.company.id,
            "cmc_controllable": False, "cmc_avoidable": False, "cmc_commitment": "committed",
        })
        cls.consumables = Element.create(
            {"name": "Materiali di consumo", "code": "F2B.CONS", "company_id": cls.company.id, "cmc_controllable": False}
        )
        common = {"company_id": cls.company.id, "company_ids": [(6, 0, cls.company.ids)]}
        cls.amm_owner = new_test_user(
            cls.env, login="f201_ctl_amm_owner", name="F201 CTL RESP-AMM owner",
            groups="base.group_user,cmc_base.group_cmc_responsible", **common,
        )
        cls.prod_owner = new_test_user(
            cls.env, login="f201_ctl_prod_owner", name="F201 CTL Produzione owner",
            groups="base.group_user,cmc_base.group_cmc_responsible", **common,
        )
        Resp = cls.env["cmc.responsibility.center"]
        cls.resp_amm = Resp.create({
            "name": "RESP-AMM", "company_id": cls.company.id, "owner_id": cls.amm_owner.id,
            "center_ids": [(6, 0, cls.sg.ids)],
        })
        cls.resp_prod = Resp.create({
            "name": "Produzione", "company_id": cls.company.id, "owner_id": cls.prod_owner.id,
            "center_ids": [(6, 0, cls.mon.ids)],
        })
        # a second responsibility center of the same owner: an exception of «Produzione» must not leak there (DL-045).
        # FS-0103 AC-08 (lot E1): a cost center belongs to one responsibility center at a date, so «Stabilimento» no
        # longer shares MON: it gets its own center VER with the same 1,000.00 of consumables
        cls.ver = Center.create(
            {"name": "F201 CTL VER", "plan_id": cls.plan.id, "company_id": cls.company.id, "cmc_center_type": "final"}
        )
        cls.resp_plant = Resp.create({
            "name": "Stabilimento", "company_id": cls.company.id, "owner_id": cls.prod_owner.id,
            "center_ids": [(6, 0, cls.ver.ids)],
        })
        cls._f201_cost(1000.00, OCT_DAY, center=cls.ver, cmc_cost_element_id=cls.consumables.id)
        cls._f201_cost(10000.00, OCT_DAY, center=cls.sg, cmc_cost_element_id=cls.rent.id)
        cls._f201_cost(1000.00, OCT_DAY, center=cls.mon, cmc_cost_element_id=cls.consumables.id)
        cls._f201_cost(1000.00, OCT_DAY, center=cls.sg, cmc_cost_element_id=cls.consumables.id)

    def _exception(self, resp, element, controllable=True, user=None):
        return self.env["cmc.controllability.exception"].with_user(user or self.manager).create(
            {"responsibility_id": resp.id, "element_id": element.id, "controllable": controllable}
        )

    def _summary(self, resp, user):
        return resp.with_user(user)._cmc_responsibility_summary(*OCT_SPAN)[resp.id]

    # ---- AC-07 ---------------------------------------------------------------------------------

    def test_ac07_rent_not_controllable_for_resp_amm(self):
        # FS-0101 AC-07: the owner of RESP-AMM sees the 10,000.00 of rent among the non-controllable costs
        summary = self._summary(self.resp_amm, self.amm_owner)
        self.assertAlmostEqual(summary["non_controllable_cost"], 11000.00, places=2)  # rent + consumables on SG
        self.assertAlmostEqual(summary["controllable_cost"], 0.0, places=2)
        # the exception model is part of AC-07's «senza eccezioni»: RESP-AMM has none
        self.assertFalse(self.resp_amm.controllability_exception_ids)

    # ---- AC-08 ---------------------------------------------------------------------------------

    def test_ac08_exception_controllable_in_produzione(self):
        # FS-0101 AC-08: consumables controllable for the centers of «Produzione»
        self._exception(self.resp_prod, self.consumables, controllable=True)
        summary = self._summary(self.resp_prod, self.prod_owner)
        self.assertAlmostEqual(summary["controllable_cost"], 1000.00, places=2)
        self.assertAlmostEqual(summary["non_controllable_cost"], 0.0, places=2)

    def test_ac08_exception_does_not_reach_other_responsibility_centers(self):
        # FS-0101 AC-08: «per tutti gli altri centri restano non controllabili», even for the same owner
        self._exception(self.resp_prod, self.consumables, controllable=True)
        amm = self._summary(self.resp_amm, self.amm_owner)
        self.assertAlmostEqual(amm["controllable_cost"], 0.0, places=2)
        self.assertAlmostEqual(amm["non_controllable_cost"], 11000.00, places=2)
        plant = self._summary(self.resp_plant, self.prod_owner)
        self.assertAlmostEqual(plant["controllable_cost"], 0.0, places=2)
        self.assertAlmostEqual(plant["non_controllable_cost"], 1000.00, places=2)

    def test_exception_can_make_a_nature_not_controllable(self):
        # RF-BAS-004: the exception overrides the default both ways
        self.consumables.cmc_controllable = True
        self._exception(self.resp_prod, self.consumables, controllable=False)
        prod = self._summary(self.resp_prod, self.prod_owner)
        self.assertAlmostEqual(prod["non_controllable_cost"], 1000.00, places=2)
        plant = self._summary(self.resp_plant, self.prod_owner)
        self.assertAlmostEqual(plant["controllable_cost"], 1000.00, places=2)

    def test_exception_listed_on_the_responsibility_center(self):
        # §5.3: «scheda Controllabilità» of the responsibility center; company follows the center
        exception = self._exception(self.resp_prod, self.consumables)
        self.assertEqual(self.resp_prod.controllability_exception_ids, exception)
        self.assertEqual(exception.company_id, self.company)

    def test_one_exception_per_nature_and_center(self):
        # §4.1: unique (responsibility center, nature)
        self._exception(self.resp_prod, self.consumables)
        # a UniqueIndex (IntegrityError) or a Python constraint (ValidationError): both are a refusal
        with mute_logger("odoo.sql_db"), self.assertRaises(Exception), self.cr.savepoint():
            self._exception(self.resp_prod, self.consumables, controllable=False)
            self.env.flush_all()

    # ---- rights (DL-047) ----------------------------------------------------------------------

    def test_analyst_cannot_write_exceptions(self):
        # DL-047: controllability exceptions are the Controller's
        with self.assertRaises(AccessError):
            self._exception(self.resp_prod, self.consumables, user=self.analyst)

    def test_analyst_and_responsible_read_exceptions(self):
        # §5.1: Analyst and responsible read the exceptions behind their reports
        exception = self._exception(self.resp_prod, self.consumables)
        self.assertTrue(exception.with_user(self.analyst).controllable)
        self.assertTrue(exception.with_user(self.prod_owner).controllable)
        with self.assertRaises(UserError):
            exception.with_user(self.prod_owner).write({"controllable": False})

    # ---- cost of access --------------------------------------------------------------------------

    def test_summary_queries_do_not_grow_with_natures_and_exceptions(self):
        # §4.1 «stesso numero di letture + 1 _read_group»: 2 natures vs 22 natures each with an exception
        self._exception(self.resp_prod, self.consumables)
        # warm-up: the first call of the user pays once its groups, access rights and record rules (ormcache); the
        # comparison is about volume, so both measures start from the same warm cache
        self.resp_prod.with_user(self.prod_owner)._cmc_responsibility_summary(*OCT_SPAN)
        self.env.invalidate_all()
        with self._f201_capture_queries() as small:
            self.resp_prod.with_user(self.prod_owner)._cmc_responsibility_summary(*OCT_SPAN)
        Element = self.env["cmc.cost.element"]
        for index in range(20):
            element = Element.create({"name": "F2B vol %s" % index, "code": "F2B.VOL.%02d" % index, "company_id": self.company.id})
            self._f201_cost(10.0 + index, OCT_DAY, center=self.mon, cmc_cost_element_id=element.id)
            self._exception(self.resp_prod, element, controllable=bool(index % 2))
        self.env.invalidate_all()
        with self._f201_capture_queries() as large:
            summary = self.resp_prod.with_user(self.prod_owner)._cmc_responsibility_summary(*OCT_SPAN)
        self.assertEqual(len(large), len(small), "the summary must read the exceptions in one batch")
        self.assertGreater(summary[self.resp_prod.id]["controllable_cost"], 1000.00)
