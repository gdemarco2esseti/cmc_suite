"""Shared fixture of the Fase 2 area 01 lot D1 tests (FS-0111: profiles, perimeter security, cross-company blocks).

CONTRACT (lot D1, DL-111..DL-117; names fixed by the dev-lead)
- Profiles: ``cmc_base.group_cmc_responsible`` < ``cmc_base.group_cmc_direction`` (NEW) < ``group_cmc_user`` <
  ``group_cmc_manager``; ``cmc_account.group_cmc_accountant`` (NEW) and ``cmc_hr_timesheet.group_cmc_project_manager``
  (NEW) on separate privileges.
- ``account.analytic.account.cmc_manager_id`` (NEW): the manager of a center.
- ``res.users.cmc_perimeter_center_ids`` / ``cmc_perimeter_job_ids`` (NEW, computed, read-only).
- ``res.company.cmc_perimeter_subcenters`` (NEW, default True): the manager sees the sub-centers.
- Messages (§11): "You have no access to the data of center %s", "... of job %s", "The center belongs to another
  company".

Fixture (FS-0111 §7.1, October 2026): company «F2K Alfa Meccanica» (EUR); final centers MON 59,000.00 (40,000 + 19,000),
VER 31,000.00, MAN 15,000.00, MAG 10,000.00 = 115,000.00, plus a September cost of MON (5,000.00, history for AC-04);
responsibility center RESP-PROD (owner L. Gialli) grouping the four; M. Bianchi manager of MON, V. Verdi of VER, A. Neri
of MAG; P. Costa a responsible without centers (AC-04). A neutral account (not a center) carries a 700.00 cost.

Everything new in the contract is set CONDITIONALLY here (groups, fields), so that ``setUpClass`` never crashes on the
contract: each test calls ``_f2k_require(...)`` and goes red on its own, with the missing piece in the message.

The mixin is a plain class (no test methods): several test files of several modules reuse it.
"""

from datetime import date

from lxml import etree

from odoo import Command
from odoo.tests.common import new_test_user

OCT_FROM = date(2026, 10, 1)
OCT_DAY = date(2026, 10, 15)
OCT_TO = date(2026, 10, 31)
SEP_DAY = date(2026, 9, 15)

# spec figures are costs (positive); analytic amounts carry the Odoo cost sign (negative)
OCT_COSTS = {"MON": (40000.0, 19000.0), "VER": (31000.0,), "MAN": (15000.0,), "MAG": (10000.0,)}
MON_OCT, ALL_OCT, MON_SEP, NEUTRAL = 59000.0, 115000.0, 5000.0, 700.0

# contract keys (a missing one turns the tests that need it red, with this name in the message)
DIRECTION = "cmc_base.group_cmc_direction"
RESPONSIBLE = "cmc_base.group_cmc_responsible"
ACCOUNTANT = "cmc_account.group_cmc_accountant"
PROJECT_MANAGER = "cmc_hr_timesheet.group_cmc_project_manager"
MANAGER_FIELD = "account.analytic.account.cmc_manager_id"
PERIMETER_CENTERS = "res.users.cmc_perimeter_center_ids"
PERIMETER_JOBS = "res.users.cmc_perimeter_job_ids"
SUBCENTERS = "res.company.cmc_perimeter_subcenters"

CENTER_MSG = "no access to the data of center %s"
JOB_MSG = "no access to the data of job %s"
# why the whole sentence: the core check_company message already says "... belongs to another company"
COMPANY_MSG = "The center belongs to another company"


