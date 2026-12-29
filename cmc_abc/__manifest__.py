{
    "name": "CMC - Activity-Based Costing",
    "summary": "Multistage ABC and Activity-Based Management: process view, Pareto, performance measures, initiatives, benchmark, cost of quality",
    "version": "19.0.4.0.0",
    "category": "Accounting/Management Control",
    "license": "LGPL-3",
    "author": "Giulia De Marco",
    "depends": ["cmc_base", "mail", "product"],
    "data": [
        "security/ir.model.access.csv",
        "security/cmc_abc_security.xml",
        "data/cmc_abc_data.xml",
        "views/cmc_abc_views.xml",
        "views/cmc_abc_campaign_views.xml",
        "report/report_actions.xml",
    ],
    "installable": True,
    "auto_install": False,
}
