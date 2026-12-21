"""Shared fixture of the Fase 2 area 01 lot A tests (FS-0105, FS-0111 RF-BAS-031).

A dedicated company with one final cost center «MON» (the demo data of the main company must not leak into the
period checks: cmc_account adds QC-02 (unclassified queue) and the other blocking checks to every period close), a Controller
(``group_cmc_manager``, DL-002) and an Analyst (``group_cmc_user``) of that company only.

The mixin is a plain class (no test methods): several test files reuse it.
"""

from contextlib import contextmanager
from datetime import date

from odoo.tests.common import new_test_user

OCT = date(2026, 10, 1)
OCT_DAY = date(2026, 10, 15)
OCT_SPAN = {"date_from": date(2026, 10, 1), "date_to": date(2026, 10, 31)}
SEP_DAY = date(2026, 9, 15)
NOV = date(2026, 11, 1)
NOV_DAY = date(2026, 11, 15)
DEC = date(2026, 12, 1)


class F201Mixin:
    @classmethod
    def _f201_setup(cls, label):
        eur = cls.env.ref("base.EUR")
        eur.active = True
        cls.company = cls.env["res.company"].create({"name": "F201 %s" % label, "currency_id": eur.id})
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.center = cls.env["account.analytic.account"].create(
            {"name": "F201 %s MON" % label, "plan_id": cls.plan.id, "cmc_center_type": "final", "company_id": cls.company.id}
        )
        common = {"company_id": cls.company.id, "company_ids": [(6, 0, cls.company.ids)]}
        cls.manager = new_test_user(
            cls.env, login="f201_%s_controller" % label.lower(), name="F201 %s Controller" % label,
            groups="base.group_user,cmc_base.group_cmc_manager", **common,
        )
        cls.analyst = new_test_user(
            cls.env, login="f201_%s_analyst" % label.lower(), name="F201 %s Analyst" % label,
            groups="base.group_user,cmc_base.group_cmc_user", **common,
        )
        cls.driver = cls.env["cmc.cost.driver"].create(
            {"name": "F201 %s m2" % label, "code": "F201%s" % label[:4].upper(), "company_id": cls.company.id}
        )

    @classmethod
    def _f201_cost(cls, amount, day, behavior="fixed", center=None, **vals):
        # AD-005: a cost is a negative analytic amount
        center = center or cls.center
        return cls.env["account.analytic.line"].create({
            "name": "F201 cost", "account_id": center.id, "amount": -amount, "date": day,
            "company_id": center.company_id.id, "cmc_behavior": behavior, **vals,
        })

    def _f201_period(self, month=OCT, version=False, company=None):
        return self.env["cmc.control.period"].create({
            "company_id": (company or self.company).id,
            "version_id": version.id if version else False,
            "date": month,
        })

    def _f201_close(self, month=OCT, version=False, company=None):
        period = self._f201_period(month, version=version, company=company)
        period.with_user(self.manager).action_close()
        return period

    def _f201_closing(self, compute=True, user=None, **vals):
        run = self.env["cmc.closing.run"].create(
            {"name": "F201 closing", **OCT_SPAN, "company_id": self.company.id, "method": "direct", **vals}
        )
        if compute:
            run.with_user(user or self.analyst).action_compute()
        return run

    def _f201_register(self, run):
        return self.env["cmc.run.register"].search([("res_model", "=", run._name), ("res_id", "=", run.id)])

    @contextmanager
    def _f201_capture_queries(self):
        # same hook as assertQueries, without its exact-match assertion
        queries = []
        yield from self._patchExecute(queries, flush=True)
