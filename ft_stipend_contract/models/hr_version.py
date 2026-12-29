from odoo import models


class HrVersion(models.Model):
    _inherit = 'hr.version'

    def _ft_stipend_type(self):
        """The Stipend or Contract structure type this version is on, if any."""
        return self.sudo().structure_type_id & self.env['hr.payslip']._ft_stipend_types()

    def _ft_keep_structure_type(self, structure_type):
        self.sudo().with_context(ft_salary_sync=True, tracking_disable=True).write(
            {'structure_type_id': structure_type.id})

    def _ft_sync_salary_revision(self):
        # The sync puts every edited salary on Fingertip Monthly.
        kept = [(version, version._ft_stipend_type()) for version in self]
        result = super()._ft_sync_salary_revision()
        for version, structure_type in kept:
            if structure_type:
                version._ft_keep_structure_type(structure_type)
        return result


class FtGreythrCtc(models.Model):
    _inherit = 'ft.greythr.ctc'

    def action_apply_to_payroll(self):
        self.ensure_one()
        structure_type = self.employee_id._get_version(self.effective_date)._ft_stipend_type()
        result = super().action_apply_to_payroll()
        if structure_type:
            self.employee_id._get_version(self.effective_date)._ft_keep_structure_type(structure_type)
        return result
