# -*- coding: utf-8 -*-
"""The month an employee becomes eligible counts in full.

Company policy: whatever day probation ends, that month's casual and sick
leave is given straight away, and the normal monthly leave follows on each
1st. Odoo's accrual plans credit a month at its end and cut the first,
partial month down to the days left in it, so on their own they would give
someone confirmed on 8 December nothing until 1 January, and then 0.77 day.

The allocation therefore starts on the 1st of the month of eligibility, so
Odoo never shortens a month, and this file adds that first month once, on
the day the employee becomes eligible.
"""
from odoo import _, api, fields, models


class HrLeaveAllocation(models.Model):
    _inherit = 'hr.leave.allocation'

    ftp_eligible_from = fields.Date(
        string='Eligible From', copy=False, readonly=True,
        help="The day this employee became eligible (end of probation, or "
             "joining). That month's leave is given in full on this day.")
    ftp_first_month_granted = fields.Boolean(
        string='First Month Given', copy=False, readonly=True)

    def _ftp_first_month_days(self):
        """One month of the plan, in days."""
        self.ensure_one()
        level = self.accrual_plan_id.level_ids.sorted('sequence')[:1]
        if not level:
            return 0.0
        if level.added_value_type == 'hour':
            return level.added_value / self.employee_id._get_hours_per_day(self.date_from)
        return level.added_value

    def _ftp_grant_first_month(self):
        """Give the month of eligibility in full, once, from the day it starts."""
        today = fields.Date.context_today(self)
        due = self.filtered(lambda a: (
            a.ftp_eligible_from and not a.ftp_first_month_granted
            and a.state == 'validate' and a.ftp_eligible_from <= today))
        for allocation in due:
            if allocation.accrual_plan_id.accrued_gain_time != 'end':
                # A plan that credits at the start of the month already gives
                # the first month itself: the allocation starts on the 1st.
                allocation.ftp_first_month_granted = True
                continue
            days = allocation._ftp_first_month_days()
            allocation.write({
                'number_of_days': allocation.number_of_days + days,
                'ftp_first_month_granted': True,
            })
            allocation.message_post(
                body=_("%(days)s day(s) added for %(month)s: eligible from %(date)s, "
                       "and the month of eligibility counts in full.",
                       days=f'{days:g}', month=allocation.ftp_eligible_from.strftime('%B %Y'),
                       date=allocation.ftp_eligible_from.strftime('%d %b %Y')),
                subtype_xmlid='mail.mt_note')
        return due

    @api.model
    def _ftp_cron_grant_first_month(self):
        """For allocations made ahead of the day their employee becomes eligible."""
        return self.sudo().search([
            ('ftp_eligible_from', '<=', fields.Date.context_today(self)),
            ('ftp_first_month_granted', '=', False),
            ('state', '=', 'validate'),
        ])._ftp_grant_first_month()
