from collections import defaultdict
from copy import deepcopy

from lxml.builder import E

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL, float_is_zero, float_round, format_date

from .cmc_utils import month_start

# why: the state of a run moves only through action_compute and
# action_reset_to_draft. An object() cannot travel over RPC (the context is
# JSON there), so neither a client nor a sudo() caller can fake a run as
# computed, or reopen it while its results stay on screen.
CMC_RUN_STATE = object()
# written by the confirm / unconfirm / reset actions only
CMC_CONFIRM_FIELDS = ("cmc_confirmed", "cmc_confirmed_by_id", "cmc_confirmed_on")


class CmcRunMixin(models.AbstractModel):
    """Lifecycle shared by every CMC computation run (AD-001).

    A computed (`done`) run is locked: its header input fields and its input
    lines cannot change. The only way back is `action_reset_to_draft`, which
    deletes the results. Concrete models declare which fields are inputs and
    which One2many hold results, and implement `_cmc_compute()`."""

    _name = "cmc.run.mixin"
    _description = "CMC computation run lifecycle"

    # header fields and input One2many/Many2many a computed run must keep
    _cmc_input_fields = ()
    # One2many fields holding the computed results, emptied on reset; their
    # comodels inherit cmc.run.result.mixin
    _cmc_result_fields = ()
    # stored fields a computed run still accepts (no figure depends on them)
    _cmc_editable_when_done = ("name",)
    # stored header outputs: written by Compute only (a user write is refused in any
    # state), cleared by Reset
    _cmc_output_fields = CMC_CONFIRM_FIELDS
    # a plan version keeps its rates (they are inputs) when reset
    _cmc_rates_are_inputs = False
    # one row in the run register per computed run (a plan version is approved, not registered)
    _cmc_has_register = True

    state = fields.Selection(
        selection=[("draft", "Draft"), ("done", "Computed")],
        default="draft",
        required=True,
        readonly=True,
        copy=False,
    )
    cmc_confirmed = fields.Boolean(string="Confirmed", readonly=True, copy=False)
    cmc_confirmed_by_id = fields.Many2one("res.users", string="Confirmed by", readonly=True, copy=False)
    cmc_confirmed_on = fields.Datetime(string="Confirmed on", readonly=True, copy=False)
    cmc_input_delta = fields.Float(
        string="Input Change", compute="_compute_cmc_input_delta",
        help="Cost the run would read now minus the cost it read when computed.",
    )
    cmc_upstream_changed = fields.Boolean(string="Origins Changed", compute="_compute_cmc_upstream_changed")
    cmc_measures_changed = fields.Boolean(
        string="Measures Changed", compute="_compute_cmc_measures_changed",
        help="A measure of the span changed, was added or was deleted since the run was computed.",
    )

    # ---- compute --------------------------------------------------------

    @api.depends("state")
    def _compute_cmc_input_delta(self):
        self.cmc_input_delta = 0.0
        runs = self.filtered(lambda run: run.id and run.state == "done" and run._cmc_has_register)
        if not runs:
            return
        # why sudo: the register is engine data; the figure is read-only and company-scoped
        totals = {
            row.res_id: row.snapshot_total
            for row in self.env["cmc.run.register"].sudo().search_fetch(
                [("res_model", "=", self._name), ("res_id", "in", runs.ids)], ["res_id", "snapshot_total"]
            )
        }
        for run in runs.filtered(lambda run: run.id in totals):
            current = sum(row["amount"] for row in run._cmc_snapshot_inputs())
            run.cmc_input_delta = float_round(current - totals[run.id], precision_digits=2)

    @api.depends("state")
    def _compute_cmc_measures_changed(self):
        self.cmc_measures_changed = False
        runs = self.filtered(lambda run: run.id and run.state == "done" and run._cmc_has_register)
        if not runs:
            return
        # why sudo: the snapshot is engine data, the flag is read-only and company-scoped
        rows = self.env["cmc.run.snapshot"].sudo().search_fetch(
            [("register_id.res_model", "=", self._name), ("register_id.res_id", "in", runs.ids), ("driver_id", "!=", False)],
            ["register_id", "driver_id", "center_id", "quantity"],
        )
        taken = defaultdict(dict)
        for row in rows:
            taken[row.register_id.res_id][(row.driver_id.id, row.center_id.id)] = row.quantity
        now = runs._cmc_measure_groups()
        for run in runs:
            before, after = taken[run.id], now[run.id]
            run.cmc_measures_changed = any(
                not float_is_zero(before.get(key, 0.0) - after.get(key, 0.0), precision_digits=6) for key in before.keys() | after.keys()
            )

    @api.depends("state")
    def _compute_cmc_upstream_changed(self):
        self.cmc_upstream_changed = False
        runs = self.filtered("id")
        # why sudo: the dependency must be seen whole whatever the user's rules
        usages = self.env["cmc.run.usage"].sudo().search_fetch(
            [("consumer_model", "=", self._name), ("consumer_id", "in", runs.ids)], ["consumer_id", "origin_model", "origin_id"]
        )
        changed = set()
        for model in set(usages.mapped("origin_model")):
            origins = self.env[model].sudo().browse(usages.filtered(lambda u: u.origin_model == model).mapped("origin_id")).exists()
            changed |= {(model, origin.id) for origin in origins if origin.cmc_input_delta}
        for usage in usages:
            if (usage.origin_model, usage.origin_id) in changed:
                runs.browse(usage.consumer_id).cmc_upstream_changed = True

    # ---- views ------------------------------------------------------------

    cmc_is_manager = fields.Boolean(string="Is Controller", compute="_compute_cmc_is_manager")

    @api.depends_context("uid")
    def _compute_cmc_is_manager(self):
        self.cmc_is_manager = self.env.user.has_group("cmc_base.group_cmc_manager")

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        """Every run form says that the run is confirmed, and offers the reset of a confirmed run to the Controller only,
        with a confirmation that names what is lost."""
        arch, view = super()._get_view(view_id, view_type, **options)
        if view_type == "form" and self._cmc_has_register:
            for sheet in arch.iter("sheet") if not arch.xpath("//widget[@name='web_ribbon'][@invisible='not cmc_confirmed']") else ():
                sheet.insert(0, E.widget(name="web_ribbon", title=self.env._("Confirmed"), bg_color="text-bg-success", invisible="not cmc_confirmed"))
            for button in arch.xpath("//header//button[@name='action_reset_to_draft']"):
                hidden = button.get("invisible")
                if "cmc_confirmed" in (hidden or ""):
                    continue
                confirmed = deepcopy(button)
                confirmed.set("invisible", "%snot cmc_confirmed or not cmc_is_manager" % ("(%s) or " % hidden if hidden else ""))
                confirmed.set("confirm", self.env._("This run is confirmed: resetting deletes its confirmed results. Continue?"))
                button.set("invisible", "%scmc_confirmed" % ("(%s) or " % hidden if hidden else ""))
                button.addnext(confirmed)
        return arch, view

    # ---- CRUD -----------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        if not self._cmc_state_unlocked():
            # planted by hand, the figures of a compute would falsify "what changed" at the next one
            # why not the links: a document may be born from another one (the special order from its cost sheet)
            outputs = {name for name in self._cmc_extended("_cmc_output_fields") if not self._fields[name].relational} - set(CMC_CONFIRM_FIELDS)
            planted = {name for vals in vals_list for name in outputs & vals.keys() if vals[name]}
            if planted or any(self.env.context.get("default_%s" % name) for name in outputs):
                raise UserError(self.env._("The results of a run are written by Compute only."))
        runs = super().create(vals_list)
        # checked on the records: a default_* in the context fills vals only inside super().create()
        if not self._cmc_state_unlocked():
            if any(run[fname] for run in runs for fname in CMC_CONFIRM_FIELDS):
                raise UserError(self.env._("A run is confirmed with Confirm only."))
            if any(run.state != "draft" for run in runs):
                raise UserError(
                    self.env._("A run is created in draft: compute it to make it computed.")
                )
        return runs

    def write(self, vals):
        if "state" in vals and not self._cmc_state_unlocked():
            raise UserError(
                self.env._("Use Compute or Reset to Draft to change the state of a run.")
            )
        if not set(self._cmc_result_fields + self._cmc_extended("_cmc_output_fields")).isdisjoint(vals) and not self._cmc_state_unlocked():
            raise UserError(self.env._("The results of a run are written by Compute only."))
        if not self._cmc_state_unlocked() and self._cmc_locked_fields(vals):
            # no env.su bypass: the classification gate writes as superuser
            self._cmc_check_editable()
        return super().write(vals)

    def unlink(self):
        computed = self.filtered(lambda run: run.state == "done")
        if computed:
            raise UserError(
                self.env._(
                    "Run %(runs)s is computed. Reset it to draft before deleting it.",
                    runs=", ".join(computed.mapped("display_name")),
                )
            )
        self._cmc_check_no_dependents()
        self._cmc_release_published(rates=True)
        self._cmc_register_unlink()
        return super().unlink()

    # ---- actions --------------------------------------------------------

    def action_compute(self):
        # access first: the lock and the messages below must not serve a
        # caller who cannot write these runs
        self.check_access("write")
        self._cmc_lock_rows()
        computed = self.filtered(lambda run: run.state == "done")
        if computed:
            raise UserError(
                self.env._(
                    "Run %(runs)s is already computed. Reset it to draft to compute it again.",
                    runs=", ".join(computed.mapped("display_name")),
                )
            )
        self._cmc_check_period_open(recompute=True)
        for run in self:
            # the sentinel opens the result rows to the engine only
            engine = run.with_context(cmc_run_state=CMC_RUN_STATE)
            run._cmc_take_assumptions()  # a failed earlier attempt leaves nothing behind
            for fname in self._cmc_result_fields:
                # why sudo: rows left on a draft run by a pre-AD-001 reset
                # (nothing else can write them now) must not be certified
                engine.sudo()[fname].unlink()
            # why is False: an engine that refuses its own figures leaves the run in draft with what says why, without raising
            if engine._cmc_compute() is not False:
                run._cmc_set_state("done")
        done = self.filtered(lambda run: run.state == "done")
        done._cmc_register_sync(computed=True)
        done._cmc_take_snapshot()
        return True

    def action_reset_to_draft(self):
        self.check_access("write")
        if self.filtered("cmc_confirmed"):
            self._cmc_check_manager()
        self._cmc_lock_rows()
        self._cmc_check_period_open()
        self._cmc_check_no_dependents()
        self._cmc_release_published(rates=not self._cmc_rates_are_inputs)
        unlocked = self.with_context(cmc_run_state=CMC_RUN_STATE)
        for fname in self._cmc_result_fields:
            # why: results are written by the engine only (some result models
            # give users read access alone); deleting them all, whatever the
            # user's record rules show, is part of the reset the user was just
            # allowed to perform on the run itself
            unlocked.sudo().mapped(fname).unlink()
        unlocked.write({**self._cmc_reset_values(), **dict.fromkeys(CMC_CONFIRM_FIELDS, False), "state": "draft"})
        self._cmc_register_reset()
        return True

    def action_cmc_confirm(self):
        """Confirm computed runs, origins first (RF-BAS-027)."""
        self._cmc_check_manager()
        self._cmc_lock_rows()
        if not self._cmc_has_register:
            raise UserError(self.env._("%s is approved, not confirmed.", ", ".join(self.mapped("display_name"))))
        draft = self.filtered(lambda run: run.state != "done")
        if draft:
            raise UserError(self.env._("Compute %(runs)s before confirming it.", runs=", ".join(draft.mapped("display_name"))))
        pending = [origin.display_name for origin in self._cmc_origins() if not origin._cmc_is_confirmed()]
        if pending:
            raise UserError(self.env._("Confirm %(origins)s first: this run depends on it.", origins=", ".join(pending)))
        self.filtered(lambda run: not run.cmc_confirmed).with_context(cmc_run_state=CMC_RUN_STATE).write({
            "cmc_confirmed": True, "cmc_confirmed_by_id": self.env.uid, "cmc_confirmed_on": fields.Datetime.now(),
        })
        self._cmc_register_sync()
        return True

    def action_cmc_unconfirm(self):
        self._cmc_check_manager()
        self._cmc_lock_rows()
        confirmed = self.filtered("cmc_confirmed")
        confirmed._cmc_check_period_open()
        # why sudo: the dependency must be seen whole whatever the user's rules
        usages = self.env["cmc.run.usage"].sudo().search(
            [("origin_model", "=", self._name), ("origin_id", "in", confirmed.ids)]
        )
        for model in set(usages.mapped("consumer_model")):
            consumers = self.env[model].sudo().browse(
                usages.filtered(lambda u: u.consumer_model == model).mapped("consumer_id")
            ).exists().filtered("cmc_confirmed")
            if consumers:
                raise UserError(self.env._(
                    "%(run)s is used by %(consumers)s, which is confirmed: unconfirm that first.",
                    run=", ".join(confirmed.mapped("display_name")), consumers=", ".join(consumers.mapped("display_name")),
                ))
        confirmed.with_context(cmc_run_state=CMC_RUN_STATE).write(dict.fromkeys(CMC_CONFIRM_FIELDS, False))
        confirmed._cmc_register_sync()
        return True

    # ---- hooks ----------------------------------------------------------

    def _cmc_compute(self):
        """Build the results of one run. Called by action_compute, which then
        marks the run computed, unless it returns False."""
        raise NotImplementedError

    def _cmc_reset_values(self):
        """Header outputs of the engine to clear on reset, as write() vals."""
        return dict.fromkeys(self._cmc_extended("_cmc_output_fields"), False)

    def _cmc_check_no_dependents(self):
        """Raise UserError when another computed document reads these runs and
        would be left pointing at results that no longer exist (AD-002).
        Generic part: the usages recorded by `_cmc_record_usage`."""
        if not self.ids:
            return
        # why: lock the origin rows first, so a consumer recording its usage (it locks the same
        # rows) and this reset/unlink serialize and cannot both commit
        self._cmc_lock_rows()
        # why sudo: the dependency must be seen whole whatever the user's rules
        usages = self.env["cmc.run.usage"].sudo().search(
            [("origin_model", "=", self._name), ("origin_id", "in", self.ids)]
        )
        if not usages:
            return
        consumers = []
        for model in set(usages.mapped("consumer_model")):
            ids = usages.filtered(lambda u: u.consumer_model == model).mapped("consumer_id")
            consumers += self.env[model].sudo().browse(ids).exists().mapped("display_name")
        raise UserError(
            self.env._(
                "%(origins)s is read by the computed runs %(runs)s. Reset them to draft first.",
                origins=", ".join(self.filtered(lambda rec: rec.id in usages.mapped("origin_id")).mapped("display_name")),
                runs=", ".join(consumers),
            )
        )

    def _cmc_record_usage(self, origins):
        """Register that these (computed) runs read `origins`: until the
        consumer is reset the origins cannot be reset or deleted (AD-002)."""
        if not self._cmc_state_unlocked():
            raise UserError(self.env._("Usages are recorded by Compute only."))
        # why: lock the origins and re-read their state under the lock, so a concurrent reset cannot
        # slip between this check and the insert; a draft origin is no certified source
        origins._cmc_lock_rows()
        draft = origins.filtered(lambda origin: origin.state != "done")
        if draft:
            raise UserError(draft._cmc_not_computed_message())
        Usage = self.env["cmc.run.usage"].sudo()
        known = {
            (u.consumer_id, u.origin_model, u.origin_id)
            for u in Usage.search([("consumer_model", "=", self._name), ("consumer_id", "in", self.ids)])
        }
        Usage.create([
            {
                "consumer_model": self._name,
                "consumer_id": run.id,
                "origin_model": origin._name,
                "origin_id": origin.id,
                "company_id": run.company_id.id,
            }
            for run in self
            for origin in origins
            if (run.id, origin._name, origin.id) not in known
        ])

    def _cmc_not_computed_message(self):
        """Message for draft sources read by a computed run (a version overrides the wording)."""
        return self.env._(
            "%(origins)s is not computed: a computed run can only read computed sources.",
            origins=", ".join(self.mapped("display_name")),
        )

    def _cmc_release_published(self, rates):
        """Drop what these runs registered as consumers (usages) and, when
        asked, the rates they published as producers."""
        # why sudo: usages and run rates are engine rows (sentinel for rates)
        engine = self.with_context(cmc_run_state=CMC_RUN_STATE).sudo()
        engine.env["cmc.run.usage"].search(
            [("consumer_model", "=", self._name), ("consumer_id", "in", self.ids)]
        ).unlink()
        if rates:
            engine.env["cmc.rate"].search(
                [("origin_model", "=", self._name), ("origin_id", "in", self.ids)]
            ).unlink()

    # ---- helpers --------------------------------------------------------

    def _cmc_check_manager(self):
        if not self.env.su and not self.env.user.has_group("cmc_base.group_cmc_manager"):
            raise AccessError(self.env._("Only a Controlling Manager confirms or reopens a computed run."))

    def _cmc_is_confirmed(self):
        return self.cmc_confirmed

    def _cmc_origins(self):
        """The origins (runs, plan versions) these runs registered as read: a list of one-record sets."""
        # why sudo: the dependency must be seen whole whatever the user's rules
        usages = self.env["cmc.run.usage"].sudo().search_fetch(
            [("consumer_model", "=", self._name), ("consumer_id", "in", self.ids)], ["origin_model", "origin_id"]
        )
        origins = []
        for model in set(usages.mapped("origin_model")):
            ids = usages.filtered(lambda u: u.origin_model == model).mapped("origin_id")
            origins += list(self.env[model].sudo().browse(ids).exists())
        return origins

    # ---- periods, snapshot, register (RF-BAS-026/028/029) -----------------

    def _cmc_period_span(self):
        """(date_from, date_to) a run covers, or None when it has no period of its own."""
        self.ensure_one()
        fnames = ("date_from", "date_to") if "date_from" in self._fields else ("date", "date")
        values = [self[fname] for fname in fnames if fname in self._fields and self._fields[fname].type == "date"]
        return tuple(values) if len(values) == 2 and all(values) else None

    def _cmc_run_version(self):
        field = self._fields.get("version_id")
        return self.version_id if field and field.comodel_name == "cmc.plan.version" else self.env["cmc.plan.version"]

    def _cmc_check_period_open(self, recompute=False):
        """UserError when the span of a run touches a closed month of its version (the Actual when it has none)."""
        Period = self.env["cmc.control.period"]
        for run in self:
            span = run._cmc_period_span()
            company = run.company_id if "company_id" in run._fields else False
            if span and company:
                closed = Period._cmc_closed_months(company, *span, version=run._cmc_run_version())
                if closed:
                    Period._cmc_check_open_many([(company.id, closed[0].version_id.id, closed[0].date)], recompute=recompute)

    def _cmc_snapshot_inputs(self):
        """[{"center_id", "element_id", "amount"}]: what the run reads, as it stands now. Models whose input is not
        the cost base of their span override it."""
        self.ensure_one()
        span = self._cmc_period_span()
        company = self.company_id if "company_id" in self._fields else False
        if not (span and company):
            return []
        # why sudo: a certified figure must not depend on who presses Compute
        centers = self.env["account.analytic.account"].sudo().search(
            [("cmc_center_type", "!=", False), ("company_id", "in", [False, company.id])]
        )
        costs = centers._cmc_cost_groups(*span, by_element=True, company=company)
        return [{"center_id": center, "element_id": element, "amount": amount} for (center, element), amount in costs.items()]

    def _cmc_measure_groups(self):
        """{run id: {(driver id, center id): quantity}}: the measures of the run's version in its span, as they stand
        now. ONE read per distinct (company, version, span), not per run."""
        by_scope = defaultdict(list)
        result = {run.id: {} for run in self}
        for run in self:
            span = run._cmc_period_span()
            company = run.company_id if "company_id" in run._fields else False
            if span and company:
                by_scope[(company.id, run._cmc_run_version().id, span)].append(run.id)
        for (company, version, span), ids in by_scope.items():
            # why sudo: a certified figure must not depend on who presses Compute
            rows = self.env["cmc.measure.quantity"].sudo()._read_group(
                [("company_id", "=", company), ("version_id", "=", version or False),
                 ("date", ">=", month_start(span[0])), ("date", "<=", span[1])],
                ["driver_id", "center_id"], ["quantity:sum"],
            )
            quantities = {(driver.id, center.id): quantity for driver, center, quantity in rows}
            for run_id in ids:
                result[run_id] = quantities
        return result

    def _cmc_declared_assumptions(self):
        """Method, period, version, origins and capacity basis: derived from the run, never asked (DL-012)."""
        self.ensure_one()
        span = self._cmc_period_span()
        parts = [
            self.env._("Method: %s", self._description),
            self.env._("Period: %s", "%s - %s" % tuple(format_date(self.env, day) for day in span) if span else "-"),
            self.env._("Version: %s", self._cmc_run_version().display_name or self.env._("Actual")),
        ]
        origins = ", ".join(origin.display_name for origin in self._cmc_origins())
        if origins:
            parts.append(self.env._("Upstream: %s", origins))
        if "capacity_basis" in self._fields and self.capacity_basis:
            label = dict(self._fields["capacity_basis"]._description_selection(self.env))[self.capacity_basis]
            parts.append(self.env._("Capacity basis: %s", label))
        return "; ".join(parts)

    def _cmc_add_assumptions(self, lines):
        """Lines the engine declares while computing (cost functions used, months out of range), deduplicated, order kept."""
        self.ensure_one()
        # why the cursor cache: the register is written after the Compute, which runs on another environment; the cursor
        # lives as long as the cursor is open and survives a rollback: the pop at the start of each compute is what discards a leftover
        bucket = self.env.cr.cache.setdefault("cmc_run_assumptions", {}).setdefault((self._name, self.id), [])
        bucket.extend(line for line in dict.fromkeys(lines) if line not in bucket)

    def _cmc_take_assumptions(self):
        self.ensure_one()
        return self.env.cr.cache.get("cmc_run_assumptions", {}).pop((self._name, self.id), [])

    def _cmc_registers(self):
        return self.env["cmc.run.register"].with_context(cmc_run_state=CMC_RUN_STATE).sudo().search(
            [("res_model", "=", self._name), ("res_id", "in", self.ids)]
        )

    def _cmc_register_sync(self, computed=False):
        """Create (at the first Compute) or refresh the register rows of these runs."""
        runs = self.filtered(lambda run: run._cmc_has_register)
        Register = self.env["cmc.run.register"].with_context(cmc_run_state=CMC_RUN_STATE).sudo()
        rows = {row.res_id: row for row in runs._cmc_registers()}
        for run in runs:
            span = run._cmc_period_span()
            vals = {
                "run_display_name": run.display_name,
                "method": run._description,
                "company_id": run.company_id.id if "company_id" in run._fields else False,
                "version_id": run._cmc_run_version().id,
                "date_from": span[0] if span else False,
                "date_to": span[1] if span else False,
                "state": "confirmed" if run.cmc_confirmed else run.state,
                "confirmed_by_id": run.cmc_confirmed_by_id.id,
                "confirmed_on": run.cmc_confirmed_on,
            }
            if computed:
                vals.update(computed_by_id=self.env.uid, computed_on=fields.Datetime.now(), assumptions="\n".join([run._cmc_declared_assumptions(), *run._cmc_take_assumptions()]))
            if not run.cmc_confirmed:
                vals["reopen_note"] = False
            row = rows.get(run.id)
            if row:
                row.write(vals)
            elif computed:
                month = span[0] if span else fields.Date.context_today(run)
                # why tz and company in context: the sequence reads env.tz and env.company, and without them in the
                # context each costs user/partner queries cached per env, so the cost depends on what ran before;
                # the prefix uses the sequence date, never "now" (tz irrelevant), and the run's company is the right
                # one for the numbering anyway (a run of company B is numbered by B's sequence, if it has one)
                sequence = Register.env["ir.sequence"].with_context(tz="UTC").with_company(run.company_id)
                Register.create({
                    **vals, "res_model": run._name, "res_id": run.id,
                    "name": sequence.next_by_code("cmc.run.register", sequence_date=month),
                })

    def _cmc_take_snapshot(self):
        runs = self.filtered(lambda run: run._cmc_has_register)
        if not runs:
            return
        # why sudo: the snapshot is engine data (sentinel), the user only reads it
        Snapshot = self.env["cmc.run.snapshot"].with_context(cmc_run_state=CMC_RUN_STATE).sudo()
        registers = {row.res_id: row for row in runs._cmc_registers()}
        Snapshot.search([("register_id", "in", [row.id for row in registers.values()])]).unlink()
        vals = []
        measures = runs._cmc_measure_groups()
        for run in runs:
            vals += [
                {"register_id": registers[run.id].id, "driver_id": driver, "center_id": center or False, "quantity": quantity}
                for (driver, center), quantity in measures[run.id].items()
            ]
            vals += [
                {"register_id": registers[run.id].id, "center_id": item["center_id"], "element_id": item["element_id"] or False, "amount": item["amount"]}
                for item in run._cmc_snapshot_inputs()
            ]
        Snapshot.create(vals)

    def _cmc_register_reset(self):
        rows = self._cmc_registers()
        rows.snapshot_ids.unlink()
        self._cmc_register_sync()

    def _cmc_register_unlink(self):
        self._cmc_registers().unlink()

    def _cmc_state_unlocked(self):
        return self.env.context.get("cmc_run_state") is CMC_RUN_STATE

    def _cmc_extended(self, attr):
        # why: several modules extend the same tuple on one model (e.g. cmc.plan.version): the union over the
        # classes of the MRO does not depend on the module load order, a plain override would
        return tuple(dict.fromkeys(name for cls in type(self).__mro__ for name in vars(cls).get(attr, ())))

    def _cmc_set_state(self, state):
        self.with_context(cmc_run_state=CMC_RUN_STATE).write({"state": state})

    def _cmc_locked_fields(self, vals):
        """Written stored fields (and input relations) a computed run refuses."""
        free = {"state", *self._cmc_extended("_cmc_editable_when_done")}
        return {
            fname for fname in vals
            if fname not in free
            and (fname in self._cmc_extended("_cmc_input_fields") or ((field := self._fields.get(fname)) and field.store and field.column_type))
        }

    def _cmc_check_editable(self):
        computed = self.filtered(lambda run: run.state == "done")
        if computed:
            names = ", ".join(computed.mapped("display_name"))
            raise UserError(computed._cmc_locked_message() % {"runs": names, "versions": names})

    def _cmc_locked_message(self):
        # %(runs)s is filled by the caller; subclasses name their own object
        return self.env._("Run %(runs)s is computed. Reset it to draft before changing its inputs.")

    def _cmc_lock_rows(self):
        """Serialize concurrent Compute/Reset on the same runs."""
        if not self.ids:
            return
        # why: flush first, otherwise the row lock is taken on a state the
        # current transaction has not written yet and a concurrent update can
        # slip in between
        self.env.flush_all()
        self.env.cr.execute(
            SQL(
                "SELECT id FROM %s WHERE id IN %s FOR UPDATE",
                SQL.identifier(self._table),
                tuple(self.ids),
            )
        )
        # the state read before the lock may be stale
        self.invalidate_recordset(["state"])


