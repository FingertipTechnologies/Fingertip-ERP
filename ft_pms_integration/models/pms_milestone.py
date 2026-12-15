from odoo import Command, _, fields, models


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
    amount = fields.Monetary(string='Amount (before tax)', readonly=True)
    billing_date = fields.Date(readonly=True)
    evidence = fields.Text(string='Acceptance Evidence', readonly=True)
    approved_by = fields.Char(readonly=True)
    delivery_status = fields.Char(readonly=True)
    invoice_id = fields.Many2one('account.move', readonly=True, ondelete='restrict')
    invoice_state = fields.Selection(related='invoice_id.state', string='Invoice Status')
    payment_state = fields.Selection(related='invoice_id.payment_state', string='Payment Status')

    _pms_unique = models.Constraint('UNIQUE(company_id, pms_id)', 'This PMS milestone is already in the ERP.')

    def _line_values(self):
        return {'name': f'{self.project_name} - {self.name}', 'quantity': 1, 'price_unit': self.amount}

    def _create_draft_invoice(self):
        for milestone in self:
            move = self.env['account.move'].with_company(milestone.company_id).with_context(
                default_move_type='out_invoice').create({
                    'move_type': 'out_invoice', 'partner_id': milestone.partner_id.id,
                    'currency_id': milestone.currency_id.id, 'invoice_date': milestone.billing_date,
                    'invoice_origin': milestone.contract_ref or False,
                    'invoice_line_ids': [Command.create(milestone._line_values())],
                })
            milestone.invoice_id = move
            move.message_post(body=_(
                'Draft created from PMS milestone %(name)s, approved by %(who)s. Evidence: %(evidence)s. '
                'Check the product, taxes and customer before posting.',
                name=milestone.name, who=milestone.approved_by, evidence=milestone.evidence))

    def _update_draft_invoice(self):
        """Refresh a draft from PMS without undoing Finance's taxes/account."""
        self.ensure_one()
        move = self.invoice_id
        vals = {'partner_id': self.partner_id.id, 'currency_id': self.currency_id.id, 'invoice_date': self.billing_date}
        vals = {k: v for k, v in vals.items() if (move[k].id if move._fields[k].relational else move[k]) != v}
        if vals:
            move.write(vals)
        lines = move.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        if len(lines) == 1:
            lines.write(self._line_values())

    def _pms_values(self):
        self.ensure_one()
        move = self.invoice_id
        credits = move.reversal_move_ids.filtered(lambda m: m.state == 'posted')
        posted = move.state == 'posted'
        credited = sum(credits.mapped('amount_total'))
        # what credit notes settled is not money received
        applied = sum(p['amount'] for p in move._get_all_reconciled_invoice_partials()
                      if p['aml'].move_id.move_type == 'out_refund') if posted else 0
        return {
            'pms_id': self.pms_id,
            'invoice_number': move.name if move.name not in (False, '/') else '',
            'invoice_status': move.state,
            'payment_status': move.payment_state if posted else 'not_paid',
            'due_date': move.invoice_date_due or '',
            'currency': move.currency_id.name,
            'invoiced': move.amount_total,
            'paid': max(move.amount_total - move.amount_residual - applied, 0) if posted else 0,
            'outstanding': move.amount_residual if posted else 0,
            'credited': credited,
            'credit_notes': ', '.join(credits.mapped('name')),
        }

    def action_open_invoice(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'account.move', 'res_id': self.invoice_id.id, 'view_mode': 'form'}
