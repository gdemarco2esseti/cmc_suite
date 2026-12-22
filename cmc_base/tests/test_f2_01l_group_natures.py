"""FS-0111 US-04 / AC-11 - RF-BAS-034 (Could), lot D2 (DL-111): group natures shared by the companies of a group.

CONTRACT (lot D2, names proposed by the test-writer)
- ``cmc.group.nature`` (NEW): ``code``, ``name`` (both required), ``cmc_economic_class`` (required, the same
  selection as ``cmc.cost.element.cmc_economic_class``). Shared by every company: a Controller of one company only
  reads and links the group natures created by another. Controller creates; Analyst and Direction read; the
  Responsible has no access (matrix §3, row «Nature»).
- ``res.company.cmc_group_natures`` (NEW, Boolean, default False): «Shared group natures» of the company (§6). It is
  on the company form, like ``cmc_perimeter_subcenters`` (DL-119: ``cmc_base`` has no settings page).
- ``cmc.cost.element.cmc_group_nature_id`` (NEW, Many2one ``cmc.group.nature``): mandatory for the natures of a
  company with the setting on, at the save of the nature (§7.2, §11): "Link the nature to a group nature". Switching
  the setting on is not a save of the natures: the natures already there are not refused until they are saved again.
- ``account.analytic.line.cmc_group_nature_id`` (NEW, stored related ``cmc_cost_element_id.cmc_group_nature_id``):
  the key of the report by group nature (AC-11), grouped in SQL across the companies the user has open.

Fixture: company «F2KG Alfa Meccanica» of the D1 fixture plus «F2KG Beta Servizi» (EUR), a Controller of Beta only,
a Direction user of the group (Alfa + Beta). Group natures G.PER Personnel and G.SER Services.
"""

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, tagged

from .f2_01k_common import DIRECTION, OCT_DAY, F201kMixin

GROUP_NATURE = "cmc.group.nature"
SETTING = "res.company.cmc_group_natures"
ELEMENT_LINK = "cmc.cost.element.cmc_group_nature_id"
LINE_LINK = "account.analytic.line.cmc_group_nature_id"
LINK_MSG = r"Link the nature to a group nature"

ALFA_PERSONNEL, BETA_PERSONNEL, ALFA_SERVICES = 12000.0, 8000.0, 3000.0


