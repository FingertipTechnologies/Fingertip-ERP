"""Voluntary Provident Fund (VPF).

An employee may pay more PF than the payslip works out. HR types the extra
monthly amount on the Payroll tab; the VPF rule deducts it on its own line and
books it to the account of the PF rule. The employer's share does not change.
The amount is deducted as typed, also in a month with unpaid days, but only on
a payslip that has PF.
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class HrVersion(models.Model):
    _inherit = 'hr.version'

    ft_vpf_amount = fields.Monetary(
        'VPF (Extra PF)', tracking=True, groups='hr_payroll.group_hr_payroll_user',
        help='Voluntary Provident Fund: what the employee pays every month on top of the normal PF. '
             'It is a separate line on the payslip, and the employer pays nothing extra.')

    @api.constrains('ft_vpf_amount')
    def _check_ft_vpf_amount(self):
        if any(version.ft_vpf_amount < 0 for version in self):
            raise ValidationError(self.env._('VPF cannot be negative.'))


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    ft_vpf_amount = fields.Monetary(
        related='version_id.ft_vpf_amount', readonly=False, inherited=True,
        groups='hr_payroll.group_hr_payroll_user')


class HrPayrollStructure(models.Model):
    _inherit = 'hr.payroll.structure'

    def _ft_set_vpf_account(self):
        """VPF goes to the PF office with the PF: same account, in every company."""
        rules = self.env.ref('ft_greythr_migration.greythr_structure').rule_ids
        pf, vpf = (rules.filtered(lambda rule: rule.code == code) for code in ('PF', 'VPF'))
        for company in self.env['res.company'].search([]):
            source, target = pf.with_company(company), vpf.with_company(company)
            if source.account_debit and not target.account_debit:
                target.account_debit = source.account_debit


class L10nInHrPayrollEpfReport(models.Model):
    _inherit = 'l10n.in.hr.payroll.epf.report'

    def _get_employee_pf_data(self):
        # The return has one column for the employee's PF, VPF included. The
        # EPF/EPS difference is the employer's side, so it stays as it is.
        rows = super()._get_employee_pf_data()
        month = fields.Date.to_date('%s-%02d-01' % (self.year, int(self.month)))
        slips = self.env['hr.payslip'].search([
            ('company_id', '=', self.company_id.id), ('state', 'in', ('validated', 'paid')),
            ('date_from', '>=', month), ('date_to', '<=', fields.Date.end_of(month, 'month'))])
        vpf = {}
        for line in slips.line_ids.filtered(lambda line: line.code == 'VPF'):
            key = (line.employee_id.l10n_in_uan or '', line.employee_id.name)
            vpf[key] = vpf.get(key, 0) - line.total
        return [(*row[:6], row[6] + vpf.get(row[:2], 0), *row[7:]) for row in rows]
