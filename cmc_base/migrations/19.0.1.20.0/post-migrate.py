import logging

from odoo import SUPERUSER_ID, Command, api

_logger = logging.getLogger(__name__)

# why one folder (DL-224): lots D and E both used 19.0.1.14.0 and 19.0.1.15.0 for different steps, so a database upgraded with
# one lot would skip the steps of the other; every step here changes nothing when it has already run

# groups are ADDED by a data file that is reloaded, never replaced: these records moved from the Analyst to Direction
RULES = (
    "cmc_base.cmc_responsibility_center_user_rule",
    "cmc_base.cmc_controllability_exception_user_rule",
    "cmc_base.cmc_responsibility_capital_user_rule",
    "cmc_base.cmc_center_cost_report_user_rule",
    "cmc_base.cmc_responsibility_assignment_user_rule",
)
MENUS = (
    "cmc_base.menu_cmc_tab_recording",
    "cmc_base.menu_cmc_operations",
    "cmc_base.menu_cmc_tab_decision",
    "cmc_base.menu_cmc_tab_fin",
)


def _centers_and_assignments(cr):
    # the inverse of the stored compute of cmc_center_type / cmc_is_period; only where the typology is empty, so a second
    # run changes nothing; no driver is set, the constraints are not re-run on old data
    cr.execute(
        """
        UPDATE account_analytic_account SET
               cmc_center_typology = CASE cmc_center_type
                   WHEN 'auxiliary' THEN 'auxiliary' WHEN 'intermediate' THEN 'productive' WHEN 'final' THEN 'productive'
                   ELSE 'functional' END,
               cmc_center_level = CASE cmc_center_type WHEN 'auxiliary' THEN 'intermediate' WHEN 'intermediate' THEN 'intermediate'
                   ELSE 'final' END,
               cmc_cost_destination = CASE WHEN cmc_center_type = 'final' THEN 'product'
                   WHEN cmc_center_type IS NULL THEN 'period' END
         WHERE cmc_center_typology IS NULL AND (cmc_center_type IS NOT NULL OR cmc_is_period)
        """
    )
    # an undated link is an assignment since ever; every link of the old N:M is kept
    cr.execute(
        """
        INSERT INTO cmc_responsibility_assignment
               (responsibility_id, center_id, date_from, company_id, create_uid, create_date, write_uid, write_date)
        SELECT rel.responsibility_id, rel.center_id, DATE '1900-01-01', resp.company_id, 1, NOW() AT TIME ZONE 'UTC', 1, NOW() AT TIME ZONE 'UTC'
          FROM cmc_responsibility_center_account_rel rel
          JOIN cmc_responsibility_center resp ON resp.id = rel.responsibility_id
         WHERE NOT EXISTS (
               SELECT 1 FROM cmc_responsibility_assignment a
                WHERE a.responsibility_id = rel.responsibility_id AND a.center_id = rel.center_id)
        """
    )
    cr.execute(
        "SELECT center_id FROM cmc_responsibility_center_account_rel GROUP BY center_id HAVING COUNT(*) > 1"
    )
    if shared := [row[0] for row in cr.fetchall()]:
        _logger.warning("Cost centers %s belong to several responsibility centers: all links kept, fix the overlap by hand.", shared)


def _cost_functions(cr):
    # an installed function keeps feeding every month (FS-0102 AD-208): approved since ever, with its number; of several on one
    # (company, center, nature) the first by (name, id) stays approved, the one today's split already picks. Only rows
    # without number, so a second run changes nothing
    env = api.Environment(cr, SUPERUSER_ID, {})
    cr.execute(
        "SELECT id, company_id, center_id, element_id FROM cmc_cost_function WHERE number IS NULL ORDER BY name, id"
    )
    seen = set()
    for function_id, company_id, center_id, element_id in cr.fetchall():
        key = (company_id, center_id, element_id)
        number = env["ir.sequence"].with_company(company_id).next_by_code("cmc.cost.function")
        state = "draft" if key in seen else "approved"
        seen.add(key)
        if state == "draft":
            _logger.warning("Cost function %s: another one is approved for the same center and nature; left Proposed.", number)
        cr.execute(
            "UPDATE cmc_cost_function SET number = %s, state = %s, valid_from = DATE '1900-01-01' WHERE id = %s",
            (number, state, function_id),
        )


def _profiles(cr):
    # DL-112/DL-119: the groups live in a noupdate block, so the new chain (user -> direction -> responsible) never
    # reaches the databases that already have them
    env = api.Environment(cr, SUPERUSER_ID, {})
    user = env.ref("cmc_base.group_cmc_user")
    direction = env.ref("cmc_base.group_cmc_direction")
    responsible = env.ref("cmc_base.group_cmc_responsible")
    user.write({"implied_ids": [Command.link(direction.id), Command.unlink(responsible.id)]})
    for xmlid in RULES:
        env.ref(xmlid).write({"groups": [Command.unlink(user.id)]})
    for xmlid in MENUS:
        env.ref(xmlid).write({"group_ids": [Command.unlink(user.id)]})
    _logger.info("Controlling User now implies Direction (and through it Responsible): %s", direction in user.implied_ids)


def migrate(cr, version):
    _centers_and_assignments(cr)
    _cost_functions(cr)
    _profiles(cr)
