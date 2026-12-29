"""RN-042/RN-043 (ronin 16, DL-126): unique group nature code, same economic class between nature and group nature."""

from psycopg2 import IntegrityError

from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase, tagged
from odoo.tools import mute_logger

CLASS_MSG = r"same economic class"


@tagged("post_install", "-at_install")
class TestF201lRonin16(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.g_per = cls.env["cmc.group.nature"].create({"code": "R16.PER", "name": "Personnel", "cmc_economic_class": "personnel"})
        cls.nature = cls.env["cmc.cost.element"].create(
            {"name": "R16 salari", "code": "R16.N", "cmc_economic_class": "personnel", "cmc_group_nature_id": cls.g_per.id}
        )

    def test_duplicate_code_refused(self):
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"), self.env.cr.savepoint():
            self.env["cmc.group.nature"].create({"code": "R16.PER", "name": "Dup", "cmc_economic_class": "personnel"})

    def test_mismatched_class_refused_at_link(self):
        g_ser = self.env["cmc.group.nature"].create({"code": "R16.SER", "name": "Services", "cmc_economic_class": "services"})
        with self.assertRaisesRegex(ValidationError, CLASS_MSG):
            self.nature.cmc_group_nature_id = g_ser

    def test_changing_linked_group_nature_class_refused(self):
        with self.assertRaisesRegex(ValidationError, CLASS_MSG):
            self.g_per.cmc_economic_class = "services"

    def test_matching_class_accepted(self):
        unlinked = self.env["cmc.group.nature"].create({"code": "R16.FREE", "name": "Free", "cmc_economic_class": "personnel"})
        unlinked.cmc_economic_class = "services"
        self.nature.cmc_group_nature_id = self.g_per
        self.assertEqual(self.nature.cmc_group_nature_id, self.g_per)
