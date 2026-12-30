import base64
import binascii
import re
from collections import defaultdict
from datetime import datetime, timedelta

import pytz

from odoo import fields, models

# what may be attached to a leave request; the type is set by us, never by the caller
DOCUMENT_TYPES = {
    'pdf': 'application/pdf', 'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'doc': 'application/msword',
    'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
}
DOCUMENT_MAX = 5
DOCUMENT_MAX_BYTES = 10 * 1024 * 1024  # all together


# Employee details PMS may send -> the ERP field. The bank account is taken over separately (_employee_bank).
EMPLOYEE_DETAILS = {
    **{name: name for name in (
        'job_title', 'mobile_phone', 'work_phone', 'legal_name', 'employee_type', 'birthday', 'place_of_birth', 'sex', 'marital',
        'spouse_complete_name', 'spouse_birthdate', 'children', 'private_street', 'private_street2', 'private_city',
        'private_zip', 'private_email', 'private_phone', 'emergency_contact', 'emergency_phone', 'identification_id',
        'ssnid', 'passport_id', 'passport_expiration_date', 'permit_no', 'visa_no', 'visa_expire',
        'work_permit_expiration_date', 'certificate', 'study_field', 'study_school', 'private_car_plate',
        'distance_home_work', 'distance_home_work_unit')},
    'pan': 'l10n_in_pan', 'uan': 'l10n_in_uan', 'aadhar': 'greythr_aadhar_number', 'father_name': 'greythr_father_name',
}


class PmsError(Exception):
    def __init__(self, message, code='refused', status=422):
        super().__init__(message)
        self.code, self.status = code, status


def text(payload, key, required=True):
    value = str(payload.get(key) or '').strip()
    if required and not value:
        raise PmsError(f'{key} is required.', 'invalid_payload', 400)
    return value


def day(payload, key, required=True):
    value = text(payload, key, required)
    try:
        return fields.Date.to_date(value) if value else False
    except ValueError:
        raise PmsError(f'{key} must be a date (YYYY-MM-DD).', 'invalid_payload', 400)


