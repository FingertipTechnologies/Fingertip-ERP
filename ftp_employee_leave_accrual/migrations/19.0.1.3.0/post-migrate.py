# -*- coding: utf-8 -*-
"""Only "Sick Leave" is used: hide Odoo's own "Sick Time Off" type."""
from odoo import api, SUPERUSER_ID

from odoo.addons.ftp_employee_leave_accrual.models.leave_policy_setup import (
    archive_standard_sick_type,
)


def migrate(cr, version):
    archive_standard_sick_type(api.Environment(cr, SUPERUSER_ID, {}))
