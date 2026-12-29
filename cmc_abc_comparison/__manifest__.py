{
    "name": "CMC - Traditional and ABC Costing Comparison",
    "summary": "Compare the cost of each product in full costing and in ABC over the same period, and explain the difference",
    "version": "19.0.1.0.0",
    "category": "Accounting/Management Control",
    "license": "LGPL-3",
    "author": "Giulia De Marco",
    "depends": ["cmc_abc", "cmc_full_costing"],
    "data": [
        "security/cmc_abc_comparison_security.xml",
        "security/ir.model.access.csv",
        "views/cmc_abc_comparison_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "installable": True,
    "auto_install": True,
}
