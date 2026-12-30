from odoo.addons.cmc_base.migration_utils import install_left_out_bridges


def migrate(cr, version):
    install_left_out_bridges(cr, ["cmc_abc_comparison"])
