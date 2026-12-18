{
    'name': 'PMS Integration',
    'version': '19.0.1.10.0',
    'category': 'Human Resources',
    'summary': 'API for PMS: employees, time off, billing milestones, payslips and timesheet attendance',
    'author': 'Fingertipplus Technologies',
    'license': 'LGPL-3',
    'depends': ['hr_payroll', 'hr_holidays', 'ft_portal_time_off', 'sale_management', 'crm_erp_api_receiver'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'security/rules.xml',
        'data/payslip_input.xml',
        'views/views.xml',
    ],
    'installable': True,
}
