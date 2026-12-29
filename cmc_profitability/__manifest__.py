{
    "name": "CMC - Profitability",
    "version": "19.0.1.3.0",
    "category": "Accounting/Accounting",
    "summary": "Customer, product and channel profitability: layered margins, whale curve, cost-to-serve, "
    "price waterfall, supplier TCO, transfer pricing, SBU margin",
    "author": "Giulia De Marco",
    "license": "LGPL-3",
    "depends": ["cmc_abc", "cmc_account", "cmc_direct_costing", "cmc_fin_analysis"],
    "data": [
        "security/cmc_profitability_security.xml",
        "security/ir.model.access.csv",
        "data/cmc_profitability_data.xml",
        "views/cmc_profit_run_views.xml",
        "views/cmc_profit_result_views.xml",
        "views/cmc_transfer_charge_views.xml",
        "views/cmc_abc_activity_views.xml",
        "views/res_partner_views.xml",
        "views/cmc_responsibility_views.xml",
        "views/cmc_decision_drop_views.xml",
        "report/report_actions.xml",
        "views/cmc_profitability_menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "cmc_profitability/static/src/whale/**/*",
        ],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}
