"""Collect again the months that scripts/count_company_day_shift.sql lists, after the update (DL-549).

Usage: fill MONTHS with the utc_month and the company_month of each row, then
    python odoo-bin shell -c <config> -d <database> --no-http < scripts/refresh_company_day_months.py
Closed months and the quantities held by a confirmed activity-based run stay as they are. Nothing is saved until APPLY is True.
"""

from datetime import date

MONTHS = [
    # (company id, first day of the month), for example (1, date(2026, 10, 1)),
]
APPLY = False

Fact = env["cmc.measure.quantity"]  # noqa: F821
for company_id, month in sorted(set(MONTHS)):
    company = env["res.company"].browse(company_id)  # noqa: F821
    domain = [("company_id", "=", company_id), ("version_id", "=", False), ("date", "=", month), ("origin", "=", "automatic")]
    before = {driver.id: quantity for driver, quantity in Fact._read_group(domain, ["driver_id"], ["quantity:sum"])}
    Fact._cmc_refresh_feeders(month, month, company=company)
    env.flush_all()  # noqa: F821
    after = {driver.id: quantity for driver, quantity in Fact._read_group(domain, ["driver_id"], ["quantity:sum"])}
    for driver_id in sorted(before.keys() | after.keys()):
        if before.get(driver_id, 0.0) != after.get(driver_id, 0.0):
            name = env["cmc.cost.driver"].browse(driver_id).display_name  # noqa: F821
            print(company.name, month, name, before.get(driver_id, 0.0), "->", after.get(driver_id, 0.0))
if APPLY:
    env.cr.commit()  # noqa: F821
    print("Saved.")
else:
    env.cr.rollback()  # noqa: F821
    print("Nothing saved: set APPLY = True to keep these figures.")
