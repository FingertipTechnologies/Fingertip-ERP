from collections import defaultdict
from datetime import datetime, time

from pytz import timezone

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

FULL_DAY_HOURS = 8  # 8 h or more is a full day, half of it a half day, less is LOP


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    ft_pms_released = fields.Boolean(string='Released to Employee', copy=False, readonly=True, tracking=True)
    ft_ts_status = fields.Selection([('none', 'No timesheets from PMS'), ('ok', 'From PMS timesheets')],
                                    string='Timesheet Attendance', compute='_compute_ft_timesheet')
    ft_ts_full_days = fields.Float(string='Full Days', compute='_compute_ft_timesheet')
    ft_ts_half_days = fields.Float(string='Half Days', compute='_compute_ft_timesheet')
    ft_ts_lop_days = fields.Float(string='LOP Days', compute='_compute_ft_timesheet',
                                  help='Working days with less than 4 hours count 1, half days count 0.5.')

    def _ft_check_release_right(self):
        if not self.env.user.has_group('hr_payroll.group_hr_payroll_user'):
            raise AccessError(_('Only payroll officers release payslips.'))

    def action_ft_release(self):
        self._ft_check_release_right()
        bad = self.filtered(lambda s: s.state not in ('validated', 'paid'))
        if bad:
            raise UserError(_('Confirm these payslips before releasing them: %s', ', '.join(bad.mapped('name'))))
        self.ft_pms_released = True

    def action_ft_withdraw(self):
        self._ft_check_release_right()
        self.ft_pms_released = False

    def write(self, vals):
        # A payslip taken back to draft must be reviewed and released again.
        if vals.get('state') in ('draft', 'cancel'):
            vals = dict(vals, ft_pms_released=False)
        return super().write(vals)

    # -- attendance from PMS timesheets -------------------------------------
    def _ft_planned_hours(self, date_from, date_to):
        """Hours the employee should work per day: calendar minus public holidays and approved leave."""
        employee = self.employee_id
        calendar = self.version_id.resource_calendar_id or employee.resource_calendar_id
        if not calendar:
            return {}
        tz = timezone(calendar.tz or employee.tz or 'UTC')
        start = tz.localize(datetime.combine(date_from, time.min))
        end = tz.localize(datetime.combine(date_to, time.max))
        planned = defaultdict(float)
        for begin, stop, _meta in calendar._work_intervals_batch(start, end, resources=employee.resource_id)[employee.resource_id.id]:
            planned[begin.date()] += (stop - begin).total_seconds() / 3600
        return planned

    @api.depends('employee_id', 'date_from', 'date_to', 'version_id')
    def _compute_ft_timesheet(self):
        today = fields.Date.context_today(self)
        for slip in self:
            slip.update({'ft_ts_status': 'none', 'ft_ts_full_days': 0, 'ft_ts_half_days': 0, 'ft_ts_lop_days': 0})
            if not (slip.employee_id and slip.date_from and slip.date_to):
                continue
            date_from = max(slip.date_from, slip.version_id.contract_date_start or slip.date_from)
            date_to = min(slip.date_to, slip.version_id.contract_date_end or slip.date_to, today)
            rows = self.env['ft.pms.attendance'].sudo().search([
                ('employee_id', '=', slip.employee_id.id), ('date', '>=', slip.date_from), ('date', '<=', slip.date_to)])
            if not rows or date_from > date_to:
                continue  # no timesheet data: HR decides, nothing is deducted
            logged = {row.date: row.hours for row in rows}
            full = half = lop = 0
            for day, planned in slip._ft_planned_hours(date_from, date_to).items():
                need = min(FULL_DAY_HOURS, round(planned, 2))
                if need <= 0:
                    continue
                hours = logged.get(day, 0)
                if hours >= need:
                    full += 1
                elif hours >= need / 2:
                    half += 1
                else:
                    lop += 1
            slip.update({'ft_ts_status': 'ok', 'ft_ts_full_days': full, 'ft_ts_half_days': half,
                         'ft_ts_lop_days': lop + half / 2})

    def compute_sheet(self):
        input_type = self.env.ref('ft_pms_integration.input_type_timesheet_lop', raise_if_not_found=False)
        if input_type:
            for slip in self.filtered(lambda s: s.state in ('draft', 'verify')):
                lines = slip.input_line_ids.filtered(lambda line: line.input_type_id == input_type)
                if slip.ft_ts_status != 'ok':
                    lines.unlink()
                elif lines:
                    lines[0].amount = slip.ft_ts_lop_days
                    lines[1:].unlink()
                else:
                    slip.input_line_ids = [fields.Command.create({'input_type_id': input_type.id, 'amount': slip.ft_ts_lop_days})]
        return super().compute_sheet()
