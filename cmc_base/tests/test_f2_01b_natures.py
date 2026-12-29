"""FS-0101 RF-BAS-001/003/005/006 (DL-043, DL-044) - cost and revenue natures on ``cmc.cost.element``.

CONTRACT (docs/plans/2026-12-21-fase2-01-lotto-B.md §4.1)
- New fields: ``parent_id`` (two levels), ``child_ids``, ``cmc_nature_type`` cost/revenue (default cost),
  ``cmc_economic_class`` (9 classes), ``cmc_default_directness``, ``cmc_default_traceability``,
  ``cmc_in_prime_cost``, ``cmc_in_industrial_cost``, ``cmc_in_full_cost``, ``cmc_in_economic_cost``,
  ``cmc_cost_timing`` product/period, ``cmc_industrial_period_confirmed``.
- ``_check_code_unique``: "The code %(code)s is already used in this company" (AC-01).
- ``_check_parent_level``: "A sub-nature can only hang from a first-level nature."
- create/write: figurative -> economic-technical only, period cost (AC-02); revenue -> no cost configuration.
- ``_check_period_industrial``: "A period nature does not value inventories: check that it must enter the industrial
  cost, then confirm it." unless ``cmc_industrial_period_confirmed`` (AC-09).
- ``action_load_starter_plan()``: Controller only, ~25 natures on the 9 classes for env.company, idempotent.

Actors: the Controller (``group_cmc_manager``) of a dedicated company writes natures; the Analyst
(``group_cmc_user``) is refused the starter plan (DL-047).
"""

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, tagged

from .f2_01_common import F201Mixin

DUPLICATE = r"The code N\.MAT\.01 is already used in this company"
SUB_LEVEL = r"A sub-nature can only hang from a first-level nature\."
PERIOD_INDUSTRIAL = (
    r"A period nature does not value inventories: check that it must enter the industrial cost, then confirm it\."
)
CLASSES = {
    "materials", "personnel", "services", "third_party_assets", "depreciation", "other_charges", "figurative",
    "core_revenue", "other_revenue",
}
CONFIGURATIONS = ("cmc_in_prime_cost", "cmc_in_industrial_cost", "cmc_in_full_cost", "cmc_in_economic_cost")