class CmcRunLineMixin(models.AbstractModel):
    """Input line of a CMC run: it cannot change while its run is computed."""

    _name = "cmc.run.line.mixin"
    _description = "CMC run input line"

    # name of the Many2one to the run the line belongs to
    _cmc_run_field = "run_id"

    def _cmc_guard_runs(self, runs):
        # the run row lock serializes the edit against a concurrent Compute
        runs._cmc_lock_rows()
        runs._cmc_check_editable()

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        self._cmc_guard_runs(lines[self._cmc_run_field])
        return lines

    def write(self, vals):
        self._cmc_guard_runs(self[self._cmc_run_field])
        res = super().write(vals)
        if self._cmc_run_field in vals:
            self._cmc_guard_runs(self[self._cmc_run_field])
        return res

    def unlink(self):
        self._cmc_guard_runs(self[self._cmc_run_field])
        return super().unlink()


class CmcRunResultMixin(models.AbstractModel):
    """Result row of a CMC run: written by Compute and deleted by Reset, both
    under the CMC_RUN_STATE sentinel, never by hand. A draft run must hold no
    result a user slipped in: Compute would certify it next to its own rows."""

    _name = "cmc.run.result.mixin"
    _description = "CMC run result row"

    def _cmc_check_results_open(self):
        if self.env.context.get("cmc_run_state") is not CMC_RUN_STATE:
            raise UserError(self.env._("The results of a run are written by Compute only."))

    @api.model_create_multi
    def create(self, vals_list):
        # after super(): a user without create rights gets the AccessError
        rows = super().create(vals_list)
        self._cmc_check_results_open()
        return rows

    def write(self, vals):
        # access first: a caller without the right gets the AccessError, not the sentinel message
        self.check_access("write")
        self._cmc_check_results_open()
        return super().write(vals)

    def unlink(self):
        self.check_access("unlink")
        self._cmc_check_results_open()
        return super().unlink()


