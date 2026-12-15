import base64
import csv
import io
from collections import defaultdict

from odoo import _, fields, models
from odoo.exceptions import UserError

COLUMNS = ('entry', 'date', 'journal', 'account', 'partner', 'reference', 'label', 'debit', 'credit', 'due_date', 'match')


class AccountMove(models.Model):
    _inherit = 'account.move'

    ft_history_ref = fields.Char(string='Old System Entry', copy=False, readonly=True, index='btree_not_null')

    _ft_history_unique = models.Constraint('UNIQUE(company_id, ft_history_ref)', 'This old entry is already imported.')


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    ft_history_match = fields.Char(string='Old System Payment Link', copy=False, readonly=True, index='btree_not_null')


class HistoryImport(models.TransientModel):
    _name = 'ft.accounting.history.import'
    _description = 'Accounting History Import'

    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    file = fields.Binary(string='CSV file', attachment=False)
    filename = fields.Char()
    date_from = fields.Date(string='From', required=True, default='2016-01-01')
    date_to = fields.Date(string='To', required=True, default=fields.Date.context_today)
    result = fields.Text(readonly=True)

    def _read(self):
        """(entries, errors, skipped): entries is {ref: [line values]}."""
        if not self.file:
            raise UserError(_('Choose the CSV file.'))
        try:
            rows = csv.DictReader(io.StringIO(base64.b64decode(self.file).decode('utf-8-sig')))
            missing = set(COLUMNS) - set(rows.fieldnames or ())
        except (UnicodeDecodeError, csv.Error) as exc:
            raise UserError(_('The file is not a UTF-8 CSV: %s', exc))
        if missing:
            raise UserError(_('Missing columns: %s', ', '.join(sorted(missing))))
        Move = self.env['account.move'].with_company(self.company_id)
        errors, entries, outside = [], defaultdict(list), set()
        cache = {}

        def find(model, domain, key):
            if key not in cache:
                cache[key] = self.env[model].with_company(self.company_id).search(domain)
            return cache[key]

        for number, row in enumerate(rows, start=2):
            row = {k: (row.get(k) or '').strip() for k in COLUMNS}
            problem = []
            try:
                day = fields.Date.to_date(row['date']) if row['date'] else None
                due = fields.Date.to_date(row['due_date']) if row['due_date'] else False
                debit, credit = (float(row[k].replace(',', '') or 0) for k in ('debit', 'credit'))
            except ValueError:
                errors.append(f'Line {number}: bad date (use YYYY-MM-DD) or amount')
                continue
            if not row['entry'] or not day:
                errors.append(f'Line {number}: entry and date are required')
                continue
            if not self.date_from <= day <= self.date_to:
                outside.add(row['entry'])
                continue
            if debit < 0 or credit < 0 or (debit and credit):
                problem.append('give either a debit or a credit, not negative')
            journal = find('account.journal', [('code', '=', row['journal']), ('company_id', '=', self.company_id.id)], ('j', row['journal']))
            account = find('account.account', [('code', '=', row['account']), ('company_ids', 'in', self.company_id.id)], ('a', row['account']))
            partner = self.env['res.partner']
            if row['partner']:
                partner = find('res.partner', [('name', '=', row['partner']), ('parent_id', '=', False),
                                               ('company_id', 'in', [False, self.company_id.id])], ('p', row['partner']))
                if len(partner) != 1:
                    problem.append(f'partner "{row["partner"]}": {len(partner)} matches in the ERP')
            if len(journal) != 1:
                problem.append(f'journal {row["journal"]} not found')
            if len(account) != 1:
                problem.append(f'account {row["account"]} not found')
            elif account.account_type in ('asset_receivable', 'liability_payable') and not row['partner']:
                problem.append('a receivable/payable line needs a partner')
            if problem:
                errors.append(f'Line {number}: ' + '; '.join(problem))
            entries[row['entry']].append({
                'day': day, 'journal': journal[:1], 'reference': row['reference'], 'account': account[:1],
                'vals': {'account_id': account[:1].id, 'partner_id': partner[:1].id, 'name': row['label'] or row['reference'],
                         'debit': debit, 'credit': credit, 'date_maturity': due or day,
                         'ft_history_match': row['match'] or False}})
        done = set(Move.search([('company_id', '=', self.company_id.id), ('ft_history_ref', 'in', list(entries))]).mapped('ft_history_ref'))
        for ref, lines in entries.items():
            if ref in done:
                continue
            if len({(l['day'], l['journal'].id) for l in lines}) > 1:
                errors.append(f'Entry {ref}: more than one date or journal')
            difference = sum(l['vals']['debit'] - l['vals']['credit'] for l in lines)
            if not self.company_id.currency_id.is_zero(difference):
                errors.append(f'Entry {ref}: debit and credit differ by {difference:.2f}')
            numbers = {ref, lines[0]['reference']} - {''}
            twin = Move.search(['&', ('company_id', '=', self.company_id.id), '&', ('date', '=', lines[0]['day']),
                                '|', ('name', 'in', list(numbers)), ('ref', 'in', list(numbers))], limit=1)
            if twin:
                errors.append(f'Entry {ref}: looks like {twin.display_name}, already in the ERP')
        return {r: l for r, l in entries.items() if r not in done}, errors, done, outside

    def _summary(self, entries, errors, done, outside):
        out = [f'New entries: {len(entries)}   Already imported: {len(done)}   Outside the dates: {len(outside)}   Errors: {len(errors)}']
        out += ['', 'ERRORS'] + errors[:200] if errors else []
        totals = defaultdict(lambda: [0.0, 0.0])
        for lines in entries.values():
            for line in lines:
                key = f'{line["account"].code or "?"} {line["account"].name or ""}'
                totals[key][0] += line['vals']['debit']
                totals[key][1] += line['vals']['credit']
        out += ['', 'TOTALS OF THE NEW ENTRIES (compare with the old system): account | debit | credit | balance']
        out += [f'{k} | {d:.2f} | {c:.2f} | {d - c:.2f}' for k, (d, c) in sorted(totals.items())]
        return '\n'.join(out)

    def _reopen(self):
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id, 'view_mode': 'form', 'target': 'new'}

    def action_check(self):
        self.ensure_one()
        self.result = self._summary(*self._read())
        return self._reopen()

    def action_import(self):
        """Everything or nothing, as drafts: Finance reviews, then posts."""
        self.ensure_one()
        data = self._read()
        if data[1]:
            self.result = self._summary(*data)
            return self._reopen()
        self.env['account.move'].with_company(self.company_id).create([{
            'move_type': 'entry', 'company_id': self.company_id.id, 'date': lines[0]['day'],
            'journal_id': lines[0]['journal'].id, 'ref': lines[0]['reference'] or ref, 'ft_history_ref': ref,
            'line_ids': [(0, 0, l['vals']) for l in lines],
        } for ref, lines in data[0].items()])
        self.result = 'IMPORTED AS DRAFTS\n' + self._summary(*data)
        return self._reopen()

    def action_reconcile(self):
        """Restore the old payment links between posted entries."""
        self.ensure_one()
        lines = self.env['account.move.line'].search([
            ('company_id', '=', self.company_id.id), ('ft_history_match', '!=', False), ('parent_state', '=', 'posted'),
            ('reconciled', '=', False), ('account_id.reconcile', '=', True)])
        count = 0
        for group in lines.grouped(lambda l: (l.ft_history_match, l.account_id, l.partner_id)).values():
            if len(group) > 1 and any(l.balance > 0 for l in group) and any(l.balance < 0 for l in group):
                group.reconcile()
                count += 1
        self.result = f'Payment links restored: {count}'
        return self._reopen()
