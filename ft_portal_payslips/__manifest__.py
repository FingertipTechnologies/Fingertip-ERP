{
    'name': 'Employee Portal: Payslips',
    'version': '19.0.1.0.0',
    'category': 'Human Resources/Payroll',
    'summary': 'Employees see and download their paid payslips on the employee portal',
    'author': 'Fingertip',
    'license': 'LGPL-3',
    'depends': ['ft_portal_time_off', 'ft_greythr_migration'],
    'data': ['views/portal_templates.xml'],
    'assets': {
        'web.assets_frontend': [
            'ft_portal_payslips/static/src/scss/payslips.scss',
            'ft_portal_payslips/static/src/js/payslips.js',
        ],
    },
    'installable': True,
}
