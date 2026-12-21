from odoo import fields, models
from .res_company import COLLECTION_RECIPIENTS


class MailMail(models.Model):
    _inherit = 'mail.mail'

    ft_collection_report = fields.Boolean(copy=False, readonly=True)

    def _send(self, *args, **kwargs):
        # Enforce at delivery too: old queue entries or edited recipients cannot leak the report.
        reports = self.filtered(lambda mail: mail.ft_collection_report or (mail.model == 'res.company' and (
            (mail.subject or '').startswith('Collection Insights - ')
            or (mail.subject or '').startswith('Daily Outstanding Report - '))))
        if reports:
            reports.write({'email_to': ', '.join(COLLECTION_RECIPIENTS),
                           'email_cc': False, 'recipient_ids': [(5, 0, 0)]})
        return super()._send(*args, **kwargs)