class F201kMixin:
    @classmethod
    def _f2k_setup(cls, label="F2K"):
        cls._f2k_missing = set()
        for key in (MANAGER_FIELD, PERIMETER_CENTERS, PERIMETER_JOBS, SUBCENTERS):
            model, fname = key.rsplit(".", 1)
            if fname not in cls.env[model]._fields:
                cls._f2k_missing.add(key)
        eur = cls.env.ref("base.EUR")
        eur.active = True
        cls.company = cls.env["res.company"].create({"name": "%s Alfa Meccanica" % label, "currency_id": eur.id})
        cls.env.user.company_ids = [Command.link(cls.company.id)]
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        cls.plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.centers = cls.env["account.analytic.account"]
        for code in OCT_COSTS:
            center = cls._f2k_center(code)
            setattr(cls, code.lower(), center)
            cls.centers |= center
        cls.neutral = cls.env["account.analytic.account"].create(
            {"name": "%s Generic" % label, "code": "GEN", "plan_id": cls.plan.id, "company_id": cls.company.id}
        )

        login = label.lower()
        cls.bianchi = cls._f2k_user("%s_bianchi" % login, "M. Bianchi", RESPONSIBLE)
        cls.gialli = cls._f2k_user("%s_gialli" % login, "L. Gialli", RESPONSIBLE)
        cls.costa = cls._f2k_user("%s_costa" % login, "P. Costa", RESPONSIBLE)
        cls.neri = cls._f2k_user("%s_neri" % login, "A. Neri", RESPONSIBLE)
        cls.verdi = cls._f2k_user("%s_verdi" % login, "V. Verdi", RESPONSIBLE)
        cls.direction = cls._f2k_user("%s_direction" % login, "D. Direzione", DIRECTION)
        cls.analyst = cls._f2k_user("%s_analyst" % login, "A. Analista", "cmc_base.group_cmc_user")
        cls.controller = cls._f2k_user("%s_controller" % login, "C. Controller", "cmc_base.group_cmc_manager")

        cls._f2k_set_manager(cls.mon, cls.bianchi)
        cls._f2k_set_manager(cls.ver, cls.verdi)
        cls._f2k_set_manager(cls.mag, cls.neri)
        cls.resp_prod = cls.env["cmc.responsibility.center"].create({
            "name": "RESP-PROD", "owner_id": cls.gialli.id, "company_id": cls.company.id,
            "center_ids": [Command.set(cls.centers.ids)],
        })

        cls.oct_lines = cls.env["account.analytic.line"]
        for code, amounts in OCT_COSTS.items():
            for amount in amounts:
                cls.oct_lines |= cls._f2k_cost(getattr(cls, code.lower()), amount, OCT_DAY)
        cls.mon_sep = cls._f2k_cost(cls.mon, MON_SEP, SEP_DAY)
        cls.neutral_line = cls._f2k_cost(cls.neutral, NEUTRAL, OCT_DAY)

    # ---- builders ----------------------------------------------------------------------------------

    @classmethod
    def _f2k_center(cls, code, parent=None, plan=None, company=None):
        vals = {
            "name": "F2K %s" % code, "code": code, "plan_id": (plan or cls.plan).id, "cmc_center_type": "final",
            "company_id": (company or cls.company).id,
        }
        if parent:
            vals["cmc_parent_id"] = parent.id
        return cls.env["account.analytic.account"].create(vals)

    @classmethod
    def _f2k_cost(cls, center, amount, day, **vals):
        # AD-005: a cost is a negative analytic amount
        return cls.env["account.analytic.line"].create({
            "name": "F2K cost %s" % center.code, "account_id": center.id, "amount": -amount, "date": day,
            "company_id": center.company_id.id, "cmc_behavior": "fixed", **vals,
        })

    @classmethod
    def _f2k_user(cls, login, name, *xmlids, companies=None):
        """A user with base.group_user + the given groups; a group the contract has not created yet is recorded as
        missing (not a setup crash)."""
        companies = companies or cls.company
        groups = cls.env.ref("base.group_user")
        for xmlid in xmlids:
            group = cls.env.ref(xmlid, raise_if_not_found=False)
            if group:
                groups |= group
            else:
                cls._f2k_missing.add(xmlid)
        return new_test_user(
            cls.env, login=login, name=name, group_ids=groups.ids, company_id=companies[:1].id,
            company_ids=[Command.set(companies.ids)],
        )

    @classmethod
    def _f2k_set_manager(cls, center, user):
        if MANAGER_FIELD not in cls._f2k_missing:
            center.cmc_manager_id = user

    # ---- assertions helpers ------------------------------------------------------------------------

    def _f2k_require(self, *keys):
        missing = sorted(set(keys) & self._f2k_missing)
        if missing:
            self.fail("D1 contract missing: %s" % ", ".join(missing))

    def _f2k_lines(self, user, domain=()):
        """The cost lines of the fixture company the user can see (rules apply: never superuser)."""
        self.env.invalidate_all()
        env = self.env(user=user, su=False)
        self.assertFalse(env.su, "precondition: the perimeter is checked without superuser")
        return env["account.analytic.line"].search([("company_id", "=", self.company.id), *domain])

    def _f2k_total(self, user, domain=()):
        """Total cost (positive) the user sees, through read_group as the pivot does."""
        self.env.invalidate_all()
        Line = self.env(user=user, su=False)["account.analytic.line"]
        rows = Line._read_group([("company_id", "=", self.company.id), *domain], aggregates=["amount:sum"])
        return -(rows[0][0] or 0.0)

    def _f2k_form(self, user, model, view_xmlid=None):
        """(arch, web_read specification) of the form `user` gets, built as the web client does from the view."""
        Model = self.env(user=user, su=False)[model]
        view_id = self.env.ref(view_xmlid).id if view_xmlid else False
        arch = etree.fromstring(Model.get_views([(view_id, "form")])["views"]["form"]["arch"])

        def spec(node, model_name):
            result = {}
            for child in node:
                if child.tag != "field":
                    result.update(spec(child, model_name))
                    continue
                field = self.env[model_name]._fields[child.get("name")]
                sub = {}
                if field.relational:
                    sub = {"fields": spec(child, field.comodel_name) or {"display_name": {}}}
                result[field.name] = sub
            return result

        return arch, spec(arch, model)

    def _f2k_queries(self, func):
        """Number of SQL queries run by ``func`` (cold record cache)."""
        self.env.flush_all()
        self.env.invalidate_all()
        before = self.env.cr.sql_log_count
        func()
        return self.env.cr.sql_log_count - before
