from odoo import _, api, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _name = 'account.move'
    _inherit = ['account.move', 'ft.payment.reminder.mixin']

    _ft_reminder_label = 'Invoice'
    _ft_reminder_templates = {
        'before': 'ft_payment_reminder.mail_template_invoice_before_due',
        'overdue': 'ft_payment_reminder.mail_template_invoice_overdue',
    }

    @api.model
    def _ft_reminder_domain(self):
        return [('move_type', '=', 'out_invoice'), ('state', '=', 'posted'),
                ('payment_state', 'in', ('not_paid', 'partial')),
                ('ft_stop_reminder', '=', 'no')]

    def _ft_reminder_partner(self):
        return self.partner_id

    def _ft_reminder_salesperson(self):
        return self.invoice_user_id

    def _ft_reminder_due_date(self):
        return self.invoice_date_due or self.invoice_date

    def _ft_reminder_amount(self):
        return self.amount_residual

    def _ft_check_invoice_email_dnd(self):
        blocked = self.filtered(lambda move: move.move_type in ('out_invoice', 'out_refund')
                                and move._ft_reminder_stopped())
        if blocked:
            raise UserError(_('Email blocked by DND for: %s. Clear DND on the invoice/customer to allow sending.',
                              ', '.join(blocked.mapped('display_name'))))

    def _notify_thread_by_email(self, message, recipients_data, **kwargs):
        # Keep chatter/in-app notices, but do not email invoice messages under DND.
        self.ensure_one()
        if self.move_type in ('out_invoice', 'out_refund') and self._ft_reminder_stopped():
            return False
        return super()._notify_thread_by_email(message, recipients_data, **kwargs)
