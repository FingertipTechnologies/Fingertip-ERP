import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Paid payslips keep the bank details they print from now on.

    Until now every payslip printed the employee's current bank account. Paid
    payslips get today's account saved on them. Where the change history shows
    an account changed after a payslip's month, that payslip may have been paid
    into the old account: those are logged for HR to correct on the payslip.
    """
    env = api.Environment(cr, SUPERUSER_ID, {'tracking_disable': True})
    slips = env['hr.payslip'].search([('state', '=', 'paid')])
    slips._ft_save_paid_bank()

    cr.execute("""
        SELECT employee_id, MAX(changed) FROM (
            SELECT m.res_id AS employee_id, m.date AS changed
              FROM mail_tracking_value t
              JOIN ir_model_fields f ON f.id = t.field_id
              JOIN mail_message m ON m.id = t.mail_message_id
             WHERE m.model = 'hr.employee' AND f.model = 'hr.employee'
               AND f.name = 'bank_account_ids'
            UNION ALL
            SELECT rel.employee_id, m.date
              FROM mail_tracking_value t
              JOIN ir_model_fields f ON f.id = t.field_id
              JOIN mail_message m ON m.id = t.mail_message_id
              JOIN employee_bank_account_rel rel ON rel.bank_account_id = m.res_id
             WHERE m.model = 'res.partner.bank' AND f.model = 'res.partner.bank'
               AND f.name IN ('acc_number', 'bank_id')
        ) changes GROUP BY employee_id
    """)
    changed = dict(cr.fetchall())
    to_check = slips.filtered(lambda slip: slip.employee_id.id in changed
                              and slip.date_to < changed[slip.employee_id.id].date())
    if to_check:
        _logger.warning(
            "Bank account changed after these payslips; check the bank details saved on them: %s",
            ', '.join(f'{slip.employee_id.name} ({slip.date_from:%b %Y})' for slip in to_check))
    _logger.info("Saved bank details on %d paid payslips.", len(slips))
