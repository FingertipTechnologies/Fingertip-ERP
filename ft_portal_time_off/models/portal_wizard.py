# -*- coding: utf-8 -*-
from odoo import models


class PortalWizardUser(models.TransientModel):
    _inherit = 'portal.wizard.user'

    def action_grant_access(self):
        action = super().action_grant_access()
        # A login given back to a former portal user is reactivated, not created.
        self.partner_id.sudo().with_context(active_test=False).user_ids._ft_link_employees()
        return action

    def _send_email(self):
        """Invitations from the employee's "Create Portal User" come from the time off
        sender (Settings > Time Off > Emails From, e.g. support@), not from whoever
        clicked the button (HR, 1-Dec-2026). Other portal invitations are unchanged."""
        sender = self.env.context.get('ft_invitation_email_from')
        if not sender:
            return super()._send_email()
        self.ensure_one()
        template = self.env.ref('auth_signup.portal_set_password_email')
        self.user_id.sudo().partner_id.signup_prepare()
        template.with_context(dbname=self.env.cr.dbname, lang=self.user_id.sudo().lang,
                              welcome_message=self.wizard_id.welcome_message, medium='portalinvite').send_mail(
            self.user_id.id, force_send=True, email_values={'email_from': sender})
        return True
