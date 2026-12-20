"""Fix pre-corso, corsia B2 - rate registry and plan version (K6, K7, K8, K9, M16).

CONTRACT (DISPATCH_fix.md par. 1)
- K7 / AD-120: AbstractModel ``cmc.rate.holder.mixin`` inherited by ``cmc.rate``; non-stored
  ``holder_ref = fields.Reference(selection="_selection_holder_ref", compute, inverse)`` over the existing
  ``holder_model`` / ``holder_id`` columns. ``create`` / ``write`` with ``holder_ref`` alone fill the columns
  before ``super()`` (H3: the columns are NOT NULL). Registry ``_cmc_rate_holder_models() -> [(model, label)]``
  extended with ``super()``; ``_selection_holder_ref()`` = the registry filtered on installed models;
  ``_check_holder_model``: a ``holder_model`` outside the registry -> ValidationError.
- K8 / AD-121 / M114: ``cmc.plan.version.rate_ids`` One2many ``cmc.rate`` on ``origin_id`` with
  ``context={"default_origin_model": "cmc.plan.version"}`` (H4), ``copy=False``.
  ``_cmc_rates_are_outputs()`` = the ``standard`` versions: their rates are deleted by the reset and not copied.
- K6 / F13: ``cmc.rate._cmc_publish(origin, rows, replace=False)``; ``_cmc_publish_conflicts(origin, rows)``
  = existing rates of ``origin`` on the same (holder, driver, component, element, month) key.
- K9 / AD-122: ``cmc.plan.version._cmc_scenario_evaluator_selection(versioned_only=False) -> [(key, name)]``.
- M16: ``cmc.plan.version._cmc_not_computed_message()`` -> "<names> is not approved: ..." (B1 hook, B2 override).
"""

from datetime import date
from unittest.mock import patch

import psycopg2

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger


