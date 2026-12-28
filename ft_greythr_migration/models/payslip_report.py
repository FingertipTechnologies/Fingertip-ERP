import base64

from odoo import fields, models
from odoo.tools import file_open, format_date, format_datetime

from .payroll import NATIVE_COMPONENTS


PAID_BANK_FIELDS = ('ft_paid_bank_name', 'ft_paid_bank_acc_number', 'ft_paid_bank_ifsc')


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    # The salary account a payslip was paid into, saved when it is paid, so a
    # later change of the employee's bank account does not rewrite old payslips.
    ft_paid_bank_name = fields.Char('Bank Name', copy=False, tracking=True)
    ft_paid_bank_acc_number = fields.Char('Bank Account No', copy=False, tracking=True)
    ft_paid_bank_ifsc = fields.Char('Bank IFSC', copy=False, tracking=True)

    def _ft_current_bank_values(self):
        """The employee's salary account as it is today."""
        self.ensure_one()
        bank = self.employee_id.sudo().primary_bank_account_id
        return {
            'ft_paid_bank_name': bank.bank_id.name or False,
            'ft_paid_bank_acc_number': bank.acc_number or False,
            # bank_bic fallback: banks whose IFSC still sits in the BIC field.
            'ft_paid_bank_ifsc': bank.bank_ifsc or bank.bank_bic or False,
        }

    def _ft_save_paid_bank(self):
        """Keep details already saved: a payslip paid again stays on its account."""
        for slip in self.filtered(lambda s: not any(s[name] for name in PAID_BANK_FIELDS)):
            slip.write(slip._ft_current_bank_values())

    def action_payslip_paid(self):
        unpaid = self.filtered(lambda slip: slip.state != 'paid')
        result = super().action_payslip_paid()
        unpaid.filtered(lambda slip: slip.state == 'paid')._ft_save_paid_bank()
        return result

    def _ft_report_bank(self):
        """Paid payslips print the account they were paid into; others the current one."""
        self.ensure_one()
        values = ({name: self[name] for name in PAID_BANK_FIELDS} if self.state == 'paid'
                  else self._ft_current_bank_values())
        return {name: value or '' for name, value in values.items()}

    def _ft_report_values(self):
        """Report actual computed lines; never recompute salary or round it to match a sample."""
        self.ensure_one()
        version = self.version_id
        employee = self.employee_id
        ctc = version.greythr_ctc_id
        history = self._ft_is_history()
        specs = [
            ('BASIC', 'BASIC', 'full_basic'), ('HRA', 'HRA', 'full_hra'),
            ('SPL', 'SPECIAL ALLOWANCE', 'full_special_allowance'),
            ('MEAL', 'MEAL ALLOWANCE', 'full_meal_allowance'),
            ('LTA', 'LEAVE TRAVEL ALLOWANCE', 'full_leave_travel_allowance'),
            ('CAR', 'CONVEYANCE ALLOWANCE', 'full_conveyance'),
            ('MOB', 'TELEPHONE ALLOWANCE', 'full_telephone_charges'),
            ('MEDALW', 'MEDICAL ALLOWANCE', 'full_medical_allowance'),
            ('CONSULT', 'CONSULTANCY FEES', 'full_consultancy_fees'),
            ('EDUALW', 'CHILDREN EDUCATION ALLOWANCE', 'full_children_education_allowance'),
            ('ATTIRE', 'ATTIRE ALLOWANCE', 'full_attire_allowance'),
            ('BOOKS', 'BOOKS AND PERIODICALS', 'full_book_and_periodicals'),
            ('GROSS_RECON', 'GROSS RECONCILIATION', 'gross_difference'),
            ('NTA', 'NON-TAXABLE ALLOWANCE', 'full_non_taxable_allowance'),
        ]
        earnings = []
        seen = set()
        for code, label, source in specs:
            lines = self.line_ids.filtered(lambda line: line.code == code and line.appears_on_payslip)
            actual = sum(lines.mapped('total'))
            if history:
                # greytHR's own figures; today's salary is not that month's master.
                master = actual
            else:
                master = (version[NATIVE_COMPONENTS[source]] if source in NATIVE_COMPONENTS else ctc[source]) if ctc else 0
            # Keep master salary visible for a fully unpaid month.
            if lines and (actual or master):
                earnings.append({'name': label, 'master': master, 'actual': actual})
            seen.add(code)
        for line in self.line_ids.filtered(lambda l: l.appears_on_payslip and
                l.category_id.code in ('BASIC', 'ALW') and l.code not in seen and l.total):
            earnings.append({'name': line.name.upper(), 'master': None, 'actual': line.total})
        labels = {'PF': 'PF', 'PT': 'PROF TAX', 'TDS': 'TDS', 'ESICS': 'ESI'}
        deductions = [{'name': labels.get(line.code, line.name.upper()), 'actual': -line.total}
            for line in self.line_ids.filtered(lambda l: l.appears_on_payslip and
                l.category_id.code == 'DED' and l.total)]
        gross = sum(row['actual'] for row in earnings)
        total_deductions = sum(row['actual'] for row in deductions)
        net = sum(self.line_ids.filtered(lambda l: l.code == 'NET').mapped('total'))
        days_in_month, effective_days, lop = self._greythr_days()
        bank = self._ft_report_bank()
        sex = dict(version._fields['sex']._description_selection(self.env)).get(version.sex, '')
        stamp = format_datetime(self.env, fields.Datetime.now(), tz=self.env.user.tz or 'Asia/Kolkata', dt_format='dd MMM yyyy, hh:mm a')
        words = self.currency_id.with_context(lang='en_US').amount_to_text(net)
        if words.endswith(' Rupees'):
            words = 'Rupees ' + words[:-7]
        logo = self.company_id.logo
        if not logo and self.company_id.name.upper().startswith('FINGERTIP'):
            with file_open('ft_greythr_migration/static/src/img/fingertip_logo.png', 'rb') as image:
                logo = base64.b64encode(image.read())
        return {
            'logo': logo,
            'earnings': earnings, 'deductions': deductions,
            'row_count': max(len(earnings), len(deductions), 5),
            'master_total': sum(row['master'] or 0 for row in earnings),
            'gross': gross, 'deduction_total': total_deductions, 'net': net,
            'words': words, 'gender': sex,
            'month': format_date(self.env, self.date_from, date_format='MMMM yyyy'),
            'joining': format_date(self.env, version.contract_date_start, date_format='dd MMM yyyy') if version.contract_date_start else '',
            'days_in_month': days_in_month,
            'effective_days': effective_days, 'lop': lop,
            'bank_name': bank['ft_paid_bank_name'], 'bank_account': bank['ft_paid_bank_acc_number'],
            'bank_ifsc': bank['ft_paid_bank_ifsc'],
            'designation': version.job_id.name or employee.job_title or '',
            'department': version.department_id.name or '',
            'location': version.work_location_id.name or self.company_id.city or '',
            'print_date': stamp,
        }

    def _ft_report_number(self, value):
        if value is None:
            return ''
        value = self.currency_id.round(value)
        if value == int(value):
            return str(int(value))
        return f'{value:.{self.currency_id.decimal_places}f}'
