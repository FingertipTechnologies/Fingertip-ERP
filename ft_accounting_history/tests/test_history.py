import base64

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestHistory(TransactionCase):

    def test_import(self):
        company = self.env.company
        partner = self.env['res.partner'].create({'name': 'History Customer X'})
        find = lambda kind: self.env['account.account'].search([('account_type', '=', kind), ('company_ids', 'in', company.id)], limit=1).code
        rec, inc, cash = find('asset_receivable'), find('income'), find('asset_cash')
        head = 'entry,date,journal,account,partner,reference,label,debit,credit,due_date,match\n'
        good = (f'O1,2017-05-01,MISC,{rec},{partner.name},INV9,sale,1000,0,2017-05-31,m1\nO1,2017-05-01,MISC,{inc},,INV9,sale,0,1000,,\n'
                f'O2,2017-06-01,MISC,{cash},,P9,pay,400,0,,\nO2,2017-06-01,MISC,{rec},{partner.name},P9,pay,0,400,,m1\n'
                f'O3,2015-01-01,MISC,{cash},,P9,pay,400,0,,\n')

        def wizard(body):
            return self.env['ft.accounting.history.import'].create({'file': base64.b64encode((head + body).encode())})
        count = lambda: self.env['account.move'].search_count([('ft_history_ref', 'in', ('O1', 'O2', 'O3'))])
        bad = wizard(good.replace('1000,0,', '999,0,').replace(inc + ',', 'NOPE,'))
        bad.action_import()
        self.assertIn('account NOPE not found', bad.result)
        self.assertIn('differ', bad.result)
        self.assertEqual(count(), 0)
        run = wizard(good)
        run.action_check()
        self.assertEqual(count(), 0)
        run.action_import()
        self.assertEqual(count(), 2, run.result)
        wizard(good).action_import()
        self.assertEqual(count(), 2, 'no duplicates')
        moves = self.env['account.move'].search([('ft_history_ref', 'in', ('O1', 'O2'))])
        self.assertEqual(set(moves.mapped('state')), {'draft'})
        moves.action_post()
        run.action_reconcile()
        line = moves.line_ids.filtered(lambda l: l.debit == 1000)
        self.assertEqual(line.amount_residual, 600)
        self.assertEqual(str(line.date_maturity), '2017-05-31')