@tagged("post_install", "-at_install")
class TestFixCourseB2Rates(TransactionCase):
    """K6/K7/K8/K9/M16: rates are entered by holder, owned by their version, replaced on republication."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Rate = cls.env["cmc.rate"]
        cls.Version = cls.env["cmc.plan.version"]
        plan = cls.env["account.analytic.plan"].search([("parent_id", "=", False)]).filtered(
            lambda p: p._column_name() == "account_id"
        )[:1]
        cls.center = cls.env["account.analytic.account"].create(
            {"name": "B2 rate center", "plan_id": plan.id, "cmc_center_type": "final"}
        )
        cls.hours = cls.env["cmc.cost.driver"].create({"name": "B2 machine hours", "code": "B2RATEMH"})
        cls.partner = cls.env["res.partner"].create({"name": "B2 holder customer"})
        cls.cost_object = cls.env["cmc.cost.object"]._cmc_ensure_objects(cls.partner, object_type="customer")
        cls.user = new_test_user(cls.env, login="b2_rate_user", groups="cmc_base.group_cmc_user")
        cls.manager = new_test_user(cls.env, login="b2_rate_manager", groups="cmc_base.group_cmc_manager")

    def _version(self, version_type="budget", **kw):
        vals = {
            "name": "B2 %s" % version_type, "version_type": version_type,
            "date_from": date(2026, 1, 1), "date_to": date(2026, 12, 31),
        }
        vals.update(kw)
        return self.Version.create(vals)

    def _row(self, day, value, **kw):
        return {"holder": self.center, "driver": self.hours, "date": day, "value": value, **kw}

    def _rate_vals(self, version, **kw):
        vals = {
            "holder_model": "account.analytic.account", "holder_id": self.center.id, "driver_id": self.hours.id,
            "date": date(2026, 3, 1), "value": 10.0,
        }
        vals.update(kw)
        return vals

    # ---- K7 / AD-120: holder as a Reference ---------------------------------------------

    def test_k7_rate_inherits_holder_mixin(self):
        # K7 / AD-120: one mixin for every rate-like holder (rate, decision activity, variables, LCC lines)
        self.assertIn("cmc.rate.holder.mixin", self.env)
        self.assertIsInstance(self.Rate, type(self.env["cmc.rate.holder.mixin"]))
        field = self.Rate._fields.get("holder_ref")
        self.assertTrue(field, "cmc.rate.holder_ref is missing")
        self.assertEqual(field.type, "reference")
        self.assertFalse(field.store, "holder_ref is a view on the two columns, never stored (AD-120)")

    def test_k7_registry_lists_centers_and_cost_objects(self):
        # K7: cmc_base registers cost centers and cost objects; the selection keeps installed models only
        registered = {model for model, _label in self.Rate._cmc_rate_holder_models()}
        self.assertLessEqual({"account.analytic.account", "cmc.cost.object"}, registered)
        selection = {model for model, _label in self.Rate._selection_holder_ref()}
        self.assertLessEqual({"account.analytic.account", "cmc.cost.object"}, selection)
        self.assertTrue(all(model in self.env for model in selection))

    def test_k7_user_creates_rate_with_holder_ref_only(self):
        # K7 / H3: a Controlling User types the holder in one field; the NOT NULL columns are filled before INSERT
        version = self._version()
        rate = self.Rate.with_user(self.user).create({
            "holder_ref": "account.analytic.account,%d" % self.center.id, "driver_id": self.hours.id,
            "date": date(2026, 3, 1), "value": 12.0, "origin_model": "cmc.plan.version", "origin_id": version.id,
        })
        self.assertRecordValues(rate, [{"holder_model": "account.analytic.account", "holder_id": self.center.id}])
        self.assertEqual(rate.holder_ref, self.center)

    def test_k7_holder_ref_reads_the_columns(self):
        # K7: the compute reads holder_model/holder_id (rates published by engines show their holder)
        version = self._version()
        rate = self.Rate._cmc_publish(version, [{"holder": self.cost_object, "driver": self.hours,
                                                 "date": date(2026, 3, 1), "value": 4.0}])
        self.assertEqual(rate.holder_ref, self.cost_object)

    def test_k7_write_holder_ref_updates_columns(self):
        # K7: writing the Reference moves the holder on both columns
        version = self._version()
        rate = self.Rate.create(self._rate_vals(version, origin_model="cmc.plan.version", origin_id=version.id))
        rate.with_user(self.user).write({"holder_ref": "cmc.cost.object,%d" % self.cost_object.id})
        self.assertRecordValues(rate, [{"holder_model": "cmc.cost.object", "holder_id": self.cost_object.id}])

    def test_k7_holder_outside_registry_rejected(self):
        # K7: a holder model nobody registered is a typo or a foreign record -> ValidationError
        version = self._version()
        with self.assertRaises(ValidationError):
            self.Rate.create(self._rate_vals(
                version, holder_model="res.partner", holder_id=self.partner.id,
                origin_model="cmc.plan.version", origin_id=version.id,
            ))

    # ---- K8 / AD-121 / M114: rate card on the version -----------------------------------

    def test_k8_rate_from_version_lines_gets_origin_model(self):
        # K8 / H4: the core filters origin_model on read but does not set it on create: the field context does
        version = self._version()
        version.write({"rate_ids": [Command.create({
            "holder_model": "account.analytic.account", "holder_id": self.center.id,
            "driver_id": self.hours.id, "date": date(2026, 3, 1), "value": 7.0,
        })]})
        rate = version.rate_ids
        self.assertEqual(len(rate), 1)
        self.assertRecordValues(rate, [{"origin_model": "cmc.plan.version", "origin_id": version.id, "value": 7.0}])
        field = self.Version._fields["rate_ids"]
        self.assertFalse(field.copy, "rate_ids is copy=False: copy() decides (M114)")

    def test_k8_rate_card_ignores_other_origins(self):
        # K8: a run rate with the same id as the version is not on its rate card (origin_model domain)
        version = self._version()
        mine = self.Rate._cmc_publish(version, [self._row(date(2026, 3, 1), 5.0)])
        self.assertEqual(version.rate_ids, mine)

    def test_k8_approved_version_refuses_new_rate_line(self):
        # K8 / AD-108: the rates of an approved version are locked with it
        version = self._version()
        version.with_user(self.manager).action_approve()
        with self.assertRaises(UserError):
            version.write({"rate_ids": [Command.create({
                "holder_model": "account.analytic.account", "holder_id": self.center.id,
                "driver_id": self.hours.id, "date": date(2026, 3, 1), "value": 7.0,
            })]})

    def test_m114_rates_are_outputs_only_for_standard(self):
        # M114 / K8: standard rates are results of the standard, budget/forecast rates are inputs
        budget = self._version("budget")
        forecast = self._version("forecast")
        standard = self._version("standard")
        self.assertEqual((budget | forecast | standard)._cmc_rates_are_outputs(), standard)

    def test_m114_reset_of_standard_deletes_its_rates(self):
        # M114: a reopened standard republishes at the next approval, its old rates must not survive the reset
        standard = self._version("standard")
        rate = self.Rate._cmc_publish(standard, [self._row(date(2026, 3, 1), 9.0)])
        standard.with_user(self.manager).action_approve()
        standard.with_user(self.manager).action_reset_to_draft()
        self.assertFalse(rate.exists())
        self.assertEqual(standard.state, "draft")

    def test_m114_reset_of_budget_and_forecast_keeps_rates(self):
        # M114 / risk 8: budget and forecast rates are typed inputs, the reset keeps them
        for version_type in ("budget", "forecast"):
            version = self._version(version_type)
            rate = self.Rate._cmc_publish(version, [self._row(date(2026, 3, 1), 9.0)])
            version.with_user(self.manager).action_approve()
            version.with_user(self.manager).action_reset_to_draft()
            self.assertTrue(rate.exists(), "%s rates are inputs and survive the reset" % version_type)

    def test_m114_copy_of_standard_does_not_copy_rates(self):
        # M114: a copied standard has no rates until it is approved
        standard = self._version("standard")
        self.Rate._cmc_publish(standard, [self._row(date(2026, 3, 1), 9.0)])
        new = standard.copy()
        self.assertFalse(self.Rate.search([("origin_model", "=", "cmc.plan.version"), ("origin_id", "=", new.id)]))

    def test_m114_copy_of_budget_copies_rates(self):
        # M114 / AD-121: the rate card of a budget is part of the plan, the copy carries it
        budget = self._version("budget")
        self.Rate._cmc_publish(budget, [self._row(date(2026, 3, 1), 9.0)])
        new = budget.copy()
        copied = self.Rate.search([("origin_model", "=", "cmc.plan.version"), ("origin_id", "=", new.id)])
        self.assertEqual(copied.mapped("value"), [9.0])

    # ---- K6 / F13: publish with replace -------------------------------------------------

    def test_k6_publish_on_existing_key_without_replace_fails(self):
        # K6 / AD-108: the unique key still holds when the caller does not ask to replace
        version = self._version()
        self.Rate._cmc_publish(version, [self._row(date(2026, 3, 1), 10.0)])
        with self.assertRaises(psycopg2.IntegrityError), mute_logger("odoo.sql_db"), self.env.cr.savepoint():
            self.Rate._cmc_publish(version, [self._row(date(2026, 3, 1), 11.0)])
            self.env.flush_all()

    def test_k6_publish_conflicts_returns_exactly_the_collisions(self):
        # K6 / F13: same holder, driver, component, element and MONTH of the same origin; nothing else
        version = self._version()
        other_version = self._version(name="B2 other budget")
        clash = self.Rate._cmc_publish(version, [self._row(date(2026, 3, 1), 10.0)])
        self.Rate._cmc_publish(version, [self._row(date(2026, 3, 1), 3.0, component="fixed")])
        self.Rate._cmc_publish(other_version, [self._row(date(2026, 3, 1), 10.0)])
        self.Rate._cmc_publish(version, [self._row(date(2026, 5, 1), 10.0)])
        rows = [self._row(date(2026, 3, 15), 20.0), self._row(date(2026, 4, 1), 30.0)]
        conflicts = self.Rate._cmc_publish_conflicts(version, rows)
        self.assertEqual(conflicts._name, "cmc.rate")
        self.assertEqual(set(conflicts.ids), set(clash.ids))

    def test_k6_publish_replace_swaps_the_rate(self):
        # K6 / F13: replace=True deletes the colliding rate and creates the new one; other keys untouched
        version = self._version()
        old = self.Rate._cmc_publish(version, [self._row(date(2026, 3, 1), 10.0)])
        kept = self.Rate._cmc_publish(version, [self._row(date(2026, 3, 1), 3.0, component="fixed")])
        new = self.Rate._cmc_publish(
            version, [self._row(date(2026, 3, 15), 20.0), self._row(date(2026, 4, 1), 30.0)], replace=True
        )
        self.env.flush_all()
        self.assertFalse(old.exists())
        self.assertTrue(kept.exists())
        self.assertEqual(sorted(new.mapped("value")), [20.0, 30.0])
        self.assertEqual(
            sorted(version.rate_ids.mapped(lambda r: (r.component, r.date, r.value))),
            [("fixed", date(2026, 3, 1), 3.0), ("total", date(2026, 3, 1), 20.0), ("total", date(2026, 4, 1), 30.0)],
        )

    def test_k6_publish_replace_on_approved_version_refused(self):
        # K6: replace does not bypass the version lock
        version = self._version()
        old = self.Rate._cmc_publish(version, [self._row(date(2026, 3, 1), 10.0)])
        version.with_user(self.manager).action_approve()
        with self.assertRaises(UserError):
            self.Rate._cmc_publish(version, [self._row(date(2026, 3, 1), 20.0)], replace=True)
        self.assertTrue(old.exists())

    def test_k6_user_replaces_rates_on_draft_version(self):
        # K6: a Controlling User maintains the rate card of a draft version
        version = self._version()
        old = self.Rate._cmc_publish(version, [self._row(date(2026, 3, 1), 10.0)])
        new = self.Rate.with_user(self.user)._cmc_publish(version, [self._row(date(2026, 3, 1), 15.0)], replace=True)
        self.assertFalse(old.exists())
        self.assertEqual(new.value, 15.0)

    # ---- K9 / AD-122: evaluator selection -------------------------------------------------

    def test_k9_evaluator_selection_filters_versioned(self):
        # K9 / AD-122 (M109): comparison and consolidation list the versioned evaluators only
        Version = type(self.Version)
        entries = [
            {"key": "b2_versioned", "name": "B2 Versioned", "versioned": True, "prepare": lambda version, param=None: {}},
            {"key": "b2_flat", "name": "B2 Flat", "versioned": False, "prepare": lambda version, param=None: {}},
        ]
        with patch.object(Version, "_cmc_scenario_evaluators", lambda self: entries):
            self.assertEqual(
                self.Version._cmc_scenario_evaluator_selection(),
                [("b2_versioned", "B2 Versioned"), ("b2_flat", "B2 Flat")],
            )
            self.assertEqual(
                self.Version._cmc_scenario_evaluator_selection(versioned_only=True), [("b2_versioned", "B2 Versioned")]
            )

    # ---- M16: draft version message -------------------------------------------------------

    def test_m16_draft_version_message_says_not_approved(self):
        # M16: a consumer reading a draft version is told the version is not approved (not "not computed")
        version = self._version(name="B2 Draft Budget")
        message = version._cmc_not_computed_message()
        self.assertIn("B2 Draft Budget", message)
        self.assertIn("not approved", message)
        self.assertNotIn("not computed", message)
