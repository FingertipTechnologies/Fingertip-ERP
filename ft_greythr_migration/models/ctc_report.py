from odoo import api, fields, models

# Report column -> the yearly breakup line it is shown on.
REPORT_LINES = {
    'full_basic': 'ft_annual_basic',
    'full_hra': 'ft_annual_hra',
    'full_special_allowance': 'ft_annual_fixed_allowance',
    'full_meal_allowance': 'ft_annual_meal',
    'full_leave_travel_allowance': 'ft_annual_lta',
    'full_children_education_allowance': 'ft_annual_children_education',
    'full_telephone_charges': 'ft_annual_phone',
    'full_conveyance': 'ft_annual_transport',
    'full_employer_esic': 'ft_annual_esic_employer',
    'full_gratuity': 'ft_annual_gratuity',
    'monthly_pf_employer': 'ft_annual_pf_employer',
}
# Breakup lines the report has no column for.
REPORT_ZERO_LINES = ('ft_annual_standard_allowance', 'ft_annual_performance_bonus',
                     'ft_annual_internet', 'ft_annual_lwf_employer')


class GreythrCtcReport(models.Model):
    """greytHR's CTC Breakup Report, shown on the employee's Annual CTC Breakup.

    HR (30-Nov-2026): the breakup shows greytHR's CTC report (the offer CTC), while
    salaries and payslips keep paying what greytHR actually paid. A row is shown for
    the employee's salary versions dated from its Effective Date up to its Show Until
    date; later salaries show Odoo's own breakup. Display only: nothing here is paid.
    """
    _name = 'ft.greythr.ctc.report'
    _description = 'greytHR CTC Breakup Report'
    _order = 'employee_code, effective_date desc, id desc'
    _rec_name = 'employee_code'

    employee_code = fields.Char('Employee No', required=True, index=True)
    employee_id = fields.Many2one('hr.employee', compute='_compute_employee_id', store=True, index=True)
    employee_name = fields.Char('Name')
    company_id = fields.Many2one(related='employee_id.company_id', store=True)
    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)
    effective_date = fields.Date('Effective Date', required=True)
    show_until = fields.Date('Show Until', required=True,
                             help='Salary versions dated up to this day show this report on the CTC breakup.')
    full_basic = fields.Monetary('FULL BASIC')
    full_hra = fields.Monetary('FULL HRA')
    full_conveyance = fields.Monetary('FULL CONVEYANCE')
    full_special_allowance = fields.Monetary('FULL SPECIAL ALLOWANCE')
    full_medical_allowance = fields.Monetary('FULL MEDICAL ALLOWANCE')
    full_consultancy_fees = fields.Monetary('FULL CONSULTANCY FEES')
    full_employer_esic = fields.Monetary('FULL EMPLOYER ESIC')
    full_meal_allowance = fields.Monetary('FULL MEAL ALLOWANCE')
    full_leave_travel_allowance = fields.Monetary('FULL LEAVE TRAVEL ALLOWANCE')
    full_children_education_allowance = fields.Monetary('FULL CHILDREN EDUCATION ALLOWANCE')
    full_attire_allowance = fields.Monetary('FULL ATTIRE ALLOWANCE')
    full_book_and_periodicals = fields.Monetary('FULL BOOK AND PERIODICALS')
    full_telephone_charges = fields.Monetary('FULL TELEPHONE CHARGES')
    full_gratuity = fields.Monetary('FULL GRATUITY', help='Monthly gratuity.')
    annual_ctc = fields.Monetary('ANNUAL CTC')
    monthly_ctc = fields.Monetary('MONTHLY CTC')
    annual_variable_pay = fields.Monetary('ANNUAL VARIABLE PAY')
    monthly_gross = fields.Monetary('MONTHLY GROSS')
    pf_base_limit = fields.Monetary('PF BASE LIMIT')
    eligible_for_pf = fields.Boolean('ELIGIBLE FOR PF')
    master_pf_basic = fields.Monetary('MASTER PF BASIC')
    remarks = fields.Text('Remarks')
    monthly_pf_employer = fields.Monetary(
        'PF Employer (Monthly)', compute='_compute_monthly_pf_employer',
        help="The report has no PF column: the rest of its monthly CTC after gross, employer "
             "ESI, gratuity and a twelfth of the variable pay.")

    _unique_employee_date = models.Constraint(
        'unique(employee_code, effective_date)',
        'The CTC report already has a row for this employee and effective date.')

    @api.depends('employee_code')
    def _compute_employee_id(self):
        Employee = self.env['hr.employee'].sudo().with_context(active_test=False)
        for row in self:
            code = (row.employee_code or '').strip()
            row.employee_id = code and Employee.search([('registration_number', '=', code)], limit=1)

    @api.depends('monthly_ctc', 'monthly_gross', 'full_employer_esic', 'full_gratuity', 'annual_variable_pay')
    def _compute_monthly_pf_employer(self):
        for row in self:
            row.monthly_pf_employer = (row.monthly_ctc - row.monthly_gross - row.full_employer_esic
                                       - row.full_gratuity - row.annual_variable_pay / 12.0)

    def _ft_breakup_monthly(self):
        """Monthly amount of each yearly breakup line, as the report has it."""
        self.ensure_one()
        values = {line: self[column] for column, line in REPORT_LINES.items()}
        values.update(dict.fromkeys(REPORT_ZERO_LINES, 0.0))
        return values


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    ft_ctc_report_ids = fields.One2many('ft.greythr.ctc.report', 'employee_id', string='greytHR CTC Report',
                                        groups='hr_payroll.group_hr_payroll_user')
