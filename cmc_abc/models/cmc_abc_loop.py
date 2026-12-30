"""Pure graph helpers of the activity network."""

from collections import defaultdict


def topological(nodes, arcs):
    """(order, nodes left in a cycle or after one): Kahn on plain ids, ties broken by id so the result is stable."""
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


def loops(nodes, arcs):
    """{node: representative of its loop} for the nodes that reach themselves; what is only downstream of a loop is left out."""
    out = defaultdict(set)
    for src, dst in arcs:
        out[src].add(dst)
    reach = {}
    for node in nodes:
        seen, todo = set(), list(out[node])
        while todo:
            other = todo.pop()
            if other not in seen:
                seen.add(other)
                todo += out[other]
        reach[node] = seen
    return {node: min(m for m in reach[node] if node in reach.get(m, ())) for node in nodes if node in reach[node]}
