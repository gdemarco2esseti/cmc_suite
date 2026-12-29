"""Guide case «Meccanica Esempio S.r.l.», January 2027, down to the products (spec 02, FS-0206..0208): machine and labour hours,
direct costs, revenue, commercial and administrative centers, figurative costs. A plain mixin: no test methods here."""

from datetime import date

from odoo.tests.common import TransactionCase, new_test_user

from odoo.addons.cmc_base.tests.meccanica_common import DAY27, JAN27, MeccanicaMixin

JANUARY = date(2027, 1, 1)


class SheetCommon(MeccanicaMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company, cls.plan, cls.centers = cls._meccanica_setup("SHEET")
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))
        cls.env.user.company_ids += cls.company
        for code, center in cls.centers.items():
            center.code = code
        cls.tag, cls.mon = cls.centers["TAG"], cls.centers["MON"]
        cls.users = {
            name: new_test_user(
                cls.env, "sheet_%s" % name, "base.group_user,cmc_base.group_cmc_%s" % group, company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)])
            for name, group in (("controller", "manager"), ("analyst", "user"), ("direction", "direction"), ("tag", "responsible"))
        }
        cls.tag.cmc_manager_id = cls.users["tag"]
        cls.elements = {
            code: cls.env["cmc.cost.element"].create({"name": "SHEET %s" % code, "code": "SH%s" % code[:3].upper(), "company_id": cls.company.id, "cmc_economic_class": kind})
            for code, kind in (("materials", "materials"), ("labour", "personnel"))
        }
        cls.p1, cls.p2 = cls.env["product.product"].create([{"name": "P1", "company_id": cls.company.id}, {"name": "P2", "company_id": cls.company.id}])
        cls.objects = {product: cls._object(product) for product in (cls.p1, cls.p2)}
        for product, materials, labour in ((cls.p1, 24000, 25000), (cls.p2, 30000, 30000)):
            cls._direct(product, cls.tag, materials, "materials")
            cls._direct(product, cls.mon, labour, "labour")
        cls.measures = {
            code: cls.env["cmc.cost.driver"].create({"name": name, "code": "SH_%s" % code, "company_id": cls.company.id, "measure_kind": "statistical"})
            for code, name in (("MACHINE", "machine hours"), ("LABOUR", "labour hours"), ("PRODUCED", "produced"), ("SOLD", "sold"), ("ASSEMBLY", "assembly hours"))
        }
        for product, machine, labour, produced, sold in ((cls.p1, 800, 1000, 2000, 1800), (cls.p2, 600, 1200, 1000, 1000)):
            cls._measure("MACHINE", machine, cls.tag, product)
            cls._measure("LABOUR", labour, cls.mon, product)
            cls._measure("PRODUCED", produced, None, product)
            cls._measure("SOLD", sold, None, product)
        cls.pools = {"TAG": cls._pool("Cutting", cls.tag, "MACHINE"), "MON": cls._pool("Assembly", cls.mon, "LABOUR")}
        cls.capacity = {
            "TAG": cls._capacity(cls.tag, "MACHINE", 2000, 1600, 1500, 1400), "MON": cls._capacity(cls.mon, "LABOUR", 3000, 2400, 2300, 2200),
        }

    @classmethod
    def _object(cls, product):
        return cls.env["cmc.cost.object"]._cmc_ensure_objects(product, cls.company, "product")

    @classmethod
    def _direct(cls, product, center, amount, element, day=DAY27):
        return cls._mec_cost(
            center, amount, "variable", cmc_directness="direct", cmc_cost_object_id=cls.objects[product].id, cmc_cost_element_id=cls.elements[element].id, date=day)

    @classmethod
    def _measure(cls, code, quantity, center=None, product=None, day=JANUARY):
        return cls.env["cmc.measure.quantity"].create({
            "driver_id": cls.measures[code].id, "center_id": center and center.id, "cost_object_id": product and cls.objects[product].id,
            "quantity": quantity, "date": day, "company_id": cls.company.id, "note": "test"})

    @classmethod
    def _pool(cls, name, center, measure, **vals):
        return cls.env["cmc.cost.pool"].create({
            "name": name, "center_id": center.id, "driver_id": cls.measures[measure].id if measure else False, "company_id": cls.company.id, "date_from": JANUARY,
            "criterion": "cause_effect", "rationale": "The hours measure the use of the center.", **vals})

    @classmethod
    def _capacity(cls, center, measure, theoretical, practical, normal, budget, span=JAN27):
        return cls.env["cmc.capacity.analysis"].create({
            "center_id": center.id, "driver_id": cls.measures[measure].id, "company_id": cls.company.id, **span,
            "practical_method": "manual", "capacity_theoretical": theoretical, "capacity_practical": practical, "capacity_normal": normal, "capacity_budget": budget})

    @classmethod
    def _functional(cls):
        """Commercial 21,248 on revenue, administrative 21,472 on the industrial cost of sales, figurative 7,000 on the full cost."""
        cls.com, cls.amm = cls.env["account.analytic.account"].create([
            {"name": name, "code": name, "plan_id": cls.plan.id, "company_id": cls.company.id, "cmc_is_period": True} for name in ("COM", "AMM")
        ])
        cls._mec_cost(cls.com, 21248, "fixed")
        cls._mec_cost(cls.amm, 21472, "fixed")
        for product, revenue in ((cls.p1, 117000), (cls.p2, 155000)):
            cls.env["account.analytic.line"].create({
                "name": "revenue", "account_id": cls.com.id, "amount": revenue, "date": DAY27, "company_id": cls.company.id, "cmc_cost_object_id": cls.objects[product].id})
        element = cls.env["cmc.cost.element"].create({"name": "SHEET interest", "code": "SHFIG", "company_id": cls.company.id, "cmc_kind": "figurative"})
        cls.env["cmc.figurative.cost"].create({
            "name": "Capital", "company_id": cls.company.id, **JAN27, "cost_element_id": element.id, "method": "lump", "amount": 7000})
        cls.figurative_element = element
        cls.profile = cls.env["cmc.cost.configuration"]._cmc_default_for(cls.company)
        cls.level = {line.level: line for line in cls.profile.line_ids}
        cls.level["commercial"].center_ids = cls.com
        cls.level["full"].center_ids = cls.amm

    def _costing(self, base="pools", compute=True, closing=None, **vals):
        closing = closing or self._mec_closing(self.company)
        run = self.env["cmc.costing.run"].with_user(self.users["analyst"]).create({
            "name": "January", **JAN27, "company_id": self.company.id, "closing_run_id": closing.id, "base": base, "prime_cost_source": "actual",
            "produced_measure_id": self.measures["PRODUCED"].id, "sold_measure_id": self.measures["SOLD"].id, **vals})
        if compute:
            run.action_compute()
        return run

    def _sheet(self, run, product):
        return run.result_ids.filtered(lambda result: result.product_id == product)

    def _unit(self, run, product):
        sheet = self._sheet(run, product)
        return round(sheet.unit_industrial - sheet.unit_prime, 4)

    def _row(self, run, center):
        return run.capacity_ids.filtered(lambda row: row.center_id == center)
