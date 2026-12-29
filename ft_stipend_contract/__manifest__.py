{
    'name': 'Fingertip Stipend and Contract Payroll',
    'version': '19.0.1.0.0',
    'category': 'Human Resources/Payroll',
    'summary': 'Trainees, interns and consultants on their own salary structures, with payslips HR alone can see',
    'author': 'Fingertip',
    'license': 'LGPL-3',
    'depends': ['ft_greythr_migration', 'ftp_employee_leave_accrual', 'ftp_employee_salary_advance',
                'ft_portal_payslips', 'ft_pms_integration'],
    'data': ['data/payroll_structure.xml'],
    'post_init_hook': '_ft_stipend_post_init',
    'installable': True,
}
