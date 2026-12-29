from collections import defaultdict

from odoo import api, fields, models
from odoo.fields import Domain
from odoo.tools import SQL

from odoo.addons.cmc_base.models.cmc_quality_check import month_label
from odoo.addons.cmc_base.models.cmc_utils import month_end

from .cmc_hours import format_hours


class CmcQualityCheck(models.Model):
    _inherit = "cmc.quality.check"

    @api.model
    def _cmc_qc_definitions(self):
        _ = self.env._
        return {
            **super()._cmc_qc_definitions(),
            "QC-09": {"name": _("Timesheet hours anomalies"), "severity": "warning", "locked": False, "sequence": 90},
        }

    @api.model
    def _cmc_qc_09(self, period):
        company, month = period.company_id, period.date
        # why sudo + active_test: the figure must not depend on the timesheets the user sees nor on archived records
        Line = self.env["account.analytic.line"].sudo().with_context(active_test=False)
        read = Line._cmc_read_timesheet_domain(company)
        window = read & Domain("date", ">=", month) & Domain("date", "<=", month_end(month))
        by_employee = Line._read_group(window, ["employee_id"], ["unit_amount:sum"])
        employees = self.env["hr.employee"].sudo().browse([employee.id for employee, _hours in by_employee])
        orphans = set(employees.filtered(lambda employee: not employee.cmc_center_id).ids)
        parts, domains, concerned = [], [], set()
        total = 0.0

        def add(hours, employee_ids, domain, message):
            nonlocal total
            total += hours
            concerned.update(employee_ids)
            if domain not in domains:
                domains.append(domain)
            parts.append(message)

        if orphans:
            hours = sum(hours for employee, hours in by_employee if employee.id in orphans)
            add(hours, orphans, window & Domain("employee_id", "in", sorted(orphans)),
                self.env._("%(hours)s hours of employees without a cost center", hours=format_hours(self.env, hours)))
        if company.cmc_labour_rate_mode == "employee":
            zero = window & Domain("amount", "=", 0.0) & Domain("unit_amount", "!=", 0.0)
            rows = Line._read_group(zero, ["employee_id"], ["unit_amount:sum"])
            if rows:
                hours = sum(hours for _employee, hours in rows)
                add(hours, [employee.id for employee, _hours in rows], zero,
                    self.env._("%(hours)s hours at zero cost", hours=format_hours(self.env, hours)))
        over = self.env["hr.employee"]._cmc_excess_hours(company, month, month_end(month))
        if over:
            ids = [employee.id for employee, *_rest in over]
            hours = sum(excess for *_rest, excess in over)
            add(hours, ids, window & Domain("employee_id", "in", ids),
                self.env._("%(hours)s hours over the available ones", hours=format_hours(self.env, hours)))
        for hours, employee_ids, line_ids, message in self._cmc_qc_09_untransferred(period):
            add(hours, employee_ids, Domain("id", "in", line_ids), message)
        message = parts and self.env._(
            "Timesheet anomalies of %(month)s: %(anomalies)s", month=month_label(self.env, month), anomalies="; ".join(parts),
        )
        return {
            "amount": total, "count": len(concerned), "message": message or False, "res_model": "account.analytic.line",
            "domain": Domain.OR(domains), "failed": bool(round(total, 2)),
        }

    def _cmc_qc_09_untransferred(self, period):
        """[(hours, employee ids, line ids, message)]: job hours of today against the hours the transfers read, for the
        month of the period and for the closed months whose changes it reports. Signed differences are kept apart."""
        company, month = period.company_id, period.date
        # why sudo + active_test: same scope as the transfer itself
        Line = self.env["account.analytic.line"].sudo().with_context(active_test=False)
        Read = self.env["cmc.labour.transfer.read"].sudo()
        Line.flush_model()
        Read.flush_model()
        job = Line._cmc_job_hours_domain(company)
        # why no company: a line moved to another company is still reported by the one that read it
        marked = Domain("cmc_after_close_month", "=", month)
        rows = self.env.execute_query(SQL(
            """
            SELECT r.date,
                   -- 0: still on a job, with another project or employee
                   CASE WHEN l.project_id IS DISTINCT FROM r.project_id AND l.id IS NOT NULL
                             OR l.employee_id IS DISTINCT FROM r.employee_id AND l.id IS NOT NULL THEN 0
                        ELSE SIGN(ROUND((COALESCE(l.unit_amount, 0) - r.hours)::numeric, 2)) END AS direction,
                   SUM(r.hours), SUM(COALESCE(l.unit_amount, 0)), SUM(GREATEST(ABS(r.hours), ABS(COALESCE(l.unit_amount, 0)))),
                   ARRAY_AGG(r.employee_id), ARRAY_REMOVE(ARRAY_AGG(r.line_id), NULL)
              FROM cmc_labour_transfer_read r
         LEFT JOIN account_analytic_line l
                ON l.id = r.line_id AND DATE_TRUNC('month', l.date)::date = r.date AND l.id IN %(job)s
             WHERE r.company_id = %(company)s AND (r.date = %(month)s OR r.line_id IN %(marked)s)
               AND (ROUND((COALESCE(l.unit_amount, 0) - r.hours)::numeric, 2) != 0
                    OR l.id IS NOT NULL
                       AND (l.project_id IS DISTINCT FROM r.project_id OR l.employee_id IS DISTINCT FROM r.employee_id))
          GROUP BY r.date, direction
            """,
            job=Line._search(job).subselect(), company=company.id, month=month, marked=Line._search(marked).subselect(),
        ))
        found = []
        for day, direction, read, current, gross, employee_ids, line_ids in rows:
            args = {"month": month_label(self.env, day)}
            if direction:
                message = self.env._(
                    "%(read)s hours of %(month)s already transferred, now %(current)s on jobs",
                    read=format_hours(self.env, read), current=format_hours(self.env, current), **args,
                )
                found.append(((day, 2, direction), abs(current - read), employee_ids, line_ids, message))
            else:
                message = self.env._(
                    "%(hours)s hours of %(month)s already transferred, now on another project or employee",
                    hours=format_hours(self.env, read), **args,
                )
                found.append(((day, 3, 0), float(gross), employee_ids, line_ids, message))
        # job hours no transfer read: of this month once it is transferred, or changed in a closed month
        late = marked & (Domain("date", "<", month) | Domain("date", ">", month_end(month)))
        # why sudo: an executed transfer must be seen whatever the user's rules show
        if self.env["cmc.labour.transfer"].sudo().search_count([
            ("company_id", "=", company.id), ("state", "=", "done"), ("date_from", "<=", month), ("date_to", ">=", month_end(month)),
        ], limit=1):
            late |= Domain("date", ">=", month) & Domain("date", "<=", month_end(month))
        unread = Line._read_group(
            job & late & Domain("cmc_labour_read_ids", "=", False) & Domain("unit_amount", "!=", 0.0),
            ["date:month", "cmc_after_close_month:month", "employee_id", "unit_amount"], ["id:array_agg"],
        )
        closed = self.env["cmc.control.period"]._cmc_closed_keys([(company.id, False, row[0]) for row in unread])
        groups = defaultdict(lambda: [0.0, [], []])
        for day, marker, employee, hours, ids in unread:
            day = fields.Date.to_date(day)
            is_closed = (company.id, False, day) in closed
            # an open month other than this one will read its own hours
            if day != month and not is_closed:
                continue
            group = groups[day, 0 if marker and is_closed else 1, hours > 0]
            group[0] += hours * len(ids)
            group[1].append(employee.id)
            group[2] += ids
        for (day, kind, positive), (hours, employee_ids, line_ids) in groups.items():
            args = {"hours": format_hours(self.env, hours), "month": month_label(self.env, day)}
            message = (
                self.env._("%(hours)s hours of %(month)s not transferred", **args) if kind
                else self.env._("%(hours)s hours of %(month)s logged, changed or validated after its close, not transferred", **args)
            )
            found.append(((day, kind, positive), abs(hours), employee_ids, line_ids, message))
        return [item[1:] for item in sorted(found, key=lambda item: item[0])]
