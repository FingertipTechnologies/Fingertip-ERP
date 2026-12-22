{
    'name': 'PMS Integration',
    'version': '19.0.1.11.0',
    'category': 'Human Resources',
    'summary': 'API for PMS: employees, time off and payslips',
    'author': 'Fingertipplus Technologies',
    'license': 'LGPL-3',
    'depends': ['hr_payroll', 'hr_holidays', 'ft_portal_time_off'],
    'data': [
        'security/security.xml',
        'views/views.xml',
    ],
    'installable': True,
}
