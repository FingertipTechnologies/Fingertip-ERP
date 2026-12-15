from odoo import models


class MailMail(models.Model):
    _inherit = 'mail.mail'

    def write(self, vals):
        res = super().write(vals)
        if vals.get('state') in ('sent', 'received', 'exception', 'cancel'):
            logs = self.env['ft.payment.reminder.log'].sudo().search([('mail_id', 'in', self.ids)])
            logs._update_from_mail()
        return res
