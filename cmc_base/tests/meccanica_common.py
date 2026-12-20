"""Shared fixture: the guide case «Meccanica Esempio S.r.l.», January 2027 (FS-0203 §8, FS-0204 §7.1, FS-0207 §7.1).

First total per center, split fixed / variable (FS-0203 §8 «Prima», FS-0204 §8.1, FS-0207 §7.1 step 1):
  TAG 45.200,00 = F 38.000,00 + V 7.200,00 (energia)       final
  MON 27.250,00 = F 23.650,00 + V 3.600,00                  final
  MAN 28.820,00 = F 24.100,00 + V 4.720,00                  auxiliary
  LOG 18.010,00 = F 17.650,00 + V   360,00                  auxiliary
  (MON's split is derived: V 5.455,10 - V received 1.855,10 = 3.600,00.)
Services (FS-0203 §8.1): MAN hours TAG 250, MON 150, LOG 100; LOG movements TAG 600, MON 300, MAN 100.

Reciprocal: MAN 31.245,92, LOG 24.259,18; TAG receives 30.178,47 = V 3.224,90 + F 26.953,57, MON 16.651,53 =
V 1.855,10 + F 14.796,43 (the variable vector 4.720 / 360 solved on the same system: MAN_V 4.853,06,
LOG_V 1.330,61). Second total TAG 75.378,47 = CF 64.953,57 + CV 10.424,90; MON 43.901,53 = 38.446,43 + 5.455,10.

The mixin is a plain class (no test methods): cmc_full_costing imports it for the I3 cross-engine test.
"""

from datetime import date

JAN27 = {"date_from": date(2027, 1, 1), "date_to": date(2027, 1, 31)}
DAY27 = date(2027, 1, 15)

OWN_COSTS = {  # center code: (type, fixed, variable)
    "TAG": ("final", 38000.00, 7200.00),
    "MON": ("final", 23650.00, 3600.00),
    "MAN": ("auxiliary", 24100.00, 4720.00),
    "LOG": ("auxiliary", 17650.00, 360.00),
}
SERVICES = (
    ("MAN", "TAG", 250.0), ("MAN", "MON", 150.0), ("MAN", "LOG", 100.0),
    ("LOG", "TAG", 600.0), ("LOG", "MON", 300.0), ("LOG", "MAN", 100.0),
)


class MeccanicaMixin:
    """Builds the Meccanica centers, costs and services in a dedicated company (a closing reads every center of
    its company: demo data must not leak in)."""

    @classmethod
    def _meccanica_setup(cls, label):
        eur = cls.env.ref("base.EUR")
        eur.active = True
        company = cls.env["res.company"].create({"name": "MEC %s" % label, "currency_id": eur.id})
        plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        centers = {}
        for code, (ctype, fixed, variable) in OWN_COSTS.items():
            centers[code] = cls.env["account.analytic.account"].create(
                {"name": "MEC %s %s" % (label, code), "plan_id": plan.id, "cmc_center_type": ctype, "company_id": company.id}
            )
            cls._mec_cost(centers[code], fixed, "fixed")
            cls._mec_cost(centers[code], variable, "variable")
        drivers = {
            "MAN": cls.env["cmc.cost.driver"].create({"name": "MEC %s ore manutenzione" % label, "code": "MECMAN", "company_id": company.id}),
            "LOG": cls.env["cmc.cost.driver"].create({"name": "MEC %s movimentazioni" % label, "code": "MECLOG", "company_id": company.id}),
        }
        for provider, receiver, qty in SERVICES:
            cls.env["cmc.center.service"].create({
                "provider_id": centers[provider].id, "receiver_id": centers[receiver].id,
                "driver_id": drivers[provider].id, "quantity": qty, "company_id": company.id,
            })
        return company, plan, centers

    @classmethod
    def _mec_cost(cls, center, amount, behavior, **vals):
        # AD-005: a cost is a negative analytic amount
        return cls.env["account.analytic.line"].create({
            "name": "MEC %s" % (behavior or "unclassified"), "account_id": center.id, "amount": -amount, "date": DAY27,
            "company_id": center.company_id.id, "cmc_behavior": behavior, "cmc_directness": "indirect", **vals,
        })

    @classmethod
    def _mec_closing(cls, company, method="reciprocal", compute=True, **vals):
        closing = cls.env["cmc.closing.run"].create({
            "name": "MEC closing %s" % method, **JAN27, "company_id": company.id, "method": method, **vals,
        })
        if compute:
            closing.action_compute()
        return closing

    @staticmethod
    def _mec_line(closing, center):
        return closing.line_ids.filtered(lambda line: line.center_id == center)
