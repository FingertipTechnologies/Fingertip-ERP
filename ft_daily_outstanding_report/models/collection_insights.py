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
            ('company_id', '=', self.id), ('date', '>=', report_date),
            ('date', '<', report_date + timedelta(days=FORECAST_DAYS))])
        amounts = defaultdict(lambda: [0.0] * FORECAST_DAYS)
        for forecast in forecasts:
            amounts[forecast.partner_id.commercial_partner_id][(forecast.date - report_date).days] += forecast.amount
        return self._collection_table(['Day %s' % number for number in range(1, FORECAST_DAYS + 1)], amounts)

    def _collection_receipts(self, date_from, date_to):
        """(partner, date, amount) of every customer receipt: registered payments and
        incoming bank transactions. One matched to a payment counts once, as the payment."""
        self.ensure_one()
        dates = [('company_id', '=', self.id), ('date', '>=', date_from), ('date', '<=', date_to)]
        payments = self.env['account.payment'].sudo().with_company(self).search(dates + [
            ('partner_type', '=', 'customer'), ('payment_type', '=', 'inbound'),
            ('state', 'in', ['in_process', 'paid'])])
        lines = self.env['account.bank.statement.line'].sudo().with_company(self).search(dates + [
            ('amount', '>', 0), ('state', '=', 'posted')]).filtered(self._bank_line_is_customer_receipt)
        return [(record.partner_id.commercial_partner_id, record.date,
                 (record.currency_id or self.currency_id)._convert(
                     record.amount, self.currency_id, self, record.date))
                for records in (payments, lines) for record in records]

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
        def amount(value):
            return formatLang(self.env, value, digits=0) if value else ''

        cell = 'padding:8px;white-space:nowrap'
        html = Markup('<h3>%s</h3><div style="overflow-x:auto"><table border="1" cellspacing="0" '
                      'style="border-collapse:collapse;width:100%%;font-size:14px">'
                      '<tr><th style="padding:8px;min-width:220px;text-align:left">Customer Name</th>') % title
        for name in table['columns']:
            html += Markup('<th style="%s">%s</th>') % (cell, name)
        html += Markup('<th style="%s">Total</th></tr>') % cell
        for customer, values in table['rows']:
            html += Markup('<tr><td style="padding:8px">%s</td>') % customer
            for value in values:
                html += Markup('<td align="right" style="%s">%s</td>') % (cell, amount(value))
            html += Markup('<th align="right" style="%s">%s</th></tr>') % (cell, amount(sum(values)))
        if table['rows']:
            totals = [sum(column) for column in zip(*(values for _customer, values in table['rows']))]
            html += Markup('<tr><th style="padding:8px;text-align:left">Total</th>')
            for value in totals + [sum(totals)]:
                html += Markup('<th align="right" style="%s">%s</th>') % (cell, amount(value))
            html += Markup('</tr>')
        else:
            html += Markup('<tr><td colspan="%s" style="padding:8px">%s</td></tr>') % (len(table['columns']) + 2, empty)
        return html + Markup('</table></div>')

    def _collection_body(self, insights):
        currency = self.currency_id.name
        return self._collection_html(
            'Collection Forecast - next %s days (%s)' % (FORECAST_DAYS, currency),
            insights['forecast'], 'No forecast for these days.') + self._collection_html(
            'Collection History - past %s weeks (%s)' % (HISTORY_WEEKS, currency),
            insights['history'], 'No receipts in these weeks.')
