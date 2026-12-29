from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    # Old queued bodies still contain invoice/proforma sections. Cancel those; the next run builds the new report.
    mails = env['mail.mail'].search([
        ('model', '=', 'res.company'), ('state', 'in', ['outgoing', 'exception']),
        ('subject', '=like', 'Daily Outstanding Report - %')])
    companies = env['res.company'].browse(mails.mapped('res_id')).exists()
    mails.write({'state': 'cancel', 'failure_reason': 'Replaced by the collection-only report.'})
    companies.write({'daily_outstanding_last_date': False})
