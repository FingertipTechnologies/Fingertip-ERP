def migrate(cr, version):
    # Shebin gets the report in CC instead of To, if somebody else stays in To.
    cr.execute("""
        WITH moved AS (
            DELETE FROM ft_outstanding_company_partner_rel rel
             USING res_partner partner
             WHERE partner.id = rel.partner_id
               AND lower(trim(partner.email)) = 'shebin@fingertipplus.com'
               AND EXISTS (SELECT 1 FROM ft_outstanding_company_partner_rel other
                             JOIN res_partner p ON p.id = other.partner_id
                            WHERE other.company_id = rel.company_id
                              AND lower(trim(p.email)) != 'shebin@fingertipplus.com')
         RETURNING rel.company_id, rel.partner_id)
        INSERT INTO ft_outstanding_company_cc_rel (company_id, partner_id)
        SELECT company_id, partner_id FROM moved
        ON CONFLICT DO NOTHING
    """)
