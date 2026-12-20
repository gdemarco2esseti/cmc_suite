from odoo import SUPERUSER_ID, api

# E8: OIC 10 with disposals; the scheme data is noupdate, so installed databases are migrated here and a formula
# the customer edited is left alone
SHIPPED = [
    (
        "cmc_fin_analysis.line_oic_a1", "net_income+taxes+fin_charges-fin_income",
        "net_income+taxes+fin_charges-fin_income-(disposal_proceeds-disposal_nbv)",
    ),
    (
        "cmc_fin_analysis.line_oic_b",
        "-((op_assets_nc-prev_op_assets_nc)+depreciation)-((fin_assets_nc+fin_assets_c)-(prev_fin_assets_nc+prev_fin_assets_c))",
        "-((op_assets_nc-prev_op_assets_nc)+depreciation+disposal_nbv)+disposal_proceeds-((fin_assets_nc+fin_assets_c)-(prev_fin_assets_nc+prev_fin_assets_c))",
    ),
]


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for xmlid, old, new in SHIPPED:
        line = env.ref(xmlid, raise_if_not_found=False)
        if line and line.formula == old:
            line.formula = new
