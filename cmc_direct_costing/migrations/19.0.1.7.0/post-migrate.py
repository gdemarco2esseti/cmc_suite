from odoo.addons.cmc_base.migration_utils import install_left_out_bridges


def migrate(cr, version):
    install_left_out_bridges(cr, ["cmc_direct_costing_budget", "cmc_full_costing_margin"])