class CmcReferenceRunMixin(models.AbstractModel):
    """The run the reports of a company open on (DL-538): the last confirmed, the last computed while none is confirmed."""

    _name = "cmc.reference.run.mixin"
    _description = "Reference Run of the Reports"

    cmc_is_reference = fields.Boolean(
        string="Last Run", compute="_compute_cmc_is_reference", search="_search_cmc_is_reference",
        help="The last confirmed run of the company, the last computed one while none is confirmed; runs without figures do not count.",
    )

    @api.model
    def _cmc_reference_domain(self):
        """What makes a run worth opening: one without figures would open every report empty."""
        return []

    @api.model
    def _cmc_reference_run(self, domain=None):
        """One run for each active company; ``domain``: what makes a run worth opening, by default ``_cmc_reference_domain``."""
        order = "date_to desc nulls last, id desc"
        # why sudo: the same run for every profile, also for who has no access to its costs; rows and fields stay under his rules
        runs = references = self.sudo().browse()
        for company in self.env.companies:
            base = [("company_id", "=", company.id), *(self._cmc_reference_domain() if domain is None else domain)]
            references |= (runs.search(base + [("cmc_confirmed", "=", True)], order=order, limit=1)
                           or runs.search(base + [("state", "=", "done")], order=order, limit=1))
        return references.with_env(self.env)

    @api.depends_context("uid", "allowed_company_ids")
    def _compute_cmc_is_reference(self):
        references = self._cmc_reference_run()
        for run in self:
            run.cmc_is_reference = run in references

    def _search_cmc_is_reference(self, operator, value):
        if operator != "in":
            return NotImplemented
        return [("id", "in", self._cmc_reference_run().ids)]


