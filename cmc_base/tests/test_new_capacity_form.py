from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestNewCapacityForm(TransactionCase):
    def test_a_new_analysis_opens_without_a_center(self):
        """«New» computes the pools before a center is chosen."""
        form = Form(self.env["cmc.capacity.analysis"])
        self.assertFalse(form.center_id)
        self.assertEqual(form.fixed_cost, 0.0)
