from odoo.tools import formatLang


def format_hours(env, hours):
    """Hours with at most two decimals and no trailing zeros: 24, 7.5, 1,150."""
    hours = round(hours, 2)
    digits = next(digits for digits in (0, 1, 2) if round(hours, digits) == hours)
    return formatLang(env, hours, digits=digits)
