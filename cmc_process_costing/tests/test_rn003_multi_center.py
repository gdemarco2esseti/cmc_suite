"""RN-003 — a cost line carrying a center in two plan columns is ONE cost, of ONE center (the first in plan order).

Fixture: the WP-06 network (D1 Assembly: materials 52,000, conversion 50,000 without the closing) + a final center V
on another root plan, and 400 of overhead on D1 whose other plan column also carries V. The department cost read by
a process run is D1's: conversion 50,400; a run on V reads nothing.
"""

from odoo.tests.common import tagged

from .common import ProcessCase


@tagged("post_install", "-at_install")
class TestRn003ProcessMultiCenter(ProcessCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        roots = cls.env["account.analytic.plan"].search([("parent_id", "=", False)])
        cls.plan_alt = roots.filtered(lambda p: p._column_name() != "account_id")[:1] or cls.env["account.analytic.plan"].create(
            {"name": "RN3 PRC alt plan"}
        )
        cls.v = cls.AA.create({"name": "RN3 PRC Assembly V", "plan_id": cls.plan_alt.id, "cmc_center_type": "final", "company_id": cls.company.id})
        cls.twice = cls._indirect(cls.d1, 400.0)
        cls.twice[cls.plan_alt._column_name()] = cls.v

    def test_rn003_fixture_first_center_is_d1(self):
        self.assertEqual(self.twice.cmc_center_id, self.d1)

    def test_rn003_first_center_reads_the_line(self):
        # RN-003: D1's conversion = 30,000 MOD + 20,000 overhead + 400
        run = self._run(prefill=False, compute=False)
        self.assertEqual(run._cmc_read_period_costs(), (52000.0, 50400.0))

    def test_rn003_second_center_reads_nothing(self):
        # RN-003: a process run on V does not read the line again
        run = self._run(center=self.v, prefill=False, compute=False)
        self.assertEqual(run._cmc_read_period_costs(), (0.0, 0.0))
