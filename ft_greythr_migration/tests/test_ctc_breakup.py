from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestCtcBreakup(TransactionCase):
    """Annual CTC breakup, checked against the Fingertip CTC sheet for FT0174."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].create({
            'name': 'CTC Breakup Test', 'country_id': cls.env.ref('base.in').id,
            'currency_id': cls.env.ref('base.INR').id,
        })
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id],
            tracking_disable=True, mail_create_nosubscribe=True, mail_create_nolog=True,
            ft_salary_sync=True))  # version built the standard way, no Payroll tab revision
        cls.employee = cls.env['hr.employee'].create({
            'name': 'CTC Sheet Employee', 'company_id': cls.company.id,
            'date_version': '2026-04-01', 'contract_date_start': '2026-04-01',
            'wage': 59274,
        })
        # The monthly column of the reference sheet.
        cls.version = cls.employee.version_id
        cls.version.write({
            'l10n_in_basic_salary_amount': 29637,
            'l10n_in_hra': 11855,
            'l10n_in_meal_voucher_amount': 1100,
            'l10n_in_leave_travel_allowance': 1000,
            'l10n_in_fixed_allowance': 15682,
            'l10n_in_standard_allowance': 0,
            'l10n_in_performance_bonus': 0,
            'l10n_in_phone_subscription': 0,
            'l10n_in_internet_subscription': 0,
            'l10n_in_company_transport': 0,
            'l10n_in_gratuity': 1426,
            'l10n_in_pf_employee_amount': 1800,
            'l10n_in_pf_employer_amount': 1800,
        })

    def test_yearly_is_twelve_times_monthly(self):
        v = self.version
        self.assertAlmostEqual(v.ft_annual_basic, 29637 * 12, places=2)     # 3,55,644
        self.assertAlmostEqual(v.ft_annual_hra, 11855 * 12, places=2)       # 1,42,260
        self.assertAlmostEqual(v.ft_annual_meal, 1100 * 12, places=2)       #   13,200
        self.assertAlmostEqual(v.ft_annual_lta, 1000 * 12, places=2)        #   12,000
        self.assertAlmostEqual(v.ft_annual_fixed_allowance, 15682 * 12, places=2)

    def test_gross_total_reconciles_with_the_lines_above_it(self):
        """Gross Total must equal the sum of the components printed above it."""
        v = self.version
        components = sum([
            v.ft_annual_basic, v.ft_annual_hra, v.ft_annual_standard_allowance,
            v.ft_annual_performance_bonus, v.ft_annual_lta, v.ft_annual_fixed_allowance,
            v.ft_annual_meal, v.ft_annual_phone, v.ft_annual_internet,
            v.ft_annual_transport])
        self.assertAlmostEqual(v.ft_annual_gross, components, places=2)
        self.assertAlmostEqual(v.ft_annual_gross, 59274 * 12, places=2)     # 7,11,288

    def test_total_ctc_is_gross_plus_employer_cost(self):
        v = self.version
        expected = (59274 + 1800 + 1426) * 12       # gross + PF employer + gratuity
        self.assertAlmostEqual(v.ft_annual_ctc, expected, places=2)
        self.assertAlmostEqual(v.ft_monthly_ctc, 59274 + 1800 + 1426, places=2)

    def test_variable_pay_adds_to_yearly_and_monthly_ctc(self):
        """Both CTC columns carry the variable pay: yearly in full, monthly as a twelfth."""
        v = self.version
        self.assertAlmostEqual(v.ft_monthly_variable_pay, 0, places=2)
        before_annual, before_monthly = v.ft_annual_ctc, v.ft_monthly_ctc
        v.ft_annual_variable_pay = 64000
        # Shown in whole rupees: 64,000 / 12 = 5,333.33 -> 5,333.
        self.assertAlmostEqual(v.ft_monthly_variable_pay, 5333, places=2)
        self.assertAlmostEqual(v.ft_annual_ctc, before_annual + 64000, places=2)
        self.assertAlmostEqual(v.ft_monthly_ctc, before_monthly + 5333, places=2)
        # Each total is rounded on its own, so twelve months may differ from the
        # yearly figure by a few rupees.
        self.assertAlmostEqual(v.ft_monthly_ctc * 12, v.ft_annual_ctc, delta=6)

    def test_variable_pay_stays_out_of_fixed_breakup_and_deductions(self):
        """Only the CTC totals move; fixed pay, gross, deductions and net do not."""
        v = self.version
        untouched = ['ft_annual_gross', 'l10n_in_gross_salary', 'ft_annual_basic',
                     'ft_annual_hra', 'ft_annual_meal', 'ft_annual_lta',
                     'ft_annual_fixed_allowance', 'ft_monthly_total_deductions',
                     'ft_annual_total_deductions', 'ft_monthly_net_payable',
                     'ft_annual_net_payable', 'ft_monthly_professional_tax']
        before = {name: v[name] for name in untouched}
        v.ft_annual_variable_pay = 64000
        for name in untouched:
            self.assertAlmostEqual(v[name], before[name], places=2, msg=name)
        self.assertAlmostEqual(v.ft_annual_gross, 59274 * 12, places=2)
        self.assertAlmostEqual(v.ft_monthly_net_payable, 59274 - 1800, places=2)

    def test_deductions_and_net(self):
        v = self.version
        self.assertAlmostEqual(v.ft_annual_pf_employee, 1800 * 12, places=2)
        self.assertAlmostEqual(v.ft_monthly_total_deductions, 1800, places=2)
        self.assertAlmostEqual(v.ft_annual_total_deductions, 1800 * 12, places=2)
        self.assertAlmostEqual(v.ft_monthly_net_payable, 59274 - 1800, places=2)
        self.assertAlmostEqual(v.ft_annual_net_payable, (59274 - 1800) * 12, places=2)

    def test_professional_tax_zero_when_not_configured(self):
        self.assertFalse(self.version.l10n_in_pt)
        self.assertAlmostEqual(self.version.ft_monthly_professional_tax, 0, places=2)
        self.assertAlmostEqual(self.version.ft_annual_professional_tax, 0, places=2)

    def test_readable_from_the_employee(self):
        """The delegated fields must resolve, not raise, from hr.employee."""
        self.assertAlmostEqual(
            self.employee.ft_annual_ctc, self.version.ft_annual_ctc, places=2)
        self.assertAlmostEqual(
            self.employee.ft_annual_gross, self.version.ft_annual_gross, places=2)
        self.assertAlmostEqual(
            self.employee.ft_annual_basic, self.version.ft_annual_basic, places=2)
        self.version.ft_annual_variable_pay = 64000
        self.assertAlmostEqual(
            self.employee.ft_monthly_variable_pay, 5333, places=2)   # 64,000 / 12, whole rupees
        self.assertAlmostEqual(
            self.employee.ft_monthly_ctc, self.version.ft_monthly_ctc, places=2)

    def test_yearly_figures_from_the_greythr_sheet(self):
        # Basavaraju's row: greytHR works yearly first and rounds once, so these
        # are not twelve times the monthly 18,488 / 601 / 445.
        employee = self.env['hr.employee'].create({
            'name': 'Sheet Figures', 'company_id': self.company.id,
            'date_version': '2026-04-01', 'contract_date_start': '2026-04-01', 'wage': 18488,
        })
        ctc = self.env['ft.greythr.ctc'].create({
            'employee_id': employee.id, 'effective_date': '2026-04-01',
            'full_basic': 9244, 'full_hra': 3698, 'full_special_allowance': 5546,
            'full_gratuity': 445, 'full_employer_esic': 601, 'monthly_gross': 18488,
            'monthly_ctc': 26667, 'annual_ctc': 320000, 'annual_variable_pay': 64000,
            'eligible_for_pf': True, 'master_pf_basic': 15000, 'pf_base_limit': 15000,
            'payroll_pf_mode': 'capped',
        })
        ctc.action_apply_to_payroll()
        v = employee.version_id
        # Without the sheet's yearly figures: twelve times monthly.
        self.assertEqual(v.ft_annual_fixed_pay, 18488 * 12)
        self.assertEqual(v.ft_annual_gratuity, 445 * 12)
        ctc.write({'annual_fixed_pay': 221855, 'annual_pf_employer': 21600,
                   'annual_esic_employer': 7210, 'annual_gratuity': 5336})
        self.assertEqual(v.ft_annual_fixed_pay, 221855)
        self.assertEqual(v.ft_annual_esic_employer, 7210)
        self.assertEqual(v.ft_annual_gratuity, 5336)
        self.assertEqual(v.ft_annual_ctc, 320000)
        self.assertEqual(v.ft_monthly_ctc, 26667)
        # The breakup still adds up to its own Gross Total.
        self.assertEqual(v.ft_annual_gross, 18488 * 12)
        self.assertEqual(employee.ft_annual_fixed_pay, 221855)


@tagged('post_install', '-at_install')
class TestCtcBreakupWholeRupees(TransactionCase):
    """A wage with paise must not show Total CTC 4,00,000.08 (HR, 30-Nov-2026)."""

    def test_totals_are_whole_rupees(self):
        company = self.env['res.company'].create({'name': 'Round CTC', 'country_id': self.env.ref('base.in').id,
                                                  'currency_id': self.env.ref('base.INR').id})
        env = self.env(context=dict(self.env.context, allowed_company_ids=[company.id], ft_salary_sync=True))
        employee = env['hr.employee'].create({'name': 'Paise Wage', 'company_id': company.id, 'date_version': '2026-11-01',
                                              'contract_date_start': '2026-11-01', 'wage': 29621.34})
        v = employee.version_id
        v.write({'l10n_in_basic_salary_amount': 14810.67, 'l10n_in_hra': 7405.33, 'l10n_in_gratuity': 712,
                 'l10n_in_pf_employer_amount': 3000, 'l10n_in_pf_employee_amount': 3000})
        self.assertEqual(v.ft_annual_ctc, 400000)            # 4,00,000.08 before
        self.assertEqual(v.ft_monthly_ctc, 33333)            # 33,333.34 before
        self.assertEqual(v.ft_monthly_fixed_pay, 29621)
        self.assertEqual(v.ft_annual_fixed_pay, 355456)
        for name in ('ft_annual_basic', 'ft_annual_hra', 'ft_annual_gross', 'ft_annual_net_payable', 'ft_monthly_net_payable'):
            self.assertEqual(v[name], round(v[name]), name)

    def test_total_ctc_is_the_salary_record_ctc(self):
        """A record of CTC 33,333.33 a month = 3,99,999.96 a year on a whole-rupee gross shows
        the record's 4,00,000, not the 3,99,996 the lines add up to."""
        company = self.env['res.company'].create({'name': 'Record CTC', 'country_id': self.env.ref('base.in').id,
                                                  'currency_id': self.env.ref('base.INR').id})
        env = self.env(context=dict(self.env.context, allowed_company_ids=[company.id], tracking_disable=True))
        employee = env['hr.employee'].create({'name': 'Offer 4 LPA', 'company_id': company.id, 'date_version': '2026-11-01',
                                              'contract_date_start': '2026-11-01', 'wage': 1})
        record = env['ft.greythr.ctc'].create({
            'employee_id': employee.id, 'effective_date': '2026-11-01',
            'full_basic': 14811, 'full_hra': 5924, 'full_special_allowance': 8886, 'full_gratuity': 712,
            'monthly_gross': 29621, 'monthly_ctc': 33333.33, 'annual_ctc': 399999.96,
            'eligible_for_pf': True, 'payroll_pf_mode': 'capped', 'master_pf_basic': 14811, 'pf_base_limit': 15000})
        record.action_apply_to_payroll()
        v = employee.version_id
        self.assertEqual(v.wage, 29621)
        self.assertEqual(v.ft_annual_ctc, 400000)
        self.assertEqual(v.ft_monthly_ctc, 33333)
        lines = v.ft_annual_fixed_pay + v.ft_annual_pf_employer + v.ft_annual_esic_employer + v.ft_annual_gratuity
        self.assertAlmostEqual(lines, 399996, delta=1)          # the lines themselves are unchanged


