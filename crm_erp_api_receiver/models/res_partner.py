"""ERP-owned customer codes and two-way customer/contact sync with CRM/PMS."""
import logging
import re
from urllib.parse import urlsplit

import requests
from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

# Fields that exist on both sides (ERP field -> payload key). Nothing else is synced.
COMPANY_FIELDS = {
    'name': 'name', 'website': 'website', 'email': 'email', 'phone': 'phone',
    'mobile': 'mobile', 'vat': 'vat', 'street': 'street', 'street2': 'street2',
    'city': 'city', 'zip': 'zip', 'state_id': 'state', 'country_id': 'country',
}
CONTACT_FIELDS = {
    'name': 'name', 'email': 'email', 'phone': 'phone', 'mobile': 'mobile',
    'function': 'job_title',
}


def norm_site(value):
    value = (value or '').strip().lower()
    if not value:
        return ''
    if '://' not in value:
        value = 'https://' + value
    parsed = urlsplit(value)
    host = (parsed.netloc or parsed.path).split('/')[0].split(':')[0].lower()
    return (host[4:] if host.startswith('www.') else host).rstrip('.')


def norm_vat(value):
    """GST number / Tax ID for matching; '' for placeholders such as "NA"."""
    value = re.sub(r'[^0-9A-Z]', '', (value or '').upper())
    return value if re.search(r'[0-9]', value) else ''


def norm_name(value):
    return re.sub(r'\s+', ' ', (value or '').strip()).casefold()


def norm_email(value):
    return (value or '').strip().casefold()


def norm_mobile(value):
    return re.sub(r'[^0-9+]', '', value or '')


def contact_identity_key(name, email=None, mobile=None):
    """Identity under one company, using only identifiers supplied by sender.

    When both email and mobile are supplied, BOTH must match. If only one
    exists, match that value. For name-only contacts, use the normalized name.
    """
    email = norm_email(email)
    mobile = norm_mobile(mobile)
    if email and mobile:
        return ('email_mobile', email, mobile)
    if email:
        return ('email', email)
    if mobile:
        return ('mobile', mobile)
    return ('name', norm_name(name))


class ContactMatchError(ValidationError):
    """Contact identity is ambiguous: reject the transaction rather than duplicate."""


