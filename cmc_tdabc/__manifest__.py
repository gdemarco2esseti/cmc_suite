{
    "name": "CMC - Time-Driven Activity-Based Costing",
    "summary": "TDABC: capacity cost rate, time equations inside the ABC run, measured times, isolated unused capacity",
    "version": "19.0.2.0.0",
    "category": "Accounting/Management Control",
    "license": "LGPL-3",
    "author": "Giulia De Marco",
    "depends": ["cmc_abc", "cmc_base", "mail", "product", "resource"],
    "data": [
        "security/ir.model.access.csv",
        "security/cmc_tdabc_security.xml",
        "views/cmc_tdabc_views.xml",
        "views/cmc_tdabc_time_views.xml",
        "report/report_actions.xml",
    ],
    "installable": True,
    "auto_install": False,
}
