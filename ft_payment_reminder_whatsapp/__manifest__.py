{
    'name': 'Payment Reminders: WhatsApp',
    'version': '19.0.1.0.0',
    'category': 'Accounting',
    'summary': 'Send the payment reminders on WhatsApp too, from the Finance number',
    'description': """
Set "Payment Reminder" on an approved WhatsApp template (one per document type
and reminder kind). The template's account is the sending number. Without such
a template nothing is sent on WhatsApp.
""",
    'author': 'Fingertipplus Technologies',
    'license': 'LGPL-3',
    'depends': ['ft_payment_reminder', 'whatsapp'],
    'data': ['views/views.xml'],
    'installable': True,
}
