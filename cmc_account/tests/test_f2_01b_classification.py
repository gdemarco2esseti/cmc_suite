"""FS-0106 RF-INT-001/002/007/022 (DL-031, DL-032, DL-035, DL-036, DL-038) - the classification engine.

CONTRACT (docs/plans/2026-12-21-fase2-01-lotto-B.md §4.3, §4.4)
- The suite lines are born in ``account.move.line._prepare_analytic_lines()`` for the NOT distributed share of a
  posted cost line, with ``cmc_origin`` ("distribution" on the core lines, "rule" / "forced" on the suite lines),
  ``cmc_rule_id``, the nature of the dated mapping in ``cmc_cost_element_id``; they die with Reset to Draft and with
  a change of distribution, and are born in the first open month (DL-008).
- Order (spec §2): unmapped / exclusion not approved -> queue «unmapped»; approved exclusion -> no line, core lines
  flagged ``cmc_excluded`` + ``cmc_exclusion_reason``; forced destination; first rule with destination valid at the
  date (split -> shares); none -> queue «no_rule». Only ``EXPENSE_TYPES`` accounts, companies with
  ``cmc_mapping_count`` and ``cmc_classify_on_post``.
- Residual share = 100% - max percentage on a root plan that holds destinations (CdG centers or Projects).
- ``cmc.classification.rule``: ``code``, ``rule_type`` account/split, ``destination_id``, ``split_line_ids``
  (``cmc.classification.rule.split``: destination_id, percentage), ``journal_id``, ``product_id``, ``label``,
  ``date_from/date_to``; ``account_code_prefix`` accepts a list «6310, 6311». Messages:
  «The split percentages add up to %(total)s%%: they must add up to 100%%.» (AC-11),
  «Rule %(rule)s overlaps %(other)s with the same priority %(priority)s: change the priority.» (AC-12),
  «Center %(center)s only sums its children and receives no cost: choose a child center.»
- ``account.move.line._cmc_classify_gl(move_lines)``: pure, one batch of reads.

Numbers: FS-0106 §8.1 / AC-01..03, AC-06, AC-11, AC-12 (Alfa Meccanica, October 2026). The documents are posted by an
accountant without any CdG group: the engine runs inside his posting (sudo inside the hook, §5.1).
"""

from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from .f2_01b_common import NOV, OCT, OCT_28, OCT_DAY, OCT_END, F201bCommon


