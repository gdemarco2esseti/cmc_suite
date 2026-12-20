import logging

from odoo import SUPERUSER_ID, api

from odoo.addons.cmc_kpi_mrp.models.cmc_kpi import LIBRARY, library_texts

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    langs = ["en_US", *(lang for lang, _name in env["res.lang"].get_installed() if lang != "en_US")]
    shipped = {lang: library_texts(lang) for lang in langs}
    codes = [row[0] for row in LIBRARY]
    kpis = env["cmc.kpi"].with_context(active_test=False).search([("code", "in", codes)])
    # M87: a library KPI stored with the text of its creator is rewritten in every language; one a user edited is left alone
    rewritten = kept = 0
    for kpi in kpis:
        current = {lang: kpi.with_context(lang=lang).read(["name", "description"])[0] for lang in langs}
        if all(
            current[lang][field] in {False, *(shipped[other][kpi.code][field] for other in langs)}
            for lang in langs for field in shipped[lang][kpi.code]
        ):
            for lang in langs:
                for field, text in shipped[lang][kpi.code].items():
                    kpi.update_field_translations(field, {lang: text})
            rewritten += 1
        else:
            kept += 1
    _logger.info("cmc_kpi_mrp 19.0.1.2.0: %s library KPI(s) rewritten in %s language(s), %s edited by the user kept", rewritten, len(langs), kept)
