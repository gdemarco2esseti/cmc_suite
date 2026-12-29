"""FS-0307 on the proposed decisions: a revision keeps the inputs and the proposed entries."""

from odoo.tests import tagged

from .test_h6_fs0308 import Fs0308Case
from .test_h6_fs0309 import Fs0309Case


@tagged("post_install", "-at_install")
class TestH6RevisionDrop(Fs0308Case):
    def test_revision_of_a_drop(self):
        decision = self._case(avoidable=59000)
        self._effect(decision, "Lost sales of C", 5000)
        # why: the run covers one month; a longer horizon asks two approvals on the amount of the horizon
        decision.horizon_periods = 1
        self._approved(self._computed(decision))
        revision = self._as(self.analyst, self.env["cmc.decision"]).browse(decision.action_create_revision()["res_id"])
        self.assertEqual(self._rows(revision), self._rows(decision))
        self.assertEqual(revision.drop_cost_ids.object_id, revision.drop_object_ids)
        self.assertEqual(revision.drop_cost_ids.avoidable_amount, 59000.0)
        self._computed(revision)
        self.assertEqual(revision.differential, -44000.0)
        self._assert_document(revision)


@tagged("post_install", "-at_install")
class TestH6RevisionMakeOrBuy(Fs0309Case):
    def test_revision_of_a_make_or_buy(self):
        decision = self._computed(self._component())
        self._approved(decision)
        revision = self._as(self.analyst, self.env["cmc.decision"]).browse(decision.action_create_revision()["res_id"])
        self.assertEqual(self._rows(revision), self._rows(decision))
        self.assertEqual(len(revision.unit_cost_ids), len(decision.unit_cost_ids))
        self.assertEqual(self._computed(revision).differential, -10000.0)
