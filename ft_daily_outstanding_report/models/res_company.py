import logging
from collections import defaultdict
from datetime import datetime

import pytz
from markupsafe import Markup

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.tools import email_normalize, format_amount

_logger = logging.getLogger(__name__)

INDIA_TZ = pytz.timezone('Asia/Kolkata')


class ResCompany(models.Model):
    _inherit = 'res.company'

    daily_outstanding_enabled = fields.Boolean(string='Daily Outstanding Report')
    daily_outstanding_partner_ids = fields.Many2many(
        'res.partner', 'ft_outstanding_company_partner_rel', 'company_id', 'partner_id',
        string='Report Recipients',
        help='Send the daily outstanding report to these contacts’ email addresses.')
    daily_outstanding_cc_partner_ids = fields.Many2many(
        'res.partner', 'ft_outstanding_company_cc_rel', 'company_id', 'partner_id',
        string='Report CC', help='Copy the daily outstanding report to these contacts.')
    daily_outstanding_last_date = fields.Date(copy=False, readonly=True)

    @api.constrains('daily_outstanding_enabled', 'daily_outstanding_partner_ids',
                    'daily_outstanding_cc_partner_ids')
    def _check_daily_outstanding_recipient(self):
        for company in self:
            if not company.daily_outstanding_enabled:
                continue
            if not company.daily_outstanding_partner_ids:
                raise ValidationError(_('Select at least one report recipient.'))
            invalid = (company.daily_outstanding_partner_ids | company.daily_outstanding_cc_partner_ids).filtered(
                lambda partner: not email_normalize(partner.email or ''))
            if invalid:
                raise ValidationError(_(
                    'Enter one valid address in the Email field of these contacts: %(contacts)s',
                    contacts=', '.join(invalid.mapped('display_name'))))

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
    def _bank_line_is_customer_receipt(self, line):
        """True for money in that is booked to a receivable or still unreconciled."""
        journal = line.journal_id
        accounts = line.move_id.line_ids.account_id - journal.default_account_id
        return journal.suspense_account_id in accounts or any(
            account.account_type == 'asset_receivable' for account in accounts)

    def _daily_outstanding_body(self, report_date):
        self.ensure_one()
        sections = [
            ('Pro Forma', self._outstanding_rows('sale.order',
                [('state', 'in', ['draft', 'sent', 'sale'])], 'balance_amount',
                ('date_order',))),
            ('Invoices', self._outstanding_rows('account.move',
                [('state', '=', 'posted'), ('move_type', '=', 'out_invoice'),
                 ('amount_residual', '>', 0)], 'amount_residual',
                ('invoice_date_due', 'invoice_date'))),
        ]
        body = Markup('<h2>Daily Outstanding Report</h2><p>%s — %s (India time)</p>') % (
            self.name, str(report_date))
        for title, rows in sections:
            body += Markup('<h3>%s</h3><table border="1" cellpadding="8" '
                           'cellspacing="0" style="border-collapse:collapse;width:100%%;table-layout:fixed">'
                           '<tr><th style="width:37%%;text-align:left">Customer Name</th>'
                           '<th style="width:22%%">Total Amount</th>'
                           '<th style="width:22%%">Outstanding Amount</th>'
                           '<th style="width:19%%">Aging (days)</th></tr>') % title
            totals = defaultdict(lambda: [0.0, 0.0])
            for row in rows:
                currency = row['currency']
                body += Markup('<tr><td style="overflow-wrap:anywhere;word-wrap:break-word">%s</td>'
                               '<td align="right">%s</td>'
                               '<td align="right">%s</td>'
                               '<td align="right">%s</td></tr>') % (
                    row['partner'].name,
                    format_amount(self.env, row['total'], currency),
                    format_amount(self.env, row['outstanding'], currency),
                    self._aging_label(row['oldest'], report_date))
                totals[currency][0] += row['total']
                totals[currency][1] += row['outstanding']
            for currency, amounts in totals.items():
                body += Markup('<tr><th style="text-align:left">%s</th><th>%s</th><th>%s</th>'
                               '<th></th></tr>') % (
                    ('Total (%s)' % currency.name) if len(totals) > 1 else 'Total',
                    format_amount(self.env, amounts[0], currency),
                    format_amount(self.env, amounts[1], currency))
            if not rows:
                body += Markup('<tr><td colspan="4">No outstanding amounts.</td></tr>')
            body += Markup('</table>')
        body += self._collection_body(self._collection_insights(report_date))
        return body + Markup('<p>Totals include only documents with a positive outstanding '
                             'balance. Pro forma: Total / ProForma Balance; '
                             'posted customer invoices: Total / Amount Due. '
                             'Aging (days): days from the customer\'s oldest outstanding '
                             'document to the report date, counted from the invoice due date '
                             '(invoice date when there is none) and from the pro forma order '
                             'date; "Not due" when nothing has fallen due yet.</p>')

    @api.model
    def _cron_daily_outstanding_report(self):
        now = fields.Datetime.now().replace(tzinfo=pytz.UTC).astimezone(INDIA_TZ)
        if now.hour < 8:
            return
        for company in self.sudo().search([('daily_outstanding_enabled', '=', True)]):
            # Serialize manual and scheduled runs; mail and date commit together.
            self.env.cr.execute('SELECT id FROM res_company WHERE id = %s FOR UPDATE',
                                [company.id])
            company.invalidate_recordset(['daily_outstanding_last_date'])
            if company.daily_outstanding_last_date == now.date():
                continue
            recipients = company.daily_outstanding_partner_ids
            if not recipients or any(not email_normalize(p.email or '') for p in recipients):
                _logger.warning('Daily outstanding report skipped: company %s has missing or invalid recipients', company.id)
                continue
            # One queued message for the company, with each address listed once.
            addresses = list(dict.fromkeys(
                email_normalize(recipient.email)
                for recipient in recipients.sorted('id')
            ))
            copies = list(dict.fromkeys(
                email_normalize(partner.email or '')
                for partner in company.daily_outstanding_cc_partner_ids.sorted('id')
            ))
            copies = [address for address in copies if address and address not in addresses]
            report_company = company.with_company(company).with_context(
                lang=company.partner_id.lang or 'en_US')
            self.env['mail.mail'].sudo().create({
                # Allow authorized administrators to persist the sent status.
                'model': 'res.company',
                'res_id': company.id,
                'subject': _('Daily Outstanding Report - %(company)s - %(date)s',
                             company=company.name, date=now.date()),
                'body_html': report_company._daily_outstanding_body(now.date()),
                'email_from': 'support@fingertipplus.com',
                'email_to': ', '.join(addresses),
                'email_cc': ', '.join(copies),
                'auto_delete': False,
            })
            company.daily_outstanding_last_date = now.date()
