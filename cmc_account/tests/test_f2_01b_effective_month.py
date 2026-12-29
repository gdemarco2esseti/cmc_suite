"""DL-052 «mese effettivo di una riga contabile» (ronin RN-007) and DL-053 forcing on a group center (ronin RN-008).

CONTRACT (docs/decisioni.md DL-052, DL-053)
- For company and version Actual, the effective month of a journal item is: the month of its analytic lines
  (``date``, the first open month when its own was closed - DL-008/DL-029) or of its queue item, when it has them;
  else the month of its date when open; else the first open month after it. ONE function computes it in batch, and
  queue, forcing, rebuild of the suite lines, preview and apply of the reclassification and the mapping coverage use it.
- A forcing or a reclassification that would change a closed month stays refused (DL-016/028).
- DL-053: the forcing refuses a center with children with the message of the rule («Center %(center)s only sums its
  children and receives no cost: choose a child center.»), at save time, and the wizard field ``destination_id`` has a
  domain that leaves the centers with children out.

Numbers: ronin RN-007 - October 2026 closed (threshold 0), bill of 28/10/2026, 1,500.00 on 66.99 not mapped (the
company has mappings: the engine is on) -> queue item on 01/11. Variant: 1,000.00 distributed 60% on C-101 by the
accountant -> 600.00 core line in November, 400.00 residual (the 400.00 of the DL-052 table).
"""

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import tagged
from odoo.tools.safe_eval import safe_eval

from .f2_01b_common import CLOSED_OCT, NOV, NOV_DAY, NOV_END, OCT, OCT_28, OCT_DAY, F201bCommon

FORCE_REASON = "Quota associativa di categoria"
GROUP_CENTER = r"Center .*F2B SG.* only sums its children and receives no cost: choose a child center\."


