{
    "name": "CMC - Direct Costing & Decisional",
    "version": "19.0.1.6.0",
    "category": "Accounting/Accounting",
    "summary": "Contribution margin, break-even (CVR), operating leverage, decisions",
    "author": "Giulia De Marco",
    "license": "LGPL-3",
    "depends": ["cmc_base", "mail", "product"],
    "data": [
        "security/cmc_direct_costing_security.xml",
        "security/ir.model.access.csv",
        "security/cmc_cvr_security.xml",
        "data/cmc_margin_data.xml",
        "views/cmc_cvr_views.xml",
        "views/cmc_direct_costing_views.xml",
        "views/cmc_margin_views.xml",
        "views/cmc_margin_config_views.xml",
        "views/cmc_decision_views.xml",
        "report/report_actions.xml",
        "report/cmc_decision_report.xml",
        "report/cmc_cvr_report.xml",
        "views/res_config_settings_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "cmc_direct_costing/static/src/cvr/**/*",
        ],
    },
    "post_init_hook": "post_init_hook",
    "assets": {
        "web.assets_backend": [
            "cmc_direct_costing/static/src/margin/**/*",
        ],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}
