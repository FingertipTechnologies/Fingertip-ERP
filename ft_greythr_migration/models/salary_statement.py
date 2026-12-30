"""greytHR salary statement columns on the payslip list of a pay run.

HR (Sagarika, 07-Dec-2026): the pay run should show every column of the
salary statement sheet. The figures follow the Salary Register export
(salary_register.py), so the screen and the Excel file always agree.
Deductions are shown as positive amounts: Gross - Total Deductions = Net Wage.
Display only, nothing is stored.
"""
from odoo import fields, models

from .probation import PROBATION_TYPE
from .salary_register import DEDUCTION_COLUMNS, EARNING_CATEGORIES, EARNING_COLUMNS

# Field -> payslip line code.
EARNING_FIELDS = {
    'ft_st_basic': 'BASIC', 'ft_st_hra': 'HRA', 'ft_st_special': 'SPL', 'ft_st_education': 'EDUALW',
    'ft_st_meal': 'MEAL', 'ft_st_lta': 'LTA', 'ft_st_non_taxable': 'NTA',
}
DEDUCTION_FIELDS = {
    'ft_st_pf': 'PF', 'ft_st_vpf': 'VPF', 'ft_st_esi': 'ESICS', 'ft_st_pt': 'PT', 'ft_st_income_tax': 'TDS',
}
assert set(EARNING_FIELDS.values()) == {code for code, _heading in EARNING_COLUMNS}
assert set(DEDUCTION_FIELDS.values()) == {code for code, _heading in DEDUCTION_COLUMNS}


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    ft_st_join_date = fields.Date('Join Date', compute='_compute_ft_salary_statement')
    ft_st_left = fields.Boolean('Left?', compute='_compute_ft_salary_statement')
    ft_st_status = fields.Char('Employment Status', compute='_compute_ft_salary_statement')
    ft_st_days = fields.Float('Days in Month', compute='_compute_ft_salary_statement')
    ft_st_lop = fields.Float('LOP', compute='_compute_ft_salary_statement')
    ft_st_effective_days = fields.Float('Effective Workdays', compute='_compute_ft_salary_statement')
    ft_st_basic = fields.Monetary('Basic', compute='_compute_ft_salary_statement')
    ft_st_hra = fields.Monetary('HRA', compute='_compute_ft_salary_statement')
    ft_st_special = fields.Monetary('Special Allowance', compute='_compute_ft_salary_statement')
    ft_st_education = fields.Monetary('Children Education Allowance', compute='_compute_ft_salary_statement')
    ft_st_meal = fields.Monetary('Meal Allowance', compute='_compute_ft_salary_statement')
    ft_st_lta = fields.Monetary('Leave Travel Allowance', compute='_compute_ft_salary_statement')
    ft_st_other_earnings = fields.Monetary(
        'Other Earnings', compute='_compute_ft_salary_statement',
        help='Bonus, variable pay, telephone and any other earning without its own column.')
    ft_st_non_taxable = fields.Monetary('Non-Taxable Allowance', compute='_compute_ft_salary_statement')
    ft_st_gross = fields.Monetary(
        'Gross', compute='_compute_ft_salary_statement',
        help='Everything paid out, Non-Taxable Allowance included, as on the greytHR salary statement.')
    ft_st_pf = fields.Monetary('PF', compute='_compute_ft_salary_statement')
    ft_st_vpf = fields.Monetary('VPF', compute='_compute_ft_salary_statement')
    ft_st_esi = fields.Monetary('ESI', compute='_compute_ft_salary_statement')
    ft_st_pt = fields.Monetary('Prof Tax', compute='_compute_ft_salary_statement')
    ft_st_income_tax = fields.Monetary('Income Tax', compute='_compute_ft_salary_statement')
    ft_st_other_deduction = fields.Monetary(
        'Other Deduction', compute='_compute_ft_salary_statement',
        help='Salary advance recovery and any other deduction without its own column.')
    ft_st_total_deductions = fields.Monetary('Total Deductions', compute='_compute_ft_salary_statement')

    def _compute_ft_salary_statement(self):
        probation = self.env.ref(PROBATION_TYPE, raise_if_not_found=False)
        known_earnings = set(EARNING_FIELDS.values())
        known_deductions = set(DEDUCTION_FIELDS.values())
        for slip in self:
            lines = slip.line_ids
            total = lambda code: sum(lines.filtered(lambda line: line.code == code).mapped('total'))
            earnings = lines.filtered(lambda line: line.category_id.code in EARNING_CATEGORIES)
            deductions = lines.filtered(lambda line: line.category_id.code == 'DED')
            employee, version = slip.employee_id, slip.version_id
            days = slip._greythr_days() if slip.date_from and version else (0, 0, 0)
            values = {
                'ft_st_join_date': version.contract_date_start,
                'ft_st_left': bool(employee.departure_date and slip.date_to and employee.departure_date <= slip.date_to),
                'ft_st_status': 'Probation' if probation and version.contract_type_id == probation else 'Confirmed',
                'ft_st_days': days[0], 'ft_st_effective_days': days[1], 'ft_st_lop': days[2],
                'ft_st_other_earnings': sum(earnings.filtered(lambda line: line.code not in known_earnings).mapped('total')),
                'ft_st_gross': sum(earnings.mapped('total')),
                'ft_st_other_deduction': -sum(deductions.filtered(lambda line: line.code not in known_deductions).mapped('total')),
                'ft_st_total_deductions': -sum(deductions.mapped('total')),
            }
            values.update({field: total(code) for field, code in EARNING_FIELDS.items()})
            values.update({field: -total(code) for field, code in DEDUCTION_FIELDS.items()})
            slip.update(values)


class FtGreythrCtc(models.Model):
    """Shown on Payroll > Reporting > CTC Breakup, the salary master sheet."""
    _inherit = 'ft.greythr.ctc'

    employee_number = fields.Char('Employee No', related='employee_id.registration_number')
