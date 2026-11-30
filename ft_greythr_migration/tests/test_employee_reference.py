from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestEmployeeReference(TransactionCase):
    """New employees get the next FT number after the highest one in use (HR, 30-Nov-2026)."""

    def _highest(self):
        return self.env['hr.employee']._ft_highest_employee_reference()

    def test_new_employee_gets_the_next_number(self):
        top = self._highest()
        self.env['hr.employee'].create({'name': 'Typed', 'registration_number': 'FT%04d' % (top + 5)})
        first = self.env['hr.employee'].create({'name': 'New Joiner One'})
        second = self.env['hr.employee'].create({'name': 'New Joiner Two'})
        self.assertEqual(first.registration_number, 'FT%04d' % (top + 6))     # after the typed one
        self.assertEqual(second.registration_number, 'FT%04d' % (top + 7))

    def test_typed_reference_is_kept(self):
        employee = self.env['hr.employee'].create({'name': 'Part Timer', 'registration_number': 'PT0099'})
        self.assertEqual(employee.registration_number, 'PT0099')

    def test_sequence_is_configurable(self):
        sequence = self.env.ref('ft_greythr_migration.sequence_employee_reference')
        self.assertEqual((sequence.prefix, sequence.padding), ('FT', 4))
