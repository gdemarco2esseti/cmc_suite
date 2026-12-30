{
    "name": "CMC - Direct and Full Costing Reconciliation",
    "summary": "Explain the difference between the direct costing and the full costing result through the inventories",
    "version": "19.0.1.0.0",
    "category": "Accounting/Management Control",
    "license": "LGPL-3",
    "author": "Giulia De Marco",
    "depends": ["cmc_direct_costing", "cmc_full_costing"],
    "data": [
        "security/cmc_costing_reconciliation_security.xml",
        "security/ir.model.access.csv",
        "report/report_actions.xml",
        "views/cmc_costing_reconciliation_views.xml",
    ],
    "installable": True,
    "auto_install": True,
}
