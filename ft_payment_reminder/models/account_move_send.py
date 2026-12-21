from odoo import models


class AccountMoveSend(models.AbstractModel):
    _inherit = 'account.move.send'

    def _get_default_sending_settings(self, move, from_cron=False, **custom_settings):
        settings = super()._get_default_sending_settings(move, from_cron=from_cron, **custom_settings)
        if 'email' in settings.get('sending_methods', ()):
            move._ft_check_invoice_email_dnd()
        return settings

    def _send_mail(self, move, mail_template, **kwargs):
        # Covers manual and batch invoice Send; PDF-only downloads remain available.
        move._ft_check_invoice_email_dnd()
        return super()._send_mail(move, mail_template, **kwargs)
