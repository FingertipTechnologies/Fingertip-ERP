from . import models

# Rule -> (field, account code). The codes accounts used in its manual journals.
ACCOUNTS = {
    'rule_stipend': ('account_debit', '720063'),      # Stipend-Trainees
    'rule_stipend_net': ('account_credit', '720077'),   # Stipend-Payable
    'rule_contract': ('account_debit', '720011'),     # Consulting Charges
    'rule_contract_tds': ('account_debit', '710004'),   # 194J-TDS on Professional Services
    'rule_contract_net': ('account_credit', '790000'),  # Sundry Creditors
}


def _ft_stipend_post_init(env):
    """Set journal and accounts, then move the people already on a stipend or
    contract. Leavers move too, so that their payslips are hidden as well."""
    structures = env.ref('ft_stipend_contract.stipend_structure') + env.ref('ft_stipend_contract.contract_structure')
    monthly = env.ref('ft_greythr_migration.greythr_structure')
    for company in env['res.company'].search([]):
        journal = monthly.with_company(company).journal_id
        if journal:
            structures.with_company(company).journal_id = journal
        for name, (field, code) in ACCOUNTS.items():
            account = env['account.account'].with_company(company).search(
                [('code', '=', code), ('company_ids', 'in', company.id)], limit=1)
            if account:
                env.ref('ft_stipend_contract.%s' % name).with_company(company)[field] = account
        # Deductions and reimbursements post where the monthly structure posts them.
        for rule in structures.rule_ids.with_company(company):
            source = monthly.rule_ids.with_company(company).filtered(lambda r: r.code == rule.code)[:1]
            if rule.code in ('DEDUCTION', 'REIMBURSEMENT', 'SALARY_ADVANCE') and source:
                rule.write({'account_debit': source.account_debit.id, 'account_credit': source.account_credit.id})

    stipend = env.ref('ft_stipend_contract.stipend_structure_type')
    contract = env.ref('ft_stipend_contract.contract_structure_type')
    for contract_type, structure_type in (
            ('hr.contract_type_intern', stipend),
            ('ftp_employee_leave_accrual.contract_type_trainee', stipend),
            ('ftp_employee_leave_accrual.contract_type_consultant', contract)):
        env['hr.version'].with_context(active_test=False, tracking_disable=True).search([
            ('contract_type_id', '=', env.ref(contract_type).id),
            ('structure_type_id', '=', env.ref('ft_greythr_migration.greythr_structure_type').id),
        ]).write({'structure_type_id': structure_type.id})
