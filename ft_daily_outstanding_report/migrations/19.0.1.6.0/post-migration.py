from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    # "Run Manually" on the main action now regenerates; drop the separate action.
    env = api.Environment(cr, SUPERUSER_ID, {})
    env.ref('ft_daily_outstanding_report.ir_cron_daily_outstanding_report_manual', raise_if_not_found=False) \
        and env.ref('ft_daily_outstanding_report.ir_cron_daily_outstanding_report_manual').unlink()
