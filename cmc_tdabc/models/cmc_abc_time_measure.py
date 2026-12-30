"""FS-0407: times measured from recorded intervals, timesheets and the history of the documents; quality control and proposals.

Privacy (DL-428): the user of an event is read while a detection runs and is written nowhere."""
import ast
import statistics
from datetime import timedelta

from pytz import utc

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command, Domain
from odoo.tools import float_compare, format_date, formatLang

from odoo.addons.cmc_base.models.cmc_utils import company_bounds

from .cmc_abc_time import ORIGINS

# why: figures and states move through their actions only; an object() cannot travel over RPC
SYSTEM = object()
CANCELLED = ("cancel", "1_canceled")
MIN_OBSERVATIONS = 3  # DL-501: an average of fewer is the time of a person
REASONS = [
    ("below_min", "Below the minimum"), ("above_max", "Above the maximum"), ("outlier", "Outlier"), ("over_pause", "Beyond the pause"),
    ("no_previous", "No previous event"), ("cancelled", "Cancelled document"),
]
STEP_EVENTS = [("enter", "Entering a state or stage"), ("leave", "Leaving a state or stage")]
FIGURES = (
    "event_count", "valid_count", "excluded_count", *("%s_count" % reason for reason, _label in REASONS), "coverage", "average", "median",
    "average_hours", "median_hours", "estimate", "deviation", "variation", "message", "outcome", "proposal_id", "observation_ids",
)
PROPOSAL_FIGURES = (
    "measure_id", "equation_id", "term_id", "current_minutes", "proposed_minutes", "detection_ids", "used_cost_effect", "unused_cost_effect",
)


