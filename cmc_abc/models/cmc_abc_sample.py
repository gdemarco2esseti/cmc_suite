"""Sample dictionary of a small manufacturer: the 13 macro-processes of the Process Classification Framework and 30 activities."""

from odoo.tools.translate import LazyTranslate

_lt = LazyTranslate(__name__)

# (process code, name, ((activity code, name, level), ...))
SAMPLE = (
    ("P-01", _lt("Understand markets and customers"), (
        ("S-01", _lt("Analyze customer needs"), "customer"),
        ("S-02", _lt("Measure customer satisfaction"), "customer"),
    )),
    ("P-02", _lt("Develop vision and strategy"), (
        ("S-03", _lt("Plan the business"), "facility"),
    )),
    ("P-03", _lt("Design products and services"), (
        ("S-04", _lt("Design new products"), "product"),
        ("S-05", _lt("Keep the bills of materials"), "product"),
    )),
    ("P-04", _lt("Market and sell"), (
        ("S-06", _lt("Visit customers"), "customer"),
        ("S-07", _lt("Prepare quotations"), "batch"),
        ("S-08", _lt("Enter customer orders"), "batch"),
    )),
    ("P-05", _lt("Produce and deliver products"), (
        ("S-09", _lt("Purchase materials"), "batch"),
        ("S-10", _lt("Receive goods"), "batch"),
        ("S-11", _lt("Schedule production"), "batch"),
        ("S-12", _lt("Set up machines"), "batch"),
        ("S-13", _lt("Machine the parts"), "unit"),
        ("S-14", _lt("Assemble products"), "unit"),
        ("S-15", _lt("Inspect quality"), "batch"),
        ("S-16", _lt("Ship orders"), "batch"),
    )),
    ("P-06", _lt("Produce and deliver services"), (
        ("S-17", _lt("Install at the customer"), "customer"),
    )),
    ("P-07", _lt("Invoice and serve customers"), (
        ("S-18", _lt("Issue invoices"), "batch"),
        ("S-19", _lt("Collect receivables"), "customer"),
        ("S-20", _lt("Handle customer complaints"), "customer"),
    )),
    ("P-08", _lt("Develop and manage human resources"), (
        ("S-21", _lt("Recruit and train staff"), "facility"),
        ("S-22", _lt("Run the payroll"), "facility"),
    )),
    ("P-09", _lt("Manage information resources"), (
        ("S-23", _lt("Maintain information systems"), "facility"),
    )),
    ("P-10", _lt("Manage financial and physical resources"), (
        ("S-24", _lt("Keep the general ledger"), "facility"),
        ("S-25", _lt("Manage the treasury"), "facility"),
        ("S-26", _lt("Maintain equipment"), "facility"),
    )),
    ("P-11", _lt("Manage the environment and safety"), (
        ("S-27", _lt("Ensure health and safety"), "facility"),
    )),
    ("P-12", _lt("Manage external relationships"), (
        ("S-28", _lt("Manage external relations"), "facility"),
    )),
    ("P-13", _lt("Manage improvement and change"), (
        ("S-29", _lt("Improve processes"), "facility"),
        ("S-30", _lt("Measure performance"), "facility"),
    )),
)