class PmsApi(models.AbstractModel):
    _name = 'ft.pms.api'
    _description = 'PMS API'

    def _handlers(self):
        return {
            'employee_upsert': self._employee_upsert,
            'employee_lookup': self._employee_lookup,
            'leave_info': self._leave_info,
            'leave_apply': self._leave_apply,
            'leave_amend': self._leave_amend,
            'leave_cancel': self._leave_cancel,
            'leave_decide': self._leave_decide,
            'leave_status': self._leave_status,
            'leave_history': self._leave_history,
            'milestone_upsert': self._milestone_upsert,
            'milestone_status': self._milestone_status,
            'payslip_list': self._payslip_list,
            'attendance_sync': self._attendance_sync,
            'payslip_pdf': self._payslip_pdf,
        }

    def _company(self, payload):
        name = text(payload, 'company')
        company = self.env['res.company'].search([('name', '=ilike', name.replace('\\', '\\\\').replace('%', r'\%').replace('_', r'\_'))])
        if len(company) != 1:
            raise PmsError(f'Company "{name}" is not in the ERP.', 'unknown_company')
        return company

    def _employee(self, payload, key='employee_code'):
        """The employee, matched on company + employee code."""
        company, code = self._company(payload), text(payload, key)
        employee = self.env['hr.employee'].with_company(company).search([
            ('company_id', '=', company.id), ('registration_number', '=', code)])
        if len(employee) != 1:
            raise PmsError(f'Employee {code} is not in the ERP.', 'unknown_employee')
        return employee

    # -- employees ---------------------------------------------------------
    def _named(self, model, name, company, create=True):
        """The department / job / work location with this name, created when missing."""
        Model = self.env[model].with_company(company)
        pattern = name.replace('\\', '\\\\').replace('%', r'\%').replace('_', r'\_')
        found = Model.search([('name', '=ilike', pattern), ('company_id', 'in', [company.id, False])], limit=1)
        return found or (Model.create({'name': name, 'company_id': company.id}) if create else found)

    def _employee_details(self, details, employee, company):
        """(values, labels of what was not taken over). Empty values never
        erase ERP data; a value the ERP cannot hold is skipped, so that it
        does not block the rest of the employee."""
        Employee = self.env['hr.employee'].with_context(active_test=False)
        vals, skipped = {}, []
        for key, name in EMPLOYEE_DETAILS.items():
            value, field = details.get(key), Employee._fields.get(name)
            if not value or not field:
                continue
            if field.type == 'date':
                value = day(details, key)
            elif field.type in ('integer', 'float'):
                value = int(value)
            else:
                value = str(value).strip()
            if key in ('uan', 'aadhar'):
                value = re.sub(r'[\s-]', '', value)
                valid = re.fullmatch(r'\d{12}', value)
            elif key == 'pan':
                value = value.upper()
                valid = re.fullmatch(r'[A-Z]{5}\d{4}[A-Z]', value)
            else:
                valid = field.type != 'selection' or value in field.get_values(self.env)
            if valid and key in ('uan', 'pan'):  # unique in the ERP
                valid = not Employee.search_count([(name, '=', value), ('id', '!=', employee.id)], limit=1)
            if valid:
                vals[name] = value
            else:
                skipped.append(field.string)
        for key, name in (('nationality', 'country_id'), ('country_of_birth', 'country_of_birth'),
                          ('private_country', 'private_country_id')):
            code = text(details, key, False)
            country = code and self.env['res.country'].search([('code', '=', code)], limit=1)
            if country:
                vals[name] = country.id
        state = text(details, 'private_state', False)
        if state and vals.get('private_country_id'):
            found = self.env['res.country.state'].search([
                ('code', '=', state), ('country_id', '=', vals['private_country_id'])], limit=1)
            if found:
                vals['private_state_id'] = found.id
        job = text(details, 'job', False)
        if job:
            vals['job_id'] = self._named('hr.job', job, company).id
        location = text(details, 'work_location', False)
        if location:
            found = self._named('hr.work.location', location, company, create=False)
            if found:
                vals['work_location_id'] = found.id
            else:
                skipped.append(Employee._fields['work_location_id'].string)
        coach = text(details, 'coach_code', False)
        if coach:
            found = Employee.search([('company_id', '=', company.id), ('registration_number', '=', coach)])
            if len(found) == 1 and found != employee:
                vals['coach_id'] = found.id
        return vals, skipped

    def _employee_bank(self, details, employee):
        """Give an employee without a bank account the one from PMS, as a normal
        Odoo account, so that payslips and payments find it. An account the ERP
        already has is never replaced, and a new one stays untrusted until
        somebody in the ERP allows payments to it: employees edit their own
        bank details in PMS. Returns the labels of what was not taken over."""
        number = re.sub(r'[\s-]', '', text(details, 'bank_account', False))
        ifsc = text(details, 'bank_ifsc', False).upper()
        if not number:
            return []
        accounts = employee.bank_account_ids
        if accounts:
            same = accounts.filtered(lambda a: (a.sanitized_acc_number or '').lstrip('0') == number.lstrip('0'))
            if not same:
                return [self.env._('Bank account (the ERP has another one)')]
            field = 'ifsc_code' if 'ifsc_code' in self.env['res.bank']._fields else 'bic'
            known = {code for bank in same.bank_id for code in (bank.bic, bank[field]) if code}
            return [self.env._('IFSC code (the ERP has another one)')] if ifsc and known and ifsc not in known else []
        if not re.fullmatch(r'\d{9,18}', number) or not re.fullmatch(r'[A-Z]{4}0[A-Z0-9]{6}', ifsc):
            return [self.env._('Bank account (account number or IFSC code is not valid)')]
        Account = self.env['res.partner.bank'].with_context(active_test=False)
        partner = employee.work_contact_id
        found = Account.search([('sanitized_acc_number', '=', number)])
        if not partner or found - found.filtered(lambda a: a.partner_id == partner and a.active):
            return [self.env._('Bank account (already used in the ERP)')]
        employee.bank_account_ids = found[:1] or Account.create({
            'acc_number': number, 'partner_id': partner.id,
            'bank_id': self._bank(ifsc, text(details, 'bank_name', False)).id})
        return []

    def _bank(self, ifsc, name):
        """The bank branch with this IFSC code, created when missing."""
        Bank = self.env['res.bank']
        # ft_greythr_migration adds ifsc_code; without it India keeps the code in the BIC
        field = 'ifsc_code' if 'ifsc_code' in Bank._fields else 'bic'
        bank = Bank.search(['|', (field, '=', ifsc), ('bic', '=', ifsc)], limit=1)
        if not bank:
            # named like the bank's other branches: PMS names are typed freely
            branches = Bank.search([(field, '=like', ifsc[:4] + '%')]).grouped('name')
            name = max(branches, key=lambda n: len(branches[n])) if branches else name or ifsc[:4]
            bank = Bank.create({'name': name, field: ifsc})
        return bank

    def _employee_upsert(self, payload):
        company, code = self._company(payload), text(payload, 'employee_code')
        Employee = self.env['hr.employee'].with_company(company).with_context(active_test=False)
        employee = Employee.search([('company_id', '=', company.id), ('registration_number', '=', code)])
        email = text(payload, 'work_email', False)
        if not employee and email:
            # An employee HR entered before PMS existed: link it, once.
            same = Employee.search([('company_id', '=', company.id), ('work_email', '=ilike', email.replace('_', r'\_'))])
            if len(same) > 1 or same.registration_number:
                raise PmsError(f'{email} already belongs to another ERP employee '
                               f'({", ".join(same.mapped("name"))}).', 'duplicate', 409)
            employee = same
        vals = {'name': text(payload, 'name'), 'registration_number': code}
        if email:
            vals['work_email'] = email
        if payload.get('pms_employee_id'):
            vals['ft_pms_employee_id'] = int(payload['pms_employee_id'])
        joining = day(payload, 'joining_date', False)
        if joining:
            vals['ft_joining_date'] = joining
        department = text(payload, 'department', False)
        if department:
            vals['department_id'] = self._named('hr.department', department, company).id
        manager_missing = False
        manager_code = text(payload, 'manager_code', False)
        if manager_code:
            manager = Employee.search([('company_id', '=', company.id), ('registration_number', '=', manager_code)])
            if manager and manager != employee:
                vals['parent_id'] = manager.id
            manager_missing = not manager
        more, skipped = self._employee_details(payload.get('details') or {}, employee, company)
        vals.update(more)
        if employee:
            employee.write({k: v for k, v in vals.items()
                            if (employee[k].id if employee._fields[k].relational else employee[k]) != v})
        else:
            employee = Employee.create({**vals, 'company_id': company.id})
        if vals.get('job_title'):
            employee.flush_recordset()  # a new job first puts its own name as title
            if employee.job_title != vals['job_title']:
                employee.job_title = vals['job_title']
        skipped += self._employee_bank(payload.get('details') or {}, employee)
        return {'erp_employee_id': employee.id, 'manager_missing': manager_missing, 'skipped': skipped,
                'hr_status': 'ready' if employee.ft_pms_ready else 'pending_hr'}

    def _employee_lookup(self, payload):
        """Existing employees' codes, by code or work email. Their PMS
        record ID is noted here, and the joining date where the ERP has none. A matching name alone is only suggested: it may be somebody else."""
        company = self._company(payload)
        employees = self.env['hr.employee'].search([('company_id', '=', company.id), ('registration_number', '!=', False)])

        def norm(value):
            return ' '.join(str(value or '').split()).casefold()
        by_code = employees.grouped('registration_number')
        by_email, by_name = employees.grouped(lambda e: norm(e.work_email)), employees.grouped(lambda e: norm(e.name))
        result = []
        for row in payload['employees'][:1000]:
            code, email, name = str(row.get('code') or '').strip(), norm(row.get('email')), norm(row.get('name'))
            found = by_code.get(code) if code else by_email.get(email) if email else None
            values = {'key': row['key'], 'employee_code': '', 'suggestion': ''}
            if found and len(found) == 1:
                values.update(employee_code=found.registration_number, erp_employee_id=found.id,
                              hr_status='ready' if found.ft_pms_ready else 'pending_hr')
                if row.get('pms_employee_id') and found.ft_pms_employee_id != int(row['pms_employee_id']):
                    found.ft_pms_employee_id = int(row['pms_employee_id'])
                joining = day(row, 'joining_date', False)
                if joining and not found.ft_joining_date:
                    found.ft_joining_date = joining
            elif not code and name and len(by_name.get(name) or ()) == 1:
                values['suggestion'] = by_name[name].registration_number
            result.append(values)
        return {'employees': result}

    # -- time off ----------------------------------------------------------
    def _leave_types(self, employee):
        """What the employee may apply for: the employee portal's own rule.
        Types ticked Show on Employee Portal; one that needs an allocation
        (casual, sick, maternity, paternity...) only for those who have it."""
        service = self.env['ft.portal.time.off'].with_company(employee.company_id)
        return self.env['hr.leave.type'].with_company(employee.company_id).browse(
            [values['id'] for values in service._leave_types(employee)])

    def _leave_info(self, payload):
        """Leave types with the employee's balances."""
        employee = self._employee(payload)
        types = self._leave_types(employee)
        data = {row[3]: row[1] for row in types.get_allocation_data(employee)[employee]}
        pending = dict(self.env['hr.leave']._read_group([
            ('employee_id', '=', employee.id), ('state', 'in', ('confirm', 'validate1'))],
            ['holiday_status_id'], ['number_of_days:sum']))
        pending_hours = dict(self.env['hr.leave']._read_group([
            ('employee_id', '=', employee.id), ('state', 'in', ('confirm', 'validate1'))],
            ['holiday_status_id'], ['number_of_hours:sum']))
        # what an unlimited type (Loss of Pay) has used: approved, starting this calendar year
        year = datetime(datetime.now().year, 1, 1)
        taken = self.env['hr.leave']._read_group([
            ('employee_id', '=', employee.id), ('state', '=', 'validate'),
            ('date_from', '>=', year), ('date_from', '<', year.replace(year=year.year + 1))],
            ['holiday_status_id'], ['number_of_days:sum', 'number_of_hours:sum'])
        taken = {leave_type: (days, hours) for leave_type, days, hours in taken}
        result = []
        for leave_type in types:
            info = data.get(leave_type.id)
            if leave_type.requires_allocation and not info:
                continue
            hours = leave_type.request_unit == 'hour'
            # Odoo's remaining leaves excludes requests only once approved.
            result.append({
                'id': leave_type.id, 'name': leave_type.name, 'unit': leave_type.request_unit,
                'limited': bool(leave_type.requires_allocation),
                'balance_unit': 'hours' if hours else 'days',
                'total': info['max_leaves'] if leave_type.requires_allocation else 0,
                'balance': info['remaining_leaves'] if leave_type.requires_allocation else 0,
                'available': info['virtual_remaining_leaves'] if leave_type.requires_allocation else 0,
                'pending_days': (pending_hours if hours else pending).get(leave_type, 0),
                'used': 0 if leave_type.requires_allocation else taken.get(leave_type, (0, 0))[hours],
            })
        return {'types': result, 'holidays': self._holidays(employee)}

    def _holidays(self, employee):
        """Public holidays of this year and next (Time Off > Public Holidays),
        as days in the employee's working-time zone."""
        calendar = employee.resource_calendar_id or employee.company_id.resource_calendar_id
        zone = pytz.timezone(calendar.tz or employee.tz or 'UTC')
        year = datetime.now(zone).year
        start, end = (zone.localize(datetime(y, 1, 1)).astimezone(pytz.utc).replace(tzinfo=None) for y in (year, year + 2))
        holidays = self.env['resource.calendar.leaves'].search([
            ('resource_id', '=', False), ('company_id', 'in', [False, employee.company_id.id]),
            ('calendar_id', 'in', [False, calendar.id]), ('date_from', '<', end), ('date_to', '>=', start)],
            order='date_from, id')
        # A day counts from noon: a holiday entered in another time zone
        # (e.g. 9 Nov 18:30 to 10 Nov 18:29 India time) is still 10 Nov.
        local = lambda moment, shift: (pytz.utc.localize(moment).astimezone(zone) + shift).date()
        return [{'name': holiday.name, 'date_from': local(holiday.date_from, timedelta(hours=12)),
                 'date_to': local(holiday.date_to, timedelta(hours=-12))} for holiday in holidays]

    def _leave(self, payload):
        employee = self._employee(payload)
        leave = self.env['hr.leave'].search([('ft_pms_ref', '=', text(payload, 'ref')), ('employee_id', '=', employee.id)])
        if not leave:
            raise PmsError('This leave request is not in the ERP.', 'unknown_leave', 404)
        return leave.with_company(employee.company_id)

    def _leave_values(self, leave):
        hours = leave.holiday_status_id.request_unit == 'hour'
        return {'ref': leave.ft_pms_ref, 'erp_leave_id': leave.id,
                'state': 'validate1' if leave.state == 'confirm' and leave.ft_pms_manager_id else leave.state,
                'duration': leave.number_of_hours if hours else leave.number_of_days,
                'duration_unit': 'hours' if hours else 'days',
                'date_from': leave.request_date_from, 'date_to': leave.request_date_to,
                'reason': leave.ft_pms_refuse_reason or ''}

    def _documents(self, payload):
        """The files sent with a request, checked: ir.attachment values."""
        result, size = [], 0
        for row in payload.get('documents') or []:
            name = text(row, 'name')[-200:]
            mimetype = DOCUMENT_TYPES.get(name.rpartition('.')[2].lower())
            if not mimetype:
                raise PmsError(f'{name}: attach PDF, JPG, PNG or Word files only.')
            try:
                content = base64.b64decode(text(row, 'data'), validate=True)
            except binascii.Error:
                raise PmsError(f'{name} could not be read.', 'invalid_payload', 400)
            size += len(content)
            result.append({'name': name, 'raw': content, 'mimetype': mimetype, 'res_model': 'hr.leave'})
        if len(result) > DOCUMENT_MAX or size > DOCUMENT_MAX_BYTES:
            raise PmsError('Attach at most 5 files, 10 MB in all.')
        return result

    def _leave_create(self, employee, payload):
        documents = self._documents(payload)
        leave_type = self._leave_types(employee).filtered(lambda t: t.id == int(payload['type_id']))
        if not leave_type:
            raise PmsError('This leave type is not available.')
        start, end = day(payload, 'date_from'), day(payload, 'date_to')
        if end < start:
            raise PmsError('The end date is before the start date.')
        vals = {'employee_id': employee.id, 'holiday_status_id': leave_type.id,
                'request_date_from': start, 'request_date_to': end,
                'ft_pms_ref': text(payload, 'ref'), 'private_name': text(payload, 'reason', False)}
        if leave_type.request_unit == 'half_day':
            first, last = payload.get('from_period') or 'am', payload.get('to_period') or 'pm'
            if first not in ('am', 'pm') or last not in ('am', 'pm') or (start == end and (first, last) == ('pm', 'am')):
                raise PmsError('The half-day selection is not valid.')
            vals.update(request_date_from_period=first, request_date_to_period=last)
        elif (payload.get('from_period') or 'am', payload.get('to_period') or 'pm') != ('am', 'pm'):
            # never turn a half day into a full day silently
            raise PmsError(f'{leave_type.name} cannot be taken as a half day.')
        if leave_type.request_unit == 'hour':
            if start != end:
                raise PmsError('Hourly leave must start and end on the same day.')
            hour_from, hour_to = float(payload['hour_from']), float(payload['hour_to'])
            if not 0 <= hour_from < hour_to <= 24:
                raise PmsError('The hours are not valid.')
            vals.update(request_hour_from=hour_from, request_hour_to=hour_to)
        leave = self.env['hr.leave'].with_company(employee.company_id).with_context(mail_create_nosubscribe=True).create(vals)
        if leave.number_of_days <= 0:
            raise PmsError('These dates are not working days.')
        self.env['ir.attachment'].create([{**values, 'res_id': leave.id} for values in documents])
        return leave

    def _leave_apply(self, payload):
        employee = self._employee(payload)
        leave = self.env['hr.leave'].search([('ft_pms_ref', '=', text(payload, 'ref'))])
        if leave and leave.employee_id != employee:
            raise PmsError('This reference belongs to another employee.', 'duplicate', 409)
        return self._leave_values(leave or self._leave_create(employee, payload))

    def _leave_check_changeable(self, leave):
        if leave.state in ('cancel', 'refuse'):
            raise PmsError('This request is already closed.')
        if leave.state == 'validate' and leave.request_date_from <= fields.Date.context_today(leave):
            raise PmsError('This approved leave has started. Ask HR to change it in the ERP.')

    def _leave_cancel(self, payload):
        leave = self._leave(payload)
        if leave.state != 'cancel':
            self._leave_check_changeable(leave)
            leave._force_cancel(text(payload, 'reason', False) or 'Cancelled in PMS.', 'mail.mt_note', notify_responsibles=False)
        return self._leave_values(leave)

    def _leave_amend(self, payload):
        """Cancel and re-apply under the same reference; needs approval again."""
        leave = self._leave(payload)
        self._leave_check_changeable(leave)
        leave._force_cancel('Changed in PMS.', 'mail.mt_note', notify_responsibles=False)
        leave.ft_pms_ref = f'{leave.ft_pms_ref}#old{leave.id}'
        self.env.flush_all()
        return self._leave_values(self._leave_create(leave.employee_id, payload))

    def _leave_decide(self, payload):
        """One approval, or refusal, decides: the manager's or HR's."""
        leave = self._leave(payload)
        employee = leave.employee_id
        decision, role = text(payload, 'decision'), text(payload, 'role', False) or 'manager'
        if decision not in ('approve', 'refuse') or role not in ('manager', 'hr'):
            raise PmsError('Unknown decision.', 'invalid_payload', 400)
        if role == 'hr':
            # PMS vouches for its HR users, who may have no employee code
            approver = self._employee(payload, 'approver_code') if payload.get('approver_code') else self.env['hr.employee']
            name = approver.name or text(payload, 'approver_name')
        else:
            approver = self._employee(payload, 'approver_code')
            name = approver.name
            allowed = employee.parent_id | employee.leave_manager_id.employee_ids.filtered(lambda e: e.company_id == employee.company_id)
            if approver not in allowed:
                raise PmsError("Only the employee's manager or HR can decide.", 'forbidden', 403)
        if approver == employee:
            raise PmsError('Nobody decides on their own leave.', 'forbidden', 403)
        if (decision, leave.state) in (('approve', 'validate'), ('refuse', 'refuse')):
            return self._leave_values(leave)  # a retry
        if leave.state not in ('confirm', 'validate1'):
            raise PmsError('This request is no longer waiting for approval.')
        if decision == 'refuse':
            leave.ft_pms_refuse_reason = text(payload, 'reason')
            leave.action_refuse()
        else:
            if role == 'manager':
                leave.ft_pms_manager_id = approver
            # one or two ERP steps, whatever the leave type's own setting
            if leave.state == 'confirm':
                leave.action_approve(check_state=False)
            if leave.state == 'validate1':
                leave._action_validate(False)
            leave.write({'first_approver_id': (leave.ft_pms_manager_id or approver).id, 'second_approver_id': approver.id or leave.ft_pms_manager_id.id})
        leave.message_post(body=f'{"Approved" if decision == "approve" else "Refused"} in PMS by {name} '
                                f'({"HR" if role == "hr" else "manager"}).', subtype_xmlid='mail.mt_note')
        return self._leave_values(leave)

    def _leave_history(self, payload):
        """All the employee's leave, whoever entered it and wherever."""
        employee = self._employee(payload)
        leaves = self.env['hr.leave'].with_company(employee.company_id).search([
            ('employee_id', '=', employee.id), '|', ('ft_pms_ref', '=', False), ('ft_pms_ref', 'not like', '#old')])
        for leave in leaves.filtered(lambda l: not l.ft_pms_ref):
            leave.ft_pms_ref = f'ERP-{leave.id}'
        return {'leaves': [{
            **self._leave_values(leave), 'type_id': leave.holiday_status_id.id, 'type_name': leave.holiday_status_id.name,
            'type_unit': leave.holiday_status_id.request_unit,
            'from_period': leave.request_date_from_period or 'am' if leave.request_unit_half else 'am',
            'to_period': leave.request_date_to_period or 'pm' if leave.request_unit_half else 'pm',
            'hour_from': leave.request_hour_from or 0, 'hour_to': leave.request_hour_to or 0,
            'note': leave.private_name or '',
        } for leave in leaves]}

    def _leave_status(self, payload):
        refs = payload['refs'][:500]
        return {'leaves': [self._leave_values(leave) for leave in self.env['hr.leave'].search([('ft_pms_ref', 'in', refs)])]}

    # -- milestones --------------------------------------------------------
    def _milestone_upsert(self, payload):
        company, pms_id = self._company(payload), text(payload, 'pms_id')
        Milestone = self.env['ft.pms.milestone'].with_company(company)
        milestone = Milestone.search([('company_id', '=', company.id), ('pms_id', '=', pms_id)])
        code, erp_id = text(payload, 'customer_code'), text(payload, 'erp_customer_id', False)
        domain = [('customer_code', '=', code), ('company_id', 'in', [False, company.id])]
        if erp_id:
            if not (erp_id.isascii() and erp_id.isdecimal()):
                raise PmsError('erp_customer_id must be a number.', 'invalid_payload', 400)
            domain.append(('id', '=', int(erp_id)))
        partner = self.env['res.partner'].search(domain)
        if len(partner) != 1:
            raise PmsError(f'Billing customer {code} is not in the ERP.', 'unknown_customer')
        currency_code = text(payload, 'currency')
        currency = self.env['res.currency'].search([('name', '=', currency_code)])
        if not currency:
            raise PmsError(f'Currency {currency_code} is not active in the ERP.', 'unknown_currency')
        amount = float(payload.get('amount') or 0)
        if amount < 0:
            raise PmsError('The amount cannot be negative.')
        vals = {
            'name': text(payload, 'name'), 'project_name': text(payload, 'project'),
            'contract_ref': text(payload, 'contract', False), 'partner_id': partner.id,
            'amount': amount, 'currency_id': currency.id,
            'billing_date': day(payload, 'billing_date'), 'evidence': text(payload, 'evidence', False),
            'approved_by': text(payload, 'approved_by'), 'delivery_status': text(payload, 'delivery_status'),
            'due_date': day(payload, 'milestone_due_date'), 'description': text(payload, 'description', False),
        }
        if not milestone:
            milestone = Milestone.create({**vals, 'pms_id': pms_id, 'company_id': company.id})
        elif milestone._current_billing_status() == 'to_invoice':
            milestone.write(vals)
        # invoiced or later: Finance corrects it through its own process
        return milestone._pms_values()

    def _milestone_status(self, payload):
        company = self._company(payload)
        return {'milestones': [m._pms_values() for m in self.env['ft.pms.milestone'].search([
            ('company_id', '=', company.id), ('pms_id', 'in', payload['pms_ids'][:500])])]}

    # -- attendance from timesheets ------------------------------------------
    def _attendance_sync(self, payload):
        """Approved timesheet hours per employee and day. Replaces what PMS sent for the range,
        except days already on a validated payslip: those are closed."""
        company, date_from, date_to = self._company(payload), day(payload, 'date_from'), day(payload, 'date_to')
        if date_to < date_from or (date_to - date_from).days > 62:
            raise PmsError('Send at most 62 days, date_from first.', 'invalid_payload', 400)
        closed = defaultdict(list)
        for slip in self.env['hr.payslip'].search([('company_id', '=', company.id), ('state', 'in', ('validated', 'paid')),
                                                   ('date_from', '<=', date_to), ('date_to', '>=', date_from)]):
            closed[slip.employee_id.id].append((slip.date_from, slip.date_to))

        def is_closed(employee_id, date):
            return any(start <= date <= end for start, end in closed[employee_id])

        Attendance = self.env['ft.pms.attendance']
        old = Attendance.search([('company_id', '=', company.id), ('date', '>=', date_from), ('date', '<=', date_to)])
        kept = old.filtered(lambda a: is_closed(a.employee_id.id, a.date))
        (old - kept).unlink()
        kept = {(a.employee_id.id, a.date) for a in kept}
        rows = payload.get('rows') or []
        codes = {str(row.get('employee_code') or '').strip() for row in rows}
        by_code = {e.registration_number: e for e in self.env['hr.employee'].with_company(company).search([
            ('company_id', '=', company.id), ('registration_number', 'in', list(codes))])}
        vals, unknown, skipped = {}, set(), 0
        for row in rows:
            code, date, hours = str(row.get('employee_code') or '').strip(), day(row, 'date'), float(row.get('hours') or 0)
            employee = by_code.get(code)
            if not employee:
                unknown.add(code)
            elif not date_from <= date <= date_to or hours < 0 or hours > 24:
                raise PmsError(f'Row {code} {date}: date outside the range or hours not 0-24.', 'invalid_payload', 400)
            elif (employee.id, date) in kept or is_closed(employee.id, date):
                skipped += 1
            else:
                key = (employee.id, date)
                vals[key] = {'employee_id': employee.id, 'date': date, 'hours': vals.get(key, {}).get('hours', 0) + hours}
        Attendance.create(list(vals.values()))
        return {'saved': len(vals), 'closed_skipped': skipped, 'unknown_employees': sorted(unknown)}

    # -- payslips ----------------------------------------------------------
    def _payslips(self, employee):
        return self.env['hr.payslip'].with_company(employee.company_id).search([
            ('employee_id', '=', employee.id), ('company_id', '=', employee.company_id.id),
            ('ft_pms_released', '=', True), ('state', 'in', ('validated', 'paid'))], order='date_from desc, id desc')

    def _payslip_list(self, payload):
        return {'payslips': [{
            'id': slip.id, 'name': slip.name, 'date_from': slip.date_from, 'date_to': slip.date_to,
        } for slip in self._payslips(self._employee(payload))]}

    def _payslip_pdf(self, payload):
        slip = self._payslips(self._employee(payload)).filtered(lambda s: s.id == int(payload['payslip_id']))
        if not slip:
            raise PmsError('This payslip is not available.', 'not_found', 404)
        report = next(iter(slip._get_pdf_reports()))
        return self.env['ir.actions.report'].with_context(
            lang=slip.employee_id.lang or self.env.lang)._render_qweb_pdf(report, slip.id)[0]
