import logging

from odoo import api
from odoo.tools.translate import TranslationImporter, get_po_paths

_logger = logging.getLogger(__name__)


def reload_menu_translations(cr, module, menu_names):
    """Force the module's .po translations onto the given (renamed) menus.

    why: on upgrade Odoo rewrites only en_US of a translated name and then loads the .po files
    WITHOUT overwriting the values already in the database, so a renamed menu would keep its old
    label in every other language. Only the listed menus are touched: customised translations of
    any other term are left alone (unlike a global --i18n-overwrite).
    """
    env = api.Environment(cr, api.SUPERUSER_ID, {})
    xmlids = {f"{module}.{name}" for name in menu_names}
    importer = TranslationImporter(cr, verbose=False)
    for lang, _name in env["res.lang"].get_installed():
        if lang == "en_US":
            continue
        for po_path in get_po_paths(module, lang):
            importer.load_file(po_path, lang, xmlids=xmlids)
    importer.save(overwrite=True)
    _logger.info("%s: reloaded translations of %d renamed menu(s)", module, len(xmlids))


def install_left_out_bridges(cr, names):
    """Install the auto_install modules `names` whose dependencies are all there.

    why: auto_install acts only while a dependency is being installed, so an update of CMC leaves the new bridges of an
    existing database uninstalled, without a word (RN-144, RN-156). The loop of load_modules installs them in this same run.
    """
    env = api.Environment(cr, api.SUPERUSER_ID, {})
    ready = ("installed", "to upgrade", "to install")
    missing = env["ir.module.module"].search([("name", "in", names), ("state", "=", "uninstalled"), ("auto_install", "=", True)]).filtered(
        lambda module: all(dependency.state in ready for dependency in module.dependencies_id)
    )
    if missing:
        _logger.info("Installing the CMC bridges left out: %s", ", ".join(missing.mapped("name")))
        missing.button_install()