@tagged("post_install", "-at_install")
class TestF201bEffectiveMonth(F201bCommon):
    """DL-052: a late line of a closed month lives, everywhere, in the first open month; DL-053: no forcing on a parent."""

    def setUp(self):
        super().setUp()
        # the engine is on: the company has a mapping (DL-035); 66.99 stays unmapped unless a test maps it
        self._map(self.acc_consulting, self.n_con)
        self.company.sudo().write({"cmc_queue_accountant_id": self.accountant.id, "cmc_queue_analyst_id": self.analyst.id})

    # ---- helpers -----------------------------------------------------------------------------------

    def _late_bill(self, amount=1500.00, distribution=None):
        """RN-007: October closed with threshold 0, then the bill of 28/10 on 66.99 is posted."""
        self._close(OCT, threshold=0)
        return self._bill(self.acc_other, amount, day=OCT_28, distribution=distribution)

    def _force(self, move_line, destination=None, user=None):
        wizard = self.env["cmc.force.classification.wizard"].with_user(user or self.analyst).create({
            "move_line_id": move_line.id, "destination_id": (destination or self.sg).id, "reason": FORCE_REASON,
        })
        return wizard.action_apply()

    def _reclassify(self, month=NOV):
        wizard = self.env["cmc.reclassify.wizard"].with_user(self.controller).create({"company_id": self.company.id, "date": month})
        wizard.action_preview()
        rows = wizard.preview_line_ids
        wizard.action_apply()
        return rows

    def _forcings(self, move_line):
        # only the forcings: a line classified by hand also keeps a (non forced) manual classification
        return self.env["cmc.manual.classification"].sudo().search(
            [("move_line_id", "=", move_line.id), ("forced_destination", "=", True)]
        )

    # ---- DL-052 case 1: all in the queue, forced -------------------------------------------------------

    def test_dl052_case1_late_line_queue_in_november(self):
        # DL-052 row 1 (precondition, Lotto A DL-008): the queue item of the late line lives on 01/11
        bill = self._late_bill()
        self.assertRecordValues(self._queue(bill), [{"date": NOV, "amount": 1500.00, "reason": "unmapped"}])

    def test_dl052_case1_forcing_of_a_late_line_accepted(self):
        # DL-052 row 1 / RN-007: the Analyst forces the 28/10 line: its effective month is November (open), so the
        # forcing is accepted, the suite line counts in November with competence 28/10, and the queue empties
        bill = self._late_bill()
        line = self._gl_lines(bill, self.acc_other)
        self._force(line)
        self.assertRecordValues(self._suite(bill), [{
            "account_id": self.sg.id, "amount": -1500.00, "cmc_origin": "forced", "date": NOV, "cmc_competence_date": OCT_28,
        }])
        self.assertEqual(len(self._forcings(line)), 1)
        self.assertFalse(self._queue(bill))

    def test_dl052_november_closes_after_the_forcing(self):
        # DL-052 row 1 / RN-007: once the late line is forced, November (threshold 0) closes: nothing unclassified
        bill = self._late_bill()
        self._force(self._gl_lines(bill, self.acc_other))
        period = self._close(NOV, threshold=0)
        self.assertEqual(period.state, "closed")

    # ---- DL-052 case 2: 60% distributed by the core, forcing on the residue ---------------------------

    def test_dl052_case2_forcing_on_the_residue_creates_the_line(self):
        # DL-052 row 2 / RN-007 variant: 60% on C-101 goes to November (Lotto A); the forcing on the 400.00 residue
        # must create the suite line in November and empty the queue (today: accepted, no line, queue kept - silent)
        bill = self._late_bill(1000.00, distribution=[(self.c101, 60)])
        line = self._gl_lines(bill, self.acc_other)
        core = self._analytic(bill, self.acc_other).filtered(lambda aal: aal.cmc_origin == "distribution")
        self.assertRecordValues(core, [{
            "account_id": self.c101.id, "amount": -600.00, "date": NOV, "cmc_competence_date": OCT_28,
        }])
        self.assertRecordValues(self._queue(bill), [{"date": NOV, "amount": 400.00}])
        self._force(line)
        self.assertRecordValues(self._suite(bill), [{
            "account_id": self.sg.id, "amount": -400.00, "cmc_origin": "forced", "date": NOV, "cmc_competence_date": OCT_28,
        }])
        self.assertFalse(self._queue(bill))

    # ---- DL-052 case 3: mapping from 01/11 + reclassification of November ----------------------------

    def test_dl052_case3_mapping_from_november_then_reclassify(self):
        # DL-052 row 3 / RN-007: 66.99 mapped on N.OND.01 from 01/11 (the first open month), R-090 sends it to SG;
        # the reclassification of November shows the late line and classifies it in November
        r090 = self._rule("R-090", self.sg, sequence=90, account=self.acc_other)
        bill = self._late_bill()
        line = self._gl_lines(bill, self.acc_other)
        self._map(self.acc_other, self.n_ond, date_from=NOV, user=self.analyst)
        rows = self._reclassify(NOV)
        self.assertIn(line, rows.move_line_id, "the late line is in the preview of November")
        self.assertRecordValues(self._suite(bill), [{
            "account_id": self.sg.id, "amount": -1500.00, "cmc_origin": "rule", "cmc_rule_id": r090.id,
            "cmc_cost_element_id": self.n_ond.id, "date": NOV, "cmc_competence_date": OCT_28,
        }])
        self.assertFalse(self._queue(bill))

    # ---- DL-052 case 4: new rule + reclassification of November ---------------------------------------

    def test_dl052_case4_new_rule_then_reclassify(self):
        # DL-052 row 4: 66.99 mapped (before the close) but no rule -> queue «No rule» on 01/11; a new rule R-090 and
        # the reclassification of November classify the late line in November
        self._map(self.acc_other, self.n_ond)
        bill = self._late_bill()
        line = self._gl_lines(bill, self.acc_other)
        self.assertRecordValues(self._queue(bill), [{"date": NOV, "reason": "no_rule", "amount": 1500.00}])
        r090 = self._rule("R-090", self.sg, sequence=90, account=self.acc_other)
        rows = self._reclassify(NOV)
        self.assertIn(line, rows.move_line_id, "the late line is in the preview of November")
        self.assertRecordValues(self._suite(bill), [{
            "account_id": self.sg.id, "amount": -1500.00, "cmc_rule_id": r090.id, "cmc_cost_element_id": self.n_ond.id,
            "date": NOV, "cmc_competence_date": OCT_28,
        }])
        self.assertFalse(self._queue(bill))

    # ---- DL-052 case 5: October line classified before the close -------------------------------------

    def _october_classified(self):
        """63.10 of Studio Fiscale Gamma on 15/10 routed by R-030 to AMM, then October closed."""
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)
        bill = self._bill(self.acc_consulting, 2000.00, day=OCT_DAY, partner=self.partner_gamma)
        self.assertRecordValues(self._suite(bill), [{"account_id": self.amm.id, "date": OCT_DAY}])
        self._close(OCT, threshold=0)
        return bill

    def test_dl052_case5_october_line_forcing_refused(self):
        # DL-052 row 5: effective month October (closed): the forcing is refused with the closed-period message
        bill = self._october_classified()
        line = self._gl_lines(bill, self.acc_consulting)
        with self.assertRaisesRegex(UserError, CLOSED_OCT):
            self._force(line)
        self.assertFalse(self._forcings(line))
        self.assertRecordValues(self._suite(bill), [{"account_id": self.amm.id, "date": OCT_DAY}])

    def test_dl052_case5_reclassify_november_leaves_october_alone(self):
        # DL-052 row 5: a better rule R-029 (Gamma -> COM) and the reclassification of November do not touch the
        # October line: not in the preview, still on AMM in October
        bill = self._october_classified()
        line = self._gl_lines(bill, self.acc_consulting)
        self._rule("R-029", self.com, sequence=29, account=self.acc_consulting, partner_id=self.partner_gamma.id)
        rows = self._reclassify(NOV)
        self.assertNotIn(line, rows.move_line_id)
        self.assertRecordValues(self._suite(bill), [{"account_id": self.amm.id, "date": OCT_DAY}])

    # ---- DL-052 case 6: November line, nothing closed around it --------------------------------------

    def test_dl052_case6_november_line_unchanged(self):
        # DL-052 row 6: a November line behaves as in B1: queue on its date, forcing in November, queue empty
        self._close(OCT, threshold=0)
        bill = self._bill(self.acc_other, 1500.00, day=NOV_DAY)
        self.assertRecordValues(self._queue(bill), [{"date": NOV_DAY, "amount": 1500.00}])
        self._force(self._gl_lines(bill, self.acc_other))
        self.assertRecordValues(self._suite(bill), [{"account_id": self.sg.id, "amount": -1500.00, "date": NOV_DAY}])
        self.assertFalse(self._queue(bill))

    # ---- DL-053 / RN-008: no forcing on a group center ----------------------------------------------------

    def test_dl053_forcing_on_group_center_refused(self):
        # DL-053 / FS-0106 §11: SG is the parent of MON -> the Analyst's forcing on SG is refused like the rule
        self.mon.sudo().cmc_parent_id = self.sg
        bill = self._bill(self.acc_other, 1500.00, day=NOV_DAY)
        line = self._gl_lines(bill, self.acc_other)
        with self.assertRaisesRegex(ValidationError, GROUP_CENTER):
            self._force(line, destination=self.sg)
        self.assertFalse(self._forcings(line))
        self.assertTrue(self._queue(bill))

    def test_dl053_forcing_wizard_domain_excludes_group_centers(self):
        # DL-053: the destination of the wizard offers no center with children (SG parent of MON: MON yes, SG no)
        self.mon.sudo().cmc_parent_id = self.sg
        Wizard = self.env["cmc.force.classification.wizard"].with_user(self.analyst)
        domain = Wizard.fields_get(["destination_id"])["destination_id"].get("domain")
        self.assertTrue(domain, "destination_id carries a domain")
        if isinstance(domain, str):
            domain = safe_eval(domain, {
                "company_id": self.company.id, "allowed_company_ids": self.company.ids, "context": {}, "uid": self.analyst.id,
            })
        offered = self.env["account.analytic.account"].with_user(self.analyst).search(
            list(domain) + [("id", "in", (self.sg | self.mon).ids)]
        )
        self.assertEqual(offered, self.mon)

    # ---- DL-052: mapping coverage in the effective month ----------------------------------------------

    def test_dl052_coverage_counts_late_line_in_november(self):
        # DL-052 «controllo di copertura delle mappature»: the late unmapped line counts in the completeness of
        # November (its effective month), not of the closed October
        self._late_bill()
        rows = self.env["account.move.line"].with_user(self.controller)._cmc_completeness(self.company, NOV, NOV_END)
        self.assertIn(
            (self.acc_other.id, "unmapped"), {(row["account_id"], row["status"]) for row in rows},
            "66.99 is unmapped in November, where the late line counts",
        )
