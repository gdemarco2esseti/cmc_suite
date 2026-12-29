from collections import defaultdict

from odoo import models
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tools import float_compare, float_is_zero, float_round, formatLang

from odoo.addons.cmc_base.models.cmc_utils import month_range, month_start, qty_rounding, spread

from .cmc_abc import DRIVER_QTY_ROUNDING

ALIGNED_PERCENT = 1.0  # |distortion| below this: ABC and traditional costing agree
PERCENT_TOLERANCE = 0.01


def _topological(nodes, arcs):
    """(order, nodes left in a cycle): Kahn on plain ids, ties broken by id so the result is stable."""
    incoming = dict.fromkeys(nodes, 0)
    out = defaultdict(list)
    for src, dst in arcs:
        out[src].append(dst)
        incoming[dst] += 1
    ready = sorted(node for node, count in incoming.items() if not count)
    order = []
    while ready:
        node = ready.pop(0)
        order.append(node)
        for dst in out[node]:
            incoming[dst] -= 1
            if not incoming[dst]:
                ready.append(dst)
        ready.sort()
    return order, [node for node, count in incoming.items() if count]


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
        excess = self._cmc_check_matrix(shares, info)
        pools, in_scope, unassigned, warning = self._cmc_center_pools(resources)
        warnings = [warning]
        quantities, notes = {}, {}
        fringes, heads = set(), {}
        if self.model_id:
            fringes = {r for r, data in info.items() if data["cost_type"] == "superfringe" and r not in shares}
            heads = {r: data["headcount"] for r, data in info.items() if data["cost_type"] == "effort" and data["active"] and data["headcount"] > 0}
            others = resources.browse([r for r in info if r not in shares and r not in fringes])
            driven, quantities, notes, coverage = self._cmc_driver_shares(others)
            shares.update(driven)
            warnings += coverage
        self._cmc_check_assigned(pools, shares, fringes, heads, info)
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
                    if shares.get(group_id):
                        distribute(res_id, element_id, center_id, (fixed_heads[group_id], variable_heads[group_id]), shares[group_id], group_id)
                    else:
                        unassigned += fixed_heads[group_id] + variable_heads[group_id]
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

    def _cmc_check_matrix(self, shares, info):
        """The hand lines of each resource add up. Without a version a wrong total stops the run; inside one the part not
        entered becomes a ("gap", False) share (a red check, DL-391) and the returned excess is the cost over 100%."""
        for res_id, weights in list(shares.items()):
            total = sum(weights.values())
            percent = info[res_id]["driver_basis"] == "percent"
            empty = float_is_zero(total, precision_rounding=DRIVER_QTY_ROUNDING)
            wrong = abs(total - 100.0) > PERCENT_TOLERANCE if percent else empty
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
            elif total < 100.0:
                weights[("gap", False)] = 100.0 - total
        over = {res_id: sum(weights.values()) for res_id, weights in shares.items()
                if info[res_id]["driver_basis"] == "percent" and sum(weights.values()) > 100.0 + PERCENT_TOLERANCE}
        if not over:
            return 0.0
        pools = self._cmc_center_pools(self.env["cmc.abc.resource"].browse(over))[0]
        return sum((pair[0] + pair[1]) * (1.0 - over[res_id] / 100.0) for (res_id, _element, _center), pair in pools.items() if res_id in over)

    def _cmc_check_assigned(self, pools, shares, fringes, heads, info):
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
            if not self.currency_id.is_zero(need.get(res_id, 0.0)) and not shares.get(res_id):
                raise UserError(self.env._(
                    "The resource %(name)s (%(amount)s) is not assigned to any activity.",
                    name=info[res_id]["name"], amount=formatLang(self.env, need[res_id], currency_obj=self.currency_id),
                ))

    def _cmc_tag_targets(self, tagged):
        """{tagged activity id: activity of the run it charges}. A version takes its own tags and those of the activities
        it descends from (DL-376); a run without a version takes the tags of the activities without one."""
        if not self.model_id:
            return {activity.id: activity.id for activity in tagged if not activity.sudo().model_id}
        # why sudo: the dictionary chain is engine input, whoever presses Compute
        own = self.sudo().model_id.with_context(active_test=False).activity_ids
        target_of = {}
        level = [(activity, activity.id) for activity in own]
        while level:
            for activity, target in level:
                target_of.setdefault(activity.id, target)
            level = [(activity.origin_id, target) for activity, target in level if activity.origin_id]
        return target_of

    def _cmc_extra_activity_costs(self):
        """Activity cost coming from other sources than the resource drivers and the tags, added after stage 1:
        [{"activity_id", "fixed_amount", "variable_amount", "center_id", "cost_element_id", "source_resource_id"}] (last three optional).
        Extension point; the rows count as resource cost of the run."""
        return []

    def _cmc_checks(self):
        """Values of the ``cmc.abc.check`` rows of the run, read after its results. Extension point."""
        self.ensure_one()
        expected = self.total_resource_cost + self.total_traced_cost
        actual = self.total_object_cost + self.unused_capacity_cost + self.sustaining_cost + self.unallocated_amount
        return [{
            "code": "conservation", "label": self.env._("Resources = cost objects + sustaining + unused capacity + unallocated"),
            "expected": expected, "actual": actual, "difference": actual - expected,
            "status": "ok" if self.currency_id.is_zero(actual - expected) else "error",
        }]

    def _cmc_warnings(self):
        """Texts stored in ``compute_warning``, read after the results. Extension point."""
        edges = self.line_ids.read(["activity_id", "driver_id"], load=False)
        warning = self._cmc_edge_driver_warning(edges)
        return [warning] if warning else []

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
        """Each activity, once its suppliers are done, spreads 100% of its cost over its edges.
        Returns (activity cost rows, flows, {object id: components}, activities by id)."""
        qty_step = qty_rounding(self.env)
        out = defaultdict(list)
        for edge in edges:
            if edge["activity_id"]:
                out[edge["activity_id"]].append(edge)
        arcs = [(e["activity_id"], e["target_activity_id"]) for e in edges if e["activity_id"] and e["target_activity_id"]]
        nodes = set(stage1) | set(out) | set(caps) | {dst for _src, dst in arcs}
        order, cyclic = _topological(nodes, arcs)
        acts = {a["id"]: a for a in self.env["cmc.abc.activity"].browse(sorted(nodes)).read(
            ["name", "driver_id", "cost_level", "parent_id", "is_sustaining", "center_id", "macro_id"], load=False)}
        if cyclic:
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
        driver_types = {d["id"]: d["measure_type"] for d in self.env["cmc.cost.driver"].browse(
            {a["driver_id"] for a in acts.values() if a["driver_id"]}).read(["measure_type"], load=False)}
        received = defaultdict(_pair)
        acc = defaultdict(lambda: defaultdict(_pair))  # object id -> {component: [fixed, variable]}
        rows, flows = [], []
        sustaining_object = None
        for act_id in order:
            info = acts[act_id]
            own, got = stage1.get(act_id, (0.0, 0.0)), received.get(act_id, (0.0, 0.0))
            fixed = float_round(own[0] + got[0], precision_rounding=rounding)
            variable = float_round(own[1] + got[1], precision_rounding=rounding)
            row = {
                "run_id": self.id, "activity_id": act_id, "process_id": info["parent_id"], "cost_level": info["cost_level"],
                "center_id": info["center_id"], "macro_id": info["macro_id"],
                "driver_id": info["driver_id"], "driver_type": driver_types.get(info["driver_id"]),
                "resource_cost": float_round(sum(own), precision_rounding=rounding),
                "received_cost": float_round(sum(got), precision_rounding=rounding),
                "total_cost": fixed + variable, "fixed_cost": fixed, "variable_cost": variable,
                "used_qty": 0.0, "practical_capacity": caps.get(act_id, 0.0), "rate": 0.0, "fixed_rate": 0.0,
                "variable_rate": 0.0, "charged_cost": 0.0, "unused_cost": 0.0,
            }
            rows.append(row)
            edges_a = out.get(act_id, [])
            used = sum(e["driver_qty"] for e in edges_a)
            source = {"source_activity_id": act_id}
            if info["is_sustaining"]:
                if fixed or variable:
                    sustaining_object = sustaining_object or self._cmc_sustaining_object()
                    flows.append(self._cmc_flow("sustaining", fixed, variable, target_object_id=sustaining_object.id, **source))
                continue
            cap = caps.get(act_id)
            if float_is_zero(used, precision_rounding=DRIVER_QTY_ROUNDING):
                if cap and fixed:
                    # capacity supplied and not used is idle capacity, not unallocated cost
                    fixed_rate = fixed / cap
                    row.update(fixed_rate=fixed_rate, rate=fixed_rate, unused_cost=fixed)
                    flows.append(self._cmc_flow("unused", fixed, 0.0, driver_qty=cap, rate=fixed_rate, **source))
                    fixed = 0.0
                if fixed or variable:
                    flows.append(self._cmc_flow("unallocated", fixed, variable, **source))
                continue
            if cap and float_compare(used, cap, precision_rounding=qty_step) > 0:
                raise UserError(
                    self.env._(
                        "Activity %(name)s is used for %(used)s but its practical capacity is %(capacity)s.",
                        name=info["name"], used=used, capacity=cap,
                    )
                )
            charged_fixed = float_round(fixed * used / cap, precision_rounding=rounding) if cap else fixed
            unused = float_round(fixed - charged_fixed, precision_rounding=rounding)
            fixed_rate, variable_rate = fixed / (cap or used), variable / used
            row.update(
                used_qty=used, rate=fixed_rate + variable_rate, fixed_rate=fixed_rate, variable_rate=variable_rate,
                charged_cost=charged_fixed + variable, unused_cost=unused,
            )
            shares = {e["id"]: e["driver_qty"] for e in edges_a}
            fixed_shares = spread(charged_fixed, shares, rounding)
            variable_shares = spread(variable, shares, rounding)
            for edge in edges_a:
                f, v = fixed_shares[edge["id"]], variable_shares[edge["id"]]
                extra = {"driver_qty": edge["driver_qty"], "rate": fixed_rate + variable_rate}
                if edge["target_activity_id"]:
                    received[edge["target_activity_id"]][0] += f
                    received[edge["target_activity_id"]][1] += v
                    flows.append(self._cmc_flow("activity", f, v, target_activity_id=edge["target_activity_id"], **source, **extra))
                else:
                    acc[edge["cost_object_id"]]["activity"][0] += f
                    acc[edge["cost_object_id"]]["activity"][1] += v
                    flows.append(self._cmc_flow("object", f, v, target_object_id=edge["cost_object_id"], **source, **extra))
            if unused:
                flows.append(self._cmc_flow(
                    "unused", unused, 0.0, driver_qty=(cap or used) - used, rate=fixed_rate, **source
                ))
        return rows, flows, acc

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
        order, cyclic = _topological(set(acc) | set(out), arcs)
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
            pair = {name: [float_round(x, precision_rounding=rounding) for x in parts[name]] for name in ("traced", "activity", "object", "forwarded")}
            fixed = sum(pair[name][0] for name in ("traced", "activity", "object"))
            variable = sum(pair[name][1] for name in ("traced", "activity", "object"))
            amount = float_round(fixed + variable, precision_rounding=rounding)
            qty = quantities.get(oid, 0.0)
            defect_qty = defects.get(oid, 0.0)
            results[oid] = {
                "defect_qty": defect_qty,
                "copq_amount": float_round(defect_qty * amount / qty, precision_rounding=rounding) if qty else 0.0,
                "run_id": self.id, "cost_object_id": oid, "product_id": product_of[oid],
                "traced_cost": sum(pair["traced"]), "activity_cost": sum(pair["activity"]), "object_cost": sum(pair["object"]),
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
        """Activity rates and unit costs to the registry, for every month of the run (AD-108, M129)."""
        if not self.date_from:
            return
        Activity, Driver, Object = self.env["cmc.abc.activity"], self.env["cmc.cost.driver"], self.env["cmc.cost.object"]
        components = (("total", "rate", "unit_cost"), ("fixed", "fixed_rate", "fixed_amount"), ("variable", "variable_rate", "variable_amount"))
        published = [
            {"holder": Activity.browse(row["activity_id"]), "driver": Driver.browse(row["driver_id"]), "component": component,
             "value": row[rate_field]}
            for row in rows if row["driver_id"] and row["used_qty"]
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
        """Resources -> activities -> activities -> objects -> objects, every cost conserved to the cent
        (largest remainder) with its fixed/variable nature carried along (AD-113)."""
        self.ensure_one()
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
        object_flows = self._cmc_propagate_objects(edges, acc, rounding)
        all_flows = flows + trace_flows + activity_flows + object_flows
        results = self._cmc_result_vals(acc, rounding)

        def total(*stages):
            return float_round(sum(f["amount"] for f in all_flows if f["stage"] in stages), precision_rounding=rounding)

        resource_cost, traced_cost = total("resource", "tag"), total("trace")
        unused, sustaining, unallocated = total("unused"), total("sustaining"), total("unallocated")
        object_cost = float_round(sum(r["amount"] - r["forwarded_amount"] for r in results.values()), precision_rounding=rounding)
        if float_compare(resource_cost + traced_cost, object_cost + unused + sustaining + unallocated, precision_rounding=rounding):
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
        sustaining_flow = next((f for f in all_flows if f["stage"] == "sustaining"), None)
        self.write({
            "total_resource_cost": resource_cost, "total_traced_cost": traced_cost, "total_object_cost": object_cost,
            "total_activity_cost": float_round(sum(r["resource_cost"] for r in rows), precision_rounding=rounding),
            "unused_capacity_cost": unused, "sustaining_cost": sustaining,
            "copq_total": float_round(sum(r["copq_amount"] for r in results.values()), precision_rounding=rounding),
            "in_scope_cost": float_round(in_scope, precision_rounding=rounding),
            "unassigned_cost": float_round(unassigned, precision_rounding=rounding),
            "idle_burden_rate": idle_rate, "sustaining_burden_rate": sustaining_rate,
            "sustaining_object_id": sustaining_flow["target_object_id"] if sustaining_flow else False,
        })
        self.compute_warning = "\n".join(w for w in warnings + self._cmc_warnings() if w) or False
        self.env["cmc.abc.check"].create([{**vals, "run_id": self.id} for vals in self._cmc_checks()])
