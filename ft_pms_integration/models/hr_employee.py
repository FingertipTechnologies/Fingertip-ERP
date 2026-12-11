from odoo import _, fields, models
from odoo.exceptions import UserError


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    ft_joining_date = fields.Date(string='Joining Date (PMS)', readonly=True, groups='hr.group_hr_user')
    ft_pms_employee_id = fields.Integer(string='CRM Record ID', copy=False, readonly=True, groups='hr.group_hr_user',
                                        help='The ID of this employee in the CRM/PMS.')
    ft_pms_ready = fields.Boolean(string='HR Setup Ready', copy=False, readonly=True, tracking=True, groups='hr.group_hr_user')

    def action_ft_pms_ready(self):
        for employee in self:
            missing = [label for label, value in (
                (_('Working schedule'), employee.resource_calendar_id),
                (_('Contract start date'), employee.sudo().contract_date_start),
                (_('Employee Reference'), employee.registration_number),
            ) if not value]
            if missing:
                raise UserError(_('%(name)s: first set %(missing)s.', name=employee.name, missing=', '.join(missing)))
        self.ft_pms_ready = True

    def action_ft_pms_not_ready(self):
        self.ft_pms_ready = False
