"""M87 follow-up - the manufacturing KPI library speaks the reader's language.

CONTRACT (decided, binding for the developer)
=============================================
- ``_cmc_load_mrp_library`` stores the ENGLISH source of ``name`` and ``description`` and a translation for every
  installed language, whatever the language of the user who presses "Load library".
- ``cmc.kpi.description`` becomes translatable (``translate=True``), like ``name``.
- Reloading the library never overwrites a KPI that already exists (a description edited by the controller stays).

Why: on an Italian-installed database the library was created with the creator's text (``str(_lt(...))``) for every
language, so the English user read Italian and the Italian user of an English-loaded library read English (the C7
test ``test_m87_fpy_states_its_rework_assumption`` was red on such a database).
"""

from odoo.tests import tagged

from odoo.addons.cmc_kpi_mrp.models.cmc_kpi import _SPEC, DESCRIPTIONS

from .common import KpiMrpBase

# the msgstr of cmc_kpi_mrp/i18n/it.po (the shipped translation is the reference of the Italian reader)
IT_FPY_NAME = "Resa al primo passaggio (%)"
IT_FPY_DESCRIPTION = (
    "Quota delle unità prodotte superate al primo tentativo. Assume che ogni unità prodotta da un ordine di rilavorazione "
    "sia un'unità che non ha superato il primo passaggio: primo passaggio = prodotte - rilavorate, meno le unità scartate."
)
EN_FPY_NAME = _SPEC["mrp_fpy"][0]._source
EN_FPY_DESCRIPTION = DESCRIPTIONS["mrp_fpy"]._source


@tagged("post_install", "-at_install")
class TestKpiMrpLibraryI18n(KpiMrpBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.lang"]._activate_lang("it_IT")

    def _fresh_company(self, name):
        """A company with no library yet, reachable by the CMC manager (the db may already hold the main company's)."""
        company = self.env["res.company"].create({"name": name})
        self.manager.write({"company_ids": [(4, company.id)]})
        return company

    def _load_as_manager(self, company, lang):
        """The CMC manager presses "Load library" with his interface in ``lang``."""
        kpis = self.env["cmc.kpi"].with_user(self.manager).with_context(lang=lang)._cmc_load_mrp_library(company)
        return {kpi.code: kpi for kpi in kpis}["mrp_fpy"]

    def _read(self, kpi, lang):
        kpi.invalidate_recordset(["name", "description"])
        return kpi.with_context(lang=lang)

    def test_m87_i18n_preconditions(self):
        # guard: Italian is installed and the shipped it.po really translates the FPY terms
        self.assertTrue(self.env["res.lang"]._lang_get("it_IT").active)
        self.assertEqual(_SPEC["mrp_fpy"][0]._translate("it_IT"), IT_FPY_NAME)
        self.assertEqual(DESCRIPTIONS["mrp_fpy"]._translate("it_IT"), IT_FPY_DESCRIPTION)

    def test_m87_library_loaded_in_italian_reads_english_for_english_user(self):
        # M87: loaded by an Italian manager, the English controller still reads the FPY in English
        fpy = self._load_as_manager(self._fresh_company("KPIMRP i18n IT"), "it_IT")
        en = self._read(fpy, "en_US")
        self.assertEqual(en.name, EN_FPY_NAME)
        self.assertIn("First", en.name)
        self.assertEqual(en.description, EN_FPY_DESCRIPTION)
        self.assertIn("rework", en.description)

    def test_m87_library_loaded_in_italian_reads_italian_for_italian_user(self):
        # M87: the Italian manager who loaded it reads the shipped Italian translation
        fpy = self._load_as_manager(self._fresh_company("KPIMRP i18n IT2"), "it_IT")
        it = self._read(fpy, "it_IT")
        self.assertEqual(it.name, IT_FPY_NAME)
        self.assertEqual(it.description, IT_FPY_DESCRIPTION)

    def test_m87_library_loaded_in_english_reads_italian_for_italian_user(self):
        # M87: loaded by an English manager, the Italian controller reads Italian (not the creator's English)
        fpy = self._load_as_manager(self._fresh_company("KPIMRP i18n EN"), "en_US")
        it = self._read(fpy, "it_IT")
        self.assertEqual(it.name, IT_FPY_NAME)
        self.assertEqual(it.description, IT_FPY_DESCRIPTION)
        en = self._read(fpy, "en_US")
        self.assertEqual(en.name, EN_FPY_NAME)
        self.assertEqual(en.description, EN_FPY_DESCRIPTION)

    def test_m87_kpi_description_is_translatable(self):
        # M87: a KPI description is text the user reads, so it follows the language like the name
        self.assertTrue(self.env["cmc.kpi"]._fields["description"].translate)

    def test_m87_reload_keeps_the_description_edited_by_the_controller(self):
        # M87: reloading the library adds missing KPIs only; the controller's own wording survives in his language
        company = self._fresh_company("KPIMRP i18n edit")
        fpy = self._load_as_manager(company, "it_IT")
        fpy.with_user(self.manager).with_context(lang="it_IT").write({"description": "Definizione del nostro stabilimento"})
        reloaded = self._load_as_manager(company, "it_IT")
        self.assertEqual(reloaded, fpy, "reload does not create a second FPY")
        self.assertEqual(self._read(fpy, "it_IT").description, "Definizione del nostro stabilimento")
