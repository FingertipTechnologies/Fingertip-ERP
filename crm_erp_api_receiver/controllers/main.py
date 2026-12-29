"""CRM/PMS -> ERP HTTP API; business data lives in res.partner only."""
import hmac
import json
import logging

from odoo import http
from odoo.http import request
from odoo.exceptions import ValidationError
from ..models.res_partner import ContactMatchError, norm_site, norm_vat

_logger = logging.getLogger(__name__)


class CrmErpCustomerApi(http.Controller):
    @staticmethod
    def _json(data, status):
        return request.make_response(json.dumps(data),
                                     headers=[('Content-Type', 'application/json; charset=utf-8')], status=status)

    @http.route('/api/v1/customers/upsert', type='http', auth='public', methods=['POST'],
                csrf=False, save_session=False)
    def upsert_customer(self, **kwargs):
        expected = request.env['ir.config_parameter'].sudo().get_param('crm_erp_api_receiver.bearer_token', '')
        auth = request.httprequest.headers.get('Authorization', '')
        supplied = auth[7:].strip() if auth.lower().startswith('bearer ') else ''
        if not expected or not supplied or not hmac.compare_digest(expected, supplied):
            return self._json({'success': False, 'error': 'unauthorized', 'message': 'Invalid API credentials.'}, 401)
        if not request.httprequest.is_json:
            return self._json({'success': False, 'error': 'invalid_content_type',
                               'message': 'Send application/json.'}, 415)
        try:
            payload = request.httprequest.get_json(silent=False)
        except Exception:
            return self._json({'success': False, 'error': 'invalid_json', 'message': 'Invalid JSON body.'}, 400)
        if not isinstance(payload, dict) or not isinstance(payload.get('company'), dict) or not isinstance(payload.get('contacts', []), list):
            return self._json({'success': False, 'error': 'invalid_payload',
                               'message': 'Expected company object and contacts list.'}, 400)
        data, contacts = payload['company'], payload.get('contacts', [])
        source = str(payload.get('source_system') or 'crm_pms').strip()
        source_id = str(payload.get('source_company_id') or '').strip()
        linked_id = str(payload.get('erp_customer_id') or '').strip()
        linked_code = str(payload.get('customer_code') or '').strip()
        if linked_id and (not linked_id.isascii() or not linked_id.isdecimal()
                          or len(linked_id) > 10 or not 0 < int(linked_id) <= 2147483647 or not linked_code):
            return self._json({'success': False, 'error': 'invalid_customer_link',
                               'message': 'A valid ERP Customer ID and Customer Code are required.'}, 400)
        if not source_id or (not linked_id and (
            not str(data.get('name') or '').strip()
            or not (norm_vat(str(data.get('vat') or '')) or norm_site(str(data.get('website') or '')))
        )):
            return self._json({'success': False, 'error': 'missing_identity',
                               'message': 'Company name, GST number or website, and source_company_id are required.'}, 400)
        # skip_crm_sync: values received from CRM/PMS are not sent back to it.
        P = request.env['res.partner'].sudo().with_context(skip_crm_sync=True)
        try:
            with request.env.cr.savepoint():
                if linked_id:
                    company = P.with_context(active_test=False).browse(int(linked_id)).exists()
                    if not company or not company.is_company or company.customer_code != linked_code:
                        return self._json({'success': False, 'error': 'customer_link_mismatch',
                                           'message': 'Saved ERP ID and Customer Code do not match.'}, 409)
                    match = 'linked'
                else:
                    company, match = P._find_crm_company(data)
                if match == 'ambiguous':
                    raise ValidationError('Multiple ERP companies share this GST number or website.')
                if match == 'missing_identity':
                    raise ValidationError('A GST number or website is required.')
                mapping = {'email': 'email', 'phone': 'phone', 'mobile': 'mobile', 'vat': 'vat', 'street': 'street',
                           'street2': 'street2', 'city': 'city', 'zip': 'zip'}
                if match == 'not_found':
                    vals = {'name': str(data['name']).strip(), 'website': str(data.get('website') or '').strip(),
                            'is_company': True}
                    for incoming, field_name in mapping.items():
                        if data.get(incoming) and field_name in P._fields:
                            vals[field_name] = data[incoming]
                    if data.get('country'):
                        country = request.env['res.country'].sudo().search([('code', '=ilike', data['country'])], limit=1)
                        if country:
                            vals['country_id'] = country.id
                    company = P.create(vals)
                    action = 'created'
                elif match == 'linked':
                    P._write_crm_changes(company, data, {'name': 'name', 'website': 'website', **mapping})
                    P._apply_crm_company_location(company, data)
                    company._drop_crm_pending(data.get('changed_fields'))
                    action = 'updated'
                else:
                    P._fill_empty(company, data, mapping)
                    action = 'updated'
                if not company.customer_code:
                    company.customer_code = P._generate_customer_code()
                results = []
                for item in contacts:
                    results.append(P._upsert_crm_contact(company, item, source, source_id) if isinstance(item, dict)
                                   else {'status': 'skipped', 'reason': 'invalid_contact'})
                # Originated in CRM: no ERP->CRM pass is needed, unless ERP
                # has edits of its own that are still waiting to be sent.
                vals = {'crm_sync_state': 'pending' if company.crm_edits_pending else 'success'}
                if source == 'crm_pms':
                    vals['crm_customer_id'] = source_id
                company.write(vals)
                result = {'success': True, 'action': action,
                          'customer': {'erp_customer_id': str(company.id), 'customer_code': company.customer_code,
                                       'name': company.name, 'website': company.website},
                          'contacts': results,
                          'change_sync_version': 1,
                          'message': 'Customer processed.'}
            return self._json(result, 201 if action == 'created' else 200)
        except (ValidationError, ContactMatchError) as exc:
            return self._json({'success': False, 'error': 'duplicate_exact_match', 'message': str(exc)}, 409)
        except Exception:
            _logger.exception('CRM/PMS customer API processing failed')
            return self._json({'success': False, 'error': 'processing_error',
                               'message': 'Customer processing failed. Check ERP server logs.'}, 500)
