{
    "name": "CMC - Cost Management Suite (All-in-One)",
    "summary": "Installs the whole CMC suite (19 modules): base, ABC/TDABC, full "
               "and direct costing, joint costs, budget, job and standard costing, "
               "profitability, target/LCC, process costing, ABB, scenarios, KPI, "
               "financial analysis and the account/hr_timesheet/mrp bridges",
    "description": """
CMC - Cost Management Suite (All-in-One)
========================================

Umbrella module: installs the 19 modules of the CMC suite in one step. It adds no
models of its own.

* ``cmc_kpi_mrp`` is installed automatically (``cmc_kpi`` + ``cmc_mrp``).
* ``cmc_full_costing_mrp``, ``cmc_full_costing_stock``, ``cmc_full_costing_sale`` and ``cmc_full_costing_decision``
  are installed automatically with full costing and, in turn, manufacturing, stock valuation, sales and direct costing.
* ``cmc_full_costing_margin`` (full + direct costing) and ``cmc_direct_costing_budget`` (direct costing + budget) are
  installed automatically too.
* ``cmc_abc_comparison`` (ABC + full costing: traditional against ABC cost per product) is installed automatically
  on a new database; on an existing one install it by name.
* ``cmc_timesheet_grid`` is installed automatically only with Odoo Enterprise.
* Odoo apps pulled in by the bridges: Accounting, Timesheet, Manufacturing, Inventory.
* The app appears in the main menu as "Controllo di gestione".
""",
    "version": "19.0.1.4.0",
    "category": "Accounting/Accounting",
    "license": "LGPL-3",
    "author": "Giulia De Marco",
    "depends": [
        "cmc_base",
        "cmc_abc",
        "cmc_tdabc",
        "cmc_full_costing",
        "cmc_direct_costing",
        "cmc_joint_costs",
        "cmc_account",
        "cmc_fin_analysis",
        "cmc_hr_timesheet",
        "cmc_mrp",
        "cmc_budget",
        "cmc_job_costing",
        "cmc_standard_cost",
        "cmc_profitability",
        "cmc_target_lcc",
        "cmc_process_costing",
        "cmc_abb",
        "cmc_scenario",
        "cmc_kpi",
    ],
    "installable": True,
    "application": True,
    "auto_install": False,
}