class TestCtcBreakupFromGreythrReport(TransactionCase):
    """The Annual CTC Breakup shows greytHR's CTC Breakup Report (the offer: PF 1,800 on the old
    15,000 base, gross 600 higher) while the salary pays what greytHR paid (PF 3,000). Deductions
    stay what is deducted; salaries dated after the report's Show Until show Odoo's own breakup.
    Figures are made up."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env['res.company'].create({'name': 'CTC Report', 'country_id': cls.env.ref('base.in').id,
                                                 'currency_id': cls.env.ref('base.INR').id})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[company.id], tracking_disable=True))
        cls.employee = cls.env['hr.employee'].create({
            'name': 'Report Employee', 'company_id': company.id, 'registration_number': 'TST001',
            'date_version': '2026-11-01', 'contract_date_start': '2026-11-01', 'wage': 1})
        paid = cls.env['ft.greythr.ctc'].create({
            'employee_id': cls.employee.id, 'effective_date': '2026-11-01',
            'full_basic': 50000, 'full_hra': 20000, 'full_special_allowance': 28000,
            'full_children_education_allowance': 1000, 'full_meal_allowance': 2000,
            'monthly_gross': 101000, 'monthly_ctc': 104000, 'annual_ctc': 1248000,
            'eligible_for_pf': True, 'payroll_pf_mode': 'capped', 'master_pf_basic': 50000, 'pf_base_limit': 15000})
        paid.action_apply_to_payroll()
        cls.report = cls.env['ft.greythr.ctc.report'].create({
            'employee_code': 'TST001', 'effective_date': '2026-04-01', 'show_until': '2026-11-30',
            'full_basic': 50300, 'full_hra': 20120, 'full_special_allowance': 28180,
            'full_children_education_allowance': 1000, 'full_meal_allowance': 2000,
            'monthly_gross': 101599.7, 'monthly_ctc': 103399.7, 'annual_ctc': 1240796,
            'pf_base_limit': 15000, 'eligible_for_pf': True, 'master_pf_basic': 50300})
        cls.version = cls.employee.version_id

    def test_report_row_finds_the_employee_by_code(self):
        self.assertEqual(self.report.employee_id, self.employee)
        self.assertAlmostEqual(self.report.monthly_pf_employer, 1800, places=2)

    def test_breakup_shows_the_report(self):
        v = self.version
        self.assertEqual((v.ft_annual_basic, v.ft_annual_hra, v.ft_annual_fixed_allowance), (603600, 241440, 338160))
        self.assertEqual((v.ft_annual_children_education, v.ft_annual_meal, v.ft_annual_lta), (12000, 24000, 0))
        self.assertEqual(v.ft_annual_gross, 1219196)            # 1,01,599.70 x 12
        self.assertEqual(v.ft_annual_fixed_pay, 1219196)
        self.assertEqual(v.ft_monthly_fixed_pay, 101600)
        self.assertEqual(v.ft_annual_pf_employer, 21600)
        self.assertEqual(v.ft_annual_gratuity, 0)
        self.assertEqual(v.ft_annual_ctc, 1240796)
        self.assertEqual(v.ft_monthly_ctc, 103400)
        self.assertEqual(v.ft_annual_fixed_pay + v.ft_annual_pf_employer + v.ft_annual_esic_employer
                         + v.ft_annual_gratuity + v.ft_annual_variable_pay, v.ft_annual_ctc)

    def test_deductions_are_what_is_deducted(self):
        v = self.version
        self.assertEqual(v.l10n_in_pf_employee_amount, 3000)
        self.assertEqual(v.ft_annual_pf_employee, 36000)
        self.assertEqual(v.ft_monthly_net_payable, 101000 - v.ft_monthly_total_deductions)

    def test_payslip_keeps_paying_the_salary(self):
        slip = self.env['hr.payslip'].create({
            'name': 'November', 'employee_id': self.employee.id, 'date_from': '2026-11-01', 'date_to': '2026-11-30',
            'struct_id': self.env.ref('ft_greythr_migration.greythr_structure').id})
        slip.compute_sheet()
        lines = {line.code: line.total for line in slip.line_ids}
        self.assertEqual((lines['BASIC'], lines['GROSS'], lines['PF']), (50000, 101000, -3000))

    def test_excel_monthly_column_follows_the_report(self):
        rows = {label: (yearly, monthly) for kind, label, yearly, monthly in self.employee._ft_ctc_breakup_rows()}
        self.assertEqual(rows['Basic Salary'], (603600, 50300))
        self.assertEqual(rows['PF-Employer contribution'], (21600, 1800))
        self.assertEqual(rows['Total CTC'], (1240796, 103400))
        self.assertEqual(rows['PF-Employee'][1], 3000)

    def test_salary_after_show_until_shows_odoo_breakup(self):
        december = self.version.copy({'date_version': '2026-12-01'})
        december.write({'wage': 105000, 'l10n_in_fixed_allowance': 32000})
        self.assertFalse(december._ft_ctc_report())
        self.assertEqual(december.ft_annual_basic, 600000)
        self.assertEqual(december.ft_monthly_fixed_pay, 105000)
        self.assertEqual(self.version.ft_annual_basic, 603600)     # November still shows the report
