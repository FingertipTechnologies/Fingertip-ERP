import logging

from odoo import fields, models

_logger = logging.getLogger(__name__)


class WhatsappTemplate(models.Model):
    _inherit = 'whatsapp.template'

    ft_reminder_kind = fields.Selection(
        [('before', 'Before Due Date'), ('overdue', 'Overdue')], string='Payment Reminder',
        help='Send this template for payment reminders on its document type.')


class FtPaymentReminderLog(models.Model):
    _inherit = 'ft.payment.reminder.log'

    channel = fields.Selection(selection_add=[('whatsapp', 'WhatsApp')], ondelete={'whatsapp': 'cascade'})
    wa_message_id = fields.Many2one('whatsapp.message', readonly=True, index=True, ondelete='set null')


class WhatsappMessage(models.Model):
    _inherit = 'whatsapp.message'

    def write(self, vals):
        res = super().write(vals)
        if 'state' in vals:
            for log in self.env['ft.payment.reminder.log'].sudo().search([('wa_message_id', 'in', self.ids)]):
                message = log.wa_message_id
                if message.state in ('sent', 'delivered', 'read', 'replied', 'received'):
                    log.write({'state': 'sent', 'failure_reason': False})
                elif message.state in ('error', 'bounced', 'cancel'):
                    log.write({'state': 'failed', 'failure_reason': message.failure_reason or message.failure_type or message.state})
        return res


class FtPaymentReminderMixin(models.AbstractModel):
    _inherit = 'ft.payment.reminder.mixin'

    def _ft_send_reminder(self, kind, today):
        emailed = super()._ft_send_reminder(kind, today)
        messaged = self._ft_send_whatsapp(kind)
        if messaged and not emailed:
            self.ft_reminder_last_date = today
        return emailed or messaged

    def _ft_send_whatsapp(self, kind):
        self.ensure_one()
        template = self.env['whatsapp.template'].sudo().search([
            ('ft_reminder_kind', '=', kind), ('model', '=', self._name), ('status', '=', 'approved'),
            '|', ('wa_account_id.allowed_company_ids', '=', False),
            ('wa_account_id.allowed_company_ids', 'in', self.company_id.ids)], limit=1)
        if not template:
            return False
        partner = self._ft_reminder_partner()
        try:
            with self.env.cr.savepoint():
                composer = self.env['whatsapp.composer'].sudo().create({
                    'res_model': self._name, 'res_ids': str(self.ids),
                    'wa_template_id': template.id, 'batch_mode': True})
                message = composer._create_whatsapp_messages(force_create=True)
                failed = message.state == 'error'
                self._ft_log_reminder(
                    kind, channel='whatsapp', wa_message_id=message.id, recipient=message.mobile_number,
                    state='failed' if failed else 'queued',
                    failure_reason='Customer has no valid phone number' if failed else False)
                if not failed:
                    message._send(force_send_by_cron=True)
        except Exception as exc:  # a WhatsApp problem never blocks the email
            _logger.exception('WhatsApp reminder failed for %s', self)
            self._ft_log_reminder(kind, channel='whatsapp', state='failed', recipient=partner.phone, failure_reason=str(exc))
            return False
        return not failed
