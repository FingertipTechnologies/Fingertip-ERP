import base64
import json
from datetime import date, datetime, timedelta
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import HttpCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestPmsApi(HttpCase):

    def setUp(self):
        super().setUp()
        self.token = self.api_key('pms_api', 'base.group_user,ft_pms_integration.group_pms_api')
        self.company = self.env.company
        self.env['hr.employee'].search([('registration_number', 'in', ('T1', 'M1'))]).registration_number = False

    def api_key(self, login, groups):
        user = new_test_user(self.env, login, groups=groups)
        return self.env['res.users.apikeys'].with_user(user)._generate(None, 'PMS', datetime.now() + timedelta(days=30))

    def call(self, action, expect=200, token=None, **payload):
        payload.setdefault('company', self.company.name)
        res = self.url_open('/api/v1/pms/' + action, data=json.dumps(payload),
                            headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + (self.token if token is None else token)})
        self.assertEqual(res.status_code, expect, res.text[:400])
        self.env.invalidate_all()
        return res.json() if 'json' in res.headers['Content-Type'] else res.content

    def onboard(self):
        self.call('employee_upsert', employee_code='M1', name='Mgr')
        out = self.call('employee_upsert', employee_code='T1', name='Emp', work_email='emp.t1@example.com',
                        joining_date='2026-01-05', department='PMS Test', manager_code='M1')
        return self.env['hr.employee'].browse(out['erp_employee_id'])

    def test_auth(self):
        self.call('leave_info', expect=401, token='bad', employee_code='T1')
        self.call('leave_info', expect=401, token='', employee_code='T1')
        other = self.api_key('no_pms_api', 'base.group_user')
        self.call('leave_info', expect=401, token=other, employee_code='T1')
        self.call('leave_info', expect=422, employee_code='T1')  # accepted; no such employee
        self.env['res.users.apikeys'].search([('user_id.login', '=', 'pms_api')]).sudo().unlink()
        self.call('leave_info', expect=401, employee_code='T1')

    def test_employee(self):
        employee = self.onboard()
        again = self.onboard()
        self.assertEqual(employee, again)
        self.assertEqual(employee.parent_id.name, 'Mgr')
        with self.assertRaises(UserError):
            employee.action_ft_pms_ready()
        employee.contract_date_start = date(2026, 1, 5)
        employee.action_ft_pms_ready()
        self.assertEqual(self.call('employee_upsert', employee_code='T1', name='Emp')['hr_status'], 'ready')
        self.call('employee_upsert', expect=409, employee_code='T2', name='X', work_email='emp.t1@example.com')

    def test_employee_details(self):
        employee = self.onboard()
        self.env['hr.employee'].create({'name': 'Holder', 'l10n_in_pan': 'ZZZPZ9999Z'})
        details = {
            'job': 'PMS Job', 'job_title': 'PMS Title', 'mobile_phone': '+91 90000 00001', 'work_phone': '044 1', 'birthday': '1990-02-03',
            'sex': 'female', 'marital': 'nonsense', 'private_email': 'p@example.com', 'private_country': 'IN', 'private_state': 'TN',
            'pan': 'zzzpz9999z', 'uan': '1009 9999 9991', 'coach_code': 'M1', 'children': 2}
        out = self.call('employee_upsert', employee_code='T1', name='Emp', department='PMS Other', details=details)
        self.assertEqual(len(out['skipped']), 2, 'unknown marital status, PAN of somebody else')
        self.assertEqual((employee.job_id.name, employee.job_title, employee.department_id.name), ('PMS Job', 'PMS Title', 'PMS Other'))
        self.assertEqual((employee.mobile_phone, employee.work_phone, employee.private_email), ('+91 90000 00001', '044 1', 'p@example.com'))
        self.assertEqual((employee.birthday, employee.sex, employee.children), (date(1990, 2, 3), 'female', 2))
        self.assertEqual((employee.private_state_id.code, employee.l10n_in_uan, employee.coach_id.name), ('TN', '100999999991', 'Mgr'))
        self.assertFalse(employee.l10n_in_pan)
        # a change follows; an empty value erases nothing
        self.call('employee_upsert', employee_code='T1', name='Emp', details={'job': 'pms job', 'mobile_phone': '2', 'private_email': ''})
        self.assertEqual((employee.mobile_phone, employee.private_email, employee.job_id.name), ('2', 'p@example.com', 'PMS Job'))

    def test_employee_bank(self):
        employee = self.onboard()
        ifsc = 'ZZZB0009991'
        details = {'bank_account': '9990 0011 1222', 'bank_ifsc': ifsc.lower(), 'bank_name': 'Test Bank'}

        def send(code='T1', **changes):
            return self.call('employee_upsert', employee_code=code, name='Emp', details={**details, **changes})['skipped']
        self.assertEqual(len(send(bank_ifsc='WRONG')), 1)
        self.assertEqual(len(send(bank_account='12')), 1)
        self.assertFalse(employee.bank_account_ids)
        self.assertEqual(send(), [])
        account = employee.primary_bank_account_id
        self.assertEqual((account.acc_number, account.partner_id, account.bank_id.name),
                         ('999000111222', employee.work_contact_id, 'Test Bank'))
        self.assertEqual(account.bank_id['ifsc_code' if 'ifsc_code' in account.bank_id._fields else 'bic'], ifsc)
        self.assertFalse(account.allow_out_payment, 'somebody in the ERP allows payments')
        # the same again, or without bank details, changes nothing
        account.allow_out_payment = True
        self.assertEqual(send(), [])
        self.assertEqual(send(bank_account='0999000111222'), [], 'only a leading zero differs')
        self.assertEqual(send(bank_account=''), [])
        # another account or IFSC in PMS never replaces the one in the ERP
        self.assertEqual(len(send(bank_account='999000111333')), 1)
        self.assertEqual(len(send(bank_ifsc='ZZZB0009992')), 1)
        self.assertEqual(employee.bank_account_ids, account)
        self.assertTrue(account.allow_out_payment)
        # nor is somebody else's account taken; a new branch is named like the bank's others
        self.assertEqual(len(send(code='M1')), 1)
        self.assertEqual(send(code='M1', bank_account='999000111444', bank_ifsc='ZZZB0009993', bank_name='Mgr'), [])
        self.assertEqual(employee.parent_id.primary_bank_account_id.bank_id.name, 'Test Bank')

    def test_lookup(self):
        employee = self.onboard()
        rows = [{'key': 1, 'email': 'EMP.T1@example.com '}, {'key': 2, 'code': 'T1'}, {'key': 3, 'name': ' emp', 'email': 'x@y.z'}, {'key': 4}]
        out = self.call('employee_lookup', employees=rows)['employees']
        self.assertEqual([(r['employee_code'], r['suggestion']) for r in out], [('T1', ''), ('T1', ''), ('', 'T1'), ('', '')])
        self.assertEqual(out[0]['erp_employee_id'], employee.id)
        self.call('employee_lookup', employees=[{'key': 1, 'code': 'T1', 'pms_employee_id': 4321}])
        self.assertEqual(employee.ft_pms_employee_id, 4321)
        employee.ft_joining_date = False
        for sent in ('2026-01-05', '2026-02-06'):  # only fills an empty date
            self.call('employee_lookup', employees=[{'key': 1, 'code': 'T1', 'joining_date': sent}])
            self.assertEqual(employee.ft_joining_date, date(2026, 1, 5))
        self.call('employee_upsert', employee_code='T1', name='Emp', pms_employee_id=4322)
        self.assertEqual(employee.ft_pms_employee_id, 4322)

    def test_leave(self):
        employee = self.onboard()
        half = self.env['hr.leave.type'].create({'name': 'Half', 'request_unit': 'half_day', 'requires_allocation': False,
                                                 'leave_validation_type': 'manager', 'company_id': self.company.id, 'ft_portal_visible': True})
        monday = date.today() + timedelta(days=14 - date.today().weekday())
        args = dict(employee_code='T1', ref='r1', type_id=half.id, date_from=str(monday), date_to=str(monday),
                    from_period='am', to_period='am')
        out = self.call('leave_apply', **args)
        self.assertEqual((out['duration'], out['state']), (0.5, 'confirm'))
        self.assertEqual(self.call('leave_apply', **args)['erp_leave_id'], out['erp_leave_id'], 'retry')
        self.call('leave_apply', expect=422, **dict(args, ref='r2'))  # overlap
        files = lambda *names: [{'name': n, 'data': base64.b64encode(b'%PDF-1.4 x').decode()} for n in names]
        thursday = str(monday + timedelta(days=3))
        doc = dict(args, ref='rdoc', date_from=thursday, date_to=thursday)
        for bad in (files('a.html'), files('noext'), files(*['a.pdf'] * 6), [{'name': 'a.pdf', 'data': '***'}]):
            self.call('leave_apply', expect=400 if bad[0]['data'] == '***' else 422, **dict(doc, documents=bad))
        for _retry in range(2):
            kept = self.call('leave_apply', **dict(doc, documents=files('a.pdf', 'b.JPG')))['erp_leave_id']
        attached = self.env['hr.leave'].browse(kept).attachment_ids
        self.assertEqual(sorted(attached.mapped(lambda a: (a.name, a.mimetype))), [('a.pdf', 'application/pdf'), ('b.JPG', 'image/jpeg')])
        self.assertEqual(attached[0].raw, b'%PDF-1.4 x')
        self.call('leave_cancel', employee_code='T1', ref='rdoc')
        self.call('leave_decide', expect=403, employee_code='T1', ref='r1', approver_code='T1', decision='approve')
        hr = dict(employee_code='T1', ref='r1', role='hr', approver_name='HR Person', decision='approve')
        leave = self.env['hr.leave'].browse(out['erp_leave_id'])
        self.assertEqual((leave.request_date_from_period, leave.request_date_to_period), ('am', 'am'), 'forenoon')
        for _retry in range(2):  # the manager alone is enough
            ok = self.call('leave_decide', employee_code='T1', ref='r1', approver_code='M1', decision='approve')
            self.assertEqual(ok['state'], 'validate')
        self.assertEqual(self.call('leave_decide', **hr)['state'], 'validate')
        self.assertEqual(leave.first_approver_id.registration_number, 'M1')
        friday = monday + timedelta(days=4)
        pm = dict(args, ref='rhr', date_from=str(friday), date_to=str(friday), from_period='pm', to_period='pm')
        pm_leave = self.env['hr.leave'].browse(self.call('leave_apply', **pm)['erp_leave_id'])
        self.assertEqual((pm_leave.request_date_from_period, pm_leave.request_date_to_period), ('pm', 'pm'), 'afternoon')
        self.assertEqual(self.call('leave_decide', **dict(hr, ref='rhr'))['state'], 'validate', 'HR alone is enough')
        self.call('leave_cancel', employee_code='T1', ref='rhr')
        amended = self.call('leave_amend', **dict(args, to_period='pm'))
        self.assertEqual((amended['duration'], amended['state']), (1, 'confirm'))
        self.assertEqual(self.call('leave_cancel', employee_code='T1', ref='r1')['state'], 'cancel')
        full = self.env['hr.leave.type'].create({'name': 'Full', 'request_unit': 'day', 'requires_allocation': True, 'ft_portal_visible': True,
                                                 'company_id': self.company.id})
        self.call('leave_apply', expect=422, **dict(args, ref='r3', type_id=full.id))  # half day refused
        self.call('leave_apply', expect=422, **dict(args, ref='r4', type_id=full.id, to_period='pm'))  # no balance
        offered = lambda: [t['id'] for t in self.call('leave_info', employee_code='T1')['types']]
        self.assertNotIn(full.id, offered(), 'not granted to this employee')
        hidden = self.env['hr.leave.type'].create({'name': 'Hidden', 'request_unit': 'day', 'requires_allocation': False,
                                                   'company_id': self.company.id})
        self.assertNotIn(hidden.id, offered())
        self.call('leave_apply', expect=422, **dict(args, ref='r6', type_id=hidden.id, to_period='pm'))
        self.env['hr.leave.allocation'].create({'name': 'a', 'employee_id': employee.id, 'holiday_status_id': full.id,
                                                'number_of_days': 5, 'date_from': date(2026, 1, 1)}).action_approve()
        self.assertIn(full.id, offered())
        out = self.call('leave_apply', **dict(args, ref='r5', type_id=full.id, to_period='pm'))
        info = {t['id']: t for t in self.call('leave_info', employee_code='T1')['types']}[full.id]
        self.assertEqual((info['total'], info['balance'], info['available'], info['pending_days']), (5, 5, 4, 1))
        self.assertEqual(len(self.call('leave_status', refs=['r1', 'r5'])['leaves']), 2)
        both = self.env['hr.leave.type'].create({'name': 'Both', 'request_unit': 'day', 'requires_allocation': False,
                                                 'leave_validation_type': 'both', 'company_id': self.company.id})
        day = monday + timedelta(days=1)
        self.env['hr.leave'].create({'employee_id': employee.id, 'holiday_status_id': both.id,
                                     'request_date_from': day, 'request_date_to': day})  # entered in the ERP
        history = {v['type_name']: v for v in self.call('leave_history', employee_code='T1')['leaves'] if v['state'] != 'cancel'}
        self.assertEqual(set(history), {'Full', 'Both'})
        ref = history['Both']['ref']
        ok = self.call('leave_decide', employee_code='T1', ref=ref, approver_code='M1', decision='approve')
        self.assertEqual(ok['state'], 'validate', 'also a type with two ERP approvals')

    def test_used_unlimited(self):
        employee = self.onboard()
        lop = self.env['hr.leave.type'].create({'name': 'LOP', 'request_unit': 'half_day', 'requires_allocation': False,
                                                'leave_validation_type': 'no_validation', 'company_id': self.company.id,
                                                'ft_portal_visible': True})
        def monday(year):  # first Monday of February
            day = date(year, 2, 1)
            return day + timedelta(days=-day.weekday() % 7)
        year = date.today().year
        for day, days in ((monday(year), 2), (monday(year) + timedelta(days=7), 1), (monday(year - 1), 3)):
            leave = self.env['hr.leave'].create({'employee_id': employee.id, 'holiday_status_id': lop.id,
                                                 'request_date_from': day, 'request_date_to': day + timedelta(days=days - 1)})
            self.assertEqual(leave.state, 'validate')
        refused = self.env['hr.leave'].create({'employee_id': employee.id, 'holiday_status_id': lop.id,
                                               'request_date_from': monday(year) + timedelta(days=14),
                                               'request_date_to': monday(year) + timedelta(days=14)})
        refused.action_refuse()
        info = {t['id']: t for t in self.call('leave_info', employee_code='T1')['types']}[lop.id]
        self.assertEqual(info['used'], 3, 'approved this year only')

    def test_holidays(self):
        employee = self.onboard()
        calendar = employee.resource_calendar_id or employee.company_id.resource_calendar_id
        calendar.tz = 'Asia/Kolkata'
        year = date.today().year
        self.env.user.tz = 'Asia/Kolkata'  # HR enters them in India time
        Holiday = self.env['resource.calendar.leaves']
        Holiday.search([('resource_id', '=', False)]).unlink()
        # 25 Dec in India is 24 Dec 18:30 to 25 Dec 18:29:59 UTC
        Holiday.create({'name': 'Christmas', 'calendar_id': calendar.id, 'company_id': self.company.id,
                        'date_from': datetime(year, 12, 24, 18, 30), 'date_to': datetime(year, 12, 25, 18, 29, 59)})
        Holiday.create({'name': 'Wrong zone', 'date_from': datetime(year, 11, 9, 13), 'date_to': datetime(year, 11, 10, 12, 59, 59)})
        Holiday.create({'name': 'Next year', 'date_from': datetime(year + 1, 1, 25, 18, 30), 'date_to': datetime(year + 1, 1, 26, 18, 29, 59)})
        Holiday.create({'name': 'Old', 'date_from': datetime(year - 1, 1, 25), 'date_to': datetime(year - 1, 1, 26)})
        Holiday.create({'name': 'Too far', 'date_from': datetime(year + 2, 1, 2), 'date_to': datetime(year + 2, 1, 3)})
        Holiday.create({'name': 'Own leave', 'resource_id': employee.resource_id.id,
                        'date_from': datetime(year, 6, 1), 'date_to': datetime(year, 6, 2)})
        self.env.flush_all()
        holidays = self.call('leave_info', employee_code='T1')['holidays']
        self.assertEqual([(h['name'], h['date_from'], h['date_to']) for h in holidays],
                         [('Wrong zone', f'{year}-11-10', f'{year}-11-10'), ('Christmas', f'{year}-12-25', f'{year}-12-25'), ('Next year', f'{year + 1}-01-26', f'{year + 1}-01-26')])

    def test_milestone(self):
        partner = self.env['res.partner'].create({'name': 'PMS Cust', 'is_company': True, 'website': 'https://pmscust.example.com'})
        partner.customer_code = partner.customer_code or 'PMSTEST1'
        partner.property_account_receivable_id = self.env['account.account'].search([
            ('account_type', '=', 'asset_receivable'), ('company_ids', 'in', self.company.id)], limit=1)
        args = dict(pms_id='77', customer_code=partner.customer_code, erp_customer_id=str(partner.id), name='UAT', project='P',
                    amount=1000, currency='INR', billing_date='2026-12-01', approved_by='PM', delivery_status='completed',
                    milestone_due_date='2026-12-05', description='Sign-off')
        self.call('milestone_upsert', expect=422, **dict(args, erp_customer_id=str(partner.id + 1)))
        self.call('milestone_upsert', **args)
        out = self.call('milestone_upsert', **dict(args, amount=2000))
        milestone = self.env['ft.pms.milestone'].search([('pms_id', '=', '77')])
        self.assertEqual(partner.ft_pms_milestone_ids, milestone)
        self.assertEqual((out['billing_status'], milestone.amount, milestone.due_date, milestone.description),
                         ('to_invoice', 2000, date(2026, 12, 5), 'Sign-off'))
        self.assertFalse(milestone.invoice_id)
        self.assertFalse(self.env['account.move'].search_count([('partner_id', '=', partner.id)]), 'no draft invoice')
        finance = milestone.with_user(new_test_user(self.env, 'pms_finance', groups='account.group_account_invoice'))
        with self.assertRaises(UserError):
            finance.action_mark_partial()  # not invoiced yet
        for action, status in (('action_mark_invoiced', 'invoiced'), ('action_mark_partial', 'partial'), ('action_mark_paid', 'paid')):
            getattr(finance, action)()
            self.assertEqual(self.call('milestone_status', pms_ids=['77'])['milestones'][0]['billing_status'], status)
        self.call('milestone_upsert', **dict(args, amount=9000))
        self.assertEqual(milestone.amount, 2000, 'an invoiced milestone is Finance territory')

    def test_payslip(self):
        employee = self.onboard()
        manager = employee.parent_id
        slip = self.env['hr.payslip'].create({'name': 'Dec', 'employee_id': employee.id,
                                              'date_from': date(2026, 11, 1), 'date_to': date(2026, 11, 30)})
        with self.assertRaises(UserError):
            slip.action_ft_release()
        slip.state = 'validated'
        self.assertFalse(self.call('payslip_list', employee_code='T1')['payslips'])
        slip.action_ft_release()
        self.assertEqual(len(self.call('payslip_list', employee_code='T1')['payslips']), 1)
        self.assertFalse(self.call('payslip_list', employee_code='M1')['payslips'])
        self.call('payslip_pdf', expect=404, employee_code=manager.registration_number, payslip_id=slip.id)
        with patch.object(self.env.registry['ir.actions.report'], '_render_qweb_pdf', lambda *a, **k: (b'%PDF-x', 'pdf')):
            self.assertEqual(self.call('payslip_pdf', employee_code='T1', payslip_id=slip.id), b'%PDF-x')
        slip.state = 'draft'
        self.call('payslip_pdf', expect=404, employee_code='T1', payslip_id=slip.id)
        self.assertFalse(slip.ft_pms_released)

    def test_attendance(self):
        employee = self.onboard()
        self.env['resource.calendar.leaves'].search([('date_from', '<', '2026-11-07'), ('date_to', '>', '2026-11-02')]).unlink()
        week = dict(date_from='2026-11-02', date_to='2026-11-08')  # Monday to Sunday
        rows = [dict(employee_code='T1', date=d, hours=h) for d, h in
                (('2026-11-02', 9), ('2026-11-03', 5), ('2026-11-04', 2), ('2026-11-06', 6), ('2026-11-06', 2))]  # Thursday: nothing
        out = self.call('attendance_sync', rows=rows + [dict(employee_code='NOPE', date='2026-11-02', hours=8)], **week)
        self.assertEqual((out['saved'], out['unknown_employees']), (4, ['NOPE']))
        self.call('attendance_sync', expect=400, rows=[dict(employee_code='T1', date='2026-12-01', hours=8)], **week)
        slip = self.env['hr.payslip'].create({'name': 'W', 'employee_id': employee.id,
                                              'date_from': date(2026, 11, 2), 'date_to': date(2026, 11, 6)})
        # 9 h and 6+2 h full, 5 h half, 2 h and nothing LOP
        self.assertEqual((slip.ft_ts_status, slip.ft_ts_full_days, slip.ft_ts_half_days, slip.ft_ts_lop_days), ('ok', 2, 1, 2.5))
        other = self.env['hr.payslip'].create({'name': 'O', 'employee_id': employee.parent_id.id,
                                               'date_from': date(2026, 11, 2), 'date_to': date(2026, 11, 6)})
        self.assertEqual((other.ft_ts_status, other.ft_ts_lop_days), ('none', 0), 'no timesheets: nothing deducted')
        slip.write({'state': 'validated', 'done_date': datetime.now()})
        out = self.call('attendance_sync', rows=[dict(employee_code='T1', date='2026-11-04', hours=8)], **week)
        self.assertEqual((out['saved'], out['closed_skipped']), (0, 1))
        self.assertEqual(sorted(self.env['ft.pms.attendance'].search([('employee_id', '=', employee.id)]).mapped('hours')), [2, 5, 8, 9],
                         'a closed pay period keeps its hours')
