"""Security audit of spec 03 (I1): the cumulated view of a user is his own."""

from odoo.exceptions import AccessError
from odoo.tests.common import tagged

from .test_h5_fs0302 import BetaCase


@tagged("post_install", "-at_install")
class TestAuditReconciliationStatement(BetaCase):
    def test_i1_statement_of_another_user(self):
        statement = self._beta_statement(self._beta_march(), user="analyst")
        with self.assertRaises(AccessError):
            statement.with_user(self.beta.users["direction"]).read(["statement_type"])
