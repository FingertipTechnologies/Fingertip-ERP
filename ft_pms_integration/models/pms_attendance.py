from odoo import fields, models


class PmsAttendance(models.Model):
    """Hours an employee logged in approved PMS timesheets, one row per day."""
    _name = 'ft.pms.attendance'
    _description = 'PMS Timesheet Hours'
    _order = 'date desc, employee_id'

    employee_id = fields.Many2one('hr.employee', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='employee_id.company_id', store=True, index=True)
    date = fields.Date(required=True, index=True)
    hours = fields.Float(required=True)

    _employee_date_unique = models.Constraint('UNIQUE(employee_id, date)', 'One row per employee and day.')
