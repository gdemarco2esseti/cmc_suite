"""Pure solver of the constrained mix: max c.x with A.x <= b and lower <= x <= upper, on exact fractions.

`rows` = [(coefficients, capacity)] with non-negative coefficients and `lower` already feasible; `upper` holds None for
"no limit". Continuous optimum by bounded-variable primal simplex with Bland's rule (no cycling): among equal ratios the
variable listed first is served first. Whole quantities by best-first branch and bound on that relaxation.
"""

import heapq
from fractions import Fraction
from math import ceil, floor, gcd, lcm


class Unbounded(Exception):
    def __init__(self, index):
        super().__init__(index)
        self.index = index


def solve(values, rows, lower, upper):
    """(quantities, marginal value of each row) of the continuous optimum."""
    n, m = len(values), len(rows)
    bound = [None if high is None else high - low for low, high in zip(lower, upper, strict=True)]
    # a product that does not add value stays at its minimum
    bound = [Fraction(0) if value <= 0 else top for value, top in zip(values, bound, strict=True)] + [None] * m
    table = [[*coefs, *(Fraction(int(i == k)) for k in range(m))] for i, (coefs, _capacity) in enumerate(rows)]
    level = [capacity - sum(a * low for a, low in zip(coefs, lower, strict=True)) for coefs, capacity in rows]
    reduced = [*values, *([Fraction(0)] * m)]
    basis = [n + i for i in range(m)]
    at_top = [False] * (n + m)
    while True:
        basic = set(basis)
        enter = next((
            j for j in range(n + m)
            if j not in basic and bound[j] != 0 and (reduced[j] < 0 if at_top[j] else reduced[j] > 0)
        ), None)
        if enter is None:
            break
        sign = -1 if at_top[enter] else 1
        step, leave = bound[enter], None
        for i in range(m):
            a = sign * table[i][enter]
            if a > 0:
                limit = level[i] / a
            elif a < 0 and bound[basis[i]] is not None:
                limit = (bound[basis[i]] - level[i]) / -a
            else:
                continue
            if step is None or limit < step or (limit == step and leave is not None and basis[i] < basis[leave]):
                step, leave = limit, i
        if step is None:
            raise Unbounded(enter)
        moves = [sign * table[i][enter] for i in range(m)]
        level = [value - a * step for value, a in zip(level, moves, strict=True)]
        if leave is None:
            at_top[enter] = not at_top[enter]
            continue
        entering_value = bound[enter] - step if at_top[enter] else step
        at_top[basis[leave]] = moves[leave] < 0
        at_top[enter] = False
        pivot = table[leave][enter]
        table[leave] = [value / pivot for value in table[leave]]
        level[leave] = entering_value
        for i in range(m):
            factor = table[i][enter]
            if i != leave and factor:
                table[i] = [x - factor * y for x, y in zip(table[i], table[leave], strict=True)]
        factor = reduced[enter]
        reduced = [x - factor * y for x, y in zip(reduced, table[leave], strict=True)]
        basis[leave] = enter
    position = {j: i for i, j in enumerate(basis)}
    quantities = [
        low + (level[position[j]] if j in position else bound[j] if at_top[j] else 0) for j, low in enumerate(lower)
    ]
    return quantities, [-reduced[n + i] for i in range(m)]


def fill(start, order, values, rows, upper, integer=False):
    """Serve the products in `order`, each as far as every constraint allows, on top of `start`."""
    quantities = list(start)
    used = [sum(a * q for a, q in zip(coefs, quantities, strict=True)) for coefs, _capacity in rows]
    for j in order:
        if values[j] <= 0:
            continue
        rooms = [(capacity - used[i]) / coefs[j] for i, (coefs, capacity) in enumerate(rows) if coefs[j]]
        if upper[j] is not None:
            rooms.append(upper[j] - quantities[j])
        if not rooms:
            raise Unbounded(j)
        room = max(min(rooms), 0)
        if integer:
            room = Fraction(floor(room))
        quantities[j] += room
        used = [used[i] + coefs[j] * room for i, (coefs, _capacity) in enumerate(rows)]
    return quantities


def node_limit(products, constraints):
    """Branch-and-bound nodes allowed: the work of one node grows with products² x constraints."""
    return max(20, min(20000, 4_000_000 // max(products * products * (constraints + 1), 1)))


def solve_integer(values, rows, lower, upper, max_nodes):
    """(best whole quantities found, gap): gap is 0 when the optimum is proven, else the most that can still be missing.
    `lower` and `upper` are whole numbers."""
    def worth(quantities):
        return sum(v * q for v, q in zip(values, quantities, strict=True))

    def rounded(quantities):
        return fill([Fraction(floor(q)) for q in quantities], range(len(values)), values, rows, upper, integer=True)

    # why apart: a product that loses money stays at its minimum, a fixed amount off the common step of the others
    fixed = sum(v * q for v, q in zip(values, lower, strict=True) if v < 0)
    # the rest of every whole mix is worth a multiple of the common step of the values: bounds are cut down to it
    steps = [v for v in values if v > 0]
    step = Fraction(gcd(*(v.numerator for v in steps)), lcm(*(v.denominator for v in steps))) if steps else Fraction(1)

    def ceiling(quantities):
        return floor((worth(quantities) - fixed) / step) * step + fixed

    root, _duals = solve(values, rows, lower, upper)
    best = rounded(root)
    heap, count, nodes = [(-ceiling(root), 0, root, lower, upper)], 0, 1
    while heap:
        top, _order, quantities, low, high = heap[0]
        if -top <= worth(best):
            break
        if nodes >= max_nodes:
            return best, -top - worth(best)
        heapq.heappop(heap)
        split = next((j for j, q in enumerate(quantities) if q.denominator != 1), None)
        if split is None:
            best = max(best, quantities, key=worth)
            continue
        below = (low, [*high[:split], Fraction(floor(quantities[split])), *high[split + 1:]])
        above = ([*low[:split], Fraction(ceil(quantities[split])), *low[split + 1:]], high)
        for child_low, child_high in (below, above):
            if any(sum(a * q for a, q in zip(coefs, child_low, strict=True)) > capacity for coefs, capacity in rows):
                continue
            child, _duals = solve(values, rows, child_low, child_high)
            nodes += 1
            best = max(best, rounded(child), key=worth)
            if ceiling(child) > worth(best):
                count += 1
                # -count: among equal bounds the newest node first, so that the search dives
                heapq.heappush(heap, (-ceiling(child), -count, child, child_low, child_high))
    return best, Fraction(0)
