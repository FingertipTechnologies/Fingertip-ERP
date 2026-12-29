from odoo import api, models
from odoo.fields import Domain


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    @api.model
    def _ft_stipend_types(self):
        return (self.env.ref('ft_stipend_contract.stipend_structure_type')
                + self.env.ref('ft_stipend_contract.contract_structure_type'))

    def _ft_hidden_domain(self):
        """Payslips only HR may see: those on the Stipend and Contract structures,
        and earlier ones of an employment version that is on them now (November
        2026 was paid on Fingertip Monthly)."""
        types = self._ft_stipend_types()
        return Domain('struct_id.type_id', 'in', types.ids) | Domain('version_id.structure_type_id', 'in', types.ids)

    def _check_send_payslip_mail(self):
        self.ensure_one()
        return super()._check_send_payslip_mail() and not self.sudo().filtered_domain(self._ft_hidden_domain())

    def _get_paid_amount(self):
        self.ensure_one()
        if (self.struct_id not in self._ft_stipend_types().default_struct_id
                or self.env.context.get('no_paid_amount') or self.env.context.get('salary_simulation')):
            return super()._get_paid_amount()
        # Calendar days, as on Fingertip Monthly.
        if not any(line.is_paid and line.number_of_days for line in self.worked_days_line_ids):
            return 0.0
        days_in_month, effective, _lop = self._greythr_days()
        return self.version_id.wage * effective / days_in_month
