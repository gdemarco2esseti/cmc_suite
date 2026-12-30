import logging
from collections import defaultdict
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import SQL, float_compare, float_round, format_date

from .cmc_quality_check import month_label
from .cmc_utils import company_day, company_tz, month_end, month_start

_logger = logging.getLogger(__name__)


class CmcMeasureQuantity(models.Model):
    _name = "cmc.measure.quantity"
    _inherit = ["cmc.month.mixin", "cmc.run.line.mixin"]
    _description = "Measure Quantity"
    _order = "date desc, id"
    _check_company_auto = True
    _cmc_run_field = "version_id"

    driver_id = fields.Many2one("cmc.cost.driver", required=True, index=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    version_id = fields.Many2one(
        "cmc.plan.version", string="Plan Version", ondelete="cascade", index=True, check_company=True,
        help="Empty = actual quantity.",
    )
    center_id = fields.Many2one("account.analytic.account", string="Cost Center", index=True, check_company=True)
    cost_object_id = fields.Many2one("cmc.cost.object", index=True, check_company=True)
    quantity = fields.Float(digits="Product Unit")
    feeder_key = fields.Char(index=True, help="Feeder that loaded the fact; empty = entered by hand.")
    origin = fields.Selection(
        selection=[("automatic", "Automatic"), ("manual", "Manual"), ("imported", "Imported"), ("carried_forward", "Carried forward")],
        required=True, default="manual", index=True,
    )
    note = fields.Text(help="Source of the data (e.g. floor plan, meter reading).")
    author_id = fields.Many2one("res.users", string="Author", readonly=True, help="Who last set the value.")
    entered_on = fields.Datetime(readonly=True)
    history_ids = fields.One2many("cmc.measure.quantity.history", "measure_id", string="History", readonly=True)
    used_by_register_ids = fields.Many2many(
        "cmc.run.register", string="Used by Confirmed Runs", compute="_compute_used_by_register_ids",
        help="Confirmed runs whose input snapshot holds this measure.",
    )
    confirmed_run_warning = fields.Char(compute="_compute_confirmed_run_warning")

    _company_date_driver_idx = models.Index("(company_id, date, driver_id, version_id)")

    @api.constrains("date", "version_id")
    def _check_date_in_version(self):
        for fact in self.filtered("version_id"):
            version = fact.version_id
            if not month_start(version.date_from) <= fact.date <= version.date_to:
                raise ValidationError(
                    self.env._("A planned quantity must fall inside the span of its plan version.")
                )

    def _cmc_perimeter_center(self):
        return self.center_id

    def _cmc_perimeter_job(self):
        return False

    # ---- closed periods (DL-007): a measure belongs to the month and the version it is dated in ----

    def _cmc_period_keys(self, vals=None):
        if vals is None:
            return [(fact.company_id.id, fact.version_id.id, fact.date) for fact in self]
        return [(
            (vals.get("company_id") or fact.company_id.id), (vals["version_id"] if "version_id" in vals else fact.version_id.id),
            fields.Date.to_date(vals["date"]) if vals.get("date") else fact.date,
        ) for fact in self]

    # ---- origin, hand-entry rules (FS-0104 §11) and history ----

    @api.model
    def _cmc_check_hand_values(self, origin, note, quantity):
        if origin == "manual" and not (note or "").strip():
            raise ValidationError(self.env._("Indicate the source of the data (e.g. floor plan, meter reading)."))
        if origin != "automatic" and quantity < 0:
            raise ValidationError(self.env._("The quantity of a measure cannot be negative."))

    def _cmc_entity_label(self):
        self.ensure_one()
        return self.center_id.code or self.center_id.name or self.cost_object_id.display_name or ""

    @api.model
    def _cmc_grain_fields(self):
        """The fields that make a measure unique within an Actual month; a bridge that adds a dimension extends the list."""
        return ["company_id", "driver_id", "date", "center_id", "cost_object_id"]

    def _cmc_grain_vals(self, **override):
        """{grain field: id or value} of the measure (all empty on an empty recordset), `override` taking precedence."""
        vals = {name: (self[name].id if self._fields[name].relational else self[name]) or False for name in self._cmc_grain_fields()}
        return {**vals, **override}

    def _cmc_check_one_per_key(self):
        """One Actual measure per grain (company, driver, month, centre, cost object...): a broad read, the keys compared in memory."""
        actual = self.filtered(lambda fact: not fact.version_id)
        if not actual:
            return
        found = self.search_fetch(
            Domain("version_id", "=", False) & Domain("company_id", "in", actual.company_id.ids)
            & Domain("driver_id", "in", actual.driver_id.ids) & Domain("date", "in", actual.mapped("date")),
            self._cmc_grain_fields(),
        )
        count = defaultdict(int)
        for fact in found:
            count[tuple(fact._cmc_grain_vals().values())] += 1
        for fact in actual:
            if count[tuple(fact._cmc_grain_vals().values())] > 1:
                raise ValidationError(self.env._(
                    "A measure of %(driver)s for %(entity)s in %(month)s already exists: change it.",
                    driver=fact.driver_id.name, entity=fact._cmc_entity_label(), month=month_label(self.env, fact.date),
                ))

    @api.model
    def _cmc_check_analyst_only(self, origins):
        if "automatic" in origins and not self.env.user.has_group("cmc_base.group_cmc_user"):
            raise UserError(self.env._("Only the Analyst changes a measure collected automatically."))

    def _cmc_check_hand_write(self, vals):
        """Before a user's write: an automatic measure is not corrected by hand; the rules of the values that will stand."""
        self._cmc_check_analyst_only(self.mapped("origin") + [vals.get("origin")])
        for fact in self.filtered(lambda fact: not fact.version_id):
            if (
                fact.origin == "automatic" and vals.get("origin") != "manual"
                and vals.keys() & {"quantity", "driver_id", "center_id", "cost_object_id", "date"}
            ):
                raise UserError(self.env._(
                    "The measure is collected automatically: correct the source document or convert the measure to manual with a note."
                ))
            if not vals.get("version_id"):
                self._cmc_check_hand_values(vals.get("origin", fact.origin), vals.get("note", fact.note), vals.get("quantity", fact.quantity))

    @api.model_create_multi
    def create(self, vals_list):
        company = self.env.company.id
        self.env["cmc.control.period"]._cmc_check_open_many(
            [(vals.get("company_id") or company, vals.get("version_id"), fields.Date.to_date(vals.get("date"))) for vals in vals_list]
        )
        hand = not self.env.su
        if hand:
            self._cmc_check_analyst_only([vals.get("origin") for vals in vals_list])
        for vals in vals_list:
            if hand and not vals.get("version_id"):
                self._cmc_check_hand_values(vals.get("origin", "manual"), vals.get("note"), vals.get("quantity", 0.0))
        now = fields.Datetime.now()
        facts = super().create([{"author_id": self.env.uid, "entered_on": now, **vals} for vals in vals_list])
        if hand:
            facts._cmc_check_one_per_key()
        return facts

    def write(self, vals):
        if vals.keys() & {"date", "version_id", "company_id", "quantity", "driver_id", "center_id", "cost_object_id"}:
            self.env["cmc.control.period"]._cmc_check_open_many(self._cmc_period_keys() + self._cmc_period_keys(vals))
        hand = not self.env.su
        if hand and "origin" not in vals and vals.keys() & {"quantity", "note"}:
            # a carried or imported value that somebody confirms or changes is his manual one from now on
            reopened = self.filtered(lambda fact: fact.origin in ("carried_forward", "imported"))
            if reopened and reopened != self:
                return (self - reopened).write(vals) and reopened.write(vals)
            if reopened:
                vals = {**vals, "origin": "manual"}
        if hand:
            self._cmc_check_hand_write(vals)
        if vals.get("origin") == "manual" and "feeder_key" not in vals:
            vals = {**vals, "feeder_key": False}
        changed = {}
        if "quantity" in vals:
            digits = self.env["decimal.precision"].precision_get("Product Unit")
            changed = {fact.id: fact.quantity for fact in self if float_compare(fact.quantity, vals["quantity"], precision_digits=digits)}
        if vals.keys() & {"quantity", "note"}:
            vals = {**vals, "author_id": self.env.uid, "entered_on": fields.Datetime.now()}
        res = super().write(vals)
        if changed:
            # why sudo: the history is written by the system only (read-only ACL)
            self.env["cmc.measure.quantity.history"].sudo().create([
                {"measure_id": fact.id, "company_id": fact.company_id.id, "quantity_before": changed[fact.id], "quantity_after": vals["quantity"],
                 "user_id": self.env.uid}
                for fact in self if fact.id in changed
            ])
        if hand and vals.keys() & {"version_id", *self._cmc_grain_fields()}:
            self._cmc_check_one_per_key()
        return res

    def unlink(self):
        self.env["cmc.control.period"]._cmc_check_open_many(self._cmc_period_keys())
        return super().unlink()

    # ---- used by confirmed runs (AC-05) ----

    def _cmc_confirmed_registers(self):
        """{measure id: registers}: the confirmed runs of the measure's company and version whose span covers its month and
        whose snapshot holds its (driver, center). Two reads whatever the number of measures."""
        result = {fact.id: self.env["cmc.run.register"] for fact in self}
        facts = self.filtered("date")
        if not facts:
            return result
        # why sudo: the register and its snapshot are engine data; the flag is read-only and company-scoped
        registers = self.env["cmc.run.register"].sudo().search([
            ("state", "=", "confirmed"), ("company_id", "in", facts.company_id.ids), ("version_id", "in", list({fact.version_id.id or False for fact in facts})),
            ("date_from", "<=", month_end(max(facts.mapped("date")))), ("date_to", ">=", min(facts.mapped("date"))),
        ])
        if not registers:
            return result
        held = {
            (register.id, driver.id, center.id)
            for register, driver, center in self.env["cmc.run.snapshot"].sudo()._read_group(
                [("register_id", "in", registers.ids), ("driver_id", "in", facts.driver_id.ids)], ["register_id", "driver_id", "center_id"],
            )
        }
        for fact in facts:
            result[fact.id] = registers.filtered(
                lambda register: register.company_id == fact.company_id and register.version_id == fact.version_id
                and register.date_from <= month_end(fact.date) and register.date_to >= fact.date
                and (register.id, fact.driver_id.id, fact.center_id.id) in held
            )
        return result

    @api.depends("driver_id", "center_id", "date", "company_id", "version_id")
    def _compute_used_by_register_ids(self):
        registers = self._cmc_confirmed_registers()
        for fact in self:
            fact.used_by_register_ids = registers[fact.id]

    @api.depends("used_by_register_ids")
    def _compute_confirmed_run_warning(self):
        for fact in self:
            fact.confirmed_run_warning = bool(fact.used_by_register_ids) and self.env._(
                "The measure is used by the confirmed run %(runs)s: the run does not change; to use the new value reset it to draft "
                "and compute it again.", runs=", ".join(fact.used_by_register_ids.sudo().mapped("name")),
            )

    # ---- span, missing measures, carry-forward and reminder (FS-0104 §5.1, US-04) ----

    @api.model
    def _cmc_span_quantities(self, company, date_from, date_to, drivers, version=False):
        """{(driver id, center id): quantity} over the span: a flow driver sums its months, a stock driver is worth its last month."""
        version = version or self.env["cmc.plan.version"]
        rows = self._read_group(
            Domain("company_id", "=", company.id) & Domain("version_id", "=", version.id or False) & Domain("driver_id", "in", drivers.ids)
            & Domain("date", ">=", month_start(date_from)) & Domain("date", "<=", date_to),
            ["driver_id", "center_id", "date:month"], ["quantity:sum"],
        )
        result, last = defaultdict(float), {}
        for driver, center, month, quantity in rows:
            key, month = (driver.id, center.id), fields.Date.to_date(month)
            if driver.period_behavior != "stock":
                result[key] += quantity
            elif key not in last or month > last[key]:
                last[key], result[key] = month, quantity
        return dict(result)

    @api.model
    def _cmc_missing_measures(self, company, month):
        """The Actual measures of the month before `month`, not automatic, whose key has no Actual measure in `month`: two searches."""
        month = month_start(month)
        previous = self.search([
            ("company_id", "=", company.id), ("version_id", "=", False), ("origin", "!=", "automatic"),
            ("date", "=", month - relativedelta(months=1)),
        ])
        typed = self.search_fetch(
            [("company_id", "=", company.id), ("version_id", "=", False), ("date", "=", month), ("driver_id", "in", previous.driver_id.ids)],
            self._cmc_grain_fields(),
        )
        keys = {tuple(fact._cmc_grain_vals(date=month).values()) for fact in typed}
        return previous.filtered(lambda fact: tuple(fact._cmc_grain_vals(date=month).values()) not in keys)

    @api.model
    def _cmc_reminder_deadline(self, company, month):
        day, left = month_start(month) + relativedelta(months=1), max(company.cmc_measure_due_workday, 1)
        while True:
            if day.weekday() < 5:
                left -= 1
                if not left:
                    return day
            day += timedelta(days=1)

    @api.model
    def _cmc_responsibles(self, missing, month):
        """{(driver id, center id): user}: the driver's responsible, else the centre manager,
        else the owner of the responsibility center the centre belongs to in `month`."""
        centers = missing.center_id
        # why sudo: who owns a centre is not the business of the user who happens to run the reminder
        assignments = self.env["cmc.responsibility.assignment"].sudo().search([
            ("center_id", "in", centers.ids), ("date_from", "<=", month_end(month)), "|", ("date_to", "=", False), ("date_to", ">=", month),
        ])
        owners = {assignment.center_id.id: assignment.responsibility_id.owner_id for assignment in assignments}
        return {
            (fact.driver_id.id, fact.center_id.id):
                fact.driver_id.responsible_id or fact.center_id.cmc_manager_id or owners.get(fact.center_id.id)
            for fact in missing
        }

    @api.model
    def _cmc_carry_forward_measures(self, company, month):
        """Carry the missing manual measures into `month` (company option) and remind who owns them."""
        month = month_start(month)
        if self.env["cmc.control.period"]._cmc_is_closed(company, month):
            return
        missing = self._cmc_missing_measures(company, month)
        if company.cmc_measure_carry_forward:
            self.create([
                {**fact._cmc_grain_vals(date=month), "quantity": fact.quantity, "origin": "carried_forward"} for fact in missing
            ])
        deadline = self._cmc_reminder_deadline(company, month)
        summary = self.env._(
            "Confirm or update the measures of %(month)s by %(deadline)s", month=month_label(self.env, month), deadline=format_date(self.env, deadline),
        )
        Driver = self.env["cmc.cost.driver"]
        Driver._cmc_schedule_reminders([
            (Driver.browse(driver), user, summary, deadline) for (driver, _center), user in self._cmc_responsibles(missing, month).items()
        ])

    @api.model
    def _cmc_cron_measure_reminders(self):
        for company in self.env["res.company"].search([]):
            self._cmc_carry_forward_measures(company, month_start(company_day(company) - relativedelta(months=1)))

    # ---- feeders --------------------------------------------------------

    @api.model
    def _cmc_feeder_profiles(self):
        """Declarative hook of the bridges: one dict per measure they load.

        ``key``, ``model``, ``domain``, ``date_field``, ``quantity`` ("__count" or
        a field summed), ``driver`` (xmlid or record), ``center_field`` /
        ``object_field`` (Many2one path or False), ``object_type`` and an
        optional ``sign`` (1/-1) and ``uom_field`` (Many2one to the UoM of the
        summed quantity: it is grouped too and each group converted to the
        ``uom_id`` of the object, so the query count stays independent of the
        source rows). Profiles sharing a key are summed."""
        return []

    @api.model
    def _cmc_set_quantities(self, changes):
        """Set a different quantity on each measure of `changes` {measure: quantity} with its history, in two queries whatever their
        number (a write per distinct value would cost more as more source lines change)."""
        if not changes:
            return
        now, uid = fields.Datetime.now(), self.env.uid
        digits = self.env["decimal.precision"].precision_get("Product Unit")
        changes = {fact: float_round(quantity, precision_digits=digits) for fact, quantity in changes.items()}
        facts = self.browse(fact.id for fact in changes)
        # why SQL: one UPDATE for values that differ per row; no stored field depends on the quantity and the guards
        # (closed months, runs) do not apply to the Actual months a feeder refreshes
        self.env.cr.execute(SQL(
            "UPDATE %s AS fact SET quantity = new.quantity, author_id = %s, entered_on = %s, write_uid = %s, write_date = %s "
            "FROM (VALUES %s) AS new(id, quantity) WHERE fact.id = new.id",
            SQL.identifier(self._table), uid, now, uid, now,
            SQL(", ").join(SQL("(%s::int, %s::numeric)", fact.id, quantity) for fact, quantity in changes.items()),
        ))
        history = [
            {"measure_id": fact.id, "company_id": fact.company_id.id, "quantity_before": fact.quantity, "quantity_after": quantity, "user_id": uid}
            for fact, quantity in changes.items()
        ]
        facts.invalidate_recordset(["quantity", "author_id", "entered_on", "write_uid", "write_date"])
        # why sudo: the history is written by the system only (read-only ACL)
        self.env["cmc.measure.quantity.history"].sudo().create(history)

    @api.model
    def _cmc_cron_refresh_feeders(self):
        for company in self.env["res.company"].search([]):
            today = company_day(company)
            self._cmc_refresh_feeders(month_start(today - relativedelta(months=1)), today, company=company)

    @api.model
    def _cmc_refresh_feeders(self, date_from, date_to, company=None, keys=None):
        """Upsert the actual facts of each feeder key for the company over the months of the span (AD-209),
        aggregating the source with `_read_group` only."""
        # why sudo: engine; the source models are not the user's business
        self = self.sudo()
        company = company or self.env.company
        start, stop = month_start(date_from), month_end(date_to) + timedelta(days=1)
        profiles = [p for p in self._cmc_feeder_profiles() if keys is None or p["key"] in keys]
        totals = defaultdict(float)  # (key, driver, month, center, object) -> quantity
        objects = {}  # (object type, source model) -> source records
        driver_ids, profile_keys = set(), {p["key"] for p in profiles}
        for profile in profiles:
            driver = profile["driver"]
            if isinstance(driver, str):
                driver = self.env.ref(driver)
            driver_ids.add(driver.id)
            groupby = [f"{profile['date_field']}:month"]
            groupby += [profile[name] for name in ("center_field", "object_field", "uom_field") if profile.get(name)]
            domain = Domain(profile["domain"]) & Domain.AND([
                [(profile["date_field"], ">=", start)],
                [(profile["date_field"], "<", stop)],
                [("company_id", "=", company.id)],
            ])
            quantity = "__count" if profile["quantity"] == "__count" else f"{profile['quantity']}:sum"
            # why the timezone: the bounds and the month of a date and time are those of the company, not of who collects (DL-547)
            Source = self.env[profile["model"]].with_context(tz=company_tz(company))
            for *group, qty in Source._read_group(domain, groupby, [quantity]):
                group = iter(group)
                month = fields.Date.to_date(next(group))
                center = next(group) if profile.get("center_field") else False
                obj = next(group) if profile.get("object_field") else False
                qty = qty or 0.0
                if profile.get("uom_field"):
                    qty = next(group)._compute_quantity(qty, obj.uom_id)
                totals[(profile["key"], driver, month, center, obj, profile.get("object_type"))] += (
                    qty * profile.get("sign", 1)
                )
                if obj:
                    key = (profile.get("object_type"), obj._name)
                    objects[key] = objects.get(key, obj.browse()) | obj
        # a closed month is frozen: the feeders leave it as it is
        frozen = set(self.env["cmc.control.period"]._cmc_closed_months(company, start, stop - timedelta(days=1)).mapped("date"))
        totals = {key: qty for key, qty in totals.items() if key[2] not in frozen}
        # one batch of cost objects per type, then one replace and one create
        object_ids = {}
        for (object_type, _model), records in objects.items():
            ensured = self.env["cmc.cost.object"]._cmc_ensure_objects(
                records, company=company, object_type=object_type or None
            )
            for record, cost_object in zip(records, ensured):
                object_ids[(object_type, record)] = cost_object.id
        # AD-209: the key is driver x month x centre x object, whoever loaded it; a measure a person took over stays his
        wanted = defaultdict(float)
        names = {}
        for (key, driver, month, center, obj, object_type), qty in totals.items():
            slot = tuple(self.browse()._cmc_grain_vals(
                company_id=company.id, driver_id=driver.id, date=month, center_id=center.id if center else False,
                cost_object_id=object_ids[(object_type, obj)] if obj else False,
            ).values())
            wanted[slot] += qty
            names.setdefault(slot, key)
        found = self.search_fetch(
            [("version_id", "=", False), ("company_id", "=", company.id), ("date", ">=", start), ("date", "<", stop),
             ("date", "not in", list(frozen)), ("driver_id", "in", list(driver_ids))],
            [*self._cmc_grain_fields(), "origin", "feeder_key", "quantity"],
        )
        existing = defaultdict(lambda: self.browse())
        for fact in found:
            existing[tuple(fact._cmc_grain_vals().values())] |= fact
        digits = self.env["decimal.precision"].precision_get("Product Unit")
        changes, vanished = {}, self.browse()
        for slot, facts in existing.items():
            automatic = facts.filtered(lambda fact: fact.origin == "automatic" and fact.feeder_key in profile_keys)
            if automatic and slot not in wanted:
                vanished |= automatic
            elif automatic and float_compare(automatic[0].quantity, wanted[slot], precision_digits=digits):
                changes[automatic[0]] = wanted[slot]
        vanished.unlink()
        self._cmc_set_quantities(changes)
        self.create([
            {**dict(zip(self._cmc_grain_fields(), slot)), "quantity": wanted[slot], "feeder_key": names[slot], "origin": "automatic"}
            for slot in wanted if slot not in existing
        ])


class CmcMeasureQuantityHistory(models.Model):
    """Each change of the value of a measure: what it was, who changed it and when (FS-0104 §5.2). Written by the system only."""

    _name = "cmc.measure.quantity.history"
    _description = "Measure Quantity History"
    _order = "id desc"

    measure_id = fields.Many2one("cmc.measure.quantity", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="measure_id.company_id", store=True, index=True)
    quantity_before = fields.Float(digits="Product Unit")
    quantity_after = fields.Float(digits="Product Unit")
    user_id = fields.Many2one("res.users", required=True)
    changed_on = fields.Datetime(required=True, default=fields.Datetime.now)
