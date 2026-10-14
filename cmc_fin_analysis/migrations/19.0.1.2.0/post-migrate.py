from odoo import SUPERUSER_ID, api

# (xmlid, model, field, old shipped value, new shipped value): the data is noupdate, so installed databases are
# migrated here; a value the customer edited is left alone
SHIPPED = [
    ("cmc_fin_analysis.line_liq_residual_pct", "formula", "liq_residual/liq_generated*100", "liq_residual/liq_generated"),  # M50
    (
        "cmc_fin_analysis.ratio_wacc", "expression",
        "ke*equity/(equity+pfn)+rod*(1-tax_rate)*pfn/(equity+pfn)",
        "(ke*equity+rod*(1-tax_rate)*max(pfn,0))/(equity+max(pfn,0)) if (ke*equity+rod*(1-tax_rate)*max(pfn,0)) > 0 else None",  # M49
    ),
]


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for xmlid, field, old, new in SHIPPED:
        record = env.ref(xmlid, raise_if_not_found=False)
        if record and record[field] == old:
            record[field] = new