class CmcAbcTimeMeasure(models.Model):
    _name = "cmc.abc.time.measure"
    _inherit = ["cmc.abc.time.reader"]
    _description = "TDABC Time Measure"
    _order = "model_id, name, id"
    _check_company_auto = True

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    model_id = fields.Many2one("cmc.abc.model", string="Model Version", required=True, ondelete="cascade", index=True, check_company=True)
    company_id = fields.Many2one("res.company", compute="_compute_company_id", store=True, precompute=True, index=True)
    activity_id = fields.Many2one("cmc.abc.activity", ondelete="cascade", index=True, check_company=True)
    equation_id = fields.Many2one("cmc.abc.time.equation", ondelete="cascade", index=True, check_company=True)
    term_id = fields.Many2one("cmc.abc.time.term", string="Term", ondelete="cascade", help="Empty: the base time.", check_company=True)
    process_id = fields.Many2one("cmc.abc.activity", string="Process", ondelete="set null", check_company=True)
    source = fields.Selection(ORIGINS, string="Origin", required=True, default="event_log")
    result_type = fields.Selection([("work", "Working time"), ("lead", "Lead time")], required=True, default="work")
    start_event = fields.Selection(
        [("create", "Creation of the document"), *STEP_EVENTS, ("previous_same_user", "Previous event of the same user")])
    start_field = fields.Char()
    start_value = fields.Char(help="Technical value of the state, or id of the stage.")
    end_event = fields.Selection(STEP_EVENTS)
    end_field = fields.Char()
    end_value = fields.Char(help="Technical value of the state, or id of the stage.")
    minutes_field = fields.Char(string="Field of the Recorded Minutes")
    pause_minutes = fields.Float(string="Pause Threshold (min)", default=30.0)
    min_minutes = fields.Float(string="Minimum (min)", default=1.0)
    max_factor = fields.Float(string="Maximum (x estimate)", default=3.0, help="0: no maximum.")
    outlier_rule = fields.Selection(
        [("none", "None"), ("iqr", "Above Q3 + 3 x interquartile range")], string="Outliers", required=True, default="none")
    min_sample = fields.Integer(string="Minimum Sample", default=30)
    min_coverage = fields.Float(string="Minimum Coverage (%)", default=60.0)
    deviation_threshold = fields.Float(string="Deviation Threshold (%)", default=10.0)
    variation_threshold = fields.Float(
        string="Spread Threshold (%)", default=50.0, help="Coefficient of variation above which a transaction driver does not follow the consumption.")
    permanent_periods = fields.Integer(string="Consecutive Periods for a Permanent Change", default=2)
    calendar_id = fields.Many2one("resource.calendar", string="Working Calendar", check_company=True)
    # text for who has no use for technical names (Responsible, Direction)
    date_field_label = fields.Char(string="Reference Date Field", compute="_compute_labels")
    minutes_field_label = fields.Char(string="Recorded Minutes", compute="_compute_labels")
    start_field_label = fields.Char(string="Starting Field", compute="_compute_labels")
    end_field_label = fields.Char(string="Ending Field", compute="_compute_labels")
    start_value_label = fields.Char(string="Starting State", compute="_compute_labels")
    end_value_label = fields.Char(string="Ending State", compute="_compute_labels")
    condition_label = fields.Char(string="Condition in Words", compute="_compute_labels")

    @api.depends("model_id.company_id")
    def _compute_company_id(self):
        for measure in self:
            measure.company_id = measure.model_id.company_id or self.env.company

    @api.depends("document_model", "document_domain", "date_field", "minutes_field", "start_field", "start_value", "end_field", "end_value")
    @api.depends_context("lang")
    def _compute_labels(self):
        for measure in self:
            model = measure.document_model
            for fname in ("date_field", "minutes_field", "start_field", "end_field"):
                measure["%s_label" % fname] = measure._cmc_path_label(model, measure[fname])
            measure.start_value_label = measure._cmc_state_label(model, measure.start_field, measure.start_value)
            measure.end_value_label = measure._cmc_state_label(model, measure.end_field, measure.end_value)
            measure.condition_label = measure._cmc_condition_label(model, measure.document_domain)

    @api.depends("name", "model_id.name")
    @api.depends_context("cmc_show_version")
    def _compute_display_name(self):
        super()._compute_display_name()
        if self.env.context.get("cmc_show_version"):
            for measure in self.filtered("model_id"):
                measure.display_name = "%s [%s]" % (measure.name, measure.model_id.name)

    @api.onchange("equation_id")
    def _onchange_equation_id(self):
        # proposals for a new measure: the documents of the equation are the usual place to read its times from
        equation = self.equation_id
        self.activity_id = equation.activity_id or self.activity_id
        if equation and not self.document_model:
            self.document_model, self.date_field = equation.document_model, equation.date_field

    @api.constrains("document_model", "document_domain", "date_field", "source")
    def _check_reader(self):
        super(CmcAbcTimeMeasure, self.filtered(lambda m: m.source != "estimate"))._check_reader()

    @api.constrains(
        "result_type", "equation_id", "term_id", "activity_id", "model_id", "calendar_id", "source", "active", "document_model", "minutes_field",
        "start_event", "start_field", "start_value", "end_event", "end_field", "end_value")
    def _check_measure(self):
        for measure in self:
            if measure.result_type == "lead":
                if measure.equation_id or measure.term_id:
                    raise ValidationError(self.env._(
                        "Lead time includes waits and queues: it cannot feed a cost. Use a working-time method."))
                if not measure.calendar_id:
                    raise ValidationError(self.env._("%s: a lead time needs a working calendar.", measure.name))
            linked = measure.activity_id | measure.process_id | measure.equation_id.activity_id
            if linked.model_id and linked.model_id != measure.model_id or measure.equation_id and (
                measure.activity_id and measure.activity_id != measure.equation_id.activity_id
            ) or measure.term_id and measure.term_id.equation_id != measure.equation_id:
                raise ValidationError(self.env._("%s: activity, equation and term must match, in the same model version.", measure.name))
            # why also on an archived measure: it can still be detected
            if measure.document_model in self.env:
                for path in (measure.start_field, measure.end_field, measure.minutes_field):
                    if path:
                        measure._cmc_check_no_person(measure.document_model, path)
            if not measure.active:
                continue  # the shipped examples are completed before they are activated
            if measure.source != "estimate" and not measure.document_model:
                raise ValidationError(self.env._("%s: choose the document the times are read from.", measure.name))
            if measure.source == "interval":
                field = measure._cmc_walk_field(measure._cmc_document_env(), measure.minutes_field)
                if not field or field.type not in ("integer", "float"):
                    raise ValidationError(self.env._("%s: give the number of the document that holds the recorded minutes.", measure.name))
            elif measure.source == "event_log":
                if not measure.end_event or not measure.start_event:
                    raise ValidationError(self.env._("%s: choose the start and the end step.", measure.name))
                measure._check_step(measure.end_field, measure.end_value)
                if measure.start_event in ("enter", "leave"):
                    measure._check_step(measure.start_field, measure.start_value)

    def _check_step(self, fname, value):
        message = self._cmc_check_tracked(fname)
        if message:
            raise ValidationError(message)
        field = self.env[self.document_model]._fields[fname]
        if field.type == "selection":
            valid = value in dict(field._description_selection(self.env))
        else:
            valid = field.type == "many2one" and (value or "").isdigit()
        if not valid:
            raise ValidationError(self.env._("%(measure)s: %(value)s is not a value of the step.", measure=self.name, value=value or ""))

    def _cmc_current(self, day):
        """(equation, term) of the measured time in the version valid on ``day``."""
        self.ensure_one()
        equation, term = self.equation_id, self.term_id
        if not equation:
            return equation, term
        current = equation.search([
            ("activity_id", "=", equation.activity_id.id), ("document_model", "=", equation.document_model),
            *equation._cmc_valid_domain(day, day),
        ], limit=1) or equation
        if term and current != equation:
            term = current.term_ids.filtered(lambda t: (t.name, t.kind) == (term.name, term.kind))[:1]
        return current, term

    # ---- events ----------------------------------------------------------------

    def _cmc_events(self, date_from, date_to):
        """[{document_id, date_start, date_end, minutes, reason}] of the period, quality not applied yet."""
        self.ensure_one()
        if self.source == "event_log":
            return self._cmc_log_events(date_from, date_to)
        documents = self._cmc_documents(date_from, date_to, self.company_id)
        if self.source == "interval":
            return [
                {"document_id": document.id, "date_start": False, "reason": False,
                 "date_end": fields.Datetime.to_datetime(self._cmc_value(document, self.date_field)),
                 "minutes": self._cmc_value(document, self.minutes_field)}
                for document in documents
            ]
        activity, chain = self.activity_id, self.env["cmc.abc.activity"]
        while activity:
            chain |= activity
            activity = activity.origin_id
        # why sudo: the hours of every employee are engine input; only their total is used
        Line = self.env["account.analytic.line"].sudo()
        hour = self.env.ref("uom.product_uom_hour")
        groups = Line._read_group(
            Line._cmc_hour_domain() & Domain([
                ("company_id", "=", self.company_id.id), ("cmc_excluded", "=", False), ("cmc_activity_id", "in", chain.ids),
                ("date", ">=", date_from), ("date", "<=", date_to),
            ]), ["product_uom_id"], ["unit_amount:sum"])
        minutes = sum(amount * unit.factor / hour.factor for unit, amount in groups) * 60.0
        if not minutes:
            return []
        return [{"document_id": document.id, "date_start": False, "date_end": False, "reason": False, "minutes": minutes / len(documents)}
                for document in documents]

    def _cmc_log_events(self, date_from, date_to):
        start, end = company_bounds(self.company_id, date_from, date_to)
        # why sudo: documents and history are engine input, as for the reader
        model = self.env[self.document_model].sudo().with_context(active_test=False)
        ended = self.env["mail.tracking.value"].sudo()._read_group([
            ("mail_message_id.model", "=", model._name), ("mail_message_id.date", ">=", start), ("mail_message_id.date", "<", end),
            ("field_id", "=", self.env["ir.model.fields"]._get(model._name, self.end_field).id),
        ], ["mail_message_id"])
        res_ids = self.env["mail.message"].sudo().union(*(message for (message,) in ended)).mapped("res_id")
        documents = model.search(
            Domain(ast.literal_eval((self.document_domain or "[]").strip())) & Domain("company_id", "=", self.company_id.id) & Domain("id", "in", res_ids))
        stepped = self.start_event in ("enter", "leave")
        history = self._cmc_history(model._name, documents.ids, list({self.end_field, *([self.start_field] if stepped else [])}))
        state = "parent_state" if model._name == "account.move.line" else "state"

        def step(change, fname, event, value):
            _date, name, old, new, _user = change
            return name == fname and str(new if event == "enter" else old) == value and old != new

        events = []
        for document in documents:
            changes = history.get(document.id, [])
            previous_end = None
            for change in changes:
                if not step(change, self.end_field, self.end_event, self.end_value):
                    continue
                moment, user = change[0], change[4]
                if start <= moment < end:
                    begin = False
                    if self.start_event == "create":
                        begin = document.create_date
                    elif stepped:
                        begin = next((
                            c[0] for c in reversed(changes)
                            if c[0] <= moment and (previous_end is None or c[0] > previous_end)
                            and step(c, self.start_field, self.start_event, self.start_value)), False)
                    events.append({
                        "document_id": document.id, "date_start": begin, "date_end": moment, "minutes": 0.0, "reason": False, "user": user,
                        "cancelled": state in model._fields and document[state] in CANCELLED,
                    })
                previous_end = moment
        events.sort(key=lambda e: (e["date_end"], e["document_id"]))
        last = {}
        for event in events:
            user = event.pop("user")
            if self.start_event == "previous_same_user":
                event["date_start"], last[user] = last.get(user, False), event["date_end"]
        self._cmc_time_events(events)
        return events

    def _cmc_time_events(self, events):
        """Minutes and reason of each event: elapsed time, or working time of the calendar for a lead time."""
        working = []
        timed = [e for e in events if e["date_start"]]
        if self.result_type == "lead" and timed:
            span = (utc.localize(min(e["date_start"] for e in timed)), utc.localize(max(e["date_end"] for e in timed)))
            working = [
                (begin.astimezone(utc).replace(tzinfo=None), stop.astimezone(utc).replace(tzinfo=None))
                for begin, stop, _records in self.calendar_id._work_intervals_batch(*span)[False]
            ]
        for event in events:
            begin, stop = event["date_start"], event["date_end"]
            if begin and self.result_type == "lead":
                event["minutes"] = sum(
                    max((min(stop, last) - max(begin, first)).total_seconds(), 0.0) for first, last in working) / 60.0
            elif begin:
                event["minutes"] = (stop - begin).total_seconds() / 60.0
            if event.pop("cancelled"):
                event["reason"] = "cancelled"
            elif not begin:
                event["reason"] = "no_previous"
            elif self.start_event == "previous_same_user" and event["minutes"] > self.pause_minutes:
                event["reason"] = "over_pause"

    def _cmc_expected(self, equation, events, date_from, date_to):
        """{document id: minutes of the equation}: a measure of the whole document is read against the whole equation, terms included.
        Under the key False, the average of the period, for the events that are not documents of the equation."""
        Reader = self.env[self.document_model]
        documents = Reader.browse({event["document_id"] for event in events}) if self.document_model == equation.document_model else Reader
        minutes = {doc_id: time["minutes"] for doc_id, time in equation._cmc_evaluate(documents).items()}
        if not minutes:
            others = equation._cmc_documents(date_from, date_to, self.company_id)
            times = [time["minutes"] for time in equation._cmc_evaluate(others).values()]
            minutes[False] = statistics.fmean(times) if times else equation.base_minutes
        return minutes

    def _cmc_quality(self, events, estimate, expected=None):
        """Set the reason of the events outside the thresholds; return the minutes of the valid ones."""
        expected = expected or {}
        if self.source != "timesheet":
            for event in events:
                maximum = self.max_factor * expected.get(event["document_id"], expected.get(False, estimate))
                if event["reason"]:
                    continue
                # a lead time of no working minutes is a real one (sent and confirmed on a closing day)
                if self.result_type == "work" and float_compare(event["minutes"], self.min_minutes, precision_digits=4) < 0:
                    event["reason"] = "below_min"
                elif maximum > 0 and float_compare(event["minutes"], maximum, precision_digits=4) > 0:
                    event["reason"] = "above_max"
        values = [event["minutes"] for event in events if not event["reason"]]
        if self.outlier_rule == "iqr" and len(values) > 1:
            first, _second, third = statistics.quantiles(values, n=4, method="inclusive")
            limit = third + 3 * (third - first)
            for event in events:
                if not event["reason"] and event["minutes"] > limit:
                    event["reason"] = "outlier"
            values = [event["minutes"] for event in events if not event["reason"]]
        return values


