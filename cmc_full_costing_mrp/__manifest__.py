{
    "name": "CMC - Full Costing MRP Bridge",
    "summary": "Machine hours per product from the work orders, standard use from the routings, hourly cost proposed to the work centers",
    "version": "19.0.1.0.0",
    "category": "Accounting/Management Control",
    "license": "LGPL-3",
    "author": "Giulia De Marco",
    # why both: the cost pools (cmc_full_costing) read the work order hours cmc_mrp books on the centers
    "depends": ["cmc_full_costing", "cmc_mrp"],
    "data": [
        "security/cmc_workcenter_rate_security.xml",
        "security/ir.model.access.csv",
        "views/cmc_workcenter_rate_views.xml",
    ],
    "installable": True,
    "auto_install": True,
}
