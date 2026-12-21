from odoo import _, models


class MailMail(models.Model):
    _inherit = 'mail.mail'

    def write(self, vals):
        res = super().write(vals)
        if vals.get('state') in ('sent', 'received', 'exception', 'cancel'):
            logs = self.env['ft.payment.reminder.log'].sudo().search([('mail_id', 'in', self.ids)])
            logs._update_from_mail()
        return res

    def _ft_filter_invoice_dnd(self):
        invoice_mails = self.filtered(lambda mail: mail.model == 'account.move' and mail.res_id)
        moves = self.env['account.move'].sudo().browse(invoice_mails.mapped('res_id')).exists()
        blocked_ids = set(moves.filtered(lambda move: move.move_type in ('out_invoice', 'out_refund')
                                        and move._ft_reminder_stopped()).ids)
        blocked = invoice_mails.filtered(lambda mail: mail.res_id in blocked_ids)
        if blocked:
            blocked.write({'state': 'cancel', 'failure_reason': _('Blocked by invoice/customer DND.')})
        return self - blocked

    def send(self, *args, **kwargs):
        allowed = self._ft_filter_invoice_dnd()
        if not allowed:
            return True
        return super(MailMail, allowed).send(*args, **kwargs)

    def _send(self, *args, **kwargs):
        # Recheck at actual delivery, including mail created before DND was enabled.
        allowed = self._ft_filter_invoice_dnd()
        if not allowed:
            return True
        return super(MailMail, allowed)._send(*args, **kwargs)
