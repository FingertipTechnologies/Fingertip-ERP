"""PMS -> ERP API. One authenticated route; the business rules are in ft.pms.api."""
import hmac
import json
import logging

from odoo import SUPERUSER_ID, http
from odoo.exceptions import UserError, ValidationError
from odoo.http import request
from odoo.addons.ft_pms_integration.models.pms_api import PmsError

_logger = logging.getLogger(__name__)


class PmsApi(http.Controller):

    @staticmethod
    def _json(data, status=200):
        return request.make_response(json.dumps(data, default=str), status=status, headers=[
            ('Content-Type', 'application/json; charset=utf-8'), ('Cache-Control', 'no-store')])

    @http.route('/api/v1/pms/<string:action>', type='http', auth='public', methods=['POST'],
                csrf=False, save_session=False)
    def call(self, action, **kw):
        expected = request.env['ir.config_parameter'].sudo().get_param('ft_pms_integration.token') or ''
        auth = request.httprequest.headers.get('Authorization', '')
        supplied = auth[7:].strip() if auth.lower().startswith('bearer ') else ''
        if not expected or not supplied or not hmac.compare_digest(expected.encode(), supplied.encode()):
            return self._json({'error': 'unauthorized', 'message': 'Invalid API credentials.'}, 401)
        api = request.env(user=SUPERUSER_ID, su=True)['ft.pms.api']
        handler = api._handlers().get(action)
        if not handler:
            return self._json({'error': 'not_found', 'message': 'Unknown action.'}, 404)
        try:
            payload = json.loads(request.httprequest.get_data() or b'{}')
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            return self._json({'error': 'invalid_json', 'message': 'Send a JSON object.'}, 400)
        try:
            with request.env.cr.savepoint():
                result = handler(payload)
                api.env.flush_all()
        except PmsError as exc:
            return self._json({'error': exc.code, 'message': str(exc)}, exc.status)
        except (UserError, ValidationError) as exc:
            return self._json({'error': 'refused', 'message': str(exc)}, 422)
        except (KeyError, TypeError, ValueError):
            _logger.exception('PMS API %s: bad payload', action)
            return self._json({'error': 'invalid_payload', 'message': 'Missing or invalid values.'}, 400)
        return self._json(result)
