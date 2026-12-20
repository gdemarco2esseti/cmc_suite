"""FS-0508 acceptance (E7, Fase 1 «numeri giusti»): material mix / yield only inside a homogeneous group.

Source: docs/specifiche-2026-12/05_standard_budget_scostamenti.md, FS-0508 §7.1 row 5 (Vernice V20) and AC-03;
gap_05 RF-STD-007 «somma quantità di componenti con unità di misura diverse e su tutti i componenti».

CONTRACT (binding for the developer; amends common.py §5 "mix_variance / yield_variance over the material lines
of the MO")
- The mix group of an MO = its material lines whose component UoM shares a reference with the others (same
  ``uom.uom`` family, ``_has_common_reference``); quantities are converted to ONE UoM of the group before the
  shares m_i = Qs_i / sum Qs and the totals sum Qa are taken; mix_i = (m_i x sum Qa - Qa_i) x Ps_i, yield_i =
  (Qs_i - m_i x sum Qa) x Ps_i, both in currency (prices per component UoM, quantities converted back).
- A material line whose UoM cannot be converted into the group (e.g. Units next to kg) is OUT of the mix:
  mix_variance 0, and the run ``compute_warning`` names the component. Price and quantity variances are
  unchanged (price + quantity = total still holds on every line).
Sign as everywhere (AD-112): natural, positive = favourable; the manual's «S» (sfavorevole) is negative here.

Oracle V20 (paint, standard 60 % resin M2 at 4,00 EUR/kg + 40 % pigment M3 at 9,00 EUR/kg, yield 90 %):
  900 kg produced -> Qs M2 600 kg, M3 400 kg; actual M2 550 kg at 4,10 (2.255), M3 500 kg at 8,80 (4.400).
  price: M2 -55, M3 +100 -> +45 (45 F); mix: M2 (0,6 x 1.050 - 550) x 4 = +320 (F), M3 (0,4 x 1.050 - 500) x 9 =
  -720 (S) -> -400 (400 S); yield: (1.000 - 1.050) x 6,00 = -300 (300 S) = M2 -120 + M3 -180;
  total actual 6.655 - standard 6.000 = -655 (655 S).
Variants: + a lid L1 in Units (1 per 10 kg: Qs 90, actual 95 at 0,50) -> M2/M3 unchanged, L1 mix 0 + warning;
  M3 bought in grams (400.000 g std at 0,009 EUR/g) -> converted: same mix / yield as the kg case.
"""

from odoo import Command
from odoo.tests.common import tagged

from .common import StdCase


