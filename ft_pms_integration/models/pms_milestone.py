from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


class FtPmsMilestone(models.Model):
    _name = 'ft.pms.milestone'
    _description = 'PMS Billing Milestone'
    _order = 'billing_date desc, id desc'

    pms_id = fields.Char(string='PMS Milestone ID', required=True, readonly=True)
    company_id = fields.Many2one('res.company', required=True, readonly=True)
    name = fields.Char(string='Milestone', required=True, readonly=True)
    project_name = fields.Char(string='Project', readonly=True)
    contract_ref = fields.Char(string='Contract', readonly=True)
    partner_id = fields.Many2one('res.partner', string='Customer', required=True, readonly=True)
    currency_id = fields.Many2one('res.currency', required=True, readonly=True)

    amount = fields.Monetary(
        string='Milestone Amount',
        currency_field='currency_id',
        readonly=True
    )

    billing_date = fields.Date(readonly=True)
    evidence = fields.Text(string='Acceptance Evidence', readonly=True)
    approved_by = fields.Char(readonly=True)
    delivery_status = fields.Char(string='PMS Status', readonly=True)
    due_date = fields.Date(readonly=True, required=True)
    description = fields.Text(readonly=True)

    billing_status = fields.Selection([
        ('to_invoice', 'To Invoice'),
        ('client_approved', 'Client Approved'),
        ('invoiced', 'Invoice Raised'),
        ('partial', 'Part Paid'),
        ('paid', 'Paid'),
    ], string='Billing Status', default='to_invoice',
       required=True, readonly=True)

    invoice_id = fields.Many2one(
        'account.move',
        readonly=True,
        ondelete='restrict'
    )

    invoice_state = fields.Selection(
        related='invoice_id.state',
        string='Invoice Status'
    )

    # Compatibility for existing database views until the module is upgraded.
    payment_state = fields.Selection(related='payment_status', readonly=True)

    invoice_number = fields.Char(string='Invoice Number')
    invoice_due_date = fields.Date(string='Invoice Due Date')

    invoiced_amount = fields.Monetary(
        string='Invoiced Amount',
        currency_field='currency_id'
    )

    paid_amount = fields.Monetary(
        string='Total Paid Amount',
        currency_field='currency_id'
    )

    outstanding_amount = fields.Monetary(
        string='Outstanding Amount',
        currency_field='currency_id',
        compute='_compute_payment_amounts',
        store=True
    )

    payment_status = fields.Selection([
        ('not_paid', 'Not Paid'),
        ('in_payment', 'In Payment'),
        ('partial', 'Partially Paid'),
        ('paid', 'Paid'),
    ], compute='_compute_payment_amounts', store=True,
       string='Payment Status')

    _pms_unique = models.Constraint(
        'UNIQUE(company_id, pms_id)',
        'This PMS milestone is already in the ERP.'
    )

    @api.depends(
        'invoiced_amount',
        'paid_amount',
        'invoice_id.payment_state',
        'invoice_id.amount_residual',
        'invoice_id.state'
    )
    def _compute_payment_amounts(self):
        for rec in self:
            if rec.invoice_id.state == 'posted':
                rec.outstanding_amount = rec.invoice_id.amount_residual
                rec.payment_status = (
                    'paid' if rec.invoice_id.payment_state == 'paid'
                    else 'in_payment' if rec.invoice_id.payment_state == 'in_payment'
                    else 'partial' if rec.invoice_id.payment_state == 'partial'
                    else 'not_paid'
                )
            else:
                rec.outstanding_amount = max(
                    rec.invoiced_amount - rec.paid_amount, 0
                )

                if rec.invoiced_amount and rec.paid_amount >= rec.invoiced_amount:
                    rec.payment_status = 'paid'
                elif rec.paid_amount > 0:
                    rec.payment_status = 'partial'
                else:
                    rec.payment_status = 'not_paid'

    def _current_billing_status(self):
        self.ensure_one()
        order = list(dict(self._fields['billing_status'].selection))
        from_invoice = 'to_invoice'

        if self.invoice_id.state == 'posted':
            from_invoice = {
                'paid': 'paid',
                'in_payment': 'invoiced',
                'partial': 'partial'
            }.get(self.invoice_id.payment_state, 'invoiced')

        return max(
            self.billing_status,
            from_invoice,
            key=order.index
        )

    def _set_billing_status(self, status, allowed_from):
        if not self.env.user.has_group('account.group_account_invoice'):
            raise AccessError(_('Only the payment team updates milestones.'))

        labels = dict(self._fields['billing_status'].selection)

        for milestone in self:
            current = milestone._current_billing_status()

            if current not in allowed_from:
                raise UserError(_(
                    'Milestone "%(name)s" is %(current)s: it cannot be set to %(new)s.',
                    name=milestone.name,
                    current=labels[current],
                    new=labels[status]
                ))

        self.sudo().write({'billing_status': status})

    def action_mark_client_approved(self):
        self._set_billing_status('client_approved', ('to_invoice',))

    def action_mark_invoiced(self):
        for rec in self:
            if not rec.invoice_number or rec.invoiced_amount <= 0:
                raise UserError(_(
                    'Enter the Invoice Number and Invoiced Amount before marking this milestone as Invoice Raised.'
                ))

        self._set_billing_status(
            'invoiced',
            ('client_approved', 'to_invoice')
        )

    def action_mark_partial(self):
        for rec in self:
            if not 0 < rec.paid_amount < rec.invoiced_amount:
                raise UserError(_(
                    'Total Paid Amount must be greater than zero and less than the Invoiced Amount.'
                ))

        self._set_billing_status('partial', ('invoiced',))

    def action_mark_paid(self):
        for rec in self:
            if rec.invoice_id.state == 'posted':
                continue

            if rec.invoiced_amount <= 0:
                raise UserError(_('Enter the Invoiced Amount first.'))

            rec.sudo().write({
                'paid_amount': rec.invoiced_amount
            })

        self._set_billing_status('paid', ('invoiced', 'partial'))

    def _pms_values(self):
        self.ensure_one()

        move = self.invoice_id
        posted = move.state == 'posted'

        if posted:
            credits = move.reversal_move_ids.filtered(
                lambda m: m.state == 'posted'
            )
            credited = sum(credits.mapped('amount_total'))
            applied = sum(
                p['amount']
                for p in move._get_all_reconciled_invoice_partials()
                if p['aml'].move_id.move_type == 'out_refund'
            )
            paid = max(
                move.amount_total - move.amount_residual - applied, 0
            )
            invoiced = move.amount_total
            outstanding = move.amount_residual
        else:
            credits = self.env['account.move']
            credited = 0
            paid = self.paid_amount
            invoiced = self.invoiced_amount
            outstanding = self.outstanding_amount

        return {
            'pms_id': self.pms_id,
            'billing_status': self._current_billing_status(),
            'invoice_number': (
                move.name if posted and move.name not in (False, '/')
                else self.invoice_number or ''
            ),
            'invoice_status': (
                move.state if move else
                'posted' if self.billing_status in (
                    'invoiced', 'partial', 'paid'
                ) else ''
            ),
            'payment_status': self.payment_status,
            'due_date': (
                move.invoice_date_due or ''
                if posted else self.invoice_due_date or ''
            ),
            'currency': self.currency_id.name,
            'invoiced': invoiced,
            'paid': paid,
            'outstanding': outstanding,
            'credited': credited,
            'credit_notes': ', '.join(credits.mapped('name')),
        }

    def action_open_milestone(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'ft.pms.milestone',
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(self.env.ref('ft_pms_integration.view_pms_milestone_form').id, 'form')],
            'target': 'current',
        }

    def action_open_invoice(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': self.invoice_id.id,
            'view_mode': 'form'
        }


class ResPartner(models.Model):
    _inherit = 'res.partner'

    ft_pms_milestone_ids = fields.One2many(
        'ft.pms.milestone',
        'partner_id',
        string='PMS Milestones',
        readonly=True
    )