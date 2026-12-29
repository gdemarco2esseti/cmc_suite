"""FS-0105 RF-BAS-025 (DL-004/005) - revisions of a plan version.

CONTRACT (docs/plans/2026-12-20-fase2-01-lotto-A.md §2.2)
- ``cmc.plan.version``: ``revision`` Integer, ``is_reference`` / ``superseded`` Boolean (readonly, copy=False),
  ``status`` Selection draft / approved / superseded (computed, stored).
- ``copy()``: «<root> rev.<N>», root = name without a ` rev.<n>` / ` (copy)` suffix, N = max revision of the lineage
  + 1; the copy is a draft.
- Approving a version supersedes the other approved versions of the same lineage; the new one is the reference.
- Locked message: "Version %(versions)s is approved: copy it into a new revision to change it."
"""

from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

from .f2_01_common import F201Mixin


@tagged("post_install", "-at_install")
class TestF201Versions(F201Mixin, TransactionCase):
    """RF-BAS-025: an approved version changes only through a new revision."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f201_setup("Versions")

    def _version(self, name="Budget 2027 rev.0", version_type="budget"):
        return self.env["cmc.plan.version"].with_user(self.analyst).create({
            "name": name, "company_id": self.company.id, "date_from": date(2027, 1, 1), "date_to": date(2027, 12, 31),
            "version_type": version_type,
        })

    def _approve(self, version):
        version.with_user(self.manager).action_approve()
        return version

    def test_new_version_is_draft_revision_zero(self):
        # RF-BAS-025: a version starts as a draft, revision 0, not yet the reference
        version = self._version()
        self.assertRecordValues(
            version, [{"revision": 0, "status": "draft", "is_reference": False, "superseded": False}]
        )

    def test_approved_version_is_reference(self):
        # RF-BAS-025: the approved version is the reference of its lineage
        version = self._approve(self._version())
        self.assertRecordValues(version, [{"status": "approved", "is_reference": True, "superseded": False}])

    def test_copy_is_next_revision_in_draft(self):
        # AC-02: the copy of «Budget 2027 rev.0» is «Budget 2027 rev.1», a draft until approved
        original = self._approve(self._version())
        copy = original.with_user(self.analyst).copy()
        self.assertRecordValues(copy, [{
            "name": "Budget 2027 rev.1", "revision": 1, "state": "draft", "status": "draft",
            "is_reference": False, "superseded": False, "parent_id": original.id,
        }])
        self.assertRecordValues(original, [{"status": "approved", "is_reference": True, "superseded": False}])

    def test_approving_copy_supersedes_original(self):
        # AC-02: after the approval rev.1 is approved and the reference, rev.0 is superseded
        original = self._approve(self._version())
        copy = original.with_user(self.analyst).copy()
        self._approve(copy)
        self.assertRecordValues(
            original | copy,
            [
                {"status": "superseded", "is_reference": False, "superseded": True, "state": "done"},
                {"status": "approved", "is_reference": True, "superseded": False, "state": "done"},
            ],
        )

    def test_copy_of_copy_is_revision_two(self):
        # DL-005: N = highest revision of the lineage + 1
        original = self._approve(self._version())
        rev1 = original.with_user(self.analyst).copy()
        rev2 = rev1.with_user(self.analyst).copy()
        self.assertRecordValues(rev2, [{"name": "Budget 2027 rev.2", "revision": 2}])

    def test_second_copy_of_original_skips_used_revision(self):
        # DL-005: copying rev.0 again after rev.1 exists gives rev.2, never a second rev.1
        original = self._approve(self._version())
        original.with_user(self.analyst).copy()
        again = original.with_user(self.analyst).copy()
        self.assertRecordValues(again, [{"name": "Budget 2027 rev.2", "revision": 2}])

    def test_copy_without_suffix_gets_revision_suffix(self):
        # DL-005: the root of «Budget 2028» is the whole name
        copy = self._version("Budget 2028").with_user(self.analyst).copy()
        self.assertRecordValues(copy, [{"name": "Budget 2028 rev.1", "revision": 1}])

    def test_copy_drops_legacy_copy_suffix(self):
        # DL-005: a name «X (copy)» made before the revisions has root «X»
        legacy = self._version("Forecast Q1 (copy)")
        copy = legacy.with_user(self.analyst).copy()
        self.assertEqual(copy.name, "Forecast Q1 rev.1")

    def test_superseded_copy_of_third_revision(self):
        # DL-005: approving rev.2 supersedes every other approved version of the lineage
        rev0 = self._approve(self._version())
        rev1 = self._approve(rev0.with_user(self.analyst).copy())
        rev2 = self._approve(rev1.with_user(self.analyst).copy())
        self.assertRecordValues(
            rev0 | rev1 | rev2,
            [
                {"status": "superseded", "is_reference": False},
                {"status": "superseded", "is_reference": False},
                {"status": "approved", "is_reference": True},
            ],
        )

    def test_other_lineage_not_superseded(self):
        # DL-005: only the same lineage is superseded (another type: DL-005 and plan §2.2 agree on this case)
        budget = self._approve(self._version())
        other = self._approve(self._version("Forecast 2027 rev.0", version_type="forecast"))
        self.assertRecordValues(
            budget | other,
            [{"status": "approved", "is_reference": True}, {"status": "approved", "is_reference": True}],
        )

    def test_measure_of_approved_version_refused_with_revision_hint(self):
        # AC-03: «The version Budget 2027 rev.0 is approved: copy it into a new revision to change it»
        version = self._version()
        measure = self.env["cmc.measure.quantity"].with_user(self.analyst).create({
            "driver_id": self.driver.id, "date": date(2027, 3, 1), "company_id": self.company.id,
            "version_id": version.id, "quantity": 100.0,
        })
        self._approve(version)
        with self.assertRaises(UserError) as caught:
            measure.with_user(self.analyst).quantity = 110.0
        self.assertEqual(
            str(caught.exception),
            "Version Budget 2027 rev.0 is approved: copy it into a new revision to change it.",
        )
        self.assertEqual(measure.quantity, 100.0)

    def test_approved_version_input_refused_with_revision_hint(self):
        # AC-03: the same wording on the version itself
        version = self._approve(self._version())
        with self.assertRaisesRegex(UserError, r"copy it into a new revision to change it"):
            version.with_user(self.analyst).date_to = date(2027, 6, 30)
