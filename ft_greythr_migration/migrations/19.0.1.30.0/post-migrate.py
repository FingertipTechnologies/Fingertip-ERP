from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """The new VPF rule books to the account accounts chose for PF."""
    api.Environment(cr, SUPERUSER_ID, {})['hr.payroll.structure']._ft_set_vpf_account()
