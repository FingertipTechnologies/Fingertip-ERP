"""Send the reminders from support@: Outlook refuses finance@ as the sender.

The templates are noupdate, so an upgrade alone would keep the old sender."""
from odoo import SUPERUSER_ID, api

TEMPLATES = ('mail_template_invoice_overdue', 'mail_template_invoice_before_due',
             'mail_template_proforma_overdue', 'mail_template_proforma_before_due')


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for name in TEMPLATES:
        template = env.ref(f'ft_payment_reminder.{name}', raise_if_not_found=False)
        if template:
            template.email_from = 'support@fingertipplus.com'
