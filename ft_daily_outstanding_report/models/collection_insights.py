from collections import defaultdict
from datetime import timedelta

from markupsafe import Markup

from odoo import models
from odoo.tools.misc import formatLang

FORECAST_DAYS = 30
HISTORY_WEEKS = 12


class ResCompany(models.Model):
    _inherit = 'res.company'

    # A table is {'columns': [title], 'rows': [(customer, [amount per column])]};
    # all amounts are in the company currency.

    def _collection_table(self, columns, amounts):
        """``amounts`` is {partner: [amount per column]}; largest customer first.
        Receipts without a customer share one row, so the totals stay complete."""
        rows = sorted(((partner.name or 'Unknown customer', values) for partner, values in amounts.items()),
                      key=lambda row: (-sum(row[1]), row[0]))
        return {'columns': columns, 'rows': rows}

    def _collection_forecast(self, report_date):
        """Sales > Forecast per customer, one column per day from report_date (Day 1)."""
        self.ensure_one()
        forecasts = self.env['ft.sales.forecast'].sudo().search([
            ('company_id', '=', self.id), ('state', '=', 'pending'), ('date', '>=', report_date),
            ('date', '<', report_date + timedelta(days=FORECAST_DAYS))])
        amounts = defaultdict(lambda: [0.0] * FORECAST_DAYS)
        for forecast in forecasts:
            amounts[forecast.partner_id.commercial_partner_id][(forecast.date - report_date).days] += forecast.amount
        return self._collection_table(['Day %s' % number for number in range(1, FORECAST_DAYS + 1)], amounts)

    def _collection_receipts(self, date_from, date_to):
        """(partner, bank date, amount) of the customer money received in the bank.
        Registered payments are not counted themselves: only their bank receipt is."""
        self.ensure_one()
        lines = self.env['account.bank.statement.line'].sudo().with_company(self).search([
            ('company_id', '=', self.id), ('date', '>=', date_from), ('date', '<=', date_to),
            ('amount', '>', 0), ('state', '=', 'posted')])
        receipts = []
        for line in lines.filtered(self._bank_line_is_customer_receipt):
            amount = (line.currency_id or self.currency_id)._convert(
                line.amount, self.currency_id, self, line.date)
            partner = line.partner_id.commercial_partner_id
            if not partner:
                # Take the customer(s) from the payments matched to the receipt.
                for partial in self._bank_line_payment_partials(line):
                    payer = partial.debit_move_id.payment_id.partner_id.commercial_partner_id
                    receipts.append((payer, line.date, partial.amount))
                    amount -= partial.amount
            if self.currency_id.compare_amounts(amount, 0) > 0:
                receipts.append((partner, line.date, amount))
        return receipts

    def _collection_history(self, report_date):
        """Receipts per customer and week (Monday to Sunday); W1 is the current week."""
        this_week = report_date - timedelta(days=report_date.weekday())
        amounts = defaultdict(lambda: [0.0] * HISTORY_WEEKS)
        for partner, date, amount in self._collection_receipts(
                this_week - timedelta(weeks=HISTORY_WEEKS - 1), report_date):
            amounts[partner][(this_week - date + timedelta(days=6)).days // 7] += amount
        return self._collection_table(['W%s' % number for number in range(1, HISTORY_WEEKS + 1)], amounts)

    def _collection_insights(self, report_date):
        return {'forecast': self._collection_forecast(report_date), 'history': self._collection_history(report_date)}

    def _collection_html(self, title, table, empty):
        """Customer per row, one column per day/week (as before), styled and scrollable
        so the wide matrix fits any screen or mail client."""
        def amount(value):
            return formatLang(self.env, value, digits=0) if value else ''

        cell = 'padding:6px 8px;white-space:nowrap;text-align:right;border:1px solid #dce2ea'
        head = 'padding:8px;white-space:nowrap;text-align:center;border:1px solid #1b3050'
        html = Markup('<h3 style="color:#243e63;margin:24px 0 8px">%s</h3>'
                      '<div style="width:100%%;max-width:100%%;overflow-x:auto">'
                      '<table cellspacing="0" style="border-collapse:collapse;font-size:12px;width:100%%">'
                      '<tr style="background:#243e63;color:#ffffff">'
                      '<th style="%s;text-align:left;min-width:200px">Customer Name</th>') % (title, head)
        for name in table['columns']:
            html += Markup('<th style="%s">%s</th>') % (head, name)
        html += Markup('<th style="%s">Total</th></tr>') % head
        for index, (customer, values) in enumerate(table['rows']):
            html += Markup('<tr style="background:%s"><td style="%s;text-align:left">%s</td>') % (
                '#f4f7fb' if index % 2 else '#ffffff', cell, customer)
            for value in values:
                html += Markup('<td style="%s">%s</td>') % (cell, amount(value))
            html += Markup('<td style="%s;font-weight:bold">%s</td></tr>') % (cell, amount(sum(values)))
        if table['rows']:
            totals = [sum(column) for column in zip(*(values for _customer, values in table['rows']))]
            html += Markup('<tr style="background:#e4edf8;font-weight:bold">'
                           '<td style="%s;text-align:left">Total</td>') % cell
            for value in totals + [sum(totals)]:
                html += Markup('<td style="%s">%s</td>') % (cell, amount(value))
            html += Markup('</tr>')
        else:
            html += Markup('<tr><td colspan="%s" style="%s;text-align:left">%s</td></tr>') % (
                len(table['columns']) + 2, cell, empty)
        return html + Markup('</table></div>')

    def _collection_body(self, insights):
        currency = self.currency_id.name
        forecast_total = sum(sum(values) for _customer, values in insights['forecast']['rows'])
        history_total = sum(sum(values) for _customer, values in insights['history']['rows'])
        summary = Markup('<table cellpadding="12" cellspacing="0" width="100%%" style="background:#eaf1fa">'
                         '<tr><td>Pending forecast · 30 days<br/><b>%s %s</b></td>'
                         '<td>Receipts · 12 weeks<br/><b>%s %s</b></td></tr></table>') % (
            currency, formatLang(self.env, forecast_total, digits=self.currency_id.decimal_places),
            currency, formatLang(self.env, history_total, digits=self.currency_id.decimal_places))
        return summary + self._collection_html(
            'Collection Forecast — next %s days (%s)' % (FORECAST_DAYS, currency),
            insights['forecast'], 'No pending forecast for these days.') + self._collection_html(
            'Collection History — past %s weeks (%s)' % (HISTORY_WEEKS, currency),
            insights['history'], 'No receipts in these weeks.')
