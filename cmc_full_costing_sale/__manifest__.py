{
    "name": "CMC - Full Costing Sales Bridge",
    "summary": "Check a quotation against the cost sheets; salespeople see the outcome, not the costs",
    "version": "19.0.1.0.0",
    "category": "Accounting/Management Control",
    "license": "LGPL-3",
    "author": "Giulia De Marco",
    "depends": ["cmc_full_costing", "sale"],
    "data": ["security/cmc_full_costing_sale_security.xml", "views/sale_order_views.xml", "views/cmc_offer_check_views.xml"],
    "installable": True,
    "auto_install": True,
}
