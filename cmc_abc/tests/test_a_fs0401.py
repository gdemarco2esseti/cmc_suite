"""FS-0401 - activity dictionary of a model version: level, type, process, macro-activity, ABM attributes, attribute campaign.

CONTRACT (see a_common)
- ``cmc.abc.campaign``: ``name``, ``model_id``, ``company_id``, ``blind`` (default True), ``state`` draft / open / closed, ``line_ids``,
  ``missing_activity_ids`` (activities without the four judgement attributes). ``action_cmc_open()`` (Controller, draft version) creates one
  line per active activity of the version; ``action_cmc_close()``.
- ``cmc.abc.campaign.line``: ``campaign_id``, ``activity_id``, ``center_id``, ``company_id``, ``blind``, ``value_added_id`` (VA_CLASS),
  ``importance_id`` (IMPORTANCE), ``performance_id`` (PERFORMANCE), ``efficiency_id`` (IMPROVEMENT) -> ``cmc.attribute.value``;
  ``last_cost`` (computed: cost of the activity in the latest computed run of the version; 0 for a Responsible while blind).
  Saving a line writes the values on the activity and one history row per changed value. A Responsible reads and writes the lines of his
  perimeter, the four values only. List action ``cmc_abc.action_cmc_abc_campaign_line``.
"""

from datetime import date
from pathlib import Path

import polib
from freezegun import freeze_time

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import tagged

from .a_common import JAN_FROM, JAN_TO, AbcModelCase
from .abc2_common import D_FROM, D_TO, Abc2Case

MSG_CODE = "The activity code must be unique in the model version."
MSG_LEVEL = "Indicate the hierarchy level of the activity (unit, batch, product, customer, facility)."
MSG_SECONDARY = "A secondary activity must indicate the basis that charges it to the primary ones."
MSG_FACILITY = "Facility-level activities are not charged to products and customers."
MSG_MACRO = "Only activities with the same level and the same driver can be grouped."
MSG_DELETE = "Activity used in confirmed runs: you can only archive it."
MSG_PROTOTYPE = "In the prototype describe the work that serves an object: meetings and supervision belong to the activities they serve."
MSG_VERB = 'Use the form verb + object (e.g. "Set up the machine").'

# messages without placeholders: the exact text of the spec for the Italian user
ITALIAN = {
    MSG_CODE: "Il codice dell'attività deve essere univoco nella versione del modello.",
    MSG_LEVEL: "Indica il livello gerarchico dell'attività (unità, lotto, prodotto, cliente, struttura).",
    MSG_SECONDARY: "Un'attività secondaria deve indicare la base di ribaltamento sulle primarie.",
    MSG_FACILITY: "Le attività di struttura non si ribaltano su prodotti e clienti.",
    MSG_MACRO: "Si raggruppano solo attività con lo stesso livello e lo stesso driver.",
    MSG_DELETE: "Attività usata in elaborazioni confermate: puoi solo archiviarla.",
    MSG_PROTOTYPE: "Nel prototipo descrivi il lavoro che serve un oggetto: riunioni e supervisione vanno nelle attività che servono.",
    MSG_VERB: 'Usa la forma verbo + oggetto (es. "Attrezzare la macchina").',
    "Model used by confirmed runs: create a new version.": "Modello usato da elaborazioni confermate: crea una nuova versione.",
    "An approved model already exists for these periods.": "Esiste già un modello approvato per i periodi indicati.",
    "Document the assumptions of the model before approving it.": "Documenta le ipotesi del modello prima di approvarlo.",
}


