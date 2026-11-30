from datetime import date

from odoo import Command
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.ft_portal_payslips.models.portal_payslips import inr


@tagged('post_install', '-at_install')
class PortalPayslipsCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.history = cls.env.ref('ft_greythr_migration.greythr_history_structure')

        def person(login):
            user = new_test_user(cls.env, login=login, groups='base.group_portal', password=login + '-pass1234')
            employee = cls.env['hr.employee'].sudo().with_context(ft_salary_sync=True).create({
                'name': login.title(), 'user_id': user.id, 'company_id': cls.company.id,
                'registration_number': 'FT9' + str(len(login)).zfill(3) + login[:2].upper(),
                'date_version': '2026-04-01', 'contract_date_start': '2026-04-01', 'wage': 30000})
            return user, employee

        cls.user, cls.employee = person('payee')
        cls.other_user, cls.other = person('someoneelse')

        def slip(employee, month, state='paid', lop=0.0, basic=15000, hra=6000, spl=9000, pf=1800, pt=200, nta=0):
            days = 30 if month in (4, 6, 9, 11) else 31
            inputs = {'days': days, 'lop': lop, 'effective': days - lop, 'basic': basic, 'hra': hra, 'spl': spl,
                      'pf': pf, 'pt': pt, 'nta': nta}
            s = cls.env['hr.payslip'].create({
                'name': 'Slip', 'employee_id': employee.id, 'struct_id': cls.history.id,
                'date_from': date(2026, month, 1), 'date_to': date(2026, month, days),
                'input_line_ids': [Command.create({
                    'input_type_id': cls.env.ref('ft_greythr_migration.input_type_hist_' + key).id, 'amount': amount})
                    for key, amount in inputs.items() if amount]})
            s.compute_sheet()
            if state == 'paid':
                s.write({'state': 'paid', 'paid_date': date(2026, month, days)})
            elif state == 'validated':
                s.write({'state': 'validated'})
            return s

        cls.april = slip(cls.employee, 4)
        cls.may = slip(cls.employee, 5, lop=1.5, basic=14274, hra=5710, spl=8564)
        cls.june_confirmed = slip(cls.employee, 6, state='validated')
        cls.july_draft = slip(cls.employee, 7, state='draft')
        cls.others = slip(cls.other, 4, basic=40000, hra=16000, spl=24000)

    def service(self):
        return self.env['ft.portal.payslips'].sudo()


@tagged('post_install', '-at_install')
class TestPortalPayslips(PortalPayslipsCase):

    def test_only_own_paid_payslips(self):
        slips = self.service()._slips(self.employee)
        self.assertEqual(slips, self.may | self.april, 'paid only, newest first; not confirmed or draft')
        self.assertFalse(self.service()._slip(self.employee, self.others.id), "another employee's payslip")
        self.assertFalse(self.service()._slip(self.employee, self.june_confirmed.id), 'not paid yet')
        self.assertFalse(self.service()._slips(self.env['hr.employee']))

    def test_page_values(self):
        values = self.service()._page_values(self.employee)
        current = values['ft_current']
        self.assertEqual(current['id'], self.may.id, 'the latest paid month opens first')
        self.assertEqual((current['days'], current['lop'], current['paid_days']), (31, 1.5, 29.5))
        self.assertEqual(current['gross'], 14274 + 5710 + 8564)
        self.assertEqual(current['net'], 14274 + 5710 + 8564 - 1800 - 200)
        self.assertEqual(current['deducted'], 2000)
        self.assertEqual(dict(current['deductions'])['Professional Tax'], 200)
        self.assertEqual([m['short'] for m in values['ft_months']], ['May 26', 'Apr 26'])
        self.assertEqual(values['ft_year_label'], '2026–27')
        self.assertEqual(values['ft_ytd']['pf'], 3600)
        self.assertEqual(values['ft_ytd']['net'], 28000 + current['net'])

    def test_pick_a_month(self):
        values = self.service()._page_values(self.employee, slip_id=self.april.id)
        self.assertEqual(values['ft_current']['id'], self.april.id)
        self.assertEqual(values['ft_ytd']['net'], 28000, 'year to date stops at the month picked')
        values = self.service()._page_values(self.employee, slip_id=self.others.id)
        self.assertEqual(values['ft_current']['id'], self.may.id, "someone else's id falls back to your latest")

    def test_indian_grouping(self):
        self.assertEqual([inr(v) for v in (983, 44496, 341112, 2579001, 0, -1500.4)],
                         ['₹983', '₹44,496', '₹3,41,112', '₹25,79,001', '₹0', '-₹1,500'])

    def test_no_payslips(self):
        values = self.service()._page_values(self.env['hr.employee'].create({'name': 'New Joiner'}))
        self.assertFalse(values['ft_months'])
        self.assertFalse(values['ft_current'])


@tagged('post_install', '-at_install')
class TestPortalPayslipPages(HttpCase, PortalPayslipsCase):

    def test_page_and_pdf(self):
        self.authenticate('payee', 'payee-pass1234')
        page = self.url_open('/my/payslips')
        self.assertEqual(page.status_code, 200)
        for text in ('Pay<em>slips</em>', 'May 2026', '₹28,000', 'Download PDF', 'Your months', 'Provident fund', 'Take-home pay'):
            self.assertIn(text, page.text)
        self.assertNotIn('Coming soon', page.text)
        self.assertIn('href="/my/payslips"', self.url_open('/my/time-off').text, 'the bar links to Payslips')
        pdf = self.url_open('/my/payslips/%s/pdf' % self.may.id)
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf.headers['Content-Type'], 'application/pdf')
        self.assertIn('Payslip - May 2026.pdf', pdf.headers['Content-Disposition'])
        self.assertEqual(self.url_open('/my/payslips/%s/pdf' % self.others.id).status_code, 404)
        self.assertEqual(self.url_open('/my/payslips/%s/pdf' % self.june_confirmed.id).status_code, 404)

    def test_theme_saved_on_the_login(self):
        self.authenticate('payee', 'payee-pass1234')
        self.assertIn('data-ft-theme="auto"', self.url_open('/my/payslips').text)
        self.make_jsonrpc_request('/my/portal-theme', {'theme': 'dark'})
        self.assertEqual(self.user.ft_portal_theme, 'dark')
        self.assertIn('data-ft-theme="dark"', self.url_open('/my/payslips').text)
        self.assertIn('data-ft-theme="dark"', self.url_open('/my/time-off').text, 'the whole portal follows')
