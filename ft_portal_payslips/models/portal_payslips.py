"""What the employee portal's Payslips page shows.

Agreed with HR (30-Nov-2026): employees log in to the portal and see only
their own payslips, and only once they are Paid; every paid month shows,
from April 2026 (the greytHR history months included). The PDF is the one
HR prints for that payslip.
"""
from odoo import api, models

EARNING_CATEGORIES = ('BASIC', 'ALW', 'FT_NTA')   # GROSS includes the non-taxable allowance, as greytHR's
HISTORY_STRUCTURE = 'ft_greythr_migration.greythr_history_structure'


def financial_year(day):
    return day.year if day.month >= 4 else day.year - 1


def inr(amount):
    """Rupees in the Indian grouping, whole rupees: 341112 -> '₹3,41,112'."""
    number = int(round(amount or 0))
    digits = str(abs(number))
    if len(digits) > 3:
        head, tail, groups = digits[:-3], digits[-3:], []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        digits = ','.join(([head] if head else []) + groups) + ',' + tail
    return ('-' if number < 0 else '') + '₹' + digits


def fy_label(start):
    return '%s–%02d' % (start, (start + 1) % 100)


class FtPortalPayslips(models.AbstractModel):
    _name = 'ft.portal.payslips'
    _description = 'Employee portal: payslips'

    @api.model
    def _slips(self, employee):
        """The employee's paid payslips, newest first. Always filtered by employee."""
        if not employee:
            return self.env['hr.payslip'].sudo().browse()
        return self.env['hr.payslip'].sudo().search(
            [('employee_id', '=', employee.id), ('state', '=', 'paid')], order='date_from desc, id desc')

    @api.model
    def _slip(self, employee, slip_id):
        """One of the employee's paid payslips, or an empty record."""
        slips = self._slips(employee)
        return slips.filtered(lambda s: s.id == slip_id)[:1]

    @api.model
    def _days(self, slip):
        history = self.env.ref(HISTORY_STRUCTURE, raise_if_not_found=False)
        if history and slip.struct_id == history:
            inputs = {line.input_type_id.code: line.amount for line in slip.input_line_ids}
            days = inputs.get('HIST_DAYS') or ((slip.date_to - slip.date_from).days + 1)
            return days, inputs.get('HIST_LOP', 0.0)
        days, _effective, lop = slip._greythr_days()
        return days, lop

    @api.model
    def _slip_values(self, slip):
        lines = slip.line_ids.filtered('total').sorted('sequence')
        category = lambda line: line.salary_rule_id.category_id.code
        earnings = [(line.name, line.total) for line in lines if category(line) in EARNING_CATEGORIES]
        deductions = [(line.name, -line.total) for line in lines if category(line) == 'DED']
        nta = sum(line.total for line in lines if category(line) == 'FT_NTA')
        total = lambda code: sum(lines.filtered(lambda line: line.code == code).mapped('total'))
        gross, net = total('GROSS'), total('NET')
        deducted = sum(amount for _name, amount in deductions)
        days, lop = self._days(slip)
        whole = net + deducted or 1.0
        return {
            'slip': slip, 'id': slip.id,
            'month': slip.date_from.strftime('%B %Y'), 'short': slip.date_from.strftime('%b %y'),
            'fy': financial_year(slip.date_from),
            'earnings': earnings, 'deductions': deductions, 'nta': nta,
            'gross': gross, 'net': net, 'deducted': deducted,
            'days': days, 'lop': lop, 'paid_days': days - lop, 'paid_on': slip.paid_date,
            'net_share': round(net / whole * 100, 2), 'ded_share': round(deducted / whole * 100, 2),
            'pf': -total('PF') - total('VPF'), 'pt': -total('PT'),
        }

    @api.model
    def _page_values(self, employee, slip_id=None, fy=None):
        slips = self._slips(employee)
        years = sorted({financial_year(slip.date_from) for slip in slips}, reverse=True)
        selected = slips.filtered(lambda s: s.id == slip_id)[:1] if slip_id else self.env['hr.payslip']
        if not selected and fy in years:
            selected = slips.filtered(lambda s: financial_year(s.date_from) == fy)[:1]
        selected = selected or slips[:1]
        year = financial_year(selected.date_from) if selected else (years[0] if years else None)
        in_year = slips.filtered(lambda s: financial_year(s.date_from) == year)
        months = [self._slip_values(slip) for slip in in_year]
        current = next((m for m in months if m['id'] == selected.id), None)
        to_date = [m for m in months if current and m['slip'].date_from <= current['slip'].date_from]
        bank = employee.sudo().primary_bank_account_id
        pan = employee.sudo().l10n_in_pan or ''
        return {
            'ft_employee': employee,
            'ft_inr': inr,
            'ft_months': months,
            'ft_current': current,
            'ft_years': [(y, fy_label(y)) for y in years],
            'ft_year': year, 'ft_year_label': fy_label(year) if year else '',
            'ft_ytd': {
                'gross': sum(m['gross'] for m in to_date), 'pf': sum(m['pf'] for m in to_date),
                'pt': sum(m['pt'] for m in to_date), 'net': sum(m['net'] for m in to_date),
            },
            'ft_bank': ('%s ···· %s' % (bank.bank_id.name or '', (bank.acc_number or '')[-4:])).strip() if bank else '',
            'ft_pan': ('······' + pan[-4:]) if pan else '',
            'ft_job': employee.sudo().job_title or employee.sudo().job_id.name or '',
        }
