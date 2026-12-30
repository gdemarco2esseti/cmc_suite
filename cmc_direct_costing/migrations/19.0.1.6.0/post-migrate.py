from odoo.addons.cmc_base.migration_utils import reload_menu_translations


def migrate(cr, version):
    # FS-0301: the typed statement is renamed to tell it apart from the computed one
    reload_menu_translations(cr, "cmc_direct_costing", ["menu_cmc_direct_costing", "action_cmc_direct_costing"])
