"""Where employees see their payslips: the ERP portal and the PMS portal."""
from odoo import api, models


class FtPortalPayslips(models.AbstractModel):
    _inherit = 'ft.portal.payslips'

    @api.model
    def _slips(self, employee):
        slips = super()._slips(employee)
        return slips - slips.filtered_domain(slips._ft_hidden_domain())


class PmsApi(models.AbstractModel):
    _inherit = 'ft.pms.api'

    def _payslips(self, employee):
        slips = super()._payslips(employee)
        return slips - slips.filtered_domain(slips._ft_hidden_domain())