@tagged("post_install", "-at_install")
class TestF201bClassification(F201bCommon):
    """FS-0106: every cost line of the general ledger finds nature and destination, or says why not."""

    def setUp(self):
        super().setUp()
        # 63.10 Consulenze -> N.CON.01; R-030 (priority 30) sends 63.10 to AMM (AC-01..03)
        self._map(self.acc_consulting, self.n_con)
        self.r030 = self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)

    # ---- AC-01..03 distribution first, rules on the residue -------------------------------------

    def test_ac01_full_distribution_wins(self):
        # FS-0106 AC-01: 3,000.00 on 63.10 distributed 100% on C-101 -> C-101, origin «Distribution»; AMM gets nothing
        bill = self._bill(self.acc_consulting, 3000.00, distribution=[(self.c101, 100)])
        lines = self._analytic(bill, self.acc_consulting)
        self.assertRecordValues(lines, [{
            "account_id": self.c101.id, "amount": -3000.00, "cmc_origin": "distribution",
            "cmc_cost_element_id": self.n_con.id, "cmc_rule_id": False,
        }])
        self.assertFalse(self._suite(bill))
        self.assertFalse(self._queue(bill))

    def test_ac02_rule_on_undistributed_line(self):
        # FS-0106 AC-02: 2,000.00 on 63.10 without distribution -> AMM, nature Consulenze, origin «Regola R-030»
        bill = self._bill(self.acc_consulting, 2000.00)
        self.assertRecordValues(self._analytic(bill, self.acc_consulting), [{
            "account_id": self.amm.id, "amount": -2000.00, "cmc_origin": "rule", "cmc_rule_id": self.r030.id,
            "cmc_cost_element_id": self.n_con.id, "date": OCT_DAY,
        }])
        self.assertEqual(self._analytic(bill, self.acc_consulting).move_line_id, self._gl_lines(bill, self.acc_consulting))
        self.assertFalse(self._queue(bill))

    def test_ac03_partial_distribution_residue_to_rule(self):
        # FS-0106 AC-03: 1,000.00 with 60% on C-101 -> 600.00 on C-101 (distribution) + 400.00 on AMM (R-030)
        bill = self._bill(self.acc_consulting, 1000.00, distribution=[(self.c101, 60)])
        lines = self._analytic(bill, self.acc_consulting).sorted(lambda line: line.amount)
        self.assertRecordValues(lines, [
            {"account_id": self.c101.id, "amount": -600.00, "cmc_origin": "distribution", "cmc_rule_id": False},
            {"account_id": self.amm.id, "amount": -400.00, "cmc_origin": "rule", "cmc_rule_id": self.r030.id},
        ])

    def test_distribution_on_a_plan_without_destinations_leaves_all_to_rules(self):
        # DL-032: 100% on an optional «business line» plan takes no center away -> 100% to the rules
        business = self.env["account.analytic.plan"].create({"name": "F2B Business line"})
        line_of_business = self.env["account.analytic.account"].create(
            {"name": "F2B Retail", "plan_id": business.id, "company_id": self.company.id}
        )
        bill = self._bill(self.acc_consulting, 1000.00, distribution=[(line_of_business, 100)])
        suite = self._suite(bill)
        self.assertRecordValues(suite, [{"account_id": self.amm.id, "amount": -1000.00, "cmc_rule_id": self.r030.id}])

    def test_queue_when_no_rule(self):
        # FS-0106 §2 priority 4: mapped account, no rule -> queue «No rule», no suite line
        self._map(self.acc_energy, self.n_ene)
        bill = self._bill(self.acc_energy, 14000.00)
        self.assertFalse(self._suite(bill))
        self.assertRecordValues(self._queue(bill), [{"reason": "no_rule", "amount": 14000.00}])

    def test_queue_when_account_unmapped(self):
        # FS-0106 §8.2: 66.99 not mapped -> queue «Account not mapped»
        bill = self._bill(self.acc_other, 1500.00)
        self.assertFalse(self._suite(bill))
        self.assertRecordValues(self._queue(bill), [{"reason": "unmapped", "amount": 1500.00}])

    def test_rule_with_validity_and_priority(self):
        # FS-0106 §5.1: «Valida dal / al» and «numero più basso = valutata prima»
        expired = self._rule("R-020", self.sg, sequence=20, account=self.acc_consulting, date_to=date(2026, 9, 30))
        bill = self._bill(self.acc_consulting, 2000.00)
        self.assertEqual(self._suite(bill).cmc_rule_id, self.r030, "an expired rule does not route")
        expired.date_to = False
        bill = self._bill(self.acc_consulting, 2000.00)
        self.assertEqual(self._suite(bill).cmc_rule_id, expired, "priority 20 comes before 30")

    def test_rule_prefix_list(self):
        # DL-038: «6310, 6311» as in the core distribution models
        self._map(self.acc_consulting_tax, self.n_con)
        rule = self._rule("R-031", self.com, sequence=31, account_code_prefix="63.10, 63.11")
        bill = self._bill(self.acc_consulting_tax, 800.00)
        self.assertRecordValues(self._suite(bill), [{"account_id": self.com.id, "cmc_rule_id": rule.id}])

    def test_rule_conditions_partner_and_label(self):
        # FS-0106 §5.1 «Condizioni aggiuntive»: the partner and the label restrict the rule
        rule = self._rule("R-029", self.com, sequence=29, account=self.acc_consulting, partner_id=self.partner_gamma.id,
                          label="parere")
        other = self._bill(self.acc_consulting, 2000.00)
        self.assertEqual(self._suite(other).cmc_rule_id, self.r030)
        gamma = self._bill(self.acc_consulting, 2000.00, partner=self.partner_gamma)
        self.assertEqual(self._suite(gamma).cmc_rule_id, self.r030, "the label «parere» is not in the line")
        gamma.button_draft()
        gamma.invoice_line_ids.name = "Parere fiscale ottobre"
        gamma.action_post()
        self.assertEqual(self._suite(gamma).cmc_rule_id, rule)

    # ---- split -------------------------------------------------------------------------------------

    def _split(self, code, shares, sequence=50, account=None):
        return self._rule(code, sequence=sequence, account=account or self.acc_energy, rule_type="split", split_line_ids=[
            (0, 0, {"destination_id": center.id, "percentage": pct}) for center, pct in shares
        ])

    def test_ac11_split_not_100_refused(self):
        # FS-0106 AC-11: R-050 MON 50% + VER 40% -> «Le percentuali della ripartizione sommano 90%»
        with self.assertRaisesRegex(ValidationError, r"The split percentages add up to 90(\.0+)?%: they must add up to 100%\."):
            self._split("R-050", [(self.mon, 50), (self.ver, 40)])

    def test_split_routes_the_shares(self):
        # FS-0106 §2: «ripartizione percentuale fissa» 60/40 of 1,000.00
        self._map(self.acc_energy, self.n_ene)
        rule = self._split("R-050", [(self.mon, 60), (self.ver, 40)])
        bill = self._bill(self.acc_energy, 1000.00)
        lines = self._suite(bill).sorted(lambda line: line.amount)
        self.assertRecordValues(lines, [
            {"account_id": self.mon.id, "amount": -600.00, "cmc_rule_id": rule.id, "cmc_cost_element_id": self.n_ene.id},
            {"account_id": self.ver.id, "amount": -400.00, "cmc_rule_id": rule.id, "cmc_cost_element_id": self.n_ene.id},
        ])

    def test_split_rounding_on_the_last_share(self):
        # §4.3 «arrotondamento sull'ultima quota»: 100.00 in three thirds -> the total stays 100.00
        self._map(self.acc_energy, self.n_ene)
        self._split("R-051", [(self.mon, 33.33), (self.ver, 33.33), (self.mag, 33.34)])
        bill = self._bill(self.acc_energy, 100.00)
        self.assertAlmostEqual(sum(self._suite(bill).mapped("amount")), -100.00, places=2)

    # ---- AC-12 overlap -----------------------------------------------------------------------------

    def test_ac12_overlapping_rule_same_priority_refused(self):
        # FS-0106 AC-12: R-031 on 63.10, no extra condition, priority 30 -> «La regola R-031 si sovrappone a R-030»
        with self.assertRaisesRegex(ValidationError, r"Rule R-031 overlaps R-030 with the same priority 30: change the priority\."):
            self._rule("R-031", self.com, sequence=30, account=self.acc_consulting)

    def test_ac12_condition_in_one_rule_still_overlaps(self):
        # §4.4: a criterion empty in one of the two is compatible -> R-030 (any partner) overlaps R-031 (Gamma)
        with self.assertRaises(ValidationError):
            self._rule("R-031", self.com, sequence=30, account=self.acc_consulting, partner_id=self.partner_gamma.id)

    def test_ac12_no_overlap_when_priority_or_validity_differ(self):
        # §4.4: another priority, or validity periods that do not touch, are allowed
        self._rule("R-031", self.com, sequence=31, account=self.acc_consulting)
        self.r030.date_to = date(2026, 6, 30)
        self._rule("R-032", self.com, sequence=30, account=self.acc_consulting, date_from=date(2026, 7, 1))
        self._rule("R-033", self.com, sequence=30, account=self.acc_energy)

    def test_destination_must_not_be_a_group_center(self):
        # FS-0106 §11: «Il centro {nome} è di sola sintesi e non riceve costi: scegli un centro figlio»
        self.mon.sudo().cmc_parent_id = self.sg
        with self.assertRaisesRegex(ValidationError, r"Center .*F2B SG.* only sums its children and receives no cost: choose a child center\."):
            self._rule("R-060", self.sg, sequence=60, account=self.acc_energy)

    # ---- AC-06 exclusions ----------------------------------------------------------------------------

    def test_ac06_approved_exclusion_creates_no_line(self):
        # FS-0106 AC-06: 71.01 excluded «Gestione finanziaria», 3,000.00 posted -> no analytic line, 3,000.00 excluded
        self._map(self.acc_interest, reason="financial")
        bill = self._bill(self.acc_interest, 3000.00)
        self.assertFalse(self._analytic(bill))
        self.assertFalse(self._queue(bill))
        totals = self.env["account.move.line"].with_user(self.controller)._cmc_classification_totals(self.company, OCT, OCT_END)
        self.assertAlmostEqual(totals["excluded"].get("financial", 0.0), 3000.00, places=2)

    def test_exclusion_wins_over_distribution(self):
        # DL-036: a distributed line on an excluded account keeps its core line, flagged excluded with the reason
        self._map(self.acc_interest, reason="financial")
        bill = self._bill(self.acc_interest, 3000.00, distribution=[(self.amm, 100)])
        self.assertRecordValues(self._analytic(bill), [{
            "account_id": self.amm.id, "amount": -3000.00, "cmc_excluded": True, "cmc_exclusion_reason": "financial",
        }])

    # ---- origin, companies, rights ---------------------------------------------------------------------

    def test_origin_selection(self):
        # §4.3: the four origins of a line
        keys = dict(self.env["account.analytic.line"]._fields["cmc_origin"].selection)
        self.assertEqual(set(keys), {"distribution", "rule", "forced", "excluded", "revenue"})  # FS-0108 (lotto E7)

    def test_rule_of_another_company_never_routes(self):
        # §7 multi-company: only the rules of the line's own company classify it
        other = self.setup_other_company(name="F2B rule other")["company"]
        foreign = self.env["account.analytic.account"].create(
            {"name": "F2B foreign", "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": other.id}
        )
        self.env["cmc.classification.rule"].create({
            "name": "F2B foreign", "code": "R-001", "sequence": 1, "company_id": other.id, "rule_type": "account",
            "account_code_prefix": "63.10", "destination_id": foreign.id, "date_from": date(2026, 1, 1),
        })
        bill = self._bill(self.acc_consulting, 2000.00)
        self.assertEqual(self._suite(bill).account_id, self.amm)

    def test_accountant_without_cdg_posts_and_classifies(self):
        # §5.1: the accountant has no CdG group; his posting still makes the suite line and the queue item
        self.assertFalse(self.accountant.has_group("cmc_base.group_cmc_user"))
        routed = self._bill(self.acc_consulting, 2000.00, user=self.accountant)
        queued = self._bill(self.acc_other, 1500.00, user=self.accountant)
        self.assertEqual(self._suite(routed).account_id, self.amm)
        self.assertEqual(self._queue(queued).reason, "unmapped")

    def test_no_mapping_no_engine(self):
        # DL-035: a company without mappings sees no queue item and no suite line (and pays one cached read)
        data = self.setup_other_company(name="F2B no mapping")
        other = data["company"]
        self.assertEqual(other.cmc_mapping_count, 0)
        self.assertGreater(self.company.cmc_mapping_count, 0)
        move = self.env["account.move"].with_company(other).create({
            "move_type": "in_invoice", "partner_id": self.partner_a.id, "invoice_date": OCT_DAY, "date": OCT_DAY,
            "journal_id": data["default_journal_purchase"].id,
            "invoice_line_ids": [(0, 0, {"name": "F2B", "quantity": 1, "price_unit": 1500.00, "tax_ids": [(5, 0, 0)],
                                         "account_id": data["default_account_expense"].id})],
        })
        move.action_post()
        self.assertFalse(self.env["cmc.unclassified.item"].sudo().search([("company_id", "=", other.id)]))
        self.assertFalse(move.line_ids.analytic_line_ids)

    def test_classify_on_post_switch(self):
        # §4.2 / spec §6 «classificazione automatica alla registrazione sì/no»
        self.assertTrue(self.company.cmc_classify_on_post)
        self.company.sudo().cmc_classify_on_post = False
        bill = self._bill(self.acc_consulting, 2000.00)
        self.assertFalse(self._suite(bill))
        self.assertFalse(self._queue(bill))

    def test_revenue_lines_never_routed(self):
        # DL-048: the rules route only cost residues; a revenue is never cost (E3)
        income = self.company_data["default_account_revenue"]
        self._rule("R-070", self.amm, sequence=70, account_code_prefix=income.code)
        move = self._entry([(income, -1000.00, None)])
        self.assertFalse(self._suite(move))
        self.assertFalse(self._queue(move))

    # ---- life cycle --------------------------------------------------------------------------------------

    def test_reset_and_repost_does_not_duplicate(self):
        # DL-031: the suite lines die with Reset to Draft and are born again with the posting, once
        bill = self._bill(self.acc_consulting, 2000.00)
        queued = self._bill(self.acc_other, 1500.00)
        (bill | queued).button_draft()
        self.assertFalse(self._analytic(bill))
        self.assertFalse(self._queue(queued))
        (bill | queued).action_post()
        self.assertEqual(len(self._suite(bill)), 1)
        self.assertEqual(len(self._queue(queued)), 1)

    def test_distribution_change_on_posted_line(self):
        # DL-031: the accountant adds the distribution on the posted bill -> the suite line gives way to C-101
        bill = self._bill(self.acc_consulting, 2000.00)
        line = self._gl_lines(bill, self.acc_consulting)
        line.with_user(self.accountant).analytic_distribution = {str(self.c101.id): 100}
        self.assertRecordValues(self._analytic(bill, self.acc_consulting), [
            {"account_id": self.c101.id, "amount": -2000.00, "cmc_origin": "distribution"},
        ])

    def test_late_bill_in_closed_month_lands_in_first_open_month(self):
        # FS-0106 §7.2 / DL-008: October closed, bill of 28/10 -> the suite line and the queue item live in November
        self._close(OCT)
        routed = self._bill(self.acc_consulting, 2000.00, day=OCT_28)
        queued = self._bill(self.acc_other, 1500.00, day=OCT_28)
        self.assertRecordValues(self._suite(routed), [
            {"date": NOV, "cmc_competence_date": OCT_28, "account_id": self.amm.id, "amount": -2000.00},
        ])
        self.assertRecordValues(self._queue(queued), [{"date": NOV, "amount": 1500.00}])

    def test_nature_from_the_dated_mapping_overrides(self):
        # §4.3: the nature always comes from the mapping valid at the date, even on distributed lines
        self._map(self.acc_energy, self.n_ene, date_to=date(2026, 9, 30))
        self._map(self.acc_energy, self.n_ond, date_from=date(2026, 10, 1))
        bill = self._bill(self.acc_energy, 500.00, distribution=[(self.sg, 100)])
        self.assertEqual(self._analytic(bill).cmc_cost_element_id, self.n_ond)

    # ---- RF-INT-022 import ---------------------------------------------------------------------------------

    def test_rules_import_csv(self):
        # RF-INT-022: the Controller imports rules with destination from a CSV
        fields = ["name", "code", "sequence", "rule_type", "account_code_prefix", "destination_id/.id", "date_from"]
        rows = [["Consulenze fiscali", "R-035", "35", "account", "63.11", str(self.com.id), "2026-01-01"]]
        result = self.env["cmc.classification.rule"].with_user(self.controller).with_company(self.company).load(fields, rows)
        self.assertFalse([m for m in result["messages"] if m["type"] == "error"], result["messages"])
        rule = self.env["cmc.classification.rule"].browse(result["ids"])
        self.assertRecordValues(rule, [{"code": "R-035", "destination_id": self.com.id, "sequence": 35}])
        self._map(self.acc_consulting_tax, self.n_con)
        bill = self._bill(self.acc_consulting_tax, 700.00)
        self.assertEqual(self._suite(bill).cmc_rule_id, rule)

    # ---- cost of access ----------------------------------------------------------------------------------

    def test_classify_gl_queries_do_not_grow_with_lines(self):
        # §7 risk «gancio su ogni registrazione»: a bill of 3 lines and one of 40 cost the engine the same queries
        small = self._bill(self.acc_consulting, 100.00, lines=3)
        large = self._bill(self.acc_consulting, 100.00, lines=40)
        MoveLine = self.env["account.move.line"].sudo()
        counts = []
        for move in (small, large):
            lines = self._gl_lines(move, self.acc_consulting)
            self.env.invalidate_all()
            with self._capture_queries() as queries:
                outcome = MoveLine._cmc_classify_gl(lines)
            counts.append(len(queries))
            self.assertEqual(set(outcome), set(lines.ids))
        self.assertEqual(counts[0], counts[1], "the engine reads in batch, never per line")
        self.assertEqual(len(self._suite(large)), 40)
