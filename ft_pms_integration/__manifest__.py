{
    'name': 'PMS Integration',
    'version': '19.0.1.4.0',
    'category': 'Human Resources',
    'summary': 'API for PMS: employees and time off',
    'author': 'Fingertipplus Technologies',
    'license': 'LGPL-3',
    'depends': ['hr_payroll', 'hr_holidays'],
    'data': [
        'security/security.xml',
        'views/views.xml',
    ],
    'installable': True,
}
