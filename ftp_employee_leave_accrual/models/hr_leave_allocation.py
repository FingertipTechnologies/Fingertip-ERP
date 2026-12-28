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
import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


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

    @api.model
    def _ftp_fix_existing_first_months(self):
        """Bring allocations made before this rule up to it. Runs on upgrade.

        Before 19.0.1.4.0 an allocation started on the day of eligibility, so
        Odoo credits only part of that month. Each such allocation of a current
        employee is moved to the 1st and given what the rule would have given
        by now: the first month, plus a whole month for every 1st since.
        Days HR already typed in by hand count towards that, so nothing is
        given twice. Safe to re-run: a fixed allocation starts on the 1st.
        """
        today = fields.Date.context_today(self)
        companies = self.env['res.company'].sudo().search([])
        plans = companies.ftp_casual_accrual_plan_id | companies.ftp_sick_accrual_plan_id
        candidates = self.sudo().search([
            ('accrual_plan_id', 'in', plans.ids),
            ('allocation_type', '=', 'accrual'),
            ('state', '=', 'validate'),
            ('ftp_eligible_from', '=', False),
            ('employee_id.active', '=', True),
        ]).filtered(lambda a: a.date_from.day != 1)
        fixed = self.browse()
        for allocation in candidates:
            plan = allocation.accrual_plan_id
            level = plan.level_ids.sorted('sequence')[:1]
            if (plan.accrued_gain_time != 'end' or len(plan.level_ids) != 1
                    or level.frequency != 'monthly' or int(level.first_day) != 1):
                _logger.warning("Leave accrual: %s left as it is, plan %s is not monthly "
                                "on the 1st", allocation.display_name, plan.name)
                continue
            eligible_from = allocation.date_from
            first = eligible_from.replace(day=1)
            lastcall = allocation.lastcall
            accrued = lastcall and lastcall > eligible_from
            if accrued and lastcall >= allocation._get_carryover_date(eligible_from):
                # A carry-over has run since: what was lost cannot be worked out.
                _logger.warning("Leave accrual: %s left as it is, it has been through a "
                                "carry-over; check it by hand", allocation.display_name)
                continue
            vals = {'date_from': first, 'ftp_eligible_from': eligible_from}
            if not accrued:
                # Nothing credited yet: Odoo counts from the later of lastcall
                # and the start, so both go to the 1st for a whole first month.
                # Not started yet: Odoo sets nextcall itself when it starts.
                vals.update(lastcall=first, actual_lastcall=first,
                            nextcall=level._get_next_date(first) if first <= today else False)
            allocation.write(vals)
            fixed |= allocation
            if eligible_from > today:
                # Not eligible yet: the daily check gives the month on the day.
                continue
            months = ((lastcall.year - eligible_from.year) * 12
                      + lastcall.month - eligible_from.month) if accrued else 0
            month_days = allocation._ftp_first_month_days()
            added = max(0.0, month_days * (1 + months) - allocation.number_of_days)
            allocation.write({
                'number_of_days': allocation.number_of_days + added,
                'ftp_first_month_granted': True,
            })
            allocation.message_post(
                body=_("Start moved from %(old)s to %(new)s, so %(month)s counts in full: "
                       "%(days)s day(s) added.",
                       old=eligible_from.strftime('%d %b %Y'), new=first.strftime('%d %b %Y'),
                       month=eligible_from.strftime('%B %Y'), days=f'{added:g}'),
                subtype_xmlid='mail.mt_note')
            _logger.info("Leave accrual: %s now starts on %s, %s day(s) added",
                         allocation.display_name, first, f'{added:g}')
        return fixed