class CmcAbcTimeDetection(models.Model):
    _name = "cmc.abc.time.detection"
    _description = "TDABC Time Detection"
    _order = "date_from desc, measure_id, id desc"
    _check_company_auto = True

    measure_id = fields.Many2one("cmc.abc.time.measure", required=True, ondelete="cascade", index=True, check_company=True)
    company_id = fields.Many2one("res.company", compute="_compute_company_id", store=True, precompute=True, index=True)
    result_type = fields.Selection(related="measure_id.result_type", store=True)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    observation_ids = fields.One2many("cmc.abc.time.observation", "detection_id", readonly=True)
    event_count = fields.Integer(string="Events Read", readonly=True)
    valid_count = fields.Integer(string="Valid", readonly=True)
    excluded_count = fields.Integer(string="Excluded", readonly=True)
    below_min_count = fields.Integer(string="Below the Minimum", readonly=True)
    above_max_count = fields.Integer(string="Above the Maximum", readonly=True)
    outlier_count = fields.Integer(string="Outliers", readonly=True)
    over_pause_count = fields.Integer(string="Beyond the Pause", readonly=True)
    no_previous_count = fields.Integer(string="Without a Previous Event", readonly=True)
    cancelled_count = fields.Integer(string="Cancelled Documents", readonly=True)
    coverage = fields.Float(string="Coverage (%)", readonly=True, aggregator=None)
    average = fields.Float(string="Average (min)", readonly=True, aggregator=None)
    median = fields.Float(string="Median (min)", readonly=True, aggregator=None)
    average_hours = fields.Float(string="Average (h)", readonly=True, aggregator=None)
    median_hours = fields.Float(string="Median (h)", readonly=True, aggregator=None)
    estimate = fields.Float(string="Estimate in Use (min)", readonly=True, aggregator=None)
    deviation = fields.Float(string="Deviation (%)", readonly=True, aggregator=None)
    variation = fields.Float(string="Spread (%)", readonly=True, aggregator=None, help="Standard deviation of the valid times over their average.")
    driver_warning = fields.Char(compute="_compute_driver_warning")
    message = fields.Char(readonly=True)
    outcome = fields.Selection(
        [("insufficient", "Not enough data"), ("within", "Within the threshold"), ("first_out", "Out of the threshold"),
         ("proposal", "Update proposed")], readonly=True)
    proposal_id = fields.Many2one("cmc.abc.time.proposal", string="Proposal", readonly=True, index=True, ondelete="set null")

    @api.depends("measure_id.company_id")
    def _compute_company_id(self):
        for detection in self:
            detection.company_id = detection.measure_id.company_id or self.env.company

    @api.depends("variation", "measure_id.variation_threshold", "measure_id.activity_id.driver_id.measure_type", "measure_id.equation_id.activity_id.driver_id")
    def _compute_driver_warning(self):
        """FS-0403 par. 11, rule 2: a count of executions stands for the consumption only when they last about the same."""
        for detection in self:
            # why sudo: the driver of the activity is configuration, and only its type is used
            measure = detection.measure_id.sudo()
            driver = (measure.activity_id or measure.equation_id.activity_id).driver_id
            spread = float_compare(detection.variation, measure.variation_threshold, precision_digits=4) > 0
            detection.driver_warning = driver.measure_type == "transaction" and spread and self.env._(
                "The executions have very different durations: consider a duration or weighted driver.")

    @api.depends("measure_id.name", "date_from")
    def _compute_display_name(self):
        for detection in self:
            if not detection.measure_id:
                detection.display_name = self.env._("New")
                continue
            name = detection.measure_id.name
            detection.display_name = "%s (%s)" % (name, format_date(self.env, detection.date_from)) if detection.date_from else name

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        if any(d.date_from > d.date_to for d in self):
            raise ValidationError(self.env._("The period ends before it starts."))

    @api.model_create_multi
    def create(self, vals_list):
        detections = super().create(vals_list)
        # checked on the records: a default_average in the context fills vals only inside super()
        detections._cmc_check_figures(any(detection[fname] for detection in detections for fname in FIGURES))
        return detections

    def write(self, vals):
        self._cmc_check_figures(self.env.context.get("cmc_time_system") is not SYSTEM and bool(set(FIGURES) & vals.keys()))
        read = {detection: detection._cmc_source() for detection in self if detection.event_count or detection.outcome}
        res = super().write(vals)
        if any(detection._cmc_source() != source for detection, source in read.items()):
            raise UserError(self.env._("A detection that holds figures keeps its measure and its period: create a new one."))
        self._cmc_check_figures(False)
        return res

    def _cmc_source(self):
        return self.measure_id, self.date_from, self.date_to

    def _cmc_check_figures(self, typed):
        # the type of result is that of the measure: the median beside a process reads it
        if typed or any(detection.result_type != detection.measure_id.result_type for detection in self):
            raise UserError(self.env._("The figures of a detection are written by Detect only."))

    def action_cmc_detect(self):
        """Read the events of the period again and replace what the detection held."""
        self.ensure_one()
        self.check_access("write")
        measure = self.measure_id
        if measure.source == "estimate":
            raise UserError(self.env._("%s is an estimate: there is nothing to detect.", measure.name))
        equation, term = measure._cmc_current(self.date_to)
        estimate = term.minutes if term else equation.base_minutes
        events = measure._cmc_events(self.date_from, self.date_to)
        whole = measure.result_type == "work" and equation.term_ids and not term
        expected = measure._cmc_expected(equation, events, self.date_from, self.date_to) if whole else {}
        values = measure._cmc_quality(events, estimate, expected)
        if whole and values:
            estimate = round(statistics.fmean(
                expected.get(event["document_id"], expected.get(False, estimate)) for event in events if not event["reason"]), 6)
        # why sudo: observations and older readings of the period are written by the system only
        self.sudo().observation_ids.unlink()
        older = self.sudo().search([
            ("id", "!=", self.id), ("measure_id", "=", measure.id), ("date_from", "=", self.date_from), ("date_to", "=", self.date_to)])
        decided = self.env["cmc.abc.time.proposal"].sudo().search([("detection_ids", "in", older.ids), ("state", "!=", "proposed")])
        (older - decided.detection_ids).unlink()
        self.env["cmc.abc.time.observation"].sudo().create([
            {"detection_id": self.id, "document_model": measure.document_model, "status": "excluded" if event["reason"] else "valid", **event}
            for event in events
        ])
        figures = self._cmc_figures(events, values, estimate if measure.result_type == "work" else 0.0)
        self.with_context(cmc_time_system=SYSTEM).write(figures)
        if figures["outcome"] == "first_out":
            self._cmc_propose(equation, term, estimate)
        return True

    def _cmc_figures(self, events, values, estimate):
        measure = self.measure_id
        counts = dict.fromkeys((reason for reason, _label in REASONS), 0)
        for event in events:
            if event["reason"]:
                counts[event["reason"]] += 1
        coverage = len(values) / len(events) * 100.0 if events else 0.0
        few = len(values) < MIN_OBSERVATIONS
        average = 0.0 if few else round(statistics.fmean(values), 6)
        median = 0.0 if few else round(statistics.median(values), 6)
        deviation = round((average - estimate) / estimate * 100.0, 6) if estimate and not few else 0.0
        variation = round(statistics.pstdev(values) / average * 100.0, 6) if average else 0.0
        message = outcome = False
        if few:
            outcome = "insufficient"
            message = self.env._("Fewer than 3 valid observations: no average, median or deviation is computed.")
        elif measure.result_type == "work":
            if events and float_compare(coverage, measure.min_coverage, precision_digits=4) < 0:
                outcome = "insufficient"
                message = self.env._(
                    "Only %s%% of the events can be used: the method is not reliable for this activity.", "%g" % round(coverage, 1))
            elif len(values) < measure.min_sample:
                outcome = "insufficient"
            elif estimate and float_compare(abs(deviation), measure.deviation_threshold, precision_digits=4) > 0:
                outcome = "first_out"
            else:
                outcome = "within"
        return {
            **{"%s_count" % reason: count for reason, count in counts.items()},
            "event_count": len(events), "valid_count": len(values), "excluded_count": len(events) - len(values), "coverage": coverage,
            "average": average, "median": median, "average_hours": average / 60.0, "median_hours": median / 60.0, "estimate": estimate,
            "deviation": deviation, "variation": variation, "message": message, "outcome": outcome, "proposal_id": False,
        }

    def _cmc_propose(self, equation, term, estimate):
        """A permanent change (N adjacent periods out of the threshold, DL-430) becomes a proposal."""
        measure = self.measure_id
        # the whole document was measured: the base takes the difference, the terms keep their minutes
        current = estimate if term else equation.base_minutes
        proposed = current + self.average - estimate
        if float_compare(proposed, 0.0, precision_digits=4) < 0:
            self.with_context(cmc_time_system=SYSTEM).message = self.env._(
                "The base time alone does not explain the deviation: measure the terms of the equation.")
            return
        Proposal = self.env["cmc.abc.time.proposal"].sudo()  # why sudo: proposals are raised by the system for the Controller
        streak = oldest = self
        while True:
            previous = self.search([
                ("measure_id", "=", measure.id), ("date_to", "=", oldest.date_from - timedelta(days=1)),
                ("outcome", "in", ("first_out", "proposal")),
            ], limit=1)
            # a decided proposal starts the count again
            if not previous or Proposal.search_count([("detection_ids", "in", previous.ids), ("state", "!=", "proposed")], limit=1):
                break
            streak |= previous
            oldest = previous
        if len(streak) < measure.permanent_periods:
            return
        documents = equation._cmc_documents(self.date_from, self.date_to, self.company_id)
        units = len(documents)
        if term:
            units = sum(term._cmc_minutes(documents.sudo()).values()) / term.minutes if term.minutes else 0.0
        effect = self.company_id.currency_id.round((self.average - estimate) * units * equation.group_id._cmc_rate())
        vals = {
            "measure_id": measure.id, "equation_id": equation.id, "term_id": term.id, "current_minutes": current,
            "proposed_minutes": round(proposed, 6), "used_cost_effect": effect, "unused_cost_effect": -effect,
            "detection_ids": [Command.set(streak.ids)],
        }
        proposal = Proposal.search([("measure_id", "=", measure.id), ("term_id", "=", term.id), ("state", "=", "proposed")], limit=1)
        if proposal:
            proposal.with_context(cmc_time_system=SYSTEM).write(vals)
        else:
            proposal = Proposal.create(vals)
        self.with_context(cmc_time_system=SYSTEM).write({"outcome": "proposal", "proposal_id": proposal.id})


