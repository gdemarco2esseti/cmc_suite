from odoo import api, models
from odoo.tools.translate import LazyTranslate

_lt = LazyTranslate(__name__)

# code -> (name, measure xmlid or formula, unit, direction, perspective); a "." in the source = measure
# why a dict: the Odoo extractor would otherwise export the code following a _lt() call as a translatable term (T13)
_SPEC = {
    "mrp_produced": (_lt("Produced quantity"), "cmc_mrp.cmc_measure_produced_qty", "number", "higher", "internal"),
    "mrp_scrapped": (_lt("Scrapped quantity"), "cmc_mrp.cmc_measure_scrap_qty", "number", "lower", "internal"),
    "mrp_reworked": (_lt("Reworked quantity"), "cmc_kpi_mrp.cmc_measure_rework_qty", "number", "lower", "internal"),
    "mrp_wo_minutes": (_lt("Work order minutes"), "cmc_kpi_mrp.cmc_measure_wo_minutes", "number", "lower", "internal"),
    "mrp_value_added": (_lt("Value-added minutes"), "cmc_kpi_mrp.cmc_measure_value_added_minutes", "number", "higher", "internal"),
    "mrp_lead_minutes": (_lt("Manufacturing lead minutes"), "cmc_kpi_mrp.cmc_measure_mo_lead_minutes", "number", "lower", "internal"),
    "mrp_routed_lead_minutes": (_lt("Routed manufacturing lead minutes"), "cmc_kpi_mrp.cmc_measure_routed_mo_lead_minutes", "number", "lower", "internal"),
    "mrp_routed_produced": (_lt("Routed produced quantity"), "cmc_kpi_mrp.cmc_measure_routed_produced_qty", "number", "higher", "internal"),
    "mrp_mo_done": (_lt("Manufacturing orders done"), "cmc_kpi_mrp.cmc_measure_mo_done", "number", "higher", "internal"),
    "mrp_first_pass": (_lt("First-pass units"), "mrp_produced - mrp_reworked", "number", "higher", "internal"),
    "mrp_cycle_time": (_lt("Cycle time (min per unit)"), "mrp_wo_minutes / mrp_routed_produced", "number", "lower", "internal"),
    "mrp_lead_time": (_lt("Manufacturing lead time (days)"), "mrp_lead_minutes / mrp_mo_done / 1440", "days", "lower", "internal"),
    "mrp_ppm": (_lt("Defective parts per million"), "mrp_scrapped / mrp_produced * 1000000", "number", "lower", "internal"),
    "mrp_fpy": (_lt("First-pass yield (%)"), "(mrp_first_pass - mrp_reworked - mrp_scrapped) / mrp_first_pass * 100", "percent", "higher", "internal"),
    "mrp_mce": (_lt("Manufacturing cycle efficiency (%)"), "mrp_value_added / mrp_routed_lead_minutes * 100", "percent", "higher", "internal"),
    "delivery_shipments": (_lt("Shipments"), "cmc_kpi.cmc_measure_shipments", "number", "higher", "customer"),
    "delivery_lead_minutes": (_lt("Delivery lead minutes"), "cmc_kpi_mrp.cmc_measure_delivery_lead_minutes", "number", "lower", "customer"),
    "delivery_lead_time": (_lt("Delivery lead time (days)"), "delivery_lead_minutes / delivery_shipments / 1440", "days", "lower", "customer"),
}
LIBRARY = [(code, *spec) for code, spec in _SPEC.items()]
# why: one reworked unit is one unit that failed the first pass (the rework order re-processes failed units, it does not make new ones)
DESCRIPTIONS = {
    "mrp_fpy": _lt(
        "Share of produced units that passed at the first attempt. Assumes that every unit produced by a rework order is a unit that "
        "failed the first pass: first pass = produced - reworked, minus the scrapped units."
    ),
}


def library_texts(lang):
    """code -> {field: text} of the shipped library in ``lang`` (the English source for en_US)."""
    return {
        code: {"name": name._translate(lang), **({"description": DESCRIPTIONS[code]._translate(lang)} if code in DESCRIPTIONS else {})}
        for code, name, *_rest in LIBRARY
    }


class CmcKpi(models.Model):
    _inherit = "cmc.kpi"

    def _cmc_translate_library(self):
        """Give each library KPI the shipped translation in every active language, whoever loaded it."""
        for lang in self.env["res.lang"].get_installed():
            if lang[0] == "en_US":
                continue
            texts = library_texts(lang[0])
            for kpi in self:
                for field, text in texts[kpi.code].items():
                    kpi.update_field_translations(field, {lang[0]: text})

    @api.model
    def _cmc_load_mrp_library(self, company=None):
        """Create the missing manufacturing / delivery KPIs of the company (by code) and return all of them."""
        company = company or self.env.company
        # why en_US: the source of a translated field is stored in the language of the creator; the shipped terms are English
        kpis = self.with_company(company).with_context(active_test=False, lang="en_US")
        existing = {kpi.code: kpi for kpi in kpis.search([("company_id", "=", company.id), ("code", "in", [row[0] for row in LIBRARY])])}
        vals_list = []
        for sequence, (code, name, source, unit, direction, perspective) in enumerate(LIBRARY, start=1):
            if code in existing:
                continue
            vals = {"code": code, "name": name._source, "company_id": company.id, "unit": unit, "direction": direction,
                    "perspective": perspective, "sequence": 100 + sequence}
            if code in DESCRIPTIONS:
                vals["description"] = DESCRIPTIONS[code]._source
            if "." in source:
                vals.update(source_type="measure", driver_id=self.env.ref(source).id)
            else:
                vals.update(source_type="formula", formula=source)
            vals_list.append(vals)
        created = kpis.create(vals_list) if vals_list else kpis.browse()
        created._cmc_translate_library()
        by_code = {**existing, **{kpi.code: kpi for kpi in created}}
        return self.browse().concat(*[by_code[row[0]] for row in LIBRARY])

    def action_cmc_load_mrp_library(self):
        self._cmc_load_mrp_library()
        return self.env["ir.actions.act_window"]._for_xml_id("cmc_kpi.action_cmc_kpi")
