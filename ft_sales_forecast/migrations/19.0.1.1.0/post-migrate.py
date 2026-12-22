def migrate(cr, version):
    # Until now "Cleared" was typed in the description. Only a last line
    # that says nothing else counts: "will clear this week" is still pending.
    cr.execute(r"""
        UPDATE ft_sales_forecast SET state = 'cleared'
         WHERE description ~* '(^|\n)\s*clear(ed)?[\s.!]*$'
    """)
