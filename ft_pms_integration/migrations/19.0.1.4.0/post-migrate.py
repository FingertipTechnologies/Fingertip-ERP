def migrate(cr, version):
    # The shared token is replaced by an Odoo API key.
    cr.execute("DELETE FROM ir_config_parameter WHERE key = 'ft_pms_integration.token'")