@tagged("post_install", "-at_install")
class TestAccFs0508MixYield(StdCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.kg = cls.env.ref("uom.product_uom_kgm")
        cls.gram = cls.env.ref("uom.product_uom_gram")
        cls.unit = cls.env.ref("uom.product_uom_unit")
        cls.v20 = cls._uom_product("ACC V20 paint", cls.kg)
        cls.m2 = cls._uom_product("ACC M2 resin", cls.kg, 4.10)
        cls.m3 = cls._uom_product("ACC M3 pigment", cls.kg, 8.80)
        cls.m3_g = cls._uom_product("ACC M3 pigment (g)", cls.gram, 0.01)  # actual price irrelevant: only mix / yield read
        cls.lid = cls._uom_product("ACC L1 lid", cls.unit, 0.50)

    @classmethod
    def _uom_product(cls, name, uom, price=0.0):
        product = cls.env["product.product"].create({"name": name, "is_storable": True, "categ_id": cls.categ.id, "uom_id": uom.id})
        if price:
            product.with_company(cls.company).standard_price = price
        return product

    def _v20(self, pigment=None, lid=False):
        """BoM of 900 kg V20 (yield 90 %: 1.000 kg of mix in), the done MO through the real cmc_mrp path, the approved version."""
        pigment = pigment or self.m3
        factor = 1000.0 if pigment == self.m3_g else 1.0
        components = [(self.m2, 600.0), (pigment, 400.0 * factor)] + ([(self.lid, 90.0)] if lid else [])
        bom = self.env["mrp.bom"].create({
            "product_tmpl_id": self.v20.product_tmpl_id.id, "product_qty": 900.0, "type": "normal", "company_id": self.company.id,
            "bom_line_ids": [Command.create({"product_id": comp.id, "product_qty": qty}) for comp, qty in components],
        })
        consumption = {self.m2: 550.0, pigment: 500.0 * factor, **({self.lid: 95.0} if lid else {})}
        mo = self._done_mo(self.v20, bom, 900.0, consumption)
        prices = {self.m2: 4.0, pigment: 9.0 / factor, **({self.lid: 0.50} if lid else {})}
        version = self._std_version(products=self.v20, prices=prices)
        return mo, self._run(version)

    def _material(self, run, mo, component):
        line = self._vline(run, mo, "material", component=component)
        self.assertEqual(len(line), 1, "one material line of %s" % component.name)
        return line

    def test_fs0508_ac03_v20_mix_and_yield(self):
        # FS-0508 AC-03 (green today, the oracle of the homogeneous case): price 45 F, mix 400 S (M2 320 F, M3 720 S),
        # yield 300 S, total 655 S
        mo, run = self._v20()
        m2, m3 = self._material(run, mo, self.m2), self._material(run, mo, self.m3)
        self.assertAlmostEqual(m2.price_variance + m3.price_variance, 45.0, places=2)
        self.assertAlmostEqual(m2.mix_variance, 320.0, places=2)
        self.assertAlmostEqual(m3.mix_variance, -720.0, places=2)
        self.assertAlmostEqual(m2.yield_variance + m3.yield_variance, -300.0, places=2)
        self.assertAlmostEqual(m2.total_variance + m3.total_variance, -655.0, places=2)

    def test_fs0508_ac03_component_in_units_stays_out_of_the_mix(self):
        # FS-0508 AC-03 + RF-STD-007 / gap_05: a lid in Units is not substitutable with kg: the V20 mix stays
        # 320 F / 720 S and yield 300 S (today the 90 + 95 pieces enter sum Qs / sum Qa and move every share)
        mo, run = self._v20(lid=True)
        m2, m3, lid = (self._material(run, mo, product) for product in (self.m2, self.m3, self.lid))
        self.assertAlmostEqual(m2.mix_variance, 320.0, places=2)
        self.assertAlmostEqual(m3.mix_variance, -720.0, places=2)
        self.assertAlmostEqual(m2.yield_variance + m3.yield_variance, -300.0, places=2)
        self.assertAlmostEqual(m2.total_variance + m3.total_variance, -655.0, places=2)

    def test_fs0508_incompatible_uom_mix_zero_and_warning(self):
        # gap_05 / plan E7: a component whose UoM cannot be converted has mix 0 and the run says so, naming it;
        # its price and quantity variances stay (5 extra lids x 0,50 = -2,50 usage)
        mo, run = self._v20(lid=True)
        lid = self._material(run, mo, self.lid)
        self.assertAlmostEqual(lid.mix_variance, 0.0, places=2)
        self.assertAlmostEqual(lid.quantity_variance, -2.5, places=2)
        self.assertAlmostEqual(lid.price_variance + lid.quantity_variance, lid.total_variance, places=2)
        self.assertIn(self.lid.name, run.compute_warning or "")

    def test_fs0508_quantities_converted_to_one_uom(self):
        # plan E7 «quantità convertite nella stessa UoM»: M3 kept in grams (400.000 g std, 500.000 g used) gives the
        # same mix / yield as in kg (today 600 kg + 400.000 g are summed as 400.600 «units»)
        mo, run = self._v20(pigment=self.m3_g)
        m2, m3 = self._material(run, mo, self.m2), self._material(run, mo, self.m3_g)
        self.assertAlmostEqual(m2.mix_variance, 320.0, places=2)
        self.assertAlmostEqual(m3.mix_variance, -720.0, places=2)
        self.assertAlmostEqual(m2.yield_variance + m3.yield_variance, -300.0, places=2)
        for line in m2 | m3:
            self.assertAlmostEqual(line.mix_variance + line.yield_variance, line.quantity_variance, places=2)
