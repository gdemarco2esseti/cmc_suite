"""Acceptance FS-0303 AC-02 - the parameters of a cost-volume-profit analysis read from a budget version.

Contract: ``cmc_direct_costing/tests/h2_common.py`` (``source_type`` version: the figures are the ones of the margin run of that version).
Here because only this bridge reads the lines of a version.
"""

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.cmc_direct_costing.tests.h2_common import FEB, CvrMixin


@tagged("post_install", "-at_install")
class TestFs0303Budget(CvrMixin, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._cvr_setup()
        cls.version = cls.env["cmc.plan.version"].create({
            "name": "Budget 2027 rev.1", "company_id": cls.alfa.id, "version_type": "budget", **FEB})
        keys = {"version_id": cls.version.id, "date": FEB["date_from"], "product_id": cls.products["Delta"].id, "center_id": cls.centers["F2"].id}
        cls.env["cmc.budget.line"].create([
            {**keys, "kind": "revenue", "figure": 160000, "quantity": 8000},
            {**keys, "figure": 80000, "behavior": "variable", "element_id": cls.natures["materials"].id},
            {**keys, "figure": 60000, "behavior": "fixed", "element_id": cls.natures["moulds"].id},
        ])
        cls.version.with_user(cls.users["controller"]).action_approve()

    def _analysis(self):
        return self.env["cmc.cvr.analysis"].with_user(self.users["analyst"]).create({
            "name": "Delta 2027", "company_id": self.alfa.id, "source_type": "version", "version_id": self.version.id, "object_type": "product",
            "product_id": self.products["Delta"].id})

    def test_ac02_parameters_from_the_budget(self):
        # FS-0303 AC-02 / US-01: 160,000 / 8,000, 80,000 / 8,000, 60,000 and 8,000, each one naming the version
        run = self._alfa_run(version_id=self.version.id, **FEB)
        cvr = self._analysis()
        self.assertEqual(cvr.margin_run_id, run)
        for parameter, figure in (("price_unit", 20), ("variable_unit", 10), ("fixed_cost", 60000), ("volume", 8000)):
            with self.subTest(parameter=parameter):
                self.assertAlmostEqual(cvr[parameter], figure, places=2)
                self.assertIn("Budget 2027 rev.1", cvr.source_json[parameter]["source"])
        self.assertAlmostEqual(cvr.bep_units, 6000, places=2)

    def test_version_without_a_computed_run(self):
        # contract: nothing to read yet, and the message says of which version; the run of the actual is not taken instead
        self._delta_run()
        self._alfa_run(version_id=self.version.id, compute=False, **FEB)
        self._assert_refused(UserError, self._analysis, "Budget 2027 rev.1")
