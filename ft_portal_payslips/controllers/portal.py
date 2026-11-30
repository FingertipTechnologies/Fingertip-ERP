from odoo import http
from odoo.http import request

from odoo.addons.portal.controllers.portal import CustomerPortal


class PayslipPortal(CustomerPortal):

    def _ft_payslip_employee(self):
        return request.env['ft.portal.time.off'].sudo()._employee(request.env.user)

    @http.route('/my/payslips', type='http', auth='user', website=True)
    def portal_my_payslips(self, slip=None, fy=None, **kw):
        employee = self._ft_payslip_employee()
        if not employee:
            return request.redirect('/my')
        values = self._prepare_portal_layout_values()
        values.update(request.env['ft.portal.payslips'].sudo()._page_values(
            employee, slip_id=int(slip) if str(slip or '').isdigit() else None,
            fy=int(fy) if str(fy or '').isdigit() else None))
        values.update({'page_name': 'payslips', 'ft_page': 'payslips'})
        return request.render('ft_portal_payslips.portal_my_payslips', values)

    @http.route('/my/payslips/<int:slip_id>/pdf', type='http', auth='user', website=True)
    def portal_my_payslip_pdf(self, slip_id, **kw):
        employee = self._ft_payslip_employee()
        slip = request.env['ft.portal.payslips'].sudo()._slip(employee, slip_id)
        if not slip:
            raise request.not_found()
        report = slip.struct_id.report_id or request.env.ref('hr_payroll.action_report_payslip')
        pdf, _type = request.env['ir.actions.report'].sudo()._render_qweb_pdf(report, slip.ids)
        name = 'Payslip - %s.pdf' % slip.date_from.strftime('%B %Y')
        return request.make_response(pdf, headers=[
            ('Content-Type', 'application/pdf'), ('Content-Length', len(pdf)),
            ('Content-Disposition', 'attachment; filename="%s"' % name)])
