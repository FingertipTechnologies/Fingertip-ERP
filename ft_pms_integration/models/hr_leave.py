from odoo import fields, models


class HrLeave(models.Model):
    _inherit = 'hr.leave'

    ft_pms_ref = fields.Char(string='PMS Reference', copy=False, readonly=True, index='btree_not_null')
    ft_pms_refuse_reason = fields.Char(string='Refusal Reason (PMS)', copy=False, readonly=True)

    ft_pms_manager_id = fields.Many2one(
        'hr.employee', string='Manager Approval (PMS)', copy=False, readonly=True,
        help='The manager approved in PMS; HR still has to approve.')

    _ft_pms_ref_unique = models.Constraint('UNIQUE(ft_pms_ref)', 'This PMS leave request is already in the ERP.')