class CmcAbcTimeObservation(models.Model):
    _name = "cmc.abc.time.observation"
    _description = "TDABC Time Observation"
    _order = "detection_id, date_end, id"

    detection_id = fields.Many2one("cmc.abc.time.detection", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="detection_id.company_id", store=True, index=True)
    document_model = fields.Char(string="Document Type", required=True)
    document_id = fields.Many2oneReference(string="Document", model_field="document_model", required=True)
    date_start = fields.Datetime(string="Start")
    date_end = fields.Datetime(string="End")
    minutes = fields.Float(aggregator="avg")
    status = fields.Selection([("valid", "Valid"), ("excluded", "Excluded")], required=True)
    reason = fields.Selection(REASONS)
    can_open = fields.Boolean(compute="_compute_can_open")

    @api.depends("document_model")
    @api.depends_context("uid")
    def _compute_can_open(self):
        for row in self:
            row.can_open = self.env["cmc.abc.time.reader"]._cmc_can_read(row.document_model)

    def action_cmc_open_document(self):
        self.ensure_one()
        self.check_access("read")
        return self.env["cmc.abc.time.reader"]._cmc_open_document(self.document_model, self.document_id)


class CmcAbcTimeProposal(models.Model):
    _name = "cmc.abc.time.proposal"
    _inherit = ["mail.thread"]
    _description = "TDABC Time Update Proposal"
    _order = "id desc"
    _check_company_auto = True
    _mail_post_access = "read"  # the Responsible comments without writing the proposal

    measure_id = fields.Many2one("cmc.abc.time.measure", required=True, readonly=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="measure_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    equation_id = fields.Many2one("cmc.abc.time.equation", required=True, readonly=True, ondelete="cascade", index=True)
    term_id = fields.Many2one("cmc.abc.time.term", string="Term", readonly=True, ondelete="cascade")
    current_minutes = fields.Float(string="Current Time (min)", readonly=True)
    proposed_minutes = fields.Float(string="Proposed Time (min)", readonly=True)
    detection_ids = fields.Many2many("cmc.abc.time.detection", string="Supporting Periods", readonly=True)
    used_cost_effect = fields.Monetary(string="Effect on the Used Cost", readonly=True, groups="cmc_base.group_cmc_direction")
    unused_cost_effect = fields.Monetary(string="Effect on the Unused Capacity", readonly=True, groups="cmc_base.group_cmc_direction")
    state = fields.Selection(
        [("proposed", "Proposed"), ("approved", "Approved"), ("rejected", "Rejected")], required=True, default="proposed", readonly=True,
        tracking=True)
    reason = fields.Text(tracking=True)
    new_equation_id = fields.Many2one("cmc.abc.time.equation", string="New Version", readonly=True, ondelete="set null")

    @api.depends("measure_id.name", "current_minutes", "proposed_minutes")
    def _compute_display_name(self):
        for proposal in self:
            proposal.display_name = "%s: %s → %s" % (
                proposal.measure_id.name, formatLang(self.env, proposal.current_minutes, digits=2),
                formatLang(self.env, proposal.proposed_minutes, digits=2))

    def write(self, vals):
        if self.env.context.get("cmc_time_system") is not SYSTEM:
            if {"state", "new_equation_id"} & vals.keys():
                raise UserError(self.env._("A proposal is decided with Approve or Reject."))
            if set(PROPOSAL_FIGURES) & vals.keys():
                raise UserError(self.env._("The figures of a proposal are written by the detection only."))
        return super().write(vals)

    def _cmc_check_decision(self):
        if not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only a Controlling Manager approves or rejects a proposal."))
        if self.filtered(lambda p: p.state != "proposed"):
            raise UserError(self.env._("The proposal is already decided."))

    def action_cmc_approve(self):
        """A new version of the equation from the period after the last one measured (and after any confirmed run)."""
        self._cmc_check_decision()
        for proposal in self:
            equation = proposal.equation_id
            last = max(proposal.detection_ids.mapped("date_to"))
            # why sudo: a confirmed run of anybody keeps its period
            confirmed = self.env["cmc.abc.run"].sudo().search(
                [("cmc_confirmed", "=", True), ("model_id", "=", equation.model_id.id)], order="date_to desc", limit=1)
            day = max(last, confirmed.date_to or last) + timedelta(days=1)
            if equation.model_id.date_to and day > equation.model_id.date_to:
                raise UserError(proposal._cmc_after_version_message(equation, day))
            new = equation.browse(equation.action_cmc_new_version(day)["res_id"])
            origin = {"source": proposal.measure_id.source, "source_date": fields.Date.context_today(self), "source_user_id": self.env.uid}
            term = proposal.term_id
            if term:
                new.term_ids.filtered(lambda t: (t.name, t.kind) == (term.name, term.kind))[:1].write(
                    {"minutes": proposal.proposed_minutes, **origin})
            else:
                new.write({"base_minutes": proposal.proposed_minutes, **{"base_%s" % key: value for key, value in origin.items()}})
            proposal.with_context(cmc_time_system=SYSTEM).write({"state": "approved", "new_equation_id": new.id})
        return True

    def _cmc_after_version_message(self, equation, day):
        """What to do when the change starts after the model version ends; a later copy that holds the equation is named."""
        message = self.env._(
            "The change starts on %(date)s, after the end of the version %(name)s: open the new version and type the time there.",
            date=format_date(self.env, day), name=equation.model_id.name)
        activities, versions = equation.activity_id, equation.model_id
        while versions:
            versions = versions.search([("origin_id", "in", versions.ids)])
            activities = activities.search([("origin_id", "in", activities.ids), ("model_id", "in", versions.ids)])
            found = self.env["cmc.abc.time.equation"].search(
                [("activity_id", "in", activities.ids), ("document_model", "=", equation.document_model)])
            for version in found.model_id:
                # why sudo: a confirmed run of anybody locks a version
                locked = self.env["cmc.abc.run"].sudo().search_count([("model_id", "=", version.id), ("cmc_confirmed", "=", True)], limit=1)
                if version.state != "archived" and not locked:
                    return "%s %s" % (message, self.env._("The version %s already holds this equation: type the time there.", version.name))
        return message

    def action_cmc_reject(self):
        self._cmc_check_decision()
        if any(not (proposal.reason or "").strip() for proposal in self):
            raise UserError(self.env._("Indicate why you reject the proposal."))
        self.with_context(cmc_time_system=SYSTEM).write({"state": "rejected"})
        return True
