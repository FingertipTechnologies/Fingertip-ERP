from odoo import _, fields, models
from odoo.exceptions import AccessError, UserError


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    ft_pms_released = fields.Boolean(string='Released to Employee', copy=False, readonly=True, tracking=True)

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
