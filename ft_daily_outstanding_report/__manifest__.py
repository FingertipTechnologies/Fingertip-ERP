{
    'name': 'Daily Outstanding Report',
    'version': '19.0.1.4.0',
    'category': 'Sales',
    'summary': 'Daily email at 8 AM IST: customer outstanding, collection forecast and history',
    'author': 'Fingertipplus Technologies',
    'license': 'AGPL-3',
    'depends': ['payment_status_in_sale', 'ft_sales_forecast'],
    'data': ['views/res_config_settings_views.xml', 'data/ir_cron.xml'],
    'installable': True,
}
