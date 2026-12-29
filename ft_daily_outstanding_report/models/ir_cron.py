from odoo import models


class IrCron(models.Model):
    _inherit = 'ir.cron'

    def method_direct_trigger(self):
        # "Run Manually" on the report action always builds and sends a fresh mail,
        # even if today's report was already sent; the schedule keeps once-a-day.
        report = self.env.ref('ft_daily_outstanding_report.ir_cron_daily_outstanding_report', raise_if_not_found=False)
        if report and self == report:
            self.browse().check_access('write')
            self.env['res.company']._cron_daily_outstanding_report(force=True)
            self.env['mail.mail'].sudo().search([
                ('ft_collection_report', '=', True), ('state', '=', 'outgoing')]).send()
            return True
        return super().method_direct_trigger()