@tagged("post_install", "-at_install")
class TestFs0401Dictionary(AbcModelCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "cmc.abc.model" in cls.env:
            # why its own code: tests also load the fixture dictionary (processes P-PROD, P-PURCH) into this draft model
            cls.process = cls._a_process(cls.draft_model, "Make", "P-DICT")

    def _controller_activity(self, *args, **kwargs):
        return self._a_activity(self.draft_model, self.process, *args, env=self.env(user=self.controller), **kwargs)

    # ---- US-01: code, level, name -----------------------------------------

    def test_ac01_activity_with_level_and_driver(self):
        # FS-0401 AC-01: a batch activity measured by a batch driver is saved in the draft version
        activity = self._controller_activity("Set up the machine", "A-ATT-01", driver=self.setup_hours)
        self.assertRecordValues(activity, [{
            "cost_level": "batch", "activity_type": "primary", "driver_id": self.setup_hours.id, "model_id": self.draft_model.id, "active": True,
        }])
        self.assertIn(activity, self.draft_model.activity_ids)

    def test_ac01_process_is_the_parent_the_engine_rolls_up(self):
        # FS-0401 par. 5.1: the process of an activity is its parent node, there are not two process links to keep aligned
        activity = self._controller_activity("Set up the machine", "A-ATT-01", driver=self.setup_hours)
        self.assertEqual(activity.parent_id, self.process)
        other = self._a_process(self.draft_model, "Purchase", "P-PURCH")
        activity.parent_id = other
        self.assertEqual(activity.process_id, other)

    def test_ac01_optional_levels(self):
        # FS-0401 par. 5.1: line / brand, channel and market / area are levels too, on the activity and on its driver
        for level in ("brand", "channel", "market"):
            driver = self._a_driver("Campaigns %s" % level, "F204%s" % level, "transaction", level)
            self.assertEqual(self._controller_activity("Run campaigns", "A-%s" % level, level=level, driver=driver).cost_level, level)

    def test_ac02_code_unique_in_the_version(self):
        # FS-0401 AC-02: one code, one activity inside a version
        self._controller_activity("Set up the machine", "A-ATT-01", driver=self.setup_hours)
        vals = self._a_activity_vals(self.draft_model, self.process, "Set up again", "A-ATT-01", driver=self.setup_hours)
        self._a_unique_refused(MSG_CODE, "cmc.abc.activity", vals)

    def test_ac02_same_code_in_two_versions(self):
        # FS-0401 AC-02: the code follows the activity through the versions (Model 1 already has A-ATT-01)
        activity = self._controller_activity("Set up the machine", "A-ATT-01", driver=self.setup_hours)
        self.assertEqual(activity.code, self.content.setup.code)

    def test_ac03_level_is_mandatory(self):
        # FS-0401 AC-03: no level, no activity in a version
        with self._a_refused(MSG_LEVEL):
            self._controller_activity("Set up the machine", "A-ATT-01", level=False)

    def test_ac03_level_cannot_be_emptied(self):
        # FS-0401 AC-03: the rule holds on every later save
        activity = self._controller_activity("Set up the machine", "A-ATT-01", driver=self.setup_hours)
        with self._a_refused(MSG_LEVEL):
            activity.cost_level = False

    def test_rule_name_verb_and_object(self):
        # FS-0401 par. 11: the name says verb + object; the advice never stops the save
        Activity = self.env["cmc.abc.activity"]
        self.assertTrue(Activity._cmc_name_is_verb_object("Attrezzare la macchina", "it_IT"))
        self.assertFalse(Activity._cmc_name_is_verb_object("Attrezzaggio macchina", "it_IT"))
        self.assertTrue(Activity._cmc_name_is_verb_object("Set up the machine", "en_US"))
        self.assertFalse(Activity._cmc_name_is_verb_object("Setup", "en_US"))
        activity = self._controller_activity("Setup", "A-ATT-01", driver=self.setup_hours)
        self.assertIn(MSG_VERB, activity.dictionary_warning)
        activity.name = "Set up the machine"
        self.assertFalse(activity.dictionary_warning)

    def test_rule_prototype_refuses_meetings_with_an_advice(self):
        # FS-0401 par. 11: in a prototype "supervise" and "attend meetings" are not activities; elsewhere they may be
        prototype = self._a_model("Prototype", kind="prototype")
        process = self._a_process(prototype)
        for index, name in enumerate(("Attend meetings", "Supervise the department", "Partecipare a riunioni", "Supervisionare il reparto")):
            activity = self._a_activity(prototype, process, name, "A-%s" % index, driver=self.setup_hours)
            self.assertIn(MSG_PROTOTYPE, activity.dictionary_warning or "", name)
        strategic = self._controller_activity("Attend meetings", "A-ATT-09", driver=self.setup_hours)
        self.assertNotIn(MSG_PROTOTYPE, strategic.dictionary_warning or "")

    def test_ac14_used_activity_cannot_be_deleted(self):
        # FS-0401 AC-14: an activity behind a confirmed run stays; it can only be archived, also in a version in use
        self._a_run(confirm=True)
        setup = self.content.setup.with_user(self.controller)
        with self._a_refused(MSG_DELETE):
            setup.unlink()
        setup.action_archive()
        self.assertFalse(setup.active)

    # ---- US-02: secondary and facility ------------------------------------

    def test_ac04_secondary_needs_its_basis(self):
        # FS-0401 AC-04: a support activity says how it reaches the activities it serves
        with self._a_refused(MSG_SECONDARY):
            self._controller_activity("Manage the staff", "A-ATT-02", activity_type="secondary")

    def test_ac04_secondary_without_activity_driver(self):
        # FS-0401 par. 7.1 step 3: with the basis it is saved, no driver towards the objects is asked
        activity = self._controller_activity("Manage the staff", "A-ATT-02", activity_type="secondary", reassign_driver_id=self.headcount.id)
        self.assertRecordValues(activity, [{"reassign_driver_id": self.headcount.id, "driver_id": False, "activity_type": "secondary"}])

    def test_ac05_facility_takes_no_activity_driver(self):
        # FS-0401 AC-05: business-sustaining work is never charged to products or customers, whatever the level of the driver
        activity = self._controller_activity("Keep the general ledger", "A-ATT-03", level="facility")
        for driver in (self.customer_orders, self.headcount):
            with self._a_refused(MSG_FACILITY):
                activity.driver_id = driver

    # ---- US-03: processes and macro-activities ----------------------------

    def test_ac06_macro_groups_same_level_and_driver(self):
        # FS-0401 AC-06: 2 % + 4 % of the department read as one 6 % macro-activity
        self.assertEqual(self.content.macro.activity_ids, self.content.custrec | self.content.itemrec)
        run = self._a_run()
        groups = self.env["cmc.abc.activity.cost"]._read_group(
            [("run_id", "=", run.id), ("macro_id", "=", self.content.macro.id)], ["macro_id"], ["center_share:sum", "resource_cost:sum"])
        self.assertEqual(len(groups), 1)
        self.assertAlmostEqual(groups[0][1], 6.0, places=2)
        self.assertAlmostEqual(groups[0][2], 600.0, places=2)

    def _mixed_macro(self):
        macro = self.env["cmc.abc.macro"].create({"name": "Mixed", "model_id": self.draft_model.id, "company_id": self.company_a.id})
        return macro, self._controller_activity("Set up the machine", "A-ATT-01", driver=self.setup_hours, macro_id=macro.id)

    def test_ac07_macro_refuses_mixed_levels(self):
        # FS-0401 AC-07: a batch and a unit activity have different causes, they are not grouped
        macro, _setup = self._mixed_macro()
        inspect = self._controller_activity("Inspect every piece", "A-ATT-04", level="unit", driver=self.pieces)
        with self._a_refused(MSG_MACRO):
            inspect.macro_id = macro

    def test_ac07_macro_refuses_mixed_drivers(self):
        # FS-0401 par. 7.2: same level is not enough, the driver must be the same, also when it changes later
        macro, setup = self._mixed_macro()
        self._controller_activity("Clean the machine", "A-ATT-05", driver=self.setup_hours, macro_id=macro.id)
        with self._a_refused(MSG_MACRO):
            setup.driver_id = self.setups

    def test_macro_of_another_version_refused(self):
        # plan invariant: macro-activities belong to one version
        with self.assertRaises(UserError):
            self._controller_activity(
                "Keep item data", "A-ATT-06", level="product", driver=self.master_records, macro_id=self.content.macro.id)

    def test_process_hierarchy(self):
        # FS-0401 par. 5.2: in a version a process can sit under a process, never in a loop
        child = self._a_process(self.draft_model, "Assemble", "P-ASM", parent_id=self.process.id)
        self.assertEqual(child.parent_id, self.process)
        with self.assertRaises(ValidationError):
            self.process.parent_id = child

    # ---- US-05: cost of quality and value added ---------------------------

    def _quality_run(self):
        """The four activities of FS-0401 par. 8: 10,000 / 40,000 / 25,000 / 15,000, all consumed by P1."""
        quality = self._a_center("Quality")
        self._a_cost(quality, 90000)
        resource = self.env["cmc.abc.resource"].create({
            "name": "Quality people", "code": "F204RQ", "center_id": quality.id, "driver_basis": "quantity", "model_id": self.draft_model.id,
            "company_id": self.company_a.id, "driver_id": self.setups.id,
        })
        activities = self.env["cmc.abc.activity"]
        for index, (name, coq, value_added) in enumerate((
            ("Train operators on quality", "prevention", "VA1"), ("Inspect incoming batches", "appraisal", "VA2"),
            ("Rework faulty pieces", "internal_failure", "VA4"), ("Handle customer complaints", "external_failure", "VA3"),
        )):
            values = self._a_value("COQ", coq) | self._a_value("VA_CLASS", value_added)
            activities |= self._controller_activity(
                name, "A-QUA-%s" % index, center=quality, driver=self.setups, cmc_attribute_value_ids=[Command.set(values.ids)])
        run = self.env(user=self.analyst)["cmc.abc.run"].create({
            "name": "Quality", "company_id": self.company_a.id, "model_id": self.draft_model.id, "date_from": JAN_FROM, "date_to": JAN_TO,
            "resource_line_ids": [
                Command.create({"resource_id": resource.id, "activity_id": activity.id, "quantity": quantity})
                for activity, quantity in zip(activities, (10, 40, 25, 15))
            ],
            "line_ids": [
                Command.create({"activity_id": activity.id, "cost_object_id": self.obj_p1.id, "driver_id": self.setups.id, "driver_qty": 1})
                for activity in activities
            ],
        })
        run.action_compute()
        return run

    def test_ac11_cost_of_quality(self):
        # FS-0401 AC-11: the Analyst reads 90,000 of cost of quality, 50,000 conformance and 40,000 nonconformance
        split = self._quality_run()._cmc_coq_split()
        self.assertAlmostEqual(split["coq_total"], 90000.0, places=2)
        self.assertAlmostEqual(split["conformance"], 50000.0, places=2)
        self.assertAlmostEqual(split["nonconformance"], 40000.0, places=2)

    def test_value_added_scale_has_four_classes(self):
        # FS-0401 par. 5.1: four classes, offered before the old three, which stay readable for the runs that froze them
        values = self.env.ref("cmc_base.cmc_attribute_value_added").value_ids.sorted("sequence")
        self.assertEqual(values.mapped("code"), ["VA1", "VA2", "VA3", "VA4", "VA", "BVA", "NVA"])
        for xmlid, code in (("va", "VA"), ("bva", "BVA"), ("nva", "NVA")):
            self.assertEqual(self.env.ref("cmc_base.cmc_attribute_value_%s" % xmlid).code, code)

    def test_value_added_classes_three_and_four_are_waste(self):
        # FS-0401 par. 5.1: work that is not required (classes 3 and 4) is the waste of a product, as class NVA was
        run = self._quality_run()
        self.assertAlmostEqual(run.result_ids.filtered(lambda r: r.cost_object_id == self.obj_p1).nva_cost, 40000.0, places=2)
        by_class = run._cmc_activity_cost_by_attribute("VA_CLASS")
        self.assertAlmostEqual(by_class[self._a_value("VA_CLASS", "VA4").id], 25000.0, places=2)

    def test_judgement_scales_are_shipped(self):
        # FS-0401 par. 5.1 and 6: the closed lists of the judgement attributes, ordered, usable on activities
        activity_model = self.env["ir.model"]._get("cmc.abc.activity")
        for code, expected in (
            ("IMPORTANCE", ["critical", "essential", "necessary", "deferrable"]), ("PERFORMANCE", ["exceeds", "meets", "below"]),
            ("IMPROVEMENT", ["I1", "I2", "I3", "I4", "I5"]), ("VARIABILITY", ["flexible", "committed"]),
        ):
            attribute = self.env["cmc.attribute"].search([("code", "=", code), ("company_id", "=", False)])
            self.assertEqual(attribute.value_ids.sorted("sequence").mapped("code"), expected, code)
            self.assertIn(activity_model, attribute.target_model_ids)
        self.assertEqual(self._a_value("IMPROVEMENT", "I3").weight, 3.0)

    # ---- US-06: materiality and size --------------------------------------

    def test_ac12_small_activity_is_flagged(self):
        # FS-0401 AC-12: 3 % of its center is under the 5 % threshold: a warning on the row, the Compute goes on
        run = self._a_run()
        self.assertEqual(run.state, "done")
        row_of = {row.activity_id: row for row in run.activity_cost_ids}
        self.assertAlmostEqual(row_of[self.content.file].center_share, 3.0, places=2)
        self.assertEqual(row_of[self.content.file].materiality_warning, "Weighs less than 5%: consider merging it.")
        # 5 % is not under 5 %, and the members of a 6 % macro-activity are already merged
        for activity in (self.content.chase, self.content.ledger, self.content.custrec, self.content.itemrec):
            self.assertFalse(row_of[activity].materiality_warning, activity.name)

    def test_ac12_threshold_is_a_parameter_of_the_model(self):
        # FS-0401 par. 6: the threshold is a parameter, 5 % by default
        self.assertEqual(self.draft_model.materiality_pct, 5.0)
        content = self._a_content(self.draft_model)
        self.draft_model.materiality_pct = 2.5
        run = self._a_run(content)
        self.assertFalse(run.activity_cost_ids.filtered("materiality_warning"))

    def _sized_model(self, count, kind="strategic", archived=0):
        model = self._a_model("Sized %s" % count, year=2030, kind=kind)
        process = self._a_process(model)
        self.env["cmc.abc.activity"].create([
            self._a_activity_vals(model, process, "Do work %s" % index, "W%03d" % index, driver=self.setup_hours, active=index >= archived)
            for index in range(count + archived)
        ])
        return model.with_user(self.controller)

    def test_ac13_too_many_activities_need_a_confirmation(self):
        # FS-0401 AC-13: 72 activities in a strategic model stop the approval until the Controller confirms (DL-370)
        message = "The model has 72 activities: the recommended size of a strategic model is 20-60."
        model = self._sized_model(72)
        self.assertEqual(model.approval_warning, message)
        with self._a_refused(message):
            model.action_cmc_approve()
        self.assertEqual(model.state, "draft")
        model.approval_confirmed = True
        model.action_cmc_approve()
        self.assertEqual(model.state, "approved")

    def test_ac13_size_counts_active_activities_only(self):
        # FS-0401 AC-13: 60 active activities are within the size, the archived ones do not count
        model = self._sized_model(60, archived=5)
        self.assertFalse(model.approval_warning)
        model.action_cmc_approve()
        self.assertEqual(model.state, "approved")

    def test_ac13_operational_model_is_larger(self):
        # FS-0401 par. 6: an operational model holds up to 300 activities
        self.assertFalse(self._sized_model(72, kind="operational").approval_warning)

    def test_approval_needs_a_complete_dictionary(self):
        # FS-0401 par. 5.1: center, process and driver are mandatory; a proposal can miss them, an approved dictionary cannot
        for index, (missing, vals) in enumerate((
            ("center", {"center_id": False}), ("process", {"process_id": False}), ("driver", {"driver_id": False}),
        )):
            model = self._a_model("Incomplete %s" % missing, year=2031 + index)
            self._a_activity(model, self._a_process(model), "Work without %s" % missing, "A-01", **{"driver": self.setup_hours, **vals})
            with self.subTest(missing=missing), self._a_refused("Work without %s" % missing):
                model.with_user(self.controller).action_cmc_approve()

    # ---- roles ------------------------------------------------------------

    def test_role_analyst_proposes_in_a_draft_version_only(self):
        # FS-0401 par. 3: the Analyst proposes activities; the shared dictionary and an approved one stay to the Controller
        env = self.env(user=self.analyst)
        activity = self._a_activity(self.draft_model, self.process, "Set up the machine", "A-ATT-01", driver=self.setup_hours, env=env)
        activity.name = "Set up the press"
        self.assertEqual(activity.name, "Set up the press")
        with self.assertRaises(AccessError):
            env["cmc.abc.activity"].create({"name": "Shared", "code": "F204FREE"})
        with self.assertRaises(AccessError):
            self.content.setup.with_user(self.analyst).name = "Changed"

    def test_role_direction_reads_only(self):
        # FS-0401 par. 3: Direction sees the dictionary and its attributes, and changes nothing
        setup = self.content.setup.with_user(self.direction)
        self.assertEqual(setup.cost_level, "batch")
        self.assertEqual(self.approved_model.with_user(self.direction).name, "Model 1")
        with self.assertRaises(AccessError):
            setup.name = "Changed"

    def test_other_company_sees_no_version(self):
        # plan: company rule on every new model
        company_b = self.env["res.company"].create({"name": "CMC F2-04 B"})
        user_b = self._a_user("f204_other", "cmc_base.group_cmc_manager", company=company_b)
        env_b = self.env(user=user_b, context=dict(self.env.context, allowed_company_ids=company_b.ids))
        self.assertFalse(env_b["cmc.abc.model"].search([("id", "=", self.approved_model.id)]))
        self.assertFalse(env_b["cmc.abc.macro"].search([("id", "=", self.content.macro.id)]))
        self.assertFalse(env_b["cmc.abc.activity"].search([("id", "=", self.content.setup.id)]))

    # ---- sample dictionary and translations -------------------------------

    def test_sample_dictionary_is_copied_into_the_version(self):
        # FS-0401 par. 6 and 7.1 step 1: 30 activities and 13 processes, active in the chosen version, loaded once
        model = self._a_model("From sample", year=2029)
        model.with_user(self.controller).action_cmc_load_sample()
        activities = model.activity_ids.filtered(lambda a: a.node_type == "activity")
        self.assertEqual(len(activities), 30)
        self.assertEqual(len(model.activity_ids.filtered(lambda a: a.node_type == "process")), 13)
        self.assertTrue(all(a.active and a.cost_level and a.process_id and a.company_id == self.company_a for a in activities))
        model.with_user(self.controller).action_cmc_load_sample()
        self.assertEqual(len(model.activity_ids.filtered(lambda a: a.node_type == "activity")), 30)

    def test_messages_have_the_italian_of_the_spec(self):
        # FS-0401 / FS-0412 par. 11: the Italian user reads the text of the spec (read from the catalogue, no language needed)
        catalogue = {entry.msgid: entry.msgstr for entry in polib.pofile(str(Path(__file__).parents[1] / "i18n" / "it.po"))}
        for source, italian in ITALIAN.items():
            with self.subTest(source=source):
                self.assertEqual(catalogue.get(source), italian)


@tagged("post_install", "-at_install")
class TestFs0401Campaign(AbcModelCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "cmc.abc.model" in cls.env:
            cls.work = cls._a_content(cls.draft_model)
            cls.mine = cls.work.chase | cls.work.receive | cls.work.file | cls.work.custrec | cls.work.itemrec

    def _campaign(self, model=None, **vals):
        model = model or self.draft_model
        campaign = self.env(user=self.controller)["cmc.abc.campaign"].create({"name": "Attributes 2027", "model_id": model.id, **vals})
        campaign.action_cmc_open()
        return campaign

    def _line(self, campaign, activity, user=None):
        return campaign.line_ids.filtered(lambda line: line.activity_id == activity).with_user(user or self.responsible)

    def _judgement(self, value_added="VA3"):
        return {
            "value_added_id": self._a_value("VA_CLASS", value_added).id, "importance_id": self._a_value("IMPORTANCE", "necessary").id,
            "performance_id": self._a_value("PERFORMANCE", "below").id, "efficiency_id": self._a_value("IMPROVEMENT", "I3").id,
        }

    def test_ac08_responsible_sees_his_center_only(self):
        # FS-0401 AC-08: Mario finds the activities of Purchasing, nothing of the Press department, and can read their names
        campaign = self._campaign()
        self.assertTrue(campaign.blind)
        self.assertEqual(campaign.line_ids.activity_id, self.mine | self.work.setup | self.work.hr | self.work.ledger)
        lines = self.env(user=self.responsible)["cmc.abc.campaign.line"].search([])
        self.assertEqual(lines.activity_id, self.mine)
        self.assertIn("Chase suppliers", " ".join(lines.activity_id.mapped("display_name")))
        self.assertEqual(self.env(user=self.responsible)["cmc.abc.activity"].search([("model_id", "=", self.draft_model.id)]), self.mine)

    def test_ac08_responsible_saves_the_four_judgements(self):
        # FS-0401 AC-08: value added, importance, performance and efficiency land on the activity, the other attributes stay
        self.work.chase.cmc_attribute_value_ids = [Command.link(self._a_value("COQ", "prevention").id)]
        line = self._line(self._campaign(), self.work.chase)
        line.write(self._judgement())
        expected = self._a_value("COQ", "prevention") | self.env["cmc.attribute.value"].browse(self._judgement().values())
        self.assertEqual(self.work.chase.cmc_attribute_value_ids, expected)
        line.value_added_id = self._a_value("VA_CLASS", "VA2")
        self.assertEqual(self.work.chase._cmc_attribute_value("VA_CLASS").code, "VA2")

    def test_ac08_blind_campaign_shows_no_amount(self):
        # FS-0401 AC-08: the judgement comes before the figures: no cost column in the list, no cost from the server
        run = self._a_run(self.work)
        line = self._line(self._campaign(), self.work.chase)
        self.assertFalse(line.last_cost)
        arch = self.env(user=self.responsible)["cmc.abc.campaign.line"].get_view(
            self.env.ref("cmc_abc.action_cmc_abc_campaign_line").sudo().view_id.id, "list")["arch"]
        self.assertNotIn("last_cost", arch)
        with self.assertRaises(AccessError):
            run.activity_cost_ids.with_user(self.responsible).read(["total_cost"])
        self.assertAlmostEqual(line.with_user(self.controller).last_cost, 7100.0, places=2)

    def test_ac08_open_campaign_shows_the_cost(self):
        # FS-0401 par. 6: "blind" is a choice; without it the Responsible knows what his activities cost
        self._a_run(self.work)
        self.assertAlmostEqual(self._line(self._campaign(blind=False), self.work.chase).last_cost, 7100.0, places=2)

    def test_ac09_responsible_cannot_judge_another_center(self):
        # FS-0401 AC-09: "Set up the machine" belongs to the Press department: neither the line nor the activity is Mario's
        campaign = self._campaign()
        with self.assertRaises(AccessError):
            self._line(campaign, self.work.setup).write(self._judgement())
        with self.assertRaises(AccessError):
            self.work.setup.with_user(self.responsible).cmc_attribute_value_ids = [Command.set(self._a_value("VA_CLASS", "VA4").ids)]
        self.assertFalse(self.work.setup.cmc_attribute_value_ids)

    def test_ac09_line_cannot_be_moved_to_another_activity(self):
        # FS-0401 AC-09: his own line is not a way into the activity of another center
        line = self._line(self._campaign(), self.work.chase)
        with self.assertRaises(UserError):
            line.write({"activity_id": self.work.setup.id, **self._judgement()})
        self.assertFalse(self.work.setup.cmc_attribute_value_ids)

    def test_ac09_direction_only_reads_the_campaign(self):
        # FS-0401 par. 3: Direction consults; it inherits the Responsible profile, not his right to judge
        line = self._line(self._campaign(), self.work.chase, self.direction)
        self.assertEqual(line.activity_id, self.work.chase)
        with self.assertRaises(AccessError):
            line.write(self._judgement())

    def test_ac10_history_has_value_author_and_date(self):
        # FS-0401 AC-10: the Controller reads who judged what and when
        line = self._line(self._campaign(), self.work.chase)
        with freeze_time("2027-01-10 10:00:00"):
            line.value_added_id = self._a_value("VA_CLASS", "VA3")
        history = self.work.chase.with_user(self.controller).attribute_log_ids
        self.assertRecordValues(history, [{
            "attribute_id": self.env.ref("cmc_base.cmc_attribute_value_added").id, "value_id": self._a_value("VA_CLASS", "VA3").id,
            "user_id": self.responsible.id, "date": date(2027, 1, 10),
        }])
        self.assertEqual(history.user_id.name, "Mario")

    def test_ac10_history_keeps_every_change(self):
        # FS-0401 AC-10: a change made by the Controller on the activity is history too; an unchanged value adds no row
        line = self._line(self._campaign(), self.work.chase)
        line.value_added_id = self._a_value("VA_CLASS", "VA3")
        line.write({"value_added_id": self._a_value("VA_CLASS", "VA3").id})
        self.work.chase.with_user(self.controller).cmc_attribute_value_ids = [Command.set(self._a_value("VA_CLASS", "VA1").ids)]
        history = self.work.chase.attribute_log_ids.sorted("id")
        self.assertEqual(history.mapped("value_id.code"), ["VA3", "VA1"])
        self.assertEqual(history.user_id, self.responsible | self.controller)

    def test_campaign_value_of_the_wrong_attribute_refused(self):
        # FS-0401 par. 5.1: closed lists: an importance is not a value-added class
        line = self._line(self._campaign(), self.work.chase)
        with self.assertRaises(ValidationError):
            line.value_added_id = self._a_value("IMPORTANCE", "critical")

    def test_campaign_closing_lists_what_is_missing(self):
        # FS-0401 par. 7.1 step 7: the Controller closes: the activities not judged are listed, no more judgements come in
        campaign = self._campaign()
        line = self._line(campaign, self.work.chase)
        line.write(self._judgement())
        campaign.action_cmc_close()
        self.assertEqual(campaign.state, "closed")
        self.assertEqual(campaign.missing_activity_ids, campaign.line_ids.activity_id - self.work.chase)
        with self.assertRaises(UserError):
            line.value_added_id = self._a_value("VA_CLASS", "VA1")

    def test_campaign_is_opened_and_closed_by_the_controller(self):
        # FS-0401 par. 7.1 steps 5 and 7: opening and closing are the Controller's
        campaign = self._campaign()
        for user in (self.responsible, self.direction, self.analyst):
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                campaign.with_user(user).action_cmc_close()

    def test_campaign_list_query_count(self):
        # access cost: the list reads the last cost and the judgements of all its lines together (40 lines = 3 lines)
        def lines_of(count, year):
            model = self._a_model("Volume %s" % count, year=year)
            process = self._a_process(model)
            self.env["cmc.abc.activity"].create([
                self._a_activity_vals(model, process, "Do work %s" % index, "W%03d" % index, center=self.purchasing, driver=self.purchase_orders)
                for index in range(count)
            ])
            # why browse: the prefetch of an o2m is read from its cache, emptied below: the lines would be computed one by one
            ids = self._campaign(model, blind=False).line_ids.ids
            return self.env(user=self.responsible)["cmc.abc.campaign.line"].browse(ids)

        fnames = ["activity_id", "center_id", "value_added_id", "importance_id", "performance_id", "efficiency_id", "last_cost"]
        small, big = lines_of(3, 2032), lines_of(40, 2033)
        self.env.flush_all()
        self.env.invalidate_all()
        start = self.cr.sql_log_count
        small.read(fnames)
        budget = self.cr.sql_log_count - start + 3
        self.env.invalidate_all()
        with self.assertQueryCount(budget):
            big.read(fnames)


@tagged("post_install", "-at_install")
class TestFs0401NoVersion(Abc2Case):
    """Plan invariant 3: a company that has no model version keeps its dictionary, its checks and its figures."""

    def test_activity_without_level_and_version_is_saved(self):
        # DL-366: the new mandatory data are asked inside a version only
        activity = self.env_a["cmc.abc.activity"].create({"name": "Meetings", "code": "WP07FREE"})
        self.assertFalse(activity.cost_level)
        self.assertFalse(activity.parent_id)

    def test_facility_driver_is_still_accepted(self):
        # DL-366: outside a version a facility activity may keep its facility-level driver
        driver = self._driver(self.env_a, "WP07SQM", "intensity", level="facility")
        self.mgmt.driver_id = driver
        self.assertEqual(self.mgmt.driver_id, driver)

    def test_duplicate_code_is_still_refused(self):
        # DL-366: one code per company outside the versions, with the message of today
        with self.assertRaises(Exception) as caught, self.env.cr.savepoint():
            self.env_a["cmc.abc.activity"].create({"name": "Duplicate", "code": self.setup.code})
        self.assertEqual(getattr(caught.exception, "pgcode", None), "23505")

    def test_run_without_version_is_confirmed(self):
        # DL-366: the approved model is asked only to the runs that declare one; figures unchanged
        run = self._main_run()
        run.action_cmc_confirm()
        self.assertTrue(run.cmc_confirmed)
        self.assertAlmostEqual(self._res(run, self.obj_p1).amount, 7758.0, places=2)
        self.assertAlmostEqual(run.sustaining_cost, 2000.0, places=2)

    def test_prefill_ignores_the_activities_of_a_version(self):
        # DL-366: a version drafted aside must not add its activities to the runs that do not use it
        self.assertIn("cmc.abc.model", self.env, "missing contract: model version cmc.abc.model")
        self._fact(self.env_a, self.setups, self.obj_p1, 6)
        model = self.env_a["cmc.abc.model"].create({"name": "Aside", "company_id": self.company_a.id, "date_from": D_FROM, "date_to": D_TO})
        twin = self.env_a["cmc.abc.activity"].create({
            "name": "Set up machines", "code": self.setup.code, "model_id": model.id, "cost_level": "batch", "driver_id": self.setups.id,
        })
        run = self._main_run(compute=False, edges=[])
        run.action_cmc_prefill_lines()
        self.assertEqual(run.line_ids.activity_id, self.setup)
        run = self._main_run(compute=False, edges=[], resource_lines=[], capacity=[], model_id=model.id)
        run.action_cmc_prefill_lines()
        self.assertEqual(run.line_ids.activity_id, twin)
