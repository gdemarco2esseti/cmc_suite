from collections import defaultdict

from odoo import models
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tools import float_compare, float_is_zero, float_round, format_date, formatLang

from odoo.addons.cmc_base.models.cmc_utils import largest_remainder, month_range, month_start, qty_rounding, solve_linear, spread

from .cmc_abc import DRIVER_QTY_ROUNDING
from .cmc_abc_charge import charge, is_constant
from .cmc_abc_check import GAP_EPSILON
from .cmc_abc_loop import loops, topological

ALIGNED_PERCENT = 1.0  # |distortion| below this: ABC and traditional costing agree
PERCENT_TOLERANCE = 0.01
# why: the hierarchy of the objects; a cost that would go down it stays on the upper object unless the run says otherwise
# the flows that carry the spending of a resource
RESOURCE_STAGES = ("resource", "unassigned", "unclassified")
OBJECT_RANK = {"product": 0, "order": 0, "customer": 1, "channel": 2}
SUMMARY_FIELDS = (
    "total_resource_cost", "total_traced_cost", "total_object_cost", "sustaining_cost", "unused_capacity_cost",
)


def _pair():
    return [0.0, 0.0]  # [fixed, variable]


class CmcAbcRun(models.Model):
    _inherit = "cmc.abc.run"

    # ---- ledger reads (AD-114: grouped, never per line) --------------------

    def _cmc_ledger_domains(self):
        """(cost base of the run, stamped direct lines)."""
        base = Domain(self.env["account.analytic.line"]._cmc_cost_base_domain()) & Domain("company_id", "in", [False] + self.company_id.ids)
        if self.date_from:
            base &= Domain("date", ">=", self.date_from)
        if self.date_to:
            base &= Domain("date", "<=", self.date_to)
        stamped = Domain([("cmc_directness", "=", "direct"), ("cmc_cost_object_id", "!=", False)])
        return base, stamped

    def _cmc_ledger_pools(self, resources):
        """({(resource id, element id): [fixed, variable]}, in-scope cost, unassigned cost, warning)."""
        by_center, in_scope, unassigned, warning = self._cmc_center_pools(resources)
        pools = defaultdict(_pair)
        for (res_id, element_id, _center_id), (fixed, variable) in by_center.items():
            pools[(res_id, element_id)][0] += fixed
            pools[(res_id, element_id)][1] += variable
        return pools, in_scope, unassigned, warning

    def _cmc_center_pools(self, resources):
        """({(resource id, element id, center id): [fixed, variable]}, in-scope cost, unassigned cost, warning).

        A pool is the cost of center x element x behavior, without the lines tagged to an activity
        (a direct charge of the activity) and the stamped direct ones (traced to their object).
        Inside a model version the hour lines carry no cost (DL-379).
        Semi-variable cost is split by the cost function of the center (AD-126)."""
        # why sudo: a certified pool must not depend on who presses Compute; the company domain is the scope
        Line = self.env["account.analytic.line"].sudo()
        base, stamped = self._cmc_ledger_domains()
        if self.model_id:
            base &= ~Line._cmc_hour_domain()
        pooled = Domain("cmc_activity_id", "=", False) & ~stamped
        cover = resources._cmc_coverage()
        groups = []
        in_scope = unassigned = 0.0
        centers = self.env["account.analytic.account"].sudo().browse(cover)
        for plan, plan_centers in centers.grouped("plan_id").items():
            col = plan._column_name()
            scope = base & Domain(col, "in", plan_centers.ids) & Line._cmc_first_center_domain(col)
            in_scope += Line._cmc_cost_read_group(scope)[0][0]
            groups += Line._cmc_cost_read_group(scope & pooled, [col, "cmc_cost_element_id", "cmc_behavior", "date:month"])
            if not self.trace_direct:
                unassigned += Line._cmc_cost_read_group(scope & Domain("cmc_activity_id", "=", False) & stamped)[0][0]
        semi = [(center, element, month, cost) for center, element, behavior, month, cost in groups if behavior == "semi_variable"]
        # why sudo: the cost functions of the run company are engine input, whoever presses Compute
        split = self.env["cmc.cost.function"].sudo()._cmc_split_semi_variable(semi, self.company_id) if semi else {"split": {}, "warning": False, "assumptions": []}
        self._cmc_add_assumptions(split["assumptions"])
        pools = defaultdict(_pair)
        for center, element, behavior, month, cost in groups:
            covering = [res_id for res_id, elements in cover[center.id].items() if elements is None or element.id in elements]
            if len(covering) > 1:
                raise UserError(
                    self.env._(
                        "Several resources of %(center)s cover the same cost: it would be counted twice.",
                        center=center.display_name,
                    )
                )
            if not covering:
                unassigned += cost
                continue
            pool = pools[(covering[0], element.id, center.id)]
            if behavior == "semi_variable":
                part = split["split"][(center.id, element.id or False, month)]
                pool[0] += part["fixed"]
                pool[1] += part["variable"]
            else:
                pool[behavior == "variable"] += cost
        return pools, in_scope, unassigned, split["warning"]

    def _cmc_quantities(self, driver, object_ids=None):
        """{cost object id: actual quantity of the driver in the period}."""
        if not (driver and self.date_from and self.date_to):
            return {}
        extra = [("driver_id", "=", driver.id), ("cost_object_id", "!=", False)]
        if object_ids is not None:
            extra.append(("cost_object_id", "in", list(object_ids)))
        # why sudo: facts of the run company are engine input, whoever presses Compute
        groups = self.env["cmc.measure.quantity"].sudo()._read_group(
            self._cmc_fact_domain(extra), ["cost_object_id"], ["quantity:sum"]
        )
        return {obj.id: qty for obj, qty in groups}

    # ---- stage 1: resources and tags -> activities --------------------------

    def _cmc_stage1(self, rounding):
        """(flows, {activity id: [fixed, variable]}, in-scope cost, unassigned cost, warning).

        Without a version the drivers are the lines of the run. Inside one, every resource of the version takes part: the
        lines of the run win, else the time survey or the recorded hours; superfringe goes through the groups (DL-382)."""
        lines = self.resource_line_ids.read(["resource_id", "activity_id", "percent", "quantity", "assignment_mode"], load=False)
        resources = self.resource_line_ids.resource_id
        if self.model_id:
            resources |= self.model_id.resource_ids
        info = {r["id"]: r for r in resources.read(["name", "driver_basis", "center_id", "cost_type", "headcount", "active"], load=False)}
        # {resource id: {(stage, activity id): weight}}
        shares = defaultdict(lambda: defaultdict(float))
        modes = {}
        for ln in lines:
            kind = "percent" if info[ln["resource_id"]]["driver_basis"] == "percent" else "quantity"
            key = ("resource", ln["activity_id"])
            shares[ln["resource_id"]][key] += ln[kind]
            modes[(ln["resource_id"], ln["activity_id"])] = ln["assignment_mode"]
        pools, in_scope, unassigned, warning = self._cmc_center_pools(resources)
        excess = self._cmc_check_matrix(shares, info, pools)
        elsewhere = self._cmc_resources_elsewhere()  # {resource id: ledger cost}, filled here and never distributed
        warnings = [warning]
        quantities, notes = {}, {}
        fringes, heads = set(), {}
        if self.model_id:
            fringes = {r for r, data in info.items() if data["cost_type"] == "superfringe" and r not in shares}
            heads = {r: data["headcount"] for r, data in info.items() if data["cost_type"] == "effort" and data["active"] and data["headcount"] > 0}
            others = resources.browse([r for r in info if r not in shares and r not in fringes and r not in elsewhere])
            driven, quantities, notes, coverage = self._cmc_driver_shares(others)
            shares.update(driven)
            warnings += coverage
        self._cmc_check_assigned(pools, shares, fringes, heads, info, elsewhere)
        stage1 = defaultdict(_pair)
        flows = []
        gap = excess
        counted = set()

        def distribute(res_id, element_id, center_id, pair, weights, group_id=False):
            nonlocal unassigned, gap
            fixed_shares = spread(pair[0], weights, rounding)
            variable_shares = spread(pair[1], weights, rounding)
            for key in weights:
                f, v = fixed_shares[key], variable_shares[key]
                if not (f or v):
                    continue
                stage, act_id = key
                vals = {"source_resource_id": res_id, "cost_element_id": element_id, "center_id": center_id}
                driver = group_id or res_id
                # why: the hours belong to the group, not to each cost element: written on its first row only
                if not group_id and (res_id, key) not in counted:
                    counted.add((res_id, key))
                    vals["driver_qty"] = quantities.get(res_id, {}).get(key, 0.0)
                if stage == "resource":
                    stage1[act_id][0] += f
                    stage1[act_id][1] += v
                    mode = "allocated" if group_id else modes.get((res_id, act_id)) or self._cmc_assignment_mode(info[res_id])
                    vals.update(target_activity_id=act_id, assignment_mode=mode)
                else:
                    unassigned += f + v
                    if stage == "gap":
                        gap += f + v
                        stage = "unassigned"
                vals.update(source_note=notes.get(driver, False), group_resource_id=group_id)
                flows.append(self._cmc_flow(stage, f, v, **vals))

        for (res_id, element_id, center_id), pair in pools.items():
            if res_id in fringes and heads:
                fixed_heads, variable_heads = spread(pair[0], heads, rounding), spread(pair[1], heads, rounding)
                for group_id in heads:
                    if group_id in elsewhere:
                        elsewhere[group_id] += fixed_heads[group_id] + variable_heads[group_id]
                    elif shares.get(group_id):
                        distribute(res_id, element_id, center_id, (fixed_heads[group_id], variable_heads[group_id]), shares[group_id], group_id)
                    else:
                        unassigned += fixed_heads[group_id] + variable_heads[group_id]
            elif res_id in elsewhere:
                elsewhere[res_id] += pair[0] + pair[1]
            elif shares.get(res_id):
                distribute(res_id, element_id, center_id, pair, shares[res_id])
            else:
                unassigned += pair[0] + pair[1]
        # the v1 tag: a direct charge of the activity, kept apart from the resource pools
        tags = defaultdict(_pair)
        Line = self.env["account.analytic.line"]
        groups = Line._cmc_activity_pool_groups(
            self.date_from, self.date_to, self.company_id, extra=~Line._cmc_hour_domain() if self.model_id else Domain.TRUE)
        target_of = self._cmc_tag_targets([group[0] for group in groups])
        centers = self.env["account.analytic.account"].browse(resources._cmc_coverage())
        for activity, center, element, behavior, cost in groups:
            if activity.id in target_of:
                tags[(target_of[activity.id], center.id, element.id)][behavior == "variable"] += cost
            elif center in centers:
                # a tag of another version on a center of the model: reported, never lost
                unassigned += cost
        for (act_id, center_id, element_id), pair in tags.items():
            f, v = (float_round(x, precision_rounding=rounding) for x in pair)
            stage1[act_id][0] += f
            stage1[act_id][1] += v
            flows.append(self._cmc_flow(
                "tag", f, v, cost_element_id=element_id, target_activity_id=act_id, center_id=center_id, assignment_mode="traced"))
        if self.model_id:
            self.matrix_gap_cost = float_round(gap, precision_rounding=rounding)
        return flows, stage1, in_scope, unassigned, "\n".join(dict.fromkeys(w for w in warnings if w)) or False

    def _cmc_check_matrix(self, shares, info, pools):
        """The hand lines of each resource add up. Without a version a wrong total stops the run; inside one the part not
        entered becomes a ("gap", False) share (a red check, DL-391) and the returned excess is the cost over 100%.
        Rows whose gaps are worth less than the tolerance of the company count as complete."""
        cost = defaultdict(float)
        for (res_id, _element, _center), pair in pools.items():
            cost[res_id] += pair[0] + pair[1]
        gaps = {}
        for res_id, weights in list(shares.items()):
            total = sum(weights.values())
            percent = info[res_id]["driver_basis"] == "percent"
            empty = float_is_zero(total, precision_rounding=DRIVER_QTY_ROUNDING)
            # inside a version the tolerance is the amount of the company, applied below
            wrong = abs(total - 100.0) > (GAP_EPSILON if self.model_id else PERCENT_TOLERANCE) if percent else empty
            if not wrong:
                continue
            if not self.model_id:
                raise UserError(
                    self.env._(
                        "Resource %(name)s: its drivers add up to %(total)s, they must %(rule)s.",
                        name=info[res_id]["name"], total=total,
                        rule=self.env._("total 100%") if percent else self.env._("total more than zero"),
                    )
                )
            if empty:
                del shares[res_id]
            else:
                gaps[res_id] = 100.0 - total
        if sum(abs(cost[res_id] * gap) / 100.0 for res_id, gap in gaps.items()) <= self.company_id.cmc_abc_tolerance:
            return 0.0
        for res_id, gap in gaps.items():
            if gap > 0:
                shares[res_id][("gap", False)] = gap
        return sum(cost[res_id] * gap / 100.0 for res_id, gap in gaps.items() if gap < 0)

    def _cmc_resources_elsewhere(self):
        """{resource id: 0.0} of the resources whose cost another source charges through ``_cmc_extra_activity_costs``: they need no
        driver and their pools stay out of the resource drivers; the engine adds their ledger cost here. Extension point."""
        return {}

    def _cmc_check_assigned(self, pools, shares, fringes, heads, info, elsewhere):
        """Every resource with cost reaches some activity."""
        cost = defaultdict(float)
        for (res_id, _element, _center), pair in pools.items():
            cost[res_id] += pair[0] + pair[1]
        need = defaultdict(float)
        for res_id, amount in cost.items():
            if res_id in fringes and heads:
                for group_id, share in spread(amount, heads, self.currency_id.rounding).items():
                    need[group_id] += share
            else:
                need[res_id] += amount
        for res_id in info:
            if res_id not in elsewhere and not self.currency_id.is_zero(need.get(res_id, 0.0)) and not shares.get(res_id):
                raise UserError(self.env._(
                    "The resource %(name)s (%(amount)s) is not assigned to any activity.",
                    name=info[res_id]["name"], amount=formatLang(self.env, need[res_id], currency_obj=self.currency_id),
                ))

    def _cmc_tag_targets(self, tagged):
        """{tagged activity id: activity of the run it charges}. A version takes its own tags and those of the activities
        it descends from (DL-376); a run without a version takes the tags of the activities without one."""
        if not self.model_id:
            return {activity.id: activity.id for activity in tagged if not activity.sudo().model_id}
        return self.model_id._cmc_activity_chain()

    def _cmc_extra_activity_costs(self):
        """Activity cost coming from other sources than the resource drivers and the tags, added after stage 1:
        [{"activity_id", "fixed_amount", "variable_amount", "center_id", "cost_element_id", "source_resource_id"}] (last three optional).
        Extension point; the rows count as resource cost of the run."""
        return []

    def _cmc_executions_qty(self, row, executions):
        """Quantity of the activity row for a number of executions: the same number, unless it is measured in time. Extension point."""
        return executions

    def _cmc_object_executions(self):
        """{(activity id, cost object id): documents} where the documents are known one by one. Extension point."""
        return {}

    def _cmc_consumption(self):
        """([{activity_id, cost_object_id, driver_qty}] in driver units, activities whose minutes have no driver unit)."""
        self.ensure_one()
        edges = self.line_ids.filtered(lambda e: e.activity_id and e.cost_object_id).read(["activity_id", "cost_object_id", "driver_qty"], load=False)
        timed = {row.activity_id.id: row for row in self.activity_cost_ids if row.in_minutes and row.used_qty}
        for flow in self.flow_ids.filtered(lambda f: f.stage == "object" and f.source_activity_id.id in timed and f.target_object_id):
            row = timed[flow.source_activity_id.id]
            if row.driver_unit_qty and flow.driver_qty:
                edges.append({
                    "activity_id": row.activity_id.id, "cost_object_id": flow.target_object_id.id,
                    "driver_qty": flow.driver_qty * row.driver_unit_qty / row.used_qty,
                })
        mute = self.env["cmc.abc.activity"].browse([act for act, row in timed.items() if not row.driver_unit_qty])
        return edges, mute

    def _cmc_prefill_activities(self, activities):
        """The activities whose edges are prefilled from the driver quantities. Extension point."""
        return activities

    def _cmc_warnings(self):
        """Texts stored in ``compute_warning``, read after the results. Extension point."""
        edges = self.line_ids.read(["activity_id", "driver_id"], load=False)
        empty = self.currency_id.is_zero(self.total_resource_cost + self.total_traced_cost) and self.env._(
            "No cost in the period from %(start)s to %(end)s: check the dates and the cost entries.",
            start=format_date(self.env, self.date_from), end=format_date(self.env, self.date_to))
        # out of the validity a warning only: two versions are compared on the same period (FS-0412 US-02)
        return [warning for warning in (empty, self._cmc_edge_driver_warning(edges), self._cmc_outside_version()) if warning]

    def _cmc_materiality(self, rows):
        """Weight of each activity on the cost of its center; a macro-activity counts as one (DL-375)."""
        totals, merged = defaultdict(float), defaultdict(float)
        for row in rows:
            totals[row["center_id"]] += row["resource_cost"]
            if row["macro_id"]:
                merged[(row["center_id"], row["macro_id"])] += row["resource_cost"]
        threshold = self.model_id.materiality_pct
        for row in rows:
            total = totals[row["center_id"]] if row["center_id"] else 0.0
            row["center_share"] = row["resource_cost"] / total * 100.0 if total else 0.0
            weight = merged[(row["center_id"], row["macro_id"])] / total * 100.0 if total and row["macro_id"] else row["center_share"]
            row["materiality_warning"] = (
                self.env._("Weighs less than %s%%: consider merging it.", "%g" % threshold)
                if total and self.model_id and float_compare(weight, threshold, precision_digits=4) < 0 else False
            )

    def _cmc_flow(self, stage, fixed, variable, **vals):
        return {
            "run_id": self.id, "stage": stage, "fixed_amount": fixed, "variable_amount": variable,
            "amount": fixed + variable, **vals,
        }

    def _cmc_traced(self, rounding):
        """({cost object id: [fixed, variable]}, flows): stamped direct lines straight to their object, one row per element."""
        if not self.trace_direct:
            return {}, []
        Line = self.env["account.analytic.line"].sudo()
        base, stamped = self._cmc_ledger_domains()
        if self.model_id:
            base &= ~Line._cmc_hour_domain()
        by_center = defaultdict(_pair)
        groups = Line._cmc_cost_by_center(
            base & Domain("cmc_activity_id", "=", False) & stamped,
            ["cmc_cost_object_id", "cmc_center_id", "cmc_cost_element_id", "cmc_behavior"],
        )
        for obj, center, element, behavior, cost in groups:
            by_center[(obj.id, center.id, element.id)][behavior == "variable"] += cost
        traced = defaultdict(_pair)
        for (oid, _center_id, _element_id), pair in by_center.items():
            pair[:] = [float_round(x, precision_rounding=rounding) for x in pair]
            traced[oid][0] += pair[0]
            traced[oid][1] += pair[1]
        flows = [
            self._cmc_flow("trace", f, v, target_object_id=oid, center_id=center_id, cost_element_id=element_id)
            for (oid, center_id, element_id), (f, v) in by_center.items()
        ]
        return traced, flows

    # ---- stages 2-3: activities -> activities -> objects -> objects ---------

    def _cmc_propagate_activities(self, edges, stage1, caps, rounding):
        """Each activity, once its suppliers are done, spreads its cost over its edges; the activities of a loop (model
        version only) are solved together. Returns (activity cost rows, flows, {object id: components})."""
        qty_step = qty_rounding(self.env)
        out = defaultdict(list)
        for edge in edges:
            if edge["activity_id"]:
                out[edge["activity_id"]].append(edge)
        arcs = [(e["activity_id"], e["target_activity_id"]) for e in edges if e["activity_id"] and e["target_activity_id"]]
        nodes = set(stage1) | set(out) | set(caps) | {dst for _src, dst in arcs}
        order, cyclic = topological(nodes, arcs)
        acts = {a["id"]: a for a in self.env["cmc.abc.activity"].browse(sorted(nodes)).read(
            ["name", "driver_id", "cost_level", "parent_id", "is_sustaining", "center_id", "macro_id", "activity_type"], load=False)}
        if cyclic and not self.model_id:
            raise UserError(
                self.env._(
                    "The activities %(names)s reassign cost to each other in a loop: reciprocal allocation is not supported.",
                    names=", ".join(acts[a]["name"] for a in cyclic),
                )
            )
        sender_sustaining = [acts[a]["name"] for a in out if acts[a]["is_sustaining"]]
        if sender_sustaining:
            raise UserError(
                self.env._(
                    "Business-sustaining activities (%(names)s) cannot be charged to cost objects.",
                    names=", ".join(sender_sustaining),
                )
            )
        looped = loops(cyclic, arcs) if cyclic else {}
        members = defaultdict(list)
        if looped:
            for node, loop in looped.items():
                members[loop].append(node)
            order = topological(
                {looped.get(n, n) for n in nodes},
                {(looped.get(src, src), looped.get(dst, dst)) for src, dst in arcs if looped.get(src, src) != looped.get(dst, dst)},
            )[0]
        terms = self._cmc_capacity_terms(acts, caps)
        used_of = {act_id: sum(e["driver_qty"] for e in out.get(act_id, [])) for act_id in nodes}

        def used_up(act_id):
            term = terms.get(act_id)
            return bool(term and term["capacity"]) and float_compare(used_of[act_id], term["capacity"], precision_rounding=qty_step) > 0

        driver_types = {d["id"]: d["measure_type"] for d in self.env["cmc.cost.driver"].browse(
            {a["driver_id"] for a in acts.values() if a["driver_id"]}).read(["measure_type"], load=False)}
        received = defaultdict(_pair)
        acc = defaultdict(lambda: defaultdict(_pair))  # object id -> {component: [fixed, variable]}
        rows, flows = [], []
        fixed_edges, distance = {}, {}  # loops: amounts already on their way between the members
        sustaining_object = None
        sequence = []
        for node in order:
            if node in members:
                ordered, amounts, steps = self._cmc_solve_loop(members[node], acts, out, stage1, received, terms, used_of, used_up, rounding)
                sequence += ordered
                fixed_edges.update(amounts)
                distance.update(steps)
            else:
                sequence.append(node)
        for act_id in sequence:
            info = acts[act_id]
            term = terms.get(act_id)
            own, got = stage1.get(act_id, (0.0, 0.0)), received.get(act_id, (0.0, 0.0))
            fixed = float_round(own[0] + got[0], precision_rounding=rounding)
            variable = float_round(own[1] + got[1], precision_rounding=rounding)
            capacity = term["capacity"] if term else 0.0
            used = used_of[act_id]
            row = {
                "run_id": self.id, "activity_id": act_id, "process_id": info["parent_id"], "cost_level": info["cost_level"],
                "center_id": info["center_id"], "macro_id": info["macro_id"],
                "responsibility_id": term["responsibility_id"] if term else False,
                "driver_id": info["driver_id"], "driver_type": driver_types.get(info["driver_id"]),
                "resource_cost": float_round(sum(own), precision_rounding=rounding),
                "received_cost": float_round(sum(got), precision_rounding=rounding),
                "total_cost": fixed + variable, "fixed_cost": fixed, "variable_cost": variable,
                "supplied_cost": fixed + variable, "used_qty": 0.0, "practical_capacity": capacity, "utilization_rate": 0.0,
                "rate": 0.0, "fixed_rate": 0.0, "variable_rate": 0.0, "charged_cost": 0.0, "unused_cost": 0.0,
                "unused_planned_cost": 0.0, "unused_unplanned_cost": 0.0, "spending_variance": 0.0, "volume_variance": 0.0,
            }
            rows.append(row)
            edges_a = out.get(act_id, [])
            source = {"source_activity_id": act_id}
            # a secondary activity of a version that nobody uses stays at the structure level (DL-397)
            if info["is_sustaining"] or (self.model_id and info["activity_type"] == "secondary" and not edges_a):
                if fixed or variable:
                    sustaining_object = sustaining_object or self._cmc_sustaining_object()
                    flows.append(self._cmc_flow("sustaining", fixed, variable, target_object_id=sustaining_object.id, **source))
                continue
            if float_is_zero(used, precision_rounding=DRIVER_QTY_ROUNDING):
                used = 0.0
            over = used_up(act_id)
            if over and not self.model_id:
                raise UserError(
                    self.env._(
                        "Activity %(name)s is used for %(used)s but its practical capacity is %(capacity)s.",
                        name=info["name"], used=used, capacity=capacity,
                    )
                )
            res = charge(term, fixed, variable, used, over, rounding)
            inner = [e for e in edges_a if e["id"] in fixed_edges]
            outer = [e for e in edges_a if e["id"] not in fixed_edges]
            if inner and not outer:
                self._cmc_square_loop_member(act_id, res, inner, fixed_edges, received, distance, rounding)
            unallocated = res["unallocated"]
            spending = [
                float_round(res["fixed"] + res["unused"] - res["volume"] - (fixed - unallocated[0]), precision_rounding=rounding),
                float_round(res["variable"] - (variable - unallocated[1]), precision_rounding=rounding),
            ]
            peak, planned, unplanned = self._cmc_split_unused(term, used, res, rounding)
            unused = float_round(res["unused"] - peak, precision_rounding=rounding)
            rate = res["fixed_rate"] + res["variable_rate"]
            row.update(
                supplied_cost=res["supplied"], used_qty=used, rate=rate, fixed_rate=res["fixed_rate"], variable_rate=res["variable_rate"],
                charged_cost=res["fixed"] + res["variable"], unused_cost=unused, unused_planned_cost=planned, unused_unplanned_cost=unplanned,
                spending_variance=spending[0] + spending[1], volume_variance=res["volume"],
                utilization_rate=used / capacity * 100.0 if capacity else 0.0,
            )
            if outer:
                shares = {e["id"]: e["driver_qty"] for e in outer}
                fixed_shares = spread(res["fixed"] - sum(fixed_edges[e["id"]][0] for e in inner), shares, rounding)
                variable_shares = spread(res["variable"] - sum(fixed_edges[e["id"]][1] for e in inner), shares, rounding)
            for edge in edges_a:
                inside = edge["id"] in fixed_edges
                f, v = fixed_edges[edge["id"]] if inside else (fixed_shares[edge["id"]], variable_shares[edge["id"]])
                extra = {"driver_qty": edge["driver_qty"], "rate": rate}
                if edge["target_activity_id"]:
                    if not inside:
                        received[edge["target_activity_id"]][0] += f
                        received[edge["target_activity_id"]][1] += v
                    flows.append(self._cmc_flow("activity", f, v, target_activity_id=edge["target_activity_id"], **source, **extra))
                else:
                    acc[edge["cost_object_id"]]["activity"][0] += f
                    acc[edge["cost_object_id"]]["activity"][1] += v
                    flows.append(self._cmc_flow("object", f, v, target_object_id=edge["cost_object_id"], **source, **extra))
            if peak:
                held = min(term["peak_qty"], capacity - used)
                shares = spread(peak, dict.fromkeys(term["peak_objects"], 1), rounding)
                flows += [
                    self._cmc_flow("peak", amount, 0.0, target_object_id=oid, driver_qty=held / len(shares), rate=res["fixed_rate"], **source)
                    for oid, amount in shares.items() if amount
                ]
            if unused:
                flows.append(self._cmc_flow("unused", unused, 0.0, driver_qty=capacity - used, rate=res["fixed_rate"], **source))
            if any(unallocated):
                flows.append(self._cmc_flow("unallocated", *unallocated, **source))
            if any(spending):
                flows.append(self._cmc_flow("spending_variance", -spending[0], -spending[1], **source))
            if res["volume"]:
                flows.append(self._cmc_flow("volume_variance", -res["volume"], 0.0, **source))
        return rows, flows, acc

    def _cmc_solve_loop(self, members, acts, out, stage1, received, terms, used_of, used_up, rounding):
        """Simultaneous equations of activities that serve each other: cost = own + received, fixed and variable apart.

        The amounts between the members are rounded here and added to ``received``. Returns (members, far from an exit
        first, {edge id: [fixed, variable]} between members, {member: steps to an exit})."""
        index = {act_id: i for i, act_id in enumerate(sorted(members))}
        size = len(index)
        base = [[stage1.get(a, (0.0, 0.0))[k] + received.get(a, (0.0, 0.0))[k] for a in index] for k in (0, 1)]
        matrix = [[[1.0 if i == j else 0.0 for j in range(size)] for i in range(size)] for _k in (0, 1)]
        right = [list(base[0]), list(base[1])]
        coefficient, constant, inner, exits = {}, {}, [], set()
        leak = [False, False]
        for act_id in index:
            term, used = terms.get(act_id), used_of[act_id]
            internal = [e for e in out.get(act_id, []) if e["target_activity_id"] in index]
            external = len(internal) < len(out.get(act_id, []))
            if is_constant(term):
                res = charge(term, base[0][index[act_id]], base[1][index[act_id]], used, used_up(act_id), rounding)
                constant[act_id] = (res["fixed"], res["variable"])
                factor = (0.0, 0.0)
            else:
                res = charge(term, 1000000.0, 1000000.0, used, used_up(act_id), 1e-9)
                factor = (res["fixed"] / 1000000.0, res["variable"] / 1000000.0)
                coefficient[act_id] = factor
            for k in (0, 1):
                if external or factor[k] < 1.0:
                    leak[k] = True
                    exits.add(act_id)
            for edge in internal:
                share = edge["driver_qty"] / used
                target = index[edge["target_activity_id"]]
                inner.append((act_id, share, edge))
                for k in (0, 1):
                    if act_id in constant:
                        right[k][target] += constant[act_id][k] * share
                    else:
                        matrix[k][target][index[act_id]] -= factor[k] * share
        solved = []
        for k in (0, 1):
            try:
                if not any(right[k]):
                    solved.append([0.0] * size)
                elif leak[k]:
                    solved.append(solve_linear(matrix[k], right[k]))
                else:
                    raise ValueError("no way out")
            except ValueError as error:
                raise UserError(self.env._(
                    "Circular reassignment without a solution between the activities %(names)s.",
                    names=", ".join(acts[a]["name"] for a in index),
                )) from error
        amounts = {}
        for act_id, share, edge in inner:
            pair = [
                float_round(share * (constant[act_id][k] if act_id in constant else coefficient[act_id][k] * solved[k][index[act_id]]),
                            precision_rounding=rounding)
                for k in (0, 1)
            ]
            amounts[edge["id"]] = pair
            received[edge["target_activity_id"]][0] += pair[0]
            received[edge["target_activity_id"]][1] += pair[1]
        distance, frontier, step = {}, exits, 1
        while frontier:
            distance.update(dict.fromkeys(frontier, step))
            step += 1
            frontier = {act_id for act_id, _share, edge in inner if act_id not in distance and edge["target_activity_id"] in frontier}
        return sorted(index, key=lambda a: (-distance.get(a, 0), a)), amounts, distance

    def _cmc_square_loop_member(self, act_id, res, inner, fixed_edges, received, distance, rounding):
        """A member with no edge out of the loop gives exactly what it charges: the odd cent goes to the edge towards the
        exit, or stays in its own unused capacity or volume variance."""
        gap = [float_round(res[name] - sum(fixed_edges[e["id"]][k] for e in inner), precision_rounding=rounding)
               for k, name in enumerate(("fixed", "variable"))]
        if not any(gap):
            return
        nearer = [e for e in inner if distance.get(e["target_activity_id"], 0) < distance.get(act_id, 0)]
        if nearer:
            edge = max(nearer, key=lambda e: e["driver_qty"])
            for k in (0, 1):
                fixed_edges[edge["id"]][k] += gap[k]
                received[edge["target_activity_id"]][k] += gap[k]
            return
        res["fixed"] -= gap[0]
        res["variable"] -= gap[1]
        if res["volume"]:
            res["volume"] -= gap[0] + gap[1]
        else:
            res["unused"] += gap[0] + gap[1]

    def _cmc_edge_driver_warning(self, edges):
        """Warning naming the activities whose edges are counted in a driver other than their own (M28)."""
        activities = self.env["cmc.abc.activity"].browse({e["activity_id"] for e in edges if e["activity_id"]})
        own = {a["id"]: a["driver_id"] for a in activities.read(["driver_id"], load=False)}
        wrong = {e["activity_id"] for e in edges if e["activity_id"] and e["driver_id"] and own[e["activity_id"]] not in (False, e["driver_id"])}
        if wrong:
            return self.env._(
                "The edges of these activities use a driver other than the driver of the activity: %s",
                ", ".join(activities.browse(sorted(wrong)).mapped("name")),
            )
        return False

    def _cmc_sustaining_object(self):
        return self.env["cmc.cost.object"]._cmc_ensure_objects(
            self.company_id, company=self.company_id, object_type="sustaining"
        )

    def _cmc_propagate_objects(self, edges, acc, rounding):
        """Objects pass 100% of what they hold to the objects they feed (product -> customer -> channel)."""
        out = defaultdict(list)
        for edge in edges:
            if edge["source_object_id"]:
                out[edge["source_object_id"]].append(edge)
            for oid in (edge["source_object_id"], edge["cost_object_id"]):
                if oid:
                    # an endpoint gets a result row even at zero cost
                    acc.setdefault(oid, defaultdict(_pair))
        arcs = [(e["source_object_id"], e["cost_object_id"]) for e in edges if e["source_object_id"]]
        order, cyclic = topological(set(acc) | set(out), arcs)
        if cyclic:
            names = self.env["cmc.cost.object"].sudo().browse(cyclic).mapped("display_name")
            raise UserError(
                self.env._(
                    "The cost objects %(names)s pass cost to each other in a loop: reciprocal allocation is not supported.",
                    names=", ".join(names),
                )
            )
        flows = []
        # why: in a model version the odd cent goes to who is most short of cents so far, not always to the same object (FS-0404)
        short = defaultdict(float)
        intermediate = set(self.env["cmc.cost.object"].sudo().browse(order).filtered(lambda o: o.cost_role == "intermediate").ids)
        for oid in order:
            edges_o = out.get(oid, [])
            used = sum(e["driver_qty"] for e in edges_o)
            if float_is_zero(used, precision_rounding=DRIVER_QTY_ROUNDING):
                if self.model_id and oid in intermediate:
                    self._cmc_check_passed_on(oid, sum(sum(pair) for pair in acc[oid].values()))
                continue
            held = [float_round(sum(c[i] for c in acc[oid].values()), precision_rounding=rounding) for i in (0, 1)]
            acc[oid]["forwarded"][:] = held
            parts = []
            for amount in held:
                if self.model_id:
                    edges_o = sorted(edges_o, key=lambda e: -short[e["cost_object_id"]])
                part = spread(amount, {e["id"]: e["driver_qty"] for e in edges_o}, rounding)
                for edge in edges_o:
                    short[edge["cost_object_id"]] += amount * edge["driver_qty"] / used - part[edge["id"]]
                parts.append(part)
            fixed_shares, variable_shares = parts
            for edge in edges_o:
                f, v = fixed_shares[edge["id"]], variable_shares[edge["id"]]
                acc[edge["cost_object_id"]]["object"][0] += f
                acc[edge["cost_object_id"]]["object"][1] += v
                flows.append(self._cmc_flow(
                    "object", f, v, source_object_id=oid, target_object_id=edge["cost_object_id"],
                    driver_qty=edge["driver_qty"], rate=sum(held) / used,
                ))
        return flows

    def _cmc_check_passed_on(self, object_id, held):
        """An intermediate object is no place for cost to rest."""
        if self.currency_id.is_zero(held):
            return
        obj = self.env["cmc.cost.object"].sudo().browse(object_id)  # why sudo: names for the message
        raise UserError(self.env._(
            "Driver %(driver)s has zero quantity but cost object %(cost_object)s holds %(amount)s.",
            driver=obj.cost_object_driver_id.name, cost_object=obj.display_name,
            amount=formatLang(self.env, held, currency_obj=self.currency_id),
        ))

    # ---- results ----------------------------------------------------------

    def _cmc_result_vals(self, acc, rounding):
        """One row per cost object, with the ABC figures; comparison and burdens come after."""
        objects = self.env["cmc.cost.object"].sudo().browse(acc).read(["res_model", "res_id"], load=False)
        product_of = {o["id"]: o["res_id"] if o["res_model"] == "product.product" else False for o in objects}
        quantities = self._cmc_quantities(self.output_measure_id, acc)
        defects = self._cmc_quantities(self.defect_measure_id, acc)
        results = {}
        for oid, parts in acc.items():
            pair = {
                name: [float_round(x, precision_rounding=rounding) for x in parts[name]]
                for name in ("traced", "activity", "object", "capacity", "forwarded")
            }
            fixed = sum(pair[name][0] for name in ("traced", "activity", "object", "capacity"))
            variable = sum(pair[name][1] for name in ("traced", "activity", "object", "capacity"))
            amount = float_round(fixed + variable, precision_rounding=rounding)
            qty = quantities.get(oid, 0.0)
            defect_qty = defects.get(oid, 0.0)
            results[oid] = {
                "defect_qty": defect_qty,
                "copq_amount": float_round(defect_qty * amount / qty, precision_rounding=rounding) if qty else 0.0,
                "run_id": self.id, "cost_object_id": oid, "product_id": product_of[oid],
                "traced_cost": sum(pair["traced"]), "activity_cost": sum(pair["activity"]), "object_cost": sum(pair["object"]),
                "capacity_cost": sum(pair["capacity"]),
                "amount": amount, "forwarded_amount": sum(pair["forwarded"]), "fixed_amount": fixed, "variable_amount": variable,
                "quantity": qty, "unit_cost": amount / qty if qty else 0.0,
                "traditional_cost": 0.0, "distortion_percent": 0.0, "costing_flag": False,
                "idle_burden": 0.0, "sustaining_burden": 0.0, "full_cost": amount,
            }
        return results

    def _cmc_traditional(self, results, rounding, warnings):
        """{cost object id: traditional cost} - volume base or approved rates (ABC-11)."""
        if self.traditional_basis == "volume":
            if not self.traditional_driver_id:
                raise UserError(self.env._("Pick the volume driver of the traditional comparison."))
            volume = {oid: qty for oid, qty in self._cmc_quantities(self.traditional_driver_id).items() if oid in results}
            base = sum(volume.values())
            if float_is_zero(base, precision_rounding=DRIVER_QTY_ROUNDING):
                warnings.append(self.env._(
                    "The traditional comparison was skipped: the volume driver %s has no facts in the period.",
                    self.traditional_driver_id.display_name,
                ))
                return {}
            # zero-sum (Kaplan & Cooper): the pool is the overhead ABC assigns to the compared objects, burdens included
            pool = sum(results[oid]["full_cost"] - results[oid]["traced_cost"] for oid in volume)
            shares = spread(float_round(pool, precision_rounding=rounding), volume, rounding)  # cent-exact: Σ traditional = Σ ABC
            return {oid: results[oid]["traced_cost"] + share for oid, share in shares.items()}
        if self.traditional_basis == "rate":
            version, measure = self.traditional_version_id, self.output_measure_id
            if not (version and measure and self.date_from):
                raise UserError(self.env._("Rate comparison needs an approved version, the output measure and the period."))
            self._cmc_record_usage(version)
            # why sudo: the registry rows of the approved version are engine input
            rates = self.env["cmc.rate"].sudo().search([
                ("holder_model", "=", "cmc.cost.object"), ("holder_id", "in", list(results)), ("driver_id", "=", measure.id),
                ("component", "=", "total"), ("date", "=", month_start(self.date_from)), ("company_id", "=", self.company_id.id),
                ("origin_model", "=", version._name), ("origin_id", "=", version.id),
            ])
            return {rate.holder_id: rate.value * results[rate.holder_id]["quantity"] for rate in rates}
        return {}

    def _cmc_compare(self, results, rounding, warnings):
        for oid, trad in self._cmc_traditional(results, rounding, warnings).items():
            if not trad:
                continue
            res = results[oid]
            distortion = (res["full_cost"] - trad) / trad * 100.0
            res.update(
                traditional_cost=trad, distortion_percent=distortion,
                costing_flag="aligned" if abs(distortion) < ALIGNED_PERCENT else "over" if distortion < 0 else "under",
            )

    def _cmc_burdens(self, results, unused, sustaining, rounding):
        """Idle capacity and business-sustaining cost loaded on the final cost, pro rata (Frost): rates in percent."""
        final = {oid: res["amount"] - res["forwarded_amount"] for oid, res in results.items()}
        base = sum(final.values())
        if not self.compute_burdens or float_is_zero(base, precision_rounding=rounding):
            return 0.0, 0.0
        for field, pool in (("idle_burden", unused), ("sustaining_burden", sustaining)):
            for oid, share in spread(pool, final, rounding).items():
                results[oid][field] = share
        for res in results.values():
            res["full_cost"] = res["amount"] + res["idle_burden"] + res["sustaining_burden"]
        return unused / base * 100.0, sustaining / base * 100.0

    def _cmc_publish_rates(self, rows, results):
        """Activity rates and unit costs to the registry, for every month of the run (AD-108, M129).
        A rate is published per unit of its driver: minutes that have no driver unit publish none."""
        if not self.date_from:
            return
        Activity, Driver, Object = self.env["cmc.abc.activity"], self.env["cmc.cost.driver"], self.env["cmc.cost.object"]
        components = (("total", "rate", "unit_cost"), ("fixed", "fixed_rate", "fixed_amount"), ("variable", "variable_rate", "variable_amount"))
        published = [
            {"holder": Activity.browse(row["activity_id"]), "driver": Driver.browse(row["driver_id"]), "component": component,
             "value": row[rate_field] * (row["used_qty"] / row["driver_unit_qty"] if row.get("in_minutes") else 1.0)}
            for row in rows if row["driver_id"] and row["used_qty"] and (not row.get("in_minutes") or row["driver_unit_qty"])
            for component, rate_field, _unit in components
        ]
        if self.output_measure_id:
            published += [
                {"holder": Object.browse(res["cost_object_id"]), "driver": self.output_measure_id, "component": component,
                 "value": res[field] if component == "total" else res[field] / res["quantity"]}
                for res in results.values() if res["quantity"]
                for component, _rate, field in components
            ]
        # the run rate holds for every month of the period (target costing may date its lookup in any of them)
        published = [{**rate, "date": month} for month in month_range(self.date_from, self.date_to or self.date_from) for rate in published]
        # why sudo: rates of a run are engine rows (the context carries the run sentinel)
        self.env["cmc.rate"].sudo()._cmc_publish(self, published)

    def _cmc_activity_results(self, flows, rows, results):
        """v1 snapshot (activity x object) from the flows: the frozen input of the reclassified report."""
        total_cost = {row["activity_id"]: row["total_cost"] for row in rows}
        vals = [
            {
                "run_id": self.id, "activity_id": flow["source_activity_id"], "cost_object_id": flow["target_object_id"],
                "product_id": results[flow["target_object_id"]]["product_id"], "driver_qty": flow["driver_qty"],
                "pool_amount": total_cost[flow["source_activity_id"]], "amount": flow["amount"],
            }
            for flow in flows if flow["stage"] == "object" and flow.get("source_activity_id") and flow.get("target_object_id")
        ]
        vals += [
            {
                "run_id": self.id, "activity_id": flow["source_activity_id"], "product_id": False, "driver_qty": 0.0,
                "pool_amount": flow["amount"], "amount": flow["amount"], "unallocated": True,
            }
            for flow in flows if flow["stage"] == "unallocated"
        ]
        return vals

    # ---- compute ----------------------------------------------------------

    def _cmc_compute(self):
        """A model version whose checks are red keeps only its checks: the run stays in draft, without figures (DL-391)."""
        self.ensure_one()
        with self.env.cr.savepoint() as savepoint:
            self._cmc_build_results()
            checks = self._cmc_checks()
            refused = any(check["status"] == "error" for check in checks)
            if refused:
                savepoint.rollback()
        self.env["cmc.abc.check"].create([{**vals, "run_id": self.id} for vals in checks])
        return False if refused else None

    def _cmc_edges_within_level(self, edges):
        """The edges without those going down the hierarchy of the objects (channel > customer > product)."""
        ids = {e[key] for e in edges if e["source_object_id"] for key in ("source_object_id", "cost_object_id") if e[key]}
        # why sudo: the object types are engine input
        rank = {o["id"]: OBJECT_RANK.get(o["object_type"]) for o in self.env["cmc.cost.object"].sudo().browse(ids).read(["object_type"])}

        def goes_down(edge):
            source, target = rank.get(edge["source_object_id"]), rank.get(edge["cost_object_id"])
            return source is not None and target is not None and source > target

        return [edge for edge in edges if not goes_down(edge)]

    def _cmc_build_results(self):
        """Resources -> activities -> activities -> objects -> objects, every cost conserved to the cent
        (largest remainder) with its fixed/variable nature carried along (AD-113)."""
        rounding = self.company_id.currency_id.rounding
        edges = self.line_ids.read(
            ["activity_id", "source_object_id", "target_activity_id", "cost_object_id", "driver_qty", "driver_id"], load=False
        )
        caps = {c["activity_id"]: c["practical_capacity"] for c in self.capacity_line_ids.read(["activity_id", "practical_capacity"], load=False)}
        flows, stage1, in_scope, unassigned, warning = self._cmc_stage1(rounding)
        for extra in self._cmc_extra_activity_costs():
            fixed, variable = (float_round(extra[key], precision_rounding=rounding) for key in ("fixed_amount", "variable_amount"))
            stage1[extra["activity_id"]][0] += fixed
            stage1[extra["activity_id"]][1] += variable
            flows.append(self._cmc_flow(
                "resource", fixed, variable, target_activity_id=extra["activity_id"], center_id=extra.get("center_id", False),
                cost_element_id=extra.get("cost_element_id", False), source_resource_id=extra.get("source_resource_id", False),
            ))
        warnings = [warning]
        traced, trace_flows = self._cmc_traced(rounding)
        rows, activity_flows, acc = self._cmc_propagate_activities(edges, stage1, caps, rounding)
        for oid, pair in traced.items():
            acc[oid]["traced"][:] = pair
        keep = self.model_id and self.upper_levels == "keep"
        object_flows = self._cmc_propagate_objects(self._cmc_edges_within_level(edges) if keep else edges, acc, rounding)
        # peak capacity is a cost of support of its segment: added after the objects passed their cost on
        for flow in activity_flows:
            if flow["stage"] == "peak":
                acc[flow["target_object_id"]]["capacity"][0] += flow["amount"]
        all_flows = flows + trace_flows + activity_flows + object_flows
        results = self._cmc_result_vals(acc, rounding)

        def total(*stages):
            return float_round(sum(f["amount"] for f in all_flows if f["stage"] in stages), precision_rounding=rounding)

        resource_cost, traced_cost = total("resource", "tag"), total("trace")
        unused, sustaining, unallocated = total("unused"), total("sustaining"), total("unallocated")
        object_cost = float_round(sum(r["amount"] - r["forwarded_amount"] for r in results.values()), precision_rounding=rounding)
        # a model version says so with a red check instead (DL-391)
        if not self.model_id and float_compare(
                resource_cost + traced_cost, object_cost + unused + sustaining + unallocated, precision_rounding=rounding):
            raise UserError(self.env._("The cost network does not conserve: %(inflow)s in, %(outflow)s out.",
                                       inflow=resource_cost + traced_cost, outflow=object_cost + unused + sustaining + unallocated))
        idle_rate, sustaining_rate = self._cmc_burdens(results, unused, sustaining, rounding)
        self._cmc_compare(results, rounding, warnings)
        self._cmc_publish_rates(rows, results)
        self._cmc_abm_snapshot(rows, all_flows, results)
        self._cmc_materiality(rows)
        self.env["cmc.abc.flow"].create(all_flows)
        self.env["cmc.abc.activity.cost"].create(rows)
        self.env["cmc.abc.activity.performance"].create(self._cmc_performance_vals(rows))
        self.env["cmc.abc.result"].create(list(results.values()))
        self.env["cmc.abc.activity.result"].create(self._cmc_activity_results(all_flows, rows, results))
        self.env["cmc.abc.bill.line"].create(self._cmc_bill_lines(all_flows, rows, results, rounding))
        sustaining_flow = next((f for f in all_flows if f["stage"] == "sustaining"), None)
        self.write({
            "total_resource_cost": resource_cost, "total_traced_cost": traced_cost, "total_object_cost": object_cost,
            "total_activity_cost": float_round(sum(r["resource_cost"] for r in rows), precision_rounding=rounding),
            "unused_capacity_cost": unused, "sustaining_cost": sustaining,
            "spending_variance": float_round(sum(r["spending_variance"] for r in rows), precision_rounding=rounding),
            "volume_variance": float_round(sum(r["volume_variance"] for r in rows), precision_rounding=rounding),
            "segment_capacity_cost": total("peak"),
            "rate_note": self.env._("rate not at practical capacity") if self.model_id and self.rate_type != "practical" else False,
            "copq_total": float_round(sum(r["copq_amount"] for r in results.values()), precision_rounding=rounding),
            "in_scope_cost": float_round(in_scope, precision_rounding=rounding),
            "unassigned_cost": float_round(unassigned, precision_rounding=rounding),
            "idle_burden_rate": idle_rate, "sustaining_burden_rate": sustaining_rate,
            "sustaining_object_id": sustaining_flow["target_object_id"] if sustaining_flow else False,
        })
        self.compute_warning = "\n".join(w for w in warnings + self._cmc_warnings() if w) or False
        self._cmc_summarize_recompute()

    def _cmc_summarize_recompute(self):
        """What moved since the previous compute of this run (FS-0404 par. 7.2)."""
        if not self.model_id:
            return
        figures = {name: self[name] for name in SUMMARY_FIELDS}
        previous = self.cmc_last_figures
        summary = False
        if previous:
            money = lambda amount: formatLang(self.env, amount, currency_obj=self.currency_id)  # noqa: E731
            summary = "\n".join(
                "%s: %s → %s (%s)" % (
                    self._fields[name]._description_string(self.env), money(previous.get(name, 0.0)), money(value),
                    money(value - previous.get(name, 0.0)),
                )
                for name, value in figures.items() if not self.currency_id.is_zero(value - previous.get(name, 0.0))
            ) or self.env._("Nothing moved since the previous compute.")
        self.write({"cmc_last_figures": figures, "recompute_summary": summary})

    def _cmc_bill_lines(self, flows, rows, results, rounding):
        """One row per object and direct cost element or activity: what came through intermediate objects keeps the
        activity it was born in."""
        parts = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0]))  # object -> (activity, element) -> [amount, quantity]
        for flow in flows:
            if flow["stage"] == "object" and flow.get("source_activity_id"):
                part = parts[flow["target_object_id"]][(flow["source_activity_id"], False)]
                part[0] += flow["amount"]
                part[1] += flow["driver_qty"]
        traced = defaultdict(float)
        for flow in flows:
            if flow["stage"] == "trace":
                traced[flow["target_object_id"]] += flow["amount"]
        for oid, elements in self._cmc_traced_elements(list(traced)).items():
            total = sum(elements.values())
            for element, cost in (elements.items() if total else [(False, 1.0)]):
                parts[oid][(False, element)][0] += traced[oid] * cost / (total or 1.0)
        passed = [f for f in flows if f["stage"] == "object" and f.get("source_object_id")]
        given = defaultdict(float)
        for flow in passed:
            given[flow["source_object_id"]] += flow["driver_qty"]
        # the object flows come suppliers first: the parts of a source are complete when it passes them on
        for flow in passed:
            share = flow["driver_qty"] / given[flow["source_object_id"]]
            for key, (amount, qty) in parts[flow["source_object_id"]].items():
                part = parts[flow["target_object_id"]][key]
                part[0] += amount * share
                part[1] += qty * share
        for flow in flows:
            if flow["stage"] == "peak":
                part = parts[flow["target_object_id"]][(flow["source_activity_id"], False)]
                part[0] += flow["amount"]
                part[1] += flow["driver_qty"]
        row_of = {row["activity_id"]: row for row in rows}
        lines = []
        for oid, by_key in parts.items():
            amounts = largest_remainder(results[oid]["amount"], {key: amount for key, (amount, _qty) in by_key.items()}, rounding)
            for (activity, element), (_amount, qty) in by_key.items():
                lines.append({
                    "run_id": self.id, "cost_object_id": oid, "activity_id": activity, "cost_element_id": element,
                    "cost_level": row_of[activity]["cost_level"] if activity else False,
                    "driver_qty": qty, "rate": row_of[activity]["rate"] if activity else 0.0, "amount": amounts[(activity, element)],
                })
        return lines

    def _cmc_traced_elements(self, object_ids):
        """{cost object id: {cost element id: direct cost}} of the stamped lines."""
        if not object_ids:
            return {}
        base, stamped = self._cmc_ledger_domains()
        elements = defaultdict(dict)
        # why sudo: same base as the direct trace of the run, whoever presses Compute
        for obj, element, cost in self.env["account.analytic.line"].sudo()._cmc_cost_read_group(
            base & stamped & Domain("cmc_activity_id", "=", False) & Domain("cmc_cost_object_id", "in", object_ids),
            ["cmc_cost_object_id", "cmc_cost_element_id"],
        ):
            elements[obj.id][element.id] = cost
        return {oid: elements.get(oid, {}) for oid in object_ids}
