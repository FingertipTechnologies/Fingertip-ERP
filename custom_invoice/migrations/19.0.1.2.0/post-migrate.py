from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    # The terms record is noupdate: apply the agreed name and wording here.
    env = api.Environment(cr, SUPERUSER_ID, {})
    term = env.ref('custom_invoice.payment_term_5_days', raise_if_not_found=False)
    if term:
        term.write({'name': '5 days from the date of invoice',
                    'note': '<p>Payment Terms - 5 days from the date of invoice.</p>'})
    # Drafts follow the new rule; posted invoices keep their due dates.
    if term:
        env['account.move'].search([('move_type', '=', 'out_invoice'), ('state', '=', 'draft')]) \
            .write({'invoice_payment_term_id': term.id})
        env['sale.order'].search([('state', 'in', ('draft', 'sent'))]).write({'payment_term_id': term.id})
