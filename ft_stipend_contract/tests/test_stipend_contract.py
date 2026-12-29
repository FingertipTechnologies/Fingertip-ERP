from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestStipendContract(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].create({
            'name': 'Stipend Test', 'website': 'https://example.com', 'country_id': cls.env.ref('base.in').id,
            'currency_id': cls.env.ref('base.INR').id})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id],
                                       tracking_disable=True, mail_create_nolog=True))
        cls.type = cls.env.ref('ft_stipend_contract.stipend_structure_type')
        cls.contract_type = cls.env.ref('ft_stipend_contract.contract_structure_type')
        cls.monthly_type = cls.env.ref('ft_greythr_migration.greythr_structure_type')
        cls.trainee = cls._employee('Trainee', 'ftp_employee_leave_accrual.contract_type_trainee', 10000, cls.type)
        cls.consultant = cls._employee('Consultant', 'ftp_employee_leave_accrual.contract_type_consultant', 22000,
                                       cls.contract_type)

    @classmethod
    def _employee(cls, name, contract_type, wage, structure_type):
        return cls.env['hr.employee'].create({
            'name': name, 'company_id': cls.company.id, 'date_version': '2026-11-01',
            'contract_date_start': '2026-11-01', 'contract_type_id': cls.env.ref(contract_type).id,
            'structure_type_id': structure_type.id, 'wage': wage, 'l10n_in_basic_salary_amount': wage})

    def _slip(self, employee, unpaid=0, structure=None):
        lines = [('hr_work_entry.work_entry_type_attendance', 21 - unpaid)]
        if unpaid:
            lines.append(('hr_work_entry.work_entry_type_unpaid_leave', unpaid))
        slip = self.env['hr.payslip'].create({
            'name': 'Stipend Test', 'employee_id': employee.id, 'version_id': employee.version_id.id,
            'date_from': '2026-11-01', 'date_to': '2026-11-30',
            'struct_id': (structure or employee.version_id.structure_type_id.default_struct_id).id,
            'worked_days_line_ids': [Command.create({
                'work_entry_type_id': self.env.ref(xmlid).id, 'number_of_days': days,
                'number_of_hours': days * 8}) for xmlid, days in lines]})
        slip.compute_sheet()
        return slip

    def _totals(self, slip):
        return {line.code: line.total for line in slip.line_ids if line.total}

    def test_stipend_has_no_deduction(self):
        totals = self._totals(self._slip(self.trainee))
        self.assertEqual((totals['BASIC'], totals['NET']), (10000, 10000))
        self.assertNotIn('TDS', totals)

    def test_unpaid_day_is_a_calendar_day(self):
        self.assertEqual(self._totals(self._slip(self.trainee, unpaid=1))['NET'], 9667)

    def test_consultant_pays_194j(self):
        totals = self._totals(self._slip(self.consultant))
        self.assertEqual((totals['BASIC'], totals['TDS'], totals['NET']), (22000, -2200, 19800))

    def test_salary_edit_keeps_the_structure(self):
        self.assertEqual(self.trainee.version_id.structure_type_id, self.type)
        self.trainee.version_id.write({'wage': 12000, 'l10n_in_basic_salary_amount': 12000})
        self.assertEqual(self.trainee.version_id.structure_type_id, self.type)
        self.assertEqual(self._totals(self._slip(self.trainee))['NET'], 12000)
        self.consultant.version_id.write({'wage': 25000, 'l10n_in_basic_salary_amount': 25000})
        self.assertEqual(self.consultant.version_id.structure_type_id, self.contract_type)

    def test_payslips_hidden_from_the_employee(self):
        monthly = self.monthly_type.default_struct_id
        portal, pms = self.env['ft.portal.payslips'], self.env['ft.pms.api'].sudo()
        for employee in (self.trainee, self.consultant):
            slips = self._slip(employee) + self._slip(employee, structure=monthly)
            slips.write({'state': 'paid', 'ft_pms_released': True})
            self.assertFalse(portal._slips(employee))
            self.assertFalse(pms._payslips(employee))
            self.assertFalse(any(slip._check_send_payslip_mail() for slip in slips))

    def test_other_payslips_still_visible(self):
        employee = self._employee('Permanent', 'hr.contract_type_full_time', 30000, self.monthly_type)
        slip = self._slip(employee, structure=self.monthly_type.default_struct_id)
        slip.write({'state': 'paid', 'ft_pms_released': True})
        self.assertEqual(self.env['ft.portal.payslips']._slips(employee), slip)
        self.assertEqual(self.env['ft.pms.api'].sudo()._payslips(employee), slip)
        self.assertTrue(slip._check_send_payslip_mail())
