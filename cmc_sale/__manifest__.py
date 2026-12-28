{
    "name": "CMC - Sales Bridge",
    "summary": "Sales channel (sales team) on the analytic revenues",
    "version": "19.0.1.0.0",
    "category": "Accounting/Management Control",
    "license": "LGPL-3",
    "author": "Giulia De Marco",
    "depends": ["cmc_account", "sale"],
    "data": ["data/cmc_measure_data.xml", "views/account_analytic_line_views.xml"],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "auto_install": True,
}