class CmcReferenceRowMixin(models.AbstractModel):
    """Rows of a ``cmc.reference.run.mixin`` read by who has no access to the run itself: the filter speaks of the row, not of the run."""

    _name = "cmc.reference.row.mixin"
    _description = "Row of the Reference Run"

    cmc_in_reference_run = fields.Boolean(string="In the Last Run", compute="_compute_cmc_in_reference_run", search="_search_cmc_in_reference_run")

    @api.model
    def _cmc_reference_run(self):
        """The last run that has rows of this report: a period of purchases only is the last for the suppliers, not for the customers."""
        # why sudo: which run it is does not depend on the rows the user may read
        filled = [run.id for (run,) in self.sudo()._read_group([("run_id.company_id", "in", self.env.companies.ids)], ["run_id"])]
        return self.env[self._fields["run_id"].comodel_name]._cmc_reference_run([("id", "in", filled)])

    @api.depends_context("uid", "allowed_company_ids")
    @api.depends("run_id")
    def _compute_cmc_in_reference_run(self):
        references = self._cmc_reference_run()
        for row in self:
            row.cmc_in_reference_run = row.run_id in references

    def _search_cmc_in_reference_run(self, operator, value):
        if operator != "in":
            return NotImplemented
        return [("run_id", "in", self._cmc_reference_run().ids)]
