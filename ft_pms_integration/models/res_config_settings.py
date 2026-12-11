from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    ft_pms_token = fields.Char(string='PMS API Token', config_parameter='ft_pms_integration.token', groups='base.group_system')
