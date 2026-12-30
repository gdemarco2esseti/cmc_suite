"""DL-376 for performance measures: the quantities recorded on an activity follow it into the next versions."""

from odoo.tests.common import tagged

from .a_abm_common import JAN, A8Case


@tagged("post_install", "-at_install")
class TestA8MeasureChain(A8Case):
    def test_measures_follow_the_origin_chain(self):
        activity, resources = self._work("Assemble", [(self.press, 1000)])
        output = self._e_driver("A8OUTPUT", kind="statistical")
        self.env["cmc.abc.activity.measure"].create({"activity_id": activity.id, "measure_id": output.id, "role": "output"})
        second = self._a_new_version(self.model)
        third = self._a_new_version(second)
        last = third.activity_ids.filtered(lambda a: a.origin_id.origin_id == activity)
        copy = third.resource_ids.filtered(lambda r: r.code == resources.code)
        # one quantity was recorded before the copies, one on the newest version
        for target, quantity in ((activity, 30), (last, 10)):
            self.env["cmc.measure.quantity"].create({
                "driver_id": output.id, "activity_id": target.id, "company_id": self.company_a.id, "date": JAN[0], "quantity": quantity,
                "note": "Line counter"})
        run = self._e_compute(self._run_vals([(last, copy)], model_id=third.id))
        self.assertRecordValues(run.performance_ids, [{"activity_id": last.id, "output_qty": 40.0, "cost_per_output": 25.0}])
