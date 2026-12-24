import logging
from collections import defaultdict
from datetime import datetime

import pytz
from markupsafe import Markup

from odoo import api, fields, models, _

_logger = logging.getLogger(__name__)

INDIA_TZ = pytz.timezone('Asia/Kolkata')
COLLECTION_RECIPIENTS = ('finance@fingertipplus.com', 'sunil@fingertipplus.com', 'shebin@fingertipplus.com')


class ResCompany(models.Model):
    _inherit = 'res.company'

    daily_outstanding_enabled = fields.Boolean(string='Daily Collection Insights')
    daily_outstanding_partner_ids = fields.Many2many(
        'res.partner', 'ft_outstanding_company_partner_rel', 'company_id', 'partner_id',
        string='Report Recipients',
        help='Send the daily outstanding report to these contacts’ email addresses.')
    daily_outstanding_cc_partner_ids = fields.Many2many(
        'res.partner', 'ft_outstanding_company_cc_rel', 'company_id', 'partner_id',
        string='Report CC', help='Copy the daily outstanding report to these contacts.')
    daily_outstanding_last_date = fields.Date(copy=False, readonly=True)

    @api.model
    def _india_date(self, value):
        """Calendar date of a date or datetime (stored in UTC) in India time."""
        if isinstance(value, datetime):
            return value.replace(tzinfo=pytz.UTC).astimezone(INDIA_TZ).date()
        return value or False

    @api.model
    def _aging_label(self, oldest, report_date):
        """Days the oldest outstanding document has been open on report_date."""
        if not oldest:
            return ''
        days = (report_date - oldest).days
        return _('Not due') if days < 0 else str(days)

    def _outstanding_rows(self, model, domain, balance_field, date_fields=()):
        """Outstanding totals per commercial customer and currency.

        ``date_fields`` names the document dates the aging is measured from;
        the first one that is set on a document wins (e.g. due date, then
        invoice date). Each row carries ``oldest``: the earliest such date
        over the customer's outstanding documents, or False.
        """
        self.ensure_one()
        totals = defaultdict(lambda: [0.0, 0.0, False])
        records = self.env[model].sudo().with_company(self).search(
            [('company_id', '=', self.id)] + domain)
        for record in records:
            balance = record[balance_field]
            if record.currency_id.compare_amounts(balance, 0) <= 0:
                continue
            key = (record.partner_id.commercial_partner_id, record.currency_id)
            totals[key][0] += record.amount_total
            totals[key][1] += balance
            dated = next((self._india_date(record[name]) for name in date_fields
                          if record[name]), False)
            if dated and (not totals[key][2] or dated < totals[key][2]):
                totals[key][2] = dated
        return [dict(partner=partner, currency=currency, total=amounts[0],
                     outstanding=amounts[1], oldest=amounts[2])
                for (partner, currency), amounts in sorted(
                    totals.items(), key=lambda item: (
                        -item[1][1], item[0][0].name or '',
                        item[0][0].id, item[0][1].id))]

    @api.model
    def _bank_line_payment_partials(self, line):
        """Matchings of a bank transaction with registered customer payments."""
        return line.move_id.line_ids.matched_debit_ids.filtered(
            lambda partial: partial.debit_move_id.payment_id.partner_type == 'customer'
            and partial.debit_move_id.payment_id.payment_type == 'inbound')

    @api.model
    def _bank_line_is_customer_receipt(self, line):
        """True for money in that is booked to a receivable, matched to a registered
        customer payment or still unreconciled."""
        journal = line.journal_id
        accounts = line.move_id.line_ids.account_id - journal.default_account_id
        return journal.suspense_account_id in accounts or any(
            account.account_type == 'asset_receivable' for account in accounts
        ) or bool(self._bank_line_payment_partials(line))

    def _daily_outstanding_body(self, report_date):
        self.ensure_one()
        return (Markup('<div style="font-family:Arial,sans-serif;color:#243247;width:100%%">'
                       '<h2 style="color:#243e63">Collection Insights</h2>'
                       '<p>%s — %s (India time)</p>') % (self.name, str(report_date))
                + self._collection_body(self._collection_insights(report_date))
                + Markup('<p style="font-size:12px;color:#596579">Forecast includes only pending entries '
                         'for the next 30 days, including today. History includes bank receipts, by bank date, in the '
                         'current week to the report date and the preceding 11 weeks. '
                         'All amounts are in the company currency.</p></div>'))

    @api.model
    def _cron_daily_outstanding_report(self, force=False):
        now = fields.Datetime.now().replace(tzinfo=pytz.UTC).astimezone(INDIA_TZ)
        if not force and now.hour < 8:
            return
        for company in self.sudo().search([('daily_outstanding_enabled', '=', True)]):
            # Serialize manual and scheduled runs; mail and date commit together.
            self.env.cr.execute('SELECT id FROM res_company WHERE id = %s FOR UPDATE',
                                [company.id])
            company.invalidate_recordset(['daily_outstanding_last_date'])
            if not force and company.daily_outstanding_last_date == now.date():
                continue
            report_company = company.with_company(company).with_context(
                lang=company.partner_id.lang or 'en_US')
            self.env['mail.mail'].sudo().create({
                # Allow authorized administrators to persist the sent status.
                'ft_collection_report': True,
                'model': 'res.company',
                'res_id': company.id,
                'subject': _('Collection Insights - %(company)s - %(date)s',
                             company=company.name, date=now.date()),
                'body_html': report_company._daily_outstanding_body(now.date()),
                'email_from': 'support@fingertipplus.com',
                'email_to': ', '.join(COLLECTION_RECIPIENTS),
                'email_cc': False,
                'recipient_ids': [],
                'auto_delete': False,
            })
            company.daily_outstanding_last_date = now.date()
