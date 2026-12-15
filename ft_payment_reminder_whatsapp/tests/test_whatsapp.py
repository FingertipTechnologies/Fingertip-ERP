from datetime import date, timedelta

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestWhatsappReminder(TransactionCase):

    def test_reminder(self):
        account = self.env['whatsapp.account'].create({
            'name': 'Finance', 'account_uid': 'ft1', 'app_uid': 'ft2', 'app_secret': 'x', 'token': 'x', 'phone_uid': 'ft3', 'notify_user_ids': self.env.ref('base.user_admin').ids})
        self.env['whatsapp.template'].create({
            'name': 'Overdue', 'template_name': 'ft_overdue_test', 'model_id': self.env['ir.model']._get_id('account.move'),
            'phone_field': 'partner_id.phone', 'body': 'Please pay', 'status': 'approved',
            'wa_account_id': account.id, 'ft_reminder_kind': 'overdue'})
        today = date(2026, 11, 21)
        moves = self.env['account.move']
        income = self.env['account.account'].search([('account_type', '=', 'income'), ('company_ids', 'in', self.env.company.id)], limit=1)
        for phone in ('+919812345678', False):
            partner = self.env['res.partner'].create({'name': 'WA', 'phone': phone, 'country_id': self.env.ref('base.in').id})
            partner.property_account_receivable_id = self.env['account.account'].search([
                ('account_type', '=', 'asset_receivable'), ('company_ids', 'in', self.env.company.id)], limit=1)
            move = self.env['account.move'].create({
                'move_type': 'out_invoice', 'partner_id': partner.id, 'invoice_date': today,
                'invoice_line_ids': [(0, 0, {'name': 'x', 'price_unit': 100, 'account_id': income.id, 'tax_ids': False})]})
            move.action_post()
            move.invoice_date_due = today - timedelta(days=1)
            moves |= move
        self.env['account.move']._ft_run_reminders(today)
        Log = self.env['ft.payment.reminder.log']
        good, bad = [Log.search([('res_model', '=', 'account.move'), ('res_id', '=', m.id), ('channel', '=', 'whatsapp')]) for m in moves]
        self.assertEqual((len(good), good.state, good.amount), (1, 'queued', 100))
        good.wa_message_id.state = 'delivered'
        self.assertEqual(good.state, 'sent')
        self.assertEqual(bad.state, 'failed')
        self.assertEqual(moves[0].ft_reminder_last_date, today, 'not sent twice on one day')
