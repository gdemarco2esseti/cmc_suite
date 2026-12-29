{
    "name": "CMC - Full Costing Stock Bridge",
    "summary": "Inventory valuation compared with the stock of Odoo, standard cost updates proposed and approved",
    "version": "19.0.1.0.0",
    "category": "Accounting/Management Control",
    "license": "LGPL-3",
    "author": "Giulia De Marco",
    "depends": ["cmc_full_costing", "stock_account"],
    "data": [
        "security/cmc_standard_cost_proposal_security.xml",
        "security/ir.model.access.csv",
        "views/cmc_standard_cost_proposal_views.xml",
        "views/cmc_inventory_valuation_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "installable": True,
    "auto_install": True,
}
