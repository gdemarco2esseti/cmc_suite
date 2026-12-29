"""What an activity charges to its consumers, according to its capacity data: pure functions of the engine."""

from odoo.tools import float_round


def charge(term, fixed, variable, used, used_up, rounding):
    """What one activity charges to its consumers out of its ``fixed`` + ``variable`` cost, ``used`` driver units consumed.

    ``term`` = its capacity data (None: charged on the actual quantity). ``used_up``: the use is above the capacity.
    Variances are left to the caller: spending = charged + unused - volume - (cost - unallocated)."""
    total = fixed + variable
    share = fixed / total if total else 1.0

    def round_(amount):
        return float_round(amount, precision_rounding=rounding)

    res = {"supplied": total, "fixed": 0.0, "variable": 0.0, "unused": 0.0, "volume": 0.0, "unallocated": (0.0, 0.0),
           "fixed_rate": 0.0, "variable_rate": 0.0}
    if term and term["by_volume"]:
        # budget or historical rate: the whole difference between charged and supplied is volume
        price = term["price"] if term["price"] is not None else total / term["budget"]
        charged = round_(used * price)
        res.update(
            supplied=term["reference"] or total, fixed=round_(charged * share), fixed_rate=price * share,
            variable_rate=price * (1 - share),
        )
        res["variable"] = round_(charged - res["fixed"])
        res["volume"] = round_(charged - res["supplied"])
    elif term and term["capacity"] and term["reference"]:
        supplied = term["reference"]
        charged = supplied if used_up else round_(supplied * used / term["capacity"])
        rate = charged / used if used_up else supplied / term["capacity"]
        res.update(supplied=supplied, fixed=round_(charged * share), fixed_rate=rate * share, variable_rate=rate * (1 - share))
        res["variable"] = round_(charged - res["fixed"])
        res["unused"] = round_(supplied - charged)
    elif term and term["capacity"]:
        # capacity cost is fixed; variable cost follows the volume
        res["fixed"] = fixed if used_up else round_(fixed * used / term["capacity"])
        res["unused"] = round_(fixed - res["fixed"])
        res["fixed_rate"] = fixed / (used if used_up else term["capacity"])
        if used:
            res.update(variable=variable, variable_rate=variable / used)
        else:
            res["unallocated"] = (0.0, variable)
    elif used:
        res.update(fixed=fixed, variable=variable, fixed_rate=fixed / used, variable_rate=variable / used)
    else:
        res["unallocated"] = (fixed, variable)
    return res


def is_constant(term):
    """The amount charged does not follow the cost of the activity (a budget figure or a typed price)."""
    return bool(term) and (term["price"] is not None if term["by_volume"] else bool(term["capacity"] and term["reference"]))
