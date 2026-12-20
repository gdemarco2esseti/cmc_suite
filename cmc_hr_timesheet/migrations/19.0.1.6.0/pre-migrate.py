import logging

_logger = logging.getLogger("cmc_hr_timesheet_pre_migrate_1_6_0")


def migrate(cr, version):
    # why pre, in SQL: the new stored field would otherwise be filled by one ORM compute per project. Same rule as the
    # compute (AD-139/AD-140): a project on a center account (or the core internal project of a company) is an internal activity, every other one a job.
    # cmc_center_id stays empty on purpose: no guessing the center of an employee (AC-10 reports the gaps).
    cr.execute("ALTER TABLE project_project ADD COLUMN IF NOT EXISTS cmc_timesheet_usage varchar")
    cr.execute(
        """
        UPDATE project_project p
           SET cmc_timesheet_usage = CASE
                   WHEN a.cmc_center_type IS NOT NULL OR a.cmc_is_period IS TRUE
                        OR p.id IN (SELECT internal_project_id FROM res_company WHERE internal_project_id IS NOT NULL)
                   THEN 'internal' ELSE 'job' END
          FROM project_project p2
          LEFT JOIN account_analytic_account a ON a.id = p2.account_id
         WHERE p.id = p2.id AND p.cmc_timesheet_usage IS NULL
        """
    )
    _logger.info("Set the timesheet usage of %s projects.", cr.rowcount)
