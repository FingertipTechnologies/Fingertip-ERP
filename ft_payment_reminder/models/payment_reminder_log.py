from odoo import fields, models


class FtPaymentReminderLog(models.Model):
    _name = 'ft.payment.reminder.log'
    _description = 'Payment Reminder Log'
    _order = 'id desc'
    _rec_name = 'document_name'

    create_date = fields.Datetime(string='Date', readonly=True)
    document_name = fields.Char(string='Document', readonly=True)
    res_model = fields.Char(readonly=True, index=True)
    res_id = fields.Many2oneReference(model_field='res_model', readonly=True, index=True)
    partner_id = fields.Many2one('res.partner', string='Customer', readonly=True, index=True)
    company_id = fields.Many2one('res.company', readonly=True)
    kind = fields.Selection([('before', 'Before Due Date'), ('overdue', 'Overdue')],
                            string='Reminder', readonly=True)
    channel = fields.Selection([('email', 'Email')], default='email', readonly=True)
    recipient = fields.Char(string='Sent To', readonly=True)
    due_date = fields.Date(readonly=True)
    currency_id = fields.Many2one('res.currency', readonly=True)
    amount = fields.Monetary(string='Outstanding', readonly=True)
    state = fields.Selection([('queued', 'Queued'), ('sent', 'Sent'), ('failed', 'Failed')],
                             string='Status', default='queued', readonly=True, index=True)
    failure_reason = fields.Char(readonly=True)
    mail_id = fields.Many2one('mail.mail', readonly=True, index=True, ondelete='set null')

    def _update_from_mail(self):
        """Bring the log in line with what the mail server answered."""
        for log in self:
            mail = log.mail_id
            if mail.state in ('sent', 'received'):
                log.write({'state': 'sent', 'failure_reason': False})
            elif mail.state in ('exception', 'cancel'):
                log.write({
                    'state': 'failed',
                    'failure_reason': mail.failure_reason
                    or ('Email cancelled' if mail.state == 'cancel' else 'Email not delivered'),
                })

    def action_open_document(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': self.res_model,
                'res_id': self.res_id, 'view_mode': 'form'}
