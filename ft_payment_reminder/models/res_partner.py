from odoo import api, fields, models

from .payment_reminder_mixin import STOP_SELECTION


class ResPartner(models.Model):
    _inherit = 'res.partner'

    ft_stop_reminder = fields.Selection(
        STOP_SELECTION, string='DND / Stop Invoice Emails', default='no', required=True,
        help='Yes: block manual and automatic customer invoice/credit-note emails, including queued emails. Also stop automatic invoice and pro forma reminders for this customer and its contacts. Printing remains available.')

    ft_dnd = fields.Boolean(
        string='DND (Stop Invoice Emails)', compute='_compute_ft_dnd', inverse='_inverse_ft_dnd',
        help='On: block customer invoice/credit-note emails and automatic reminders.')

    @api.depends("ft_stop_reminder")
    def _compute_ft_dnd(self):
        for partner in self:
            partner.ft_dnd = partner.ft_stop_reminder == 'yes'

    def _inverse_ft_dnd(self):
        for partner in self:
            partner.ft_stop_reminder = 'yes' if partner.ft_dnd else 'no'
