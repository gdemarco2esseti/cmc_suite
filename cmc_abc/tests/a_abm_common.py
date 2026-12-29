"""Shared builders of the FS-0410 (ABM) and FS-0412 (prototype, refresh) tests.

Figures come out of real runs of a model version valid in 2028: one resource and one cost element per amount, so that every pool of the spec is
exact to the cent. The runs carry their resource lines by hand, therefore they do not depend on the time surveys of lot A2.
"""

from datetime import date
from pathlib import Path

import polib

from odoo import Command

from .a_engine_common import AbcRunCase

JAN = (date(2028, 1, 1), date(2028, 1, 31))
FEB = (date(2028, 2, 1), date(2028, 2, 29))


class A8Case(AbcRunCase):
    """``CONTRACT`` and ``METHODS`` of each test class: what lot A8 adds (AbcRunCase names the missing pieces, one red per test)."""

    CONTRACT = {}
    METHODS = {}

    @classmethod
    def _e_missing_contract(cls):
        # a whole model missing: name it, instead of a KeyError while its methods are looked up
        absent = [name for name in {**cls.CONTRACT, **cls.METHODS} if name not in cls.env]
        return absent or super()._e_missing_contract()

    @classmethod
    def _e_build(cls):
        cls.model = cls._a_model("Model 2028", year=2028)
        cls.process = cls._e_process("A8P", cls.model)
        cls.serial = 0

    # ---- builders ---------------------------------------------------------

    @classmethod
    def _next(cls, prefix):
        cls.serial += 1
        return "%s%03d" % (prefix, cls.serial)

    @classmethod
    def _values(cls, *pairs):
        """Shipped attribute values, by (attribute, code)."""
        values = cls.env["cmc.attribute.value"]
        for attribute, code in pairs:
            value = values.search([("attribute_id.code", "=", attribute), ("attribute_id.company_id", "=", False), ("code", "=", code)])
            assert len(value) == 1, "shipped attribute value %s / %s" % (attribute, code)
            values |= value
        return values

    @classmethod
    def _work(cls, name, parts, *attributes, process=None, day=JAN[0], **vals):
        """An activity fed by ``parts`` = [(center, amount)]: one resource, one cost element and one ledger line each."""
        activity = cls._e_activity(
            name, cls._next("A8-"), process or cls.process, parts[0][0], "batch", cls.setups, cls.model,
            cmc_attribute_value_ids=[Command.set(cls._values(*attributes).ids)], **vals)
        resources = cls.env["cmc.abc.resource"]
        for center, amount in parts:
            code = cls._next("A8R")
            element = cls._e_element("Nature %s" % code, code)
            resources |= cls._e_resource("%s - %s" % (name, center.name), code, center, element, cls.model)
            if amount:
                cls._e_cost(center, amount, element, day)
        return activity, resources

    @classmethod
    def _run_vals(cls, works, span=JAN, quantities=None, **vals):
        """Every resource goes to its activity; every activity to P1 (``quantities``: activity -> [(cost object, quantity)])."""
        edges = []
        for activity, _resources in works:
            edges += [cls._e_edge(activity, obj, qty) for obj, qty in (quantities or {}).get(activity, [(cls.obj_p1, 1)])]
        return {
            "name": "A8 run", "company_id": cls.company_a.id, "model_id": cls.model.id, "date_from": span[0], "date_to": span[1],
            "resource_line_ids": [
                Command.create({"resource_id": resource.id, "activity_id": activity.id, "percent": 100})
                for activity, resources in works for resource in resources
            ],
            "line_ids": edges, **vals,
        }

    def _confirmed(self, vals, model=None):
        """Computed by the Analyst; the Controller approves the version and confirms the run."""
        run = self._e_compute(vals)
        model = model or self.model
        if model.state == "draft":
            self._e_approve(model)
        run.with_user(self.controller).action_cmc_confirm()
        return run

    # ---- readers ----------------------------------------------------------

    def _money(self, record, expected):
        for fname, amount in expected.items():
            self.assertAlmostEqual(record[fname], amount, places=2, msg=fname)

    def _count_queries(self, func):
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        func()
        self.env.flush_all()
        return self.cr.sql_log_count - start

    def _assert_italian(self, texts):
        """The Italian user reads the text of the spec (read from the catalogue, no language needed)."""
        catalogue = {entry.msgid: entry.msgstr for entry in polib.pofile(str(Path(__file__).parents[1] / "i18n" / "it.po"))}
        for source, italian in texts.items():
            with self.subTest(source=source):
                self.assertEqual(catalogue.get(source), italian)

    def _assert_screens(self, user, *xmlids):
        """The menu action exists and ``user`` can open its views and read its records."""
        for xmlid in xmlids:
            with self.subTest(action=xmlid, user=user.login):
                action = self.env.ref("cmc_abc.%s" % xmlid)
                records = self.env(user=user)[action.res_model]
                records.get_views([(False, mode) for mode in action.view_mode.split(",")])
                records.search([], limit=1)
