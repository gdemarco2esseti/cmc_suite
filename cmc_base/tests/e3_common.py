"""Shared fixture of the lot E3 tests (FS-0102 cost behaviour, cost function from history).

CONTRACT: docs/plans/2026-12-21-lotto-E3-contract.md.

On top of the F201 fixture (dedicated EUR company, Controller ``manager``, Analyst ``analyst``): the centre SG
«Servizi generali», the nature «Energia elettrica», the driver «machine hours» and the twelve months of FS-0102 §8
(Nov 2025 - Oct 2026) as Actual cost lines (semi-variable) and Actual measures, an internal user without any CdG group
(``outsider``). Only fields that exist before E3 are used here: each test goes red on its own.

Hand computation (spec §8): high-low v = 5,100 / 540 = 9.4444, K = 4,311.11 (Jun-26 and Sep-26);
OLS v = 38,931,000 / 4,037,100 = 9.643308, K = 4,111.21, R2 = 0.998175; 12 points; range 560-1,100.
Without Jun-26 (560 h): 11 points, range 640-1,100.

The mixin is a plain class (no test methods): several test files reuse it.
"""

import re
from datetime import date

from odoo.tests.common import new_test_user

from .f2_01_common import F201Mixin

HISTORY_FROM = date(2025, 11, 1)
HISTORY_TO = date(2026, 10, 31)
MONTHS = [date(2025, 11, 1), date(2025, 12, 1)] + [date(2026, m, 1) for m in range(1, 11)]
HOURS = [820, 760, 900, 980, 1050, 700, 640, 560, 930, 1010, 1100, 1020]
COSTS = [11900, 11300, 12800, 13500, 14300, 10900, 10300, 9600, 13100, 13900, 14700, 14000]
JUN26 = date(2026, 6, 1)
NOV26 = date(2026, 11, 1)
OCT26_DAY = date(2026, 10, 15)
NOV26_DAY = date(2026, 11, 15)
# why 3 or more digits: the sequence is global and never rolled back, so a database that ran the suite many times passes 999
NUMBER = re.compile(r"^FC-\d{4}-\d{3,}$")

# exact messages of the contract
M_DRIVER = "Indicate the volume driver with respect to which the cost varies."
M_STEP = "For a step cost indicate the step width and the cost per step."
M_EXCLUDED = "Indicate why the month is excluded."
M_NOT_SEPARABLE = "The driver measure does not vary in the chosen months: cost and volume cannot be separated."


class E3Mixin(F201Mixin):
    @classmethod
    def _e3_setup(cls, label):
        cls._f201_setup(label)
        tag = label.lower()
        cls.outsider = new_test_user(
            cls.env, login="e3_%s_outsider" % tag, name="E3 %s outsider" % label, groups="base.group_user",
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
        )
        Center = cls.env["account.analytic.account"]
        cls.sg = Center.create({
            "name": "Servizi generali", "code": "SG", "plan_id": cls.plan.id, "company_id": cls.company.id,
            "cmc_center_type": "auxiliary",
        })
        cls.mon_e3 = Center.create({
            "name": "Montaggio", "code": "MON", "plan_id": cls.plan.id, "company_id": cls.company.id,
            "cmc_center_type": "intermediate",
        })
        cls.energy = cls.env["cmc.cost.element"].create(
            {"name": "Energia elettrica", "code": "E3%sENE" % label[:4].upper(), "company_id": cls.company.id}
        )
        cls.rent = cls.env["cmc.cost.element"].create(
            {"name": "Affitto capannone", "code": "E3%sAFF" % label[:4].upper(), "company_id": cls.company.id}
        )
        cls.mh = cls.env["cmc.cost.driver"].create(
            {"name": "machine hours", "code": "E3%sMH" % label[:4].upper(), "company_id": cls.company.id}
        )
        cls._e3_history(cls.sg, cls.energy, cls.mh, zip(MONTHS, HOURS, COSTS, strict=True))

    @classmethod
    def _e3_history(cls, center, element, driver, rows):
        """Actual cost lines (semi-variable) and Actual measures, one per month: rows = [(month, quantity, cost)].
        Written by the superuser, as the classification engine and the feeders do."""
        rows = list(rows)
        cls.env["account.analytic.line"].create([
            {"name": "E3 history", "account_id": center.id, "amount": -cost, "date": month.replace(day=10),
             "company_id": cls.company.id, "cmc_behavior": "semi_variable", "cmc_cost_element_id": element.id}
            for month, _qty, cost in rows
        ])
        cls.env["cmc.measure.quantity"].create([
            {"driver_id": driver.id, "center_id": center.id, "company_id": cls.company.id, "date": month, "quantity": qty}
            for month, qty, _cost in rows
        ])

    # ---- helpers ---------------------------------------------------------------------------------------------------

    def _function(self, user=None, **vals):
        """A cost function of energy x SG on the spec history, created by `user` (default the Analyst)."""
        values = {
            "name": "Energia SG", "company_id": self.company.id, "center_id": self.sg.id, "element_id": self.energy.id,
            "driver_id": self.mh.id, "behavior": "semi_variable", "method": "ols",
            "date_from": HISTORY_FROM, "date_to": HISTORY_TO, **vals,
        }
        return self.env["cmc.cost.function"].with_user(user or self.analyst).create(values)

    def _manual_function(self, fixed, rate, low, high, valid_from, **vals):
        """A function typed by the Controller (method manual), still Proposed."""
        return self._function(
            user=self.manager, method="manual", fixed_amount=fixed, variable_rate=rate, range_min=low, range_max=high,
            valid_from=valid_from, date_from=False, date_to=False, **vals,
        )

    def _count_queries(self, func):
        self.env.flush_all()
        self.env.invalidate_all()
        before = self.env.cr.sql_log_count
        func()
        self.env.flush_all()
        return self.env.cr.sql_log_count - before