@tagged("post_install", "-at_install")
class TestF201bNatures(F201Mixin, TransactionCase):
    """FS-0101: one place where the Controller says «what» every cost is."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f201_setup("NAT")

    def _nature(self, user=None, **vals):
        values = {"name": "F2B nature", "code": "F2B.NAT", "cmc_economic_class": "materials", **vals}
        return self.env["cmc.cost.element"].with_user(user or self.manager).create(values)

    # ---- selections of the contract ------------------------------------------------------------

    def test_nature_selections(self):
        # RF-BAS-001: cost/revenue, the nine economic classes, product/period, direct/indirect, special/common
        Element = self.env["cmc.cost.element"]
        self.assertEqual(set(dict(Element._fields["cmc_nature_type"].selection)), {"cost", "revenue"})
        self.assertEqual(set(dict(Element._fields["cmc_economic_class"].selection)), CLASSES)
        self.assertEqual(set(dict(Element._fields["cmc_cost_timing"].selection)), {"product", "period"})
        self.assertEqual(set(dict(Element._fields["cmc_default_directness"].selection)), {"direct", "indirect"})
        self.assertEqual(set(dict(Element._fields["cmc_default_traceability"].selection)), {"special", "common"})

    def test_nature_type_defaults_to_cost(self):
        # RF-BAS-001: a nature is a cost unless the Controller says revenue
        nature = self._nature()
        self.assertEqual(nature.cmc_nature_type, "cost")

    # ---- AC-01 unique code ---------------------------------------------------------------------

    def test_ac01_duplicate_code_in_company_refused(self):
        # FS-0101 AC-01: a second N.MAT.01 in Alfa Meccanica -> «Il codice N.MAT.01 è già usato in questa azienda»
        self._nature(code="N.MAT.01", name="Materie prime dirette")
        with self.assertRaisesRegex(ValidationError, DUPLICATE):
            self._nature(code="N.MAT.01", name="Materie prime bis")

    def test_ac01_same_code_in_another_company_allowed(self):
        # FS-0101 §5.1: the code is unique per company, not across the group
        self._nature(code="N.MAT.01", name="Materie prime dirette")
        other = self.env["res.company"].create({"name": "F201 NAT other"})
        twin = self.env["cmc.cost.element"].create(
            {"name": "Materie prime dirette", "code": "N.MAT.01", "company_id": other.id, "cmc_economic_class": "materials"}
        )
        self.assertEqual(twin.company_id, other)

    # ---- hierarchy -------------------------------------------------------------------------------

    def test_two_level_hierarchy(self):
        # RF-BAS-001: «Materie» (class) -> «Materie prime dirette» (sub-nature)
        parent = self._nature(code="N.MAT", name="Materie")
        child = self._nature(code="N.MAT.01", name="Materie prime dirette", parent_id=parent.id)
        self.assertEqual(parent.child_ids, child)

    def test_third_level_refused(self):
        # RF-BAS-001: two levels only
        parent = self._nature(code="N.MAT", name="Materie")
        child = self._nature(code="N.MAT.01", name="Materie prime dirette", parent_id=parent.id)
        with self.assertRaisesRegex(ValidationError, SUB_LEVEL):
            self._nature(code="N.MAT.01.A", name="Acciaio", parent_id=child.id)

    # ---- AC-02 figurative ----------------------------------------------------------------------

    def test_ac02_figurative_only_economic_technical_period(self):
        # FS-0101 AC-02: «Interessi sul capitale proprio», figurative -> only Economic-technical, Period cost
        nature = self._nature(
            code="N.FIG.01", name="Interessi sul capitale proprio", cmc_kind="figurative", cmc_economic_class="figurative",
            cmc_in_prime_cost=True, cmc_in_industrial_cost=True, cmc_in_full_cost=True, cmc_in_economic_cost=False,
            cmc_cost_timing="product",
        )
        self.assertRecordValues(nature, [{
            "cmc_in_prime_cost": False, "cmc_in_industrial_cost": False, "cmc_in_full_cost": False,
            "cmc_in_economic_cost": True, "cmc_cost_timing": "period",
        }])

    def test_ac02_figurative_forced_on_write(self):
        # FS-0101 AC-02: turning a real nature into a figurative one normalises its configurations too
        nature = self._nature(
            code="N.FIG.02", cmc_in_prime_cost=True, cmc_in_industrial_cost=True, cmc_in_full_cost=True,
            cmc_in_economic_cost=True, cmc_cost_timing="product",
        )
        nature.with_user(self.manager).write({"cmc_kind": "figurative"})
        self.assertRecordValues(nature, [{
            "cmc_in_prime_cost": False, "cmc_in_industrial_cost": False, "cmc_in_full_cost": False,
            "cmc_in_economic_cost": True, "cmc_cost_timing": "period",
        }])
        nature.with_user(self.manager).write({"cmc_in_full_cost": True})
        self.assertFalse(nature.cmc_in_full_cost, "a figurative nature cannot be put back in the full cost")

    # ---- revenue -----------------------------------------------------------------------------------

    def test_revenue_nature_has_no_cost_configuration(self):
        # FS-0101 §7.2: cost configurations do not apply to revenues
        nature = self._nature(
            code="N.RIC.01", name="Ricavi caratteristici", cmc_nature_type="revenue", cmc_economic_class="core_revenue",
            cmc_in_prime_cost=True, cmc_in_industrial_cost=True, cmc_in_full_cost=True, cmc_in_economic_cost=True,
            cmc_cost_timing="product",
        )
        self.assertRecordValues(nature, [{
            "cmc_in_prime_cost": False, "cmc_in_industrial_cost": False, "cmc_in_full_cost": False,
            "cmc_in_economic_cost": False, "cmc_cost_timing": False,
        }])

    # ---- AC-09 period nature in the industrial cost -----------------------------------------------

    def test_ac09_period_nature_into_industrial_needs_confirmation(self):
        # FS-0101 AC-09: «Provvigioni agenti», full + economic, period: adding Industrial without confirming is refused
        nature = self._nature(
            code="N.COM.01", name="Provvigioni agenti", cmc_economic_class="services",
            cmc_in_full_cost=True, cmc_in_economic_cost=True, cmc_cost_timing="period",
        )
        with self.assertRaisesRegex(ValidationError, PERIOD_INDUSTRIAL):
            nature.with_user(self.manager).write({"cmc_in_industrial_cost": True})

    def test_ac09_period_nature_into_industrial_with_confirmation(self):
        # FS-0101 AC-09: «il salvataggio è consentito solo dopo conferma esplicita»
        nature = self._nature(
            code="N.COM.01", name="Provvigioni agenti", cmc_economic_class="services",
            cmc_in_full_cost=True, cmc_in_economic_cost=True, cmc_cost_timing="period",
        )
        nature.with_user(self.manager).write({"cmc_in_industrial_cost": True, "cmc_industrial_period_confirmed": True})
        self.assertRecordValues(nature, [{"cmc_in_industrial_cost": True, "cmc_cost_timing": "period"}])

    def test_ac09_product_nature_into_industrial_free(self):
        # FS-0101 AC-09: the warning is for period natures only
        nature = self._nature(code="N.MAT.01", cmc_cost_timing="product", cmc_in_industrial_cost=True)
        self.assertTrue(nature.cmc_in_industrial_cost)

    # ---- starter plan (DL-043) ---------------------------------------------------------------------

    def test_starter_plan_loaded_by_controller(self):
        # FS-0101 §6 / DL-043: about 25 natures on the 9 classes, for the active company only
        Element = self.env["cmc.cost.element"].with_user(self.manager)
        Element.action_load_starter_plan()
        plan = Element.search([("company_id", "=", self.company.id), ("code", "=like", "N.%")])
        self.assertGreaterEqual(len(plan), 20)
        self.assertLessEqual(len(plan), 30)
        self.assertEqual(set(plan.mapped("cmc_economic_class")), CLASSES)
        self.assertEqual(len(set(plan.mapped("code"))), len(plan), "codes are the idempotency key")
        self.assertTrue(all(plan.mapped("cmc_default_directness")), "the form makes the default directness mandatory")
        figurative = plan.filtered(lambda n: n.cmc_economic_class == "figurative")
        self.assertTrue(figurative and all(n.cmc_kind == "figurative" for n in figurative))
        revenue = plan.filtered(lambda n: n.cmc_economic_class in ("core_revenue", "other_revenue"))
        self.assertTrue(revenue and all(n.cmc_nature_type == "revenue" for n in revenue))

    def test_starter_plan_idempotent(self):
        # DL-043: pressing the button twice creates nothing new
        Element = self.env["cmc.cost.element"].with_user(self.manager)
        Element.action_load_starter_plan()
        count = Element.search_count([("company_id", "=", self.company.id)])
        Element.action_load_starter_plan()
        self.assertEqual(Element.search_count([("company_id", "=", self.company.id)]), count)

    def test_starter_plan_refused_to_analyst(self):
        # DL-047: natures are the Controller's
        with self.assertRaises(AccessError):
            self.env["cmc.cost.element"].with_user(self.analyst).action_load_starter_plan()
