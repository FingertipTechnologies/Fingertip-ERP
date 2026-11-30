import re

from odoo import api, models

SEQUENCE_CODE = 'ft.employee.reference'
FT_REFERENCE = re.compile(r'^FT(\d+)$')


class HrEmployee(models.Model):
    """New employees get the next FTxxxx Employee Reference (HR, 30-Nov-2026).

    A reference typed or imported by HR is kept. The counter always continues after
    the highest FT number in use, so references from greytHR or typed by hand are
    never handed out twice.
    """
    _inherit = 'hr.employee'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('registration_number'):
                vals['registration_number'] = self._ft_next_employee_reference()
        return super().create(vals_list)

    @api.model
    def _ft_highest_employee_reference(self):
        self.env.cr.execute("SELECT registration_number FROM hr_employee WHERE registration_number ~ '^FT[0-9]+$'")
        return max((int(FT_REFERENCE.match(code).group(1)) for (code,) in self.env.cr.fetchall()), default=0)

    @api.model
    def _ft_sync_employee_reference_sequence(self):
        """Move the counter past the highest FT number in use (never back)."""
        sequence = self.env['ir.sequence'].sudo().search([('code', '=', SEQUENCE_CODE)], limit=1)
        if sequence and sequence.number_next_actual <= self._ft_highest_employee_reference():
            sequence.number_next_actual = self._ft_highest_employee_reference() + 1
        return sequence

    @api.model
    def _ft_next_employee_reference(self):
        sequence = self._ft_sync_employee_reference_sequence()
        return sequence.next_by_id() if sequence else False