class ResPartner(models.Model):
    _inherit = 'res.partner'

    # The original ERP database did not expose res.partner.mobile. Extending the
    # standard model makes the incoming mobile number persist on that database.
    mobile = fields.Char(string='Mobile')
    crm_source_contact_key = fields.Char(copy=False, readonly=True, index=True)
    customer_code = fields.Char(string='Customer Code', copy=False, index=True, readonly=True,tracking=True,)
    crm_sync_state = fields.Selection([
        ('pending', 'Pending'), ('success', 'Synchronized'),
        ('not_found', 'Not Found in CRM/PMS'), ('failed', 'Failed')
    ], string='CRM/PMS Sync Status', default='pending', copy=False, index=True,tracking=True,)

    crm_customer_id = fields.Char(string='CRM/PMS Customer ID', copy=False, index=True, readonly=True)
    crm_pending_changes = fields.Json(copy=False, readonly=True)
    crm_edits_pending = fields.Boolean(copy=False, readonly=True, index=True)

    _sql_constraints = [
        ('erp_customer_code_unique', 'unique(customer_code)', 'Customer Code must be unique.'),
    ]

    @api.constrains('customer_code', 'is_company')
    def _check_code_company(self):
        for p in self:
            if p.customer_code and not p.is_company:
                raise ValidationError(_('Customer Code can only belong to a company.'))

    @api.model
    def _generate_customer_code(self):
        code = self.env['ir.sequence'].next_by_code('crm.erp.customer.code')
        if not code:
            raise ValidationError(_('ERP Customer Code sequence is not configured.'))
        return code

    def _check_vat(self, validation='error'):
        # International customers enter their registration number here: the
        # format of the GST number / Tax ID is never validated.
        return super()._check_vat(validation=False if validation == 'error' else validation)

    @api.model
    def _find_crm_company(self, data):
        """Match on the GST number (Tax ID) first, then on the website domain.
        Name and mobile number are never used."""
        P = self.sudo().with_context(active_test=False)
        vat, site = norm_vat(data.get('vat')), norm_site(data.get('website'))
        if not vat and not site:
            return P.browse(), 'missing_identity'

        def narrow(found):
            return (found.filtered('active') or found) if len(found) > 1 else found

        if vat:
            found = narrow(P.search([('is_company', '=', True), ('vat', '!=', False)]).filtered(
                lambda p: norm_vat(p.vat) == vat))
            if len(found) > 1 and site:
                found = found.filtered(lambda p: norm_site(p.website) == site) or found
            if found:
                return found, 'ambiguous' if len(found) > 1 else 'gst_match'
        if site:
            found = narrow(P.search([('is_company', '=', True), ('website', '!=', False)]).filtered(
                lambda p: norm_site(p.website) == site))
            if found:
                return found, 'ambiguous' if len(found) > 1 else 'domain_match'
        return P.browse(), 'not_found'

    @api.model
    def _fill_empty(self, record, data, mapping):
        vals = {}
        for incoming, field_name in mapping.items():
            value = data.get(incoming)
            if value not in (None, '') and field_name in record._fields and not record[field_name]:
                vals[field_name] = value
        if vals:
            record.sudo().write(vals)
        return vals

    @api.model
    def _write_crm_changes(self, record, data, mapping):
        """Write only explicitly edited non-blank fields."""
        incoming_fields = data.get('changed_fields')
        if not isinstance(incoming_fields, list):
            return
        vals = {mapping[key]: data[key] for key in mapping
                if key in incoming_fields and mapping[key] in record._fields
                and isinstance(data.get(key), str) and data[key].strip()
                and data[key] != record[mapping[key]]}
        if vals:
            record.write(vals)

    @api.model
    def _apply_crm_company_location(self, company, data):
        changes = data.get('changed_fields')
        if not isinstance(changes, list):
            return
        vals = {}
        country = company.country_id
        # State and country travel together: a state only exists in its country.
        if ('country' in changes or 'state' in changes) and data.get('country'):
            country = self.env['res.country'].search(
                [('code', '=ilike', data['country'])], limit=1
            )
            if not country:
                raise ValidationError(_('CRM/PMS country was not found.'))
            if country != company.country_id:
                vals['country_id'] = country.id
        if ('state' in changes or 'country_id' in vals) and data.get('state'):
            if not country:
                country = self.env['res.country'].search(
                    [('code', '=ilike', data.get('country') or '')], limit=1
                )
                if country:
                    vals['country_id'] = country.id
            if not country:
                raise ValidationError(_('A matching ERP country is required for the CRM/PMS state.'))
            states = self.env['res.country.state']
            domain = [('country_id', '=', country.id)]
            state = states.browse()
            if data.get('state_code'):
                state = states.search(domain + [('code', '=ilike', data['state_code'])], limit=2)
            if not state:
                state = states.search(domain + [('name', '=ilike', data['state'])], limit=2)
            if len(state) != 1:
                raise ValidationError(_('CRM/PMS state was not found uniquely in the ERP country.'))
            vals['state_id'] = state.id
        elif 'country_id' in vals and company.state_id and company.state_id.country_id != country:
            # The old state cannot belong to the newly selected country.
            vals['state_id'] = False
        if vals:
            company.write(vals)

    @api.model
    def _upsert_crm_contact(self, company, data, source=None, source_company_id=None):
        """Resolve saved source identity, then match legacy contacts by pre-edit identity."""
        P = self.sudo().with_context(active_test=False)
        name = (data.get('name') or '').strip()
        if not name:
            return {'status': 'skipped', 'reason': 'contact_name_missing'}
        source_contact_id = str(data.get('source_contact_id') or '').strip()
        source_key = ('%s:%s:%s' % (source, source_company_id, source_contact_id)
                      if source and source_company_id and source_contact_id else False)
        siblings = P.search([('parent_id', '=', company.id), ('is_company', '=', False),
                             ('type', '=', 'contact')])
        matches = siblings.filtered(lambda p: p.crm_source_contact_key == source_key) if source_key else P.browse()
        eligible = siblings.filtered(lambda p: not p.crm_source_contact_key) if source_key else siblings
        previous = data.get('previous_identity')

        def find(identity):
            key = contact_identity_key(identity.get('name'), identity.get('email'), identity.get('mobile'))
            if key[0] == 'email_mobile':
                return eligible.filtered(lambda p: norm_email(p.email) == key[1]
                                         and norm_mobile(p.mobile) == key[2])
            if key[0] == 'email':
                return eligible.filtered(lambda p: norm_email(p.email) == key[1])
            if key[0] == 'mobile':
                return eligible.filtered(lambda p: norm_mobile(p.mobile) == key[1])
            return eligible.filtered(lambda p: norm_name(p.name) == key[1])

        if not matches and isinstance(previous, dict):
            matches = find(previous)
        if not matches:
            matches = find(data)
        if len(matches) > 1:
            raise ContactMatchError(_('Multiple contacts match under company %s: %s') % (company.name, name))
        mapping = {'name': 'name', 'email': 'email', 'phone': 'phone',
                   'mobile': 'mobile', 'job_title': 'function'}
        if matches:
            contact = matches[0]
            if data.get('changed_fields'):
                self._write_crm_changes(contact, data, mapping)
            else:
                self._fill_empty(contact, data, mapping)
            contact._drop_crm_pending(data.get('changed_fields'))
            if source_key and not contact.crm_source_contact_key:
                contact.write({'crm_source_contact_key': source_key})
            status = 'updated'
        else:
            vals = {'name': name, 'parent_id': company.id, 'type': 'contact', 'is_company': False}
            if source_key:
                vals['crm_source_contact_key'] = source_key
            for incoming, field_name in mapping.items():
                if data.get(incoming) and field_name in P._fields:
                    vals[field_name] = data[incoming]
            contact = P.create(vals)
            status = 'created'
        return {'status': status, 'erp_contact_id': contact.id, 'source_contact_id': source_contact_id}

    def _crm_linked(self):
        """This company is already matched with a CRM/PMS company."""
        self.ensure_one()
        return bool(self.is_company and self.customer_code and (
            self.crm_customer_id or self.crm_edits_pending or self.crm_sync_state == 'success'))

    def _is_crm_contact_of(self, company):
        self.ensure_one()
        return bool(not self.is_company and self.type == 'contact' and self.name
                    and self.parent_id == company)

    def _queue_crm_company(self):
        self.sudo().write({'crm_edits_pending': True, 'crm_sync_state': 'pending'})

    def write(self, vals):
        """Remember edits of the common fields; the cron sends them to CRM/PMS."""
        if self.env.context.get('skip_crm_sync'):
            return super().write(vals)
        mapped = set(vals) & (COMPANY_FIELDS.keys() | CONTACT_FIELDS.keys())
        moved = (self.filtered(lambda p: p.parent_id.id != vals['parent_id'])
                 if vals.get('parent_id') else self.browse())
        snapshots = []
        for partner in self if mapped else self.browse():
            company = partner.commercial_partner_id
            if not company._crm_linked() or not (
                    partner == company or partner._is_crm_contact_of(company)):
                continue
            mapping = COMPANY_FIELDS if partner == company else CONTACT_FIELDS
            previous = {field: partner[field] for field in mapped & mapping.keys()}
            identity = None if partner == company else {
                key: partner[key] or '' for key in ('name', 'email', 'mobile')}
            if previous:
                snapshots.append((partner, company, mapping, previous, identity))
        if snapshots:
            # Same lock as the cron, so it cannot confirm an edit it did not send.
            self.env.cr.execute(
                'SELECT id FROM res_partner WHERE id IN %s ORDER BY id FOR UPDATE',
                (tuple(sorted({company.id for _p, company, _m, _v, _i in snapshots})),))
        result = super().write(vals)
        for partner, company, mapping, previous, identity in snapshots:
            if partner != company and not partner._is_crm_contact_of(company):
                continue
            changes = {mapping[field] for field, old in previous.items()
                       if partner[field] and partner[field] != old}
            if not changes:
                continue
            pending = dict(partner.crm_pending_changes or {})
            pending['fields'] = sorted(set(pending.get('fields', [])) | changes)
            if identity is not None:
                pending.setdefault('previous_identity', identity)
            partner.sudo().write({'crm_pending_changes': pending})
            company._queue_crm_company()
        for contact in moved:
            company = contact.commercial_partner_id
            if company._crm_linked() and contact._is_crm_contact_of(company):
                company._queue_crm_company()
        return result

    def _drop_crm_pending(self, keys):
        """CRM/PMS sent its own edit of these fields: its value wins."""
        self.ensure_one()
        pending = dict(self.crm_pending_changes or {})
        if not pending or not isinstance(keys, list):
            return
        keys = set(keys)
        if keys & {'state', 'country'}:
            keys |= {'state', 'country'}
        pending['fields'] = [key for key in pending.get('fields', []) if key not in keys]
        self.write({'crm_pending_changes': pending if pending['fields'] else False})

    def _prepare_crm_payload(self):
        """Common company fields, plus the contacts that are new or edited."""
        self.ensure_one()
        company = {key: self[field] or '' for field, key in COMPANY_FIELDS.items()
                   if field not in ('state_id', 'country_id')}
        company.update(state=self.state_id.name or '', state_code=self.state_id.code or '',
                       country=self.country_id.code or '',
                       changed_fields=(self.crm_pending_changes or {}).get('fields', []))
        contacts = []
        for partner in self.child_ids.filtered(lambda p: p._is_crm_contact_of(self)):
            pending = partner.crm_pending_changes or {}
            if partner.crm_source_contact_key and not pending:
                continue
            contact = {key: partner[field] or '' for field, key in CONTACT_FIELDS.items()}
            contact['erp_contact_id'] = str(partner.id)
            key = (partner.crm_source_contact_key or '').split(':')
            contact['crm_contact_id'] = key[2] if len(key) == 3 and key[0] == 'crm_pms' else ''
            if pending:
                contact['changed_fields'] = pending.get('fields', [])
                contact['previous_identity'] = pending.get('previous_identity')
            contacts.append(contact)
        return {'erp_customer_id': str(self.id), 'customer_code': self.customer_code,
                'company': company, 'contacts': contacts}

    def _confirm_crm_contacts(self, crm_id, sent, results):
        """Save the CRM/PMS contact IDs. Returns False if one was not processed."""
        self.ensure_one()
        P = self.sudo().with_context(active_test=False)
        confirmed = {str(item.get('erp_contact_id')): item.get('crm_contact_id')
                     for item in results if isinstance(item, dict) and item.get('crm_contact_id')}
        for item in sent:
            crm_contact_id = confirmed.get(item['erp_contact_id'])
            if not crm_contact_id:
                continue
            contact = P.browse(int(item['erp_contact_id']))
            vals = {'crm_pending_changes': False}
            key = 'crm_pms:%s:%s' % (crm_id, crm_contact_id)
            if not contact.crm_source_contact_key and not P.search_count(
                    [('crm_source_contact_key', '=', key)], limit=1):
                vals['crm_source_contact_key'] = key
            contact.write(vals)
        return all(item['erp_contact_id'] in confirmed for item in sent)

    def _send_to_crm(self):
        """Update an existing CRM/PMS company only; never request its creation."""
        self.ensure_one()
        self.env.cr.execute('SELECT id FROM res_partner WHERE id = %s FOR UPDATE', (self.id,))
        config = self.env['ir.config_parameter'].sudo()
        url = (config.get_param('crm_erp_api_receiver.crm_api_url') or '').strip()
        token = (config.get_param('crm_erp_api_receiver.crm_api_token') or '').strip()
        if not url or not token:
            raise UserError(_('Set the CRM/PMS Customer Code API URL and token in ERP settings.'))
        if not (url.startswith('https://') or url.startswith('http://127.0.0.1:')
                or url.startswith('http://localhost:')):
            raise UserError(_('Use HTTPS or a localhost URL for the CRM/PMS receiver.'))
        if not self._crm_linked() and not norm_vat(self.vat) and not norm_site(self.website):
            raise ValidationError(_('A GST number or website is required for matching.'))
        if not self.customer_code:
            self.write({'customer_code': self._generate_customer_code()})
        payload = self._prepare_crm_payload()
        response = requests.post(
            url, json=payload,
            headers={'Authorization': 'Bearer ' + token,
                     'Content-Type': 'application/json', 'Accept': 'application/json'},
            timeout=(5, 30), allow_redirects=False,
        )
        if response.status_code == 423:
            return False  # CRM/PMS is syncing this customer right now: next run
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict) or result.get('success') is not True:
            raise UserError(_('CRM/PMS did not confirm the code synchronization.'))
        matched = result.get('matched')
        if matched is False:
            self.write({'crm_sync_state': 'not_found'})
            return False
        if matched is not True:
            raise UserError(_('CRM/PMS response is missing the matched flag.'))
        customer = result.get('customer') or {}
        crm_id = customer.get('crm_customer_id')
        if not crm_id or customer.get('customer_code') != self.customer_code:
            raise UserError(_('CRM/PMS response does not confirm the ERP customer code.'))
        if result.get('change_sync_version') != 1:
            if payload['company']['changed_fields'] or payload['contacts']:
                raise UserError(_('Upgrade the CRM/PMS receiver before syncing edits.'))
        complete = self._confirm_crm_contacts(crm_id, payload['contacts'], result.get('contacts') or [])
        rejected = result.get('rejected') or []
        if rejected:
            self.message_post(body=_('CRM/PMS did not accept: %s', '; '.join(map(str, rejected))))
        self.write({
            'crm_customer_id': str(crm_id),
            'crm_pending_changes': False,
            'crm_edits_pending': not complete,
            'crm_sync_state': 'success' if complete else 'failed',
        })
        return complete

    @api.model
    def _cron_sync_existing_erp_customers(self):
        """Scan ERP companies in rotating batches; skip successes.

        A cursor in standard ir.config_parameter avoids custom tracking fields
        and prevents failed/unmatched early partners from starving later ones.
        """
        P = self.sudo().with_context(active_test=False)
        config = self.env['ir.config_parameter'].sudo()
        cursor_key = 'crm_erp_api_receiver.crm_sync_scan_cursor'
        try:
            last_id = int(config.get_param(cursor_key, '0') or '0')
        except (TypeError, ValueError):
            last_id = 0
        batch_size = 50
        # Edits made in ERP go first; failed ones are retried by the scan below.
        for company in P.search([('is_company', '=', True), ('crm_edits_pending', '=', True),
                                 ('crm_sync_state', '=', 'pending')], order='id', limit=20):
            company._sync_to_crm_safely()
        domain = [('is_company', '=', True), ('id', '>', last_id),
                  ('crm_sync_state', '!=', 'success')]
        companies = P.search(domain, order='id asc', limit=batch_size)
        if not companies:
            # Restart the scan at the smallest company ID on the next pass.
            config.set_param(cursor_key, '0')
            return
        for company in companies:
            # Matching needs the GST number or the website
            if company._crm_linked() or norm_vat(company.vat) or norm_site(company.website):
                company._sync_to_crm_safely()
            else:
                _logger.warning('Skipping ERP customer %s: GST number and website are missing.', company.id)
            config.set_param(cursor_key, str(company.id))
        self.env['ir.cron']._commit_progress()

    def _sync_to_crm_safely(self):
        """Send one company in its own transaction: no lock outlives its call,
        and a failure never affects the other companies."""
        self.ensure_one()
        cron = self.env['ir.cron']
        try:
            if not self.customer_code:
                self.write({'customer_code': self._generate_customer_code()})
            # The code must be saved before CRM/PMS receives it.
            cron._commit_progress()
            self._send_to_crm()
        except Exception:
            _logger.exception('ERP customer sync failed for partner %s', self.id)
            self.env.cr.rollback()
            self.write({'crm_sync_state': 'failed'})
        cron._commit_progress(1)

    @api.model_create_multi
    def create(self, vals_list):
        partners = super().create(vals_list)
        if not self.env.context.get('skip_crm_sync'):
            # A contact added under a synchronized company goes to CRM/PMS.
            for contact in partners:
                company = contact.commercial_partner_id
                if contact._is_crm_contact_of(company) and company._crm_linked():
                    company._queue_crm_company()
        companies = partners.filtered('is_company')

        if not companies:
            return partners

        existing_companies = self.sudo().with_context(active_test=False).search([
            ('is_company', '=', True),
            ('website', '!=', False),
            ('id', 'not in', companies.ids),
        ])

        existing_keys = {
            (norm_name(company.name), norm_site(company.website))
            for company in existing_companies
        }

        for company in companies:
            name = norm_name(company.name)
            website = norm_site(company.website)

            if not name:
                raise ValidationError(_("Company Name is required."))

            if not website:
                if norm_vat(company.vat):
                    continue  # identified by its GST number
                raise ValidationError(_("Website is required for a company."))

            key = (name, website)
            if key in existing_keys:
                raise ValidationError(_(
                    "Duplicate company. A company with the same name and website "
                    "already exists in ERP."
                ))

            # Also catch duplicates within the same import or batch.
            existing_keys.add(key)

        return partners
