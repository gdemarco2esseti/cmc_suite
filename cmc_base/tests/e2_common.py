"""Shared fixture of the lot E2 tests (FS-0104 drivers, measures, capacity; QC-08).

CONTRACT: docs/plans/2026-12-21-lotto-E2-contract.md.

On top of the F201 fixture (dedicated company, Controller ``manager``, Analyst ``analyst``): the four centres of the
spec example (MON Montaggio, VER Verniciatura, MAG Magazzino, AMM Amministrazione, with their codes), A. Neri (the
person the floor-area measure is asked to, a Controlling User), an internal user without any CdG group
(``outsider``), the floor-area driver (stock, manual) and the direct-labour-hours driver (flow).

The mixin is a plain class (no test methods): several test files reuse it.
"""

import base64
from datetime import date

from odoo.tests.common import new_test_user

from .f2_01_common import OCT, F201Mixin

AUG = date(2026, 8, 1)
SEP = date(2026, 9, 1)
NOTE = "Planimetria rev. 2025"


class E2Mixin(F201Mixin):
    @classmethod
    def _e2_setup(cls, label):
        cls._f201_setup(label)
        tag = label.lower()
        common = {"company_id": cls.company.id, "company_ids": [(6, 0, cls.company.ids)]}
        cls.neri = new_test_user(
            cls.env, login="e2_%s_neri" % tag, name="A. Neri", groups="base.group_user,cmc_base.group_cmc_user", **common
        )
        cls.outsider = new_test_user(cls.env, login="e2_%s_outsider" % tag, name="E2 %s outsider" % label, groups="base.group_user", **common)
        Center = cls.env["account.analytic.account"]
        cls.mon, cls.ver, cls.mag, cls.amm = Center.create([
            {"name": name, "code": code, "plan_id": cls.plan.id, "company_id": cls.company.id, "cmc_center_type": "intermediate"}
            for code, name in (("MON", "Montaggio"), ("VER", "Verniciatura"), ("MAG", "Magazzino"), ("AMM", "Amministrazione"))
        ])
        Driver = cls.env["cmc.cost.driver"]
        cls.m2 = Driver.create({
            "name": "E2 %s Superficie m2" % label, "code": "E2%sM2" % label[:4].upper(), "company_id": cls.company.id,
            "source": "manual", "period_behavior": "stock", "use_location": True,
        })
        cls.hours = Driver.create({
            "name": "E2 %s Ore MOD" % label, "code": "E2%sH" % label[:4].upper(), "company_id": cls.company.id,
            "source": "manual", "period_behavior": "flow", "use_center_output": True,
        })

    # ---- helpers ---------------------------------------------------------------------------------------------------

    def _measure(self, driver, center, quantity, month=OCT, user=None, note=NOTE, **vals):
        """A measure typed by `user` (default the Analyst); note=None leaves the note out."""
        values = {
            "driver_id": driver.id, "center_id": center.id, "company_id": self.company.id, "date": month, "quantity": quantity, **vals,
        }
        if note is not None:
            values["note"] = note
        return self.env["cmc.measure.quantity"].with_user(user or self.analyst).create(values)

    def _engine_measure(self, driver, center, quantity, month=OCT, **vals):
        """A measure written by the superuser (engines, scripts): the hand-entry rules do not apply to it."""
        return self.env["cmc.measure.quantity"].create({
            "driver_id": driver.id, "center_id": center.id, "company_id": self.company.id, "date": month, "quantity": quantity, **vals,
        })

    def _count_queries(self, func):
        self.env.flush_all()
        self.env.invalidate_all()
        before = self.env.cr.sql_log_count
        func()
        self.env.flush_all()
        return self.env.cr.sql_log_count - before

    @staticmethod
    def _csv(rows):
        """CSV file (header + rows) of the measure import, base64 as a Binary field wants it."""
        lines = ["driver_code,center_code,quantity,note"] + [",".join(str(cell) for cell in row) for row in rows]
        return base64.b64encode(("\n".join(lines) + "\n").encode())