@tagged("post_install", "-at_install")
class TestF201lGroupNatures(F201kMixin, TransactionCase):
    """FS-0111 US-04: the companies stay separate, their natures meet in the group natures."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f2k_setup("F2KG")
        if GROUP_NATURE not in cls.env:
            cls._f2k_missing.add(GROUP_NATURE)
        for key in (SETTING, ELEMENT_LINK, LINE_LINK):
            model, fname = key.rsplit(".", 1)
            if fname not in cls.env[model]._fields:
                cls._f2k_missing.add(key)
        eur = cls.env.ref("base.EUR")
        cls.beta = cls.env["res.company"].create({"name": "F2KG Beta Servizi", "currency_id": eur.id})
        cls.env.user.company_ids = [(4, cls.beta.id)]
        cls.amm_b = cls._f2k_center("AMM-B", company=cls.beta)
        cls.controller_beta = cls._f2k_user(
            "f2kg_controller_beta", "B. Controller", "cmc_base.group_cmc_manager", companies=cls.beta
        )
        cls.group_direction = cls._f2k_user(
            "f2kg_group_direction", "G. Direzione", DIRECTION, companies=cls.company | cls.beta
        )
        cls.g_per = cls.g_ser = None
        if GROUP_NATURE not in cls._f2k_missing:
            GroupNature = cls.env[GROUP_NATURE]
            cls.g_per = GroupNature.create({"code": "G.PER", "name": "Personnel", "cmc_economic_class": "personnel"})
            cls.g_ser = GroupNature.create({"code": "G.SER", "name": "Services", "cmc_economic_class": "services"})

    # ---- helpers ---------------------------------------------------------------------------------

    def _require(self, *keys):
        missing = sorted(set(keys) & self._f2k_missing)
        if missing:
            self.fail("D2 contract missing: %s" % ", ".join(missing))

    def _switch(self, company, active=True):
        # why sudo: the setting is on the company form, written by the administrator (§6)
        company.sudo().cmc_group_natures = active

    def _nature(self, user, company, code, name, economic_class="personnel", group_nature=None):
        vals = {"name": name, "code": code, "cmc_economic_class": economic_class, "company_id": company.id}
        if group_nature is not None:
            vals["cmc_group_nature_id"] = group_nature.id
        # fixture fix: with_company() keeps the admin's other companies in allowed_company_ids, which the Beta-only controller may not use
        return self.env["cmc.cost.element"].with_user(user).with_context(allowed_company_ids=[company.id]).create(vals)

    def _by_group_nature(self, user, companies):
        """{group nature: cost (positive)} as the pivot of the analytic lines grouped by group nature shows it."""
        self.env.flush_all()
        self.env.invalidate_all()
        Line = self.env(user=user, su=False, context={"allowed_company_ids": companies.ids})["account.analytic.line"]
        rows = Line._read_group(
            [("cmc_group_nature_id", "in", (self.g_per | self.g_ser).ids)], ["cmc_group_nature_id"], ["amount:sum"]
        )
        return {group_nature: -amount for group_nature, amount in rows}

    def _linked_lines(self):
        """Alfa: Personnel 12,000 on MON, Services 3,000 on MAN; Beta: «Stipendi impiegati» 8,000 on AMM-B."""
        self._switch(self.company)
        self._switch(self.beta)
        n_per_a = self._nature(self.controller, self.company, "N.PER.A", "Salari operai", group_nature=self.g_per)
        n_ser_a = self._nature(self.controller, self.company, "N.SER.A", "Servizi amministrativi", "services", self.g_ser)
        n_per_b = self._nature(self.controller_beta, self.beta, "N.PER.B", "Stipendi impiegati", group_nature=self.g_per)
        self._f2k_cost(self.mon, ALFA_PERSONNEL, OCT_DAY, cmc_cost_element_id=n_per_a.id)
        self._f2k_cost(self.man, ALFA_SERVICES, OCT_DAY, cmc_cost_element_id=n_ser_a.id)
        self._f2k_cost(self.amm_b, BETA_PERSONNEL, OCT_DAY, cmc_cost_element_id=n_per_b.id)
        return n_per_a, n_ser_a, n_per_b

    # ---- catalogue -------------------------------------------------------------------------------

    def test_group_nature_has_code_name_and_economic_class(self):
        # §5.1: code, name and economic class are mandatory; the classes are those of the natures (FS-0101)
        self._require(GROUP_NATURE)
        fields = self.env[GROUP_NATURE]._fields
        for fname in ("code", "name", "cmc_economic_class"):
            self.assertTrue(fields[fname].required, "%s must be required" % fname)
        self.assertEqual(
            dict(fields["cmc_economic_class"].selection),
            dict(self.env["cmc.cost.element"]._fields["cmc_economic_class"].selection),
        )

    def test_controller_creates_a_group_nature(self):
        # §3 matrix, row «Nature»: the Controller writes the configuration
        self._require(GROUP_NATURE)
        group_nature = self.env[GROUP_NATURE].with_user(self.controller).create(
            {"code": "G.AMM", "name": "Depreciation", "cmc_economic_class": "depreciation"}
        )
        self.assertEqual(group_nature.code, "G.AMM")

    def test_analyst_and_direction_read_but_do_not_create_group_natures(self):
        # §3 matrix, row «Nature»: Analyst and Direction read (L), they do not write
        self._require(GROUP_NATURE)
        for user in (self.analyst, self.direction):
            GroupNature = self.env[GROUP_NATURE].with_user(user)
            self.assertEqual(GroupNature.search([("id", "in", (self.g_per | self.g_ser).ids)]), self.g_per | self.g_ser)
            with self.assertRaises(AccessError):
                GroupNature.create({"code": "G.X", "name": "X", "cmc_economic_class": "services"})

    def test_responsible_has_no_access_to_group_natures(self):
        # §3 matrix, row «Nature»: the Responsible of center has no access (DL-115)
        self._require(GROUP_NATURE)
        with self.assertRaises(AccessError):
            self.env[GROUP_NATURE].with_user(self.bianchi).search([])

    def test_group_natures_are_shared_by_the_companies(self):
        # §5.1: «comuni a tutte le aziende» - the Controller of Beta only sees and links G.PER, created for the group
        self._require(GROUP_NATURE, ELEMENT_LINK, SETTING)
        seen = self.env[GROUP_NATURE].with_user(self.controller_beta).search([("code", "=", "G.PER")])
        self.assertEqual(seen, self.g_per)
        nature = self._nature(self.controller_beta, self.beta, "N.PER.B", "Stipendi impiegati", group_nature=self.g_per)
        self.assertEqual(nature.cmc_group_nature_id, self.g_per)

    # ---- mandatory link --------------------------------------------------------------------------

    def test_setting_off_by_default_and_nature_saves_without_link(self):
        # RF-BAS-034 is optional: without the setting nothing changes for the company
        self._require(SETTING, ELEMENT_LINK)
        self.assertFalse(self.company.cmc_group_natures, "the group natures are off by default")
        nature = self._nature(self.controller, self.company, "N.PER.A", "Salari operai")
        self.assertFalse(nature.cmc_group_nature_id)

    def test_ac11_nature_without_group_nature_is_refused(self):
        # AC-11: group natures on, the Controller of Beta creates «Stipendi impiegati» without a group nature
        self._require(SETTING, ELEMENT_LINK)
        self._switch(self.beta)
        with self.assertRaisesRegex(ValidationError, LINK_MSG):
            self._nature(self.controller_beta, self.beta, "N.PER.B", "Stipendi impiegati")

    def test_ac11_nature_linked_to_a_group_nature_saves(self):
        # AC-11: linked to G.PER the same nature is saved
        self._require(GROUP_NATURE, SETTING, ELEMENT_LINK)
        self._switch(self.beta)
        nature = self._nature(self.controller_beta, self.beta, "N.PER.B", "Stipendi impiegati", group_nature=self.g_per)
        self.assertRecordValues(nature, [{"company_id": self.beta.id, "cmc_group_nature_id": self.g_per.id}])

    def test_setting_is_per_company(self):
        # §6: the setting belongs to the company - Beta on does not oblige Alfa
        self._require(SETTING, ELEMENT_LINK)
        self._switch(self.beta)
        nature = self._nature(self.controller, self.company, "N.PER.A", "Salari operai")
        self.assertFalse(nature.cmc_group_nature_id)

    def test_removing_the_link_is_refused_while_the_setting_is_on(self):
        # §11: «nature di gruppo attive -> collegamento obbligatorio», at every save, not only at creation
        self._require(GROUP_NATURE, SETTING, ELEMENT_LINK)
        self._switch(self.beta)
        nature = self._nature(self.controller_beta, self.beta, "N.PER.B", "Stipendi impiegati", group_nature=self.g_per)
        with self.assertRaisesRegex(ValidationError, LINK_MSG):
            nature.with_user(self.controller_beta).cmc_group_nature_id = False

    def test_switching_on_keeps_existing_natures_until_they_are_saved(self):
        # §7.2 / §11: the block is «al salvataggio della natura»; switching the setting on is not a save of the natures
        self._require(GROUP_NATURE, SETTING, ELEMENT_LINK)
        nature = self._nature(self.controller, self.company, "N.PER.A", "Salari operai")
        self._switch(self.company)
        self.assertTrue(self.company.cmc_group_natures)
        with self.assertRaisesRegex(ValidationError, LINK_MSG):
            nature.with_user(self.controller).name = "Salari e stipendi operai"
        nature.with_user(self.controller).write({"name": "Salari e stipendi operai", "cmc_group_nature_id": self.g_per.id})
        self.assertEqual(nature.cmc_group_nature_id, self.g_per)

    # ---- report by group nature ------------------------------------------------------------------

    def test_ac11_report_by_group_nature_sums_alfa_and_beta(self):
        # AC-11: the report by group nature sums the Personnel of Alfa (12,000) and of Beta (8,000)
        self._require(GROUP_NATURE, SETTING, ELEMENT_LINK, LINE_LINK)
        self._linked_lines()
        totals = self._by_group_nature(self.group_direction, self.company | self.beta)
        self.assertAlmostEqual(totals.get(self.g_per, 0.0), ALFA_PERSONNEL + BETA_PERSONNEL, places=2)
        self.assertAlmostEqual(totals.get(self.g_ser, 0.0), ALFA_SERVICES, places=2)

    def test_report_by_group_nature_keeps_the_companies_separate(self):
        # US-04: the data of the companies do not mix - with Alfa only open, G.PER is Alfa's 12,000
        self._require(GROUP_NATURE, SETTING, ELEMENT_LINK, LINE_LINK)
        self._linked_lines()
        totals = self._by_group_nature(self.group_direction, self.company)
        self.assertAlmostEqual(totals.get(self.g_per, 0.0), ALFA_PERSONNEL, places=2)

    def test_relinking_a_nature_moves_its_lines_in_the_report(self):
        # §5.2: the group nature of a line is the one of its nature today - relink Alfa's personnel to another personnel group nature (RN-043: same class)
        self._require(GROUP_NATURE, SETTING, ELEMENT_LINK, LINE_LINK)
        n_per_a, _n_ser_a, _n_per_b = self._linked_lines()
        g_per2 = self.env[GROUP_NATURE].create({"code": "G.PER2", "name": "Personnel 2", "cmc_economic_class": "personnel"})
        n_per_a.with_user(self.controller).cmc_group_nature_id = g_per2
        self.env.flush_all()
        self.env.invalidate_all()
        Line = self.env(user=self.group_direction, su=False, context={"allowed_company_ids": (self.company | self.beta).ids})["account.analytic.line"]
        totals = {g: -a for g, a in Line._read_group([("cmc_group_nature_id", "in", (self.g_per | g_per2).ids)], ["cmc_group_nature_id"], ["amount:sum"])}
        self.assertAlmostEqual(totals.get(self.g_per, 0.0), BETA_PERSONNEL, places=2)
        self.assertAlmostEqual(totals.get(g_per2, 0.0), ALFA_PERSONNEL, places=2)

    def test_report_by_group_nature_cost_does_not_grow_with_the_lines(self):
        # access cost: the analytic lines grow with use; the report groups in SQL (stored key), never line by line
        self._require(GROUP_NATURE, SETTING, ELEMENT_LINK, LINE_LINK)
        n_per_a, n_ser_a, n_per_b = self._linked_lines()
        companies = self.company | self.beta
        self._by_group_nature(self.group_direction, companies)  # warm-up: rule and perimeter caches
        small = self._f2k_queries(lambda: self._by_group_nature(self.group_direction, companies))
        for i in range(60):
            self._f2k_cost(self.ver, 10.0 + i, OCT_DAY, cmc_cost_element_id=n_per_a.id)
            self._f2k_cost(self.mag, 20.0 + i, OCT_DAY, cmc_cost_element_id=n_ser_a.id)
            self._f2k_cost(self.amm_b, 30.0 + i, OCT_DAY, cmc_cost_element_id=n_per_b.id)
        big = self._f2k_queries(lambda: self._by_group_nature(self.group_direction, companies))
        self.assertLessEqual(big, small, "the report by group nature must not read the lines one by one")
        self.assertLessEqual(big, 5)

    def test_responsible_is_not_affected_by_group_natures(self):
        # D1 perimeter unchanged: M. Bianchi still sees only MON, group natures or not
        self._require(GROUP_NATURE, SETTING, ELEMENT_LINK, LINE_LINK)
        self._linked_lines()
        lines = self._f2k_lines(self.bianchi)
        self.assertEqual(lines.cmc_center_id, self.mon)
