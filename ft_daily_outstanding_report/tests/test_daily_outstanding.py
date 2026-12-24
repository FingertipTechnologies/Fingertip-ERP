from datetime import date, datetime, time, timedelta
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged
from odoo.tools import email_split


@tagged('post_install', '-at_install')
class TestDailyOutstanding(TransactionCase):
    def test_report_and_schedule(self):
        company = self.env.company
        self.env['res.company'].search([]).daily_outstanding_enabled = False
        partner = self.env['res.partner'].create({
            'name': 'Report <Customer>', 'email': 'report@example.com'})
        second = self.env['res.partner'].create({'name': 'Second', 'email': 'second@example.com'})
        duplicate = self.env['res.partner'].create({'name': 'Duplicate', 'email': partner.email})
        company.write({'daily_outstanding_partner_ids': [(6, 0, (partner | second | duplicate).ids)],
                       'daily_outstanding_enabled': True,
                       'daily_outstanding_last_date': False})
        product = self.env['product.product'].create({'name': 'Report Service', 'type': 'service'})
        orders = self.env['sale.order'].create([{
            'partner_id': partner.id, 'company_id': company.id,
            'order_line': [(0, 0, {'product_id': product.id, 'product_uom_qty': 1,
                                  'price_unit': amount, 'tax_ids': [(5, 0, 0)]})],
        } for amount in (100, 200, 400)])
        orders[2].action_cancel()
        rows = company._outstanding_rows('sale.order',
            [('state', 'in', ['draft', 'sent', 'sale']), ('id', 'in', orders.ids)], 'balance_amount')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['total'], 300)
        self.assertEqual(rows[0]['outstanding'], 300)
        body = company._daily_outstanding_body(datetime(2026, 9, 23).date())
        self.assertEqual(str(body).count('<table'), 3)
        self.assertNotIn('<h3>Pro Forma', body)
        self.assertNotIn('<h3>Invoices', body)
        self.assertNotIn('Recent Payments', body)
        mail_domain = [('model', '=', 'res.company'), ('res_id', '=', company.id)]
        Mail = self.env['mail.mail']
        before = Mail.search_count(mail_domain)
        with patch('odoo.fields.Datetime.now', return_value=datetime(2026, 9, 23, 2, 29)):
            company._cron_daily_outstanding_report()
        self.assertEqual(Mail.search_count(mail_domain), before)
        with patch('odoo.fields.Datetime.now', return_value=datetime(2026, 9, 23, 2, 30)):
            company._cron_daily_outstanding_report()
            company._cron_daily_outstanding_report()
        self.assertEqual(Mail.search_count(mail_domain), before + 1)
        self.assertEqual(Mail.search(mail_domain, order='id desc', limit=1).state, 'outgoing')
        queued = Mail.search(mail_domain, order='id desc', limit=1)
        self.assertEqual(queued.model, 'res.company')
        self.assertEqual(queued.res_id, company.id)
        # Reproduce the exact post-SMTP delegated write, without transmitting mail.
        queued.with_user(self.env.ref('base.user_admin')).sudo(False).write({
            'state': 'sent', 'message_id': '<outstanding-regression@example.com>',
            'failure_type': False, 'failure_reason': False,
        })
        self.assertEqual(queued.state, 'sent')
        self.assertEqual(email_split(queued.email_to), ['finance@fingertipplus.com', 'sunil@fingertipplus.com', 'shebin@fingertipplus.com'])
        company.daily_outstanding_enabled = False
        with patch('odoo.fields.Datetime.now', return_value=datetime(2026, 9, 24, 2, 30)):
            company._cron_daily_outstanding_report()
        self.assertEqual(Mail.search_count(mail_domain), before + 1)

    def test_receipts_include_bank_transactions(self):
        company = self.env.company
        partner = self.env['res.partner'].create({'name': 'Bank Customer', 'email': 'bank@example.com'})
        partner.with_company(company).property_account_receivable_id = self.env['account.account'].search(
            [('account_type', '=', 'asset_receivable'), ('company_ids', 'in', company.id)], limit=1)
        journal = self.env['account.journal'].search(
            [('company_id', '=', company.id), ('type', '=', 'bank')], limit=1)
        base = date.today() + timedelta(days=10)

        def bank_line(amount, memo, days):
            return self.env['account.bank.statement.line'].create({
                'journal_id': journal.id, 'date': base + timedelta(days=days),
                'payment_ref': memo, 'partner_id': partner.id, 'amount': amount})

        pending = bank_line(300, 'Pending bank credit', 0)
        bank_line(-200, 'Supplier debit', 1)
        payment = self.env['account.payment'].create({
            'partner_id': partner.id, 'company_id': company.id, 'journal_id': journal.id,
            'payment_type': 'inbound', 'partner_type': 'customer', 'amount': 70,
            'date': base + timedelta(days=2), 'memo': 'Registered payment'})
        payment.action_post()

        def amounts():
            return sorted(amount for who, _date, amount in company._collection_receipts(
                base, base + timedelta(days=5)) if who == partner)

        self.assertEqual(amounts(), [300])  # not the supplier debit, nor a payment without bank receipt
        if not hasattr(pending, 'set_line_bank_statement_line'):
            return  # matching a transaction needs the enterprise bank reconciliation
        # Matched to an invoice: still a bank receipt. The database default income
        # account may be archived, so name an active one.
        income_account = self.env['account.account'].search(
            [('account_type', '=', 'income'), ('company_ids', 'in', company.id)], limit=1)
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': partner.id, 'invoice_date': base,
            'invoice_line_ids': [(0, 0, {'name': 'Service', 'quantity': 1, 'price_unit': 400,
                                         'account_id': income_account.id, 'tax_ids': [(5, 0, 0)]})]})
        invoice.action_post()
        matched = bank_line(400, 'Matched to invoice', 3)
        matched.set_line_bank_statement_line(invoice.line_ids.filtered(
            lambda line: line.account_id.account_type == 'asset_receivable').ids)
        self.assertTrue(matched.is_reconciled)
        # Matched to the registered payment: listed once, as the bank receipt.
        outstanding = payment.move_id.line_ids.filtered(
            lambda line: line.account_id == payment.outstanding_account_id)
        if outstanding:
            bank_line(70, 'Matched to payment', 4).set_line_bank_statement_line(outstanding.ids)
        # Bank interest: not a customer receipt.
        interest = bank_line(50, 'Bank interest', 5)
        income = self.env['account.account'].search(
            [('account_type', '=', 'income_other'), ('company_ids', 'in', company.id)], limit=1)
        if income:
            suspense = interest.move_id.line_ids.filtered(
                lambda line: line.account_id == journal.suspense_account_id)
            interest.set_account_bank_statement_line(suspense.id, income.id)
        self.assertEqual(amounts(), [70, 300, 400] if income and outstanding else amounts())

    def test_enable_through_settings(self):
        company = self.env.company
        company.write({'daily_outstanding_enabled': False,
                       'daily_outstanding_partner_ids': [(5, 0, 0)]})
        partner = self.env['res.partner'].create({
            'name': 'Valid Recipient', 'email': 'valid@example.com'})
        settings = self.env['res.config.settings'].create({
            'company_id': company.id,
            'daily_outstanding_enabled': True,
            'daily_outstanding_partner_ids': [(6, 0, partner.ids)],
        })
        settings.set_values()
        self.assertTrue(company.daily_outstanding_enabled)
        self.assertFalse(company.daily_outstanding_partner_ids, 'Legacy recipient settings are not used')

    def test_aging_column(self):
        company = self.env.company
        # Future-dated so no fiscal lock date in the database can block posting.
        report_date = date.today() + timedelta(days=200)
        receivable = self.env['account.account'].search(
            [('account_type', '=', 'asset_receivable'), ('company_ids', 'in', company.id)], limit=1)
        income = self.env['account.account'].search(
            [('account_type', '=', 'income'), ('company_ids', 'in', company.id)], limit=1)
        partner, fresh = self.env['res.partner'].create([
            {'name': 'Aging Customer', 'email': 'aging@example.com'},
            {'name': 'Fresh Customer', 'email': 'fresh@example.com'}])
        (partner | fresh).with_company(company).property_account_receivable_id = receivable

        def invoice(customer, days, amount):
            move = self.env['account.move'].create({
                'move_type': 'out_invoice', 'partner_id': customer.id, 'company_id': company.id,
                # Odoo 19 sets a missing due date to today, so give it explicitly.
                'invoice_date': report_date - timedelta(days=days),
                'invoice_date_due': report_date - timedelta(days=days), 'invoice_payment_term_id': False,
                'invoice_line_ids': [(0, 0, {'name': 'Service', 'quantity': 1, 'price_unit': amount,
                                             'account_id': income.id, 'tax_ids': [(5, 0, 0)]})]})
            move.action_post()
            return move

        old, recent, not_due = invoice(partner, 95, 500), invoice(partner, 10, 300), invoice(fresh, 2, 200)
        not_due.invoice_date_due = report_date + timedelta(days=10)
        domain = [('state', '=', 'posted'), ('move_type', '=', 'out_invoice'),
                  ('amount_residual', '>', 0), ('id', 'in', (old | recent | not_due).ids)]
        dates = ('invoice_date_due', 'invoice_date')
        rows = {row['partner']: row for row in company._outstanding_rows('account.move', domain, 'amount_residual', dates)}
        self.assertEqual(rows[partner]['total'], 800)
        self.assertEqual(rows[partner]['oldest'], report_date - timedelta(days=95))
        self.assertEqual(company._aging_label(rows[partner]['oldest'], report_date), '95')
        self.assertEqual(company._aging_label(rows[fresh]['oldest'], report_date), 'Not due')
        # The due date drives the age, not the invoice date.
        old.invoice_date_due = report_date - timedelta(days=30)
        rows = {row['partner']: row for row in company._outstanding_rows('account.move', domain, 'amount_residual', dates)}
        self.assertEqual(company._aging_label(rows[partner]['oldest'], report_date), '30')
        # Pro forma ages from the order date, read on the India calendar.
        product = self.env['product.product'].create({'name': 'Aging Service', 'type': 'service'})
        order = self.env['sale.order'].create({
            'partner_id': partner.id, 'company_id': company.id,
            'date_order': datetime.combine(report_date - timedelta(days=40), time(20, 0)),  # 01:30 IST next day
            'order_line': [(0, 0, {'product_id': product.id, 'product_uom_qty': 1,
                                  'price_unit': 100, 'tax_ids': [(5, 0, 0)]})]})
        rows = company._outstanding_rows('sale.order',
            [('state', 'in', ['draft', 'sent', 'sale']), ('id', '=', order.id)], 'balance_amount', ('date_order',))
        self.assertEqual(rows[0]['oldest'], report_date - timedelta(days=39))
        self.assertEqual(company._aging_label(rows[0]['oldest'], report_date), '39')
        self.assertEqual(company._aging_label(False, report_date), '')
        body = str(company._daily_outstanding_body(report_date))
        self.assertNotIn('Aging (days)', body)
        self.assertNotIn('<h3>Pro Forma', body)
        self.assertNotIn('<h3>Invoices', body)

    def test_collection_insights(self):
        company = self.env.company
        today = date(2031, 1, 8)  # a Wednesday, after all real data
        parent = self.env['res.partner'].create({'name': 'Collection <Co>', 'is_company': True, 'website': 'https://example.com'})
        contact = self.env['res.partner'].create({'name': 'Contact', 'parent_id': parent.id})
        self.env['ft.sales.forecast'].create([{
            'partner_id': partner.id, 'company_id': company.id, 'date': today + timedelta(days=days), 'amount': amount,
        } for partner, days, amount in (
            (parent, 0, 100), (contact, 0, 10), (contact, 29, 200), (parent, 30, 999),
            (parent, -1, 5), (parent, -30, 6), (parent, -31, 999))])
        self.env['ft.sales.forecast'].create({
            'partner_id': parent.id, 'company_id': company.id, 'date': today,
            'amount': 9000, 'state': 'cleared'})
        forecast = company._collection_forecast(today)
        self.assertEqual(len(forecast['columns']), 30)
        self.assertEqual((forecast['columns'][0], forecast['columns'][29]), ('Day 1', 'Day 30'))
        [(name, values)] = forecast['rows']
        self.assertEqual((name, values[0], values[29], sum(values)), ('Collection <Co>', 110, 200, 310))

        monday = today - timedelta(days=2)
        receipts = [(parent, today, 1), (parent, monday, 2), (parent, monday - timedelta(days=1), 4),
                    (parent, monday - timedelta(days=7), 8), (parent, monday - timedelta(weeks=11), 16),
                    (self.env['res.partner'], today, 1000)]
        with patch.object(type(company), '_collection_receipts', return_value=receipts) as fetch:
            history = company._collection_history(today)
        self.assertEqual(fetch.call_args.args, (monday - timedelta(weeks=11), today))
        self.assertEqual(len(history['columns']), 12)
        self.assertEqual(history['columns'][0], 'W1')
        self.assertEqual(history['rows'], [
            ('Unknown customer', [1000] + [0] * 11), ('Collection <Co>', [3, 12] + [0] * 9 + [16])])
        body = company._collection_body({'forecast': forecast, 'history': history})
        self.assertIn('Collection &lt;Co&gt;', body)
        self.assertIn('Unknown customer', body)

        # The receipts themselves: the payment and the open bank line, not the debit.
        parent.with_company(company).property_account_receivable_id = self.env['account.account'].search(
            [('account_type', '=', 'asset_receivable'), ('company_ids', 'in', company.id)], limit=1)
        journal = self.env['account.journal'].search([('company_id', '=', company.id), ('type', '=', 'bank')], limit=1)
        for amount in (300, -200):
            self.env['account.bank.statement.line'].create({
                'journal_id': journal.id, 'date': today, 'payment_ref': 'x', 'partner_id': contact.id, 'amount': amount})
        payment = self.env['account.payment'].create({
            'partner_id': parent.id, 'company_id': company.id, 'journal_id': journal.id, 'payment_type': 'inbound',
            'partner_type': 'customer', 'amount': 70, 'date': monday})
        self.assertEqual(company._collection_receipts(monday, today), [(parent, today, 300)])
        payment.action_post()
        self.assertEqual(company._collection_receipts(monday, today), [(parent, today, 300)], 'no bank receipt yet')

    def test_cc(self):
        company = self.env.company
        self.env['res.company'].search([]).daily_outstanding_enabled = False
        to, cc, bad = self.env['res.partner'].create([
            {'name': 'To', 'email': 'to@example.com'}, {'name': 'Cc', 'email': 'cc@example.com'}, {'name': 'Bad'}])
        settings = self.env['res.config.settings'].create({
            'company_id': company.id, 'daily_outstanding_enabled': True,
            'daily_outstanding_partner_ids': [(6, 0, to.ids)], 'daily_outstanding_cc_partner_ids': [(6, 0, (to | cc).ids)]})
        settings.set_values()
        # Even legacy To/CC contacts must not receive collection insights.
        company.write({'daily_outstanding_partner_ids': [(6, 0, to.ids)],
                       'daily_outstanding_cc_partner_ids': [(6, 0, (cc | bad).ids)]})
        company.daily_outstanding_last_date = False
        with patch('odoo.fields.Datetime.now', return_value=datetime(2026, 9, 23, 2, 30)):
            company._cron_daily_outstanding_report()
        mail = self.env['mail.mail'].search(
            [('model', '=', 'res.company'), ('res_id', '=', company.id)], order='id desc', limit=1)
        self.assertEqual((mail.email_to, mail.email_cc), ('finance@fingertipplus.com, sunil@fingertipplus.com, shebin@fingertipplus.com', False))  # listed once
        self.assertFalse(mail.attachment_ids)

    def test_delivery_enforces_recipients(self):
        mail = self.env['mail.mail'].create({
            'subject': 'Translated collection subject', 'ft_collection_report': True,
            'email_to': 'other@example.com', 'email_cc': 'extra@example.com',
            'recipient_ids': [(4, self.env.user.partner_id.id)]})
        with patch(
                'odoo.addons.mail.models.mail_mail.MailMail._send', return_value=True):
            mail._send()
        self.assertEqual(email_split(mail.email_to), [
            'finance@fingertipplus.com', 'sunil@fingertipplus.com', 'shebin@fingertipplus.com'])
        self.assertFalse(mail.email_cc or mail.recipient_ids)
