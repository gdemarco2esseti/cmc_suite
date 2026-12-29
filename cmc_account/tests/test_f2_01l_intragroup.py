"""FS-0111 US-06 / AC-13 - RF-INT-023, lot D2 (DL-111): analytic lines towards a company of the group are intragroup.

CONTRACT (lot D2, names proposed by the test-writer)
- ``account.analytic.line.cmc_intragroup`` (NEW, Boolean, stored) and ``cmc_counterpart_company_id`` (NEW, Many2one
  ``res.company``, stored): True / the company when the commercial partner of the line is the partner
  (``res.company.partner_id``) of a company of the database other than the company of the line (§5.3, §11).
- «at classification»: set when the line is born and kept in step with its partner (repost of the document, partner
  written on the line); a manual classification does not remove it (it is a fact of the partner, not a choice).
- The lookup works for whoever posts: the accountant of Alfa has no access to the company Beta (sudo inside).
- Cost: the lookup does not grow with the lines of the document.

Fixture: the company of ``AccountTestInvoicingCommon`` (Alfa) and «Beta Servizi Srl» (``setup_other_company``); the
consulting account mapped to «Consulenze» and a rule to AMM; bills posted by the accountant of Alfa only.
"""

from odoo.tests.common import tagged

from .f2_01b_common import OCT_DAY, F201bCommon

INTRAGROUP = "account.analytic.line.cmc_intragroup"
COUNTERPART = "account.analytic.line.cmc_counterpart_company_id"
AC13_AMOUNT = 3000.0


@tagged("post_install", "-at_install")
class TestF201lIntragroup(F201bCommon):
    """FS-0111 US-06: the lines towards the group are marked, for the elimination in the consolidated reports."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._d2_missing = set()
        for key in (INTRAGROUP, COUNTERPART):
            model, fname = key.rsplit(".", 1)
            if fname not in cls.env[model]._fields:
                cls._d2_missing.add(key)
        cls.beta = cls.setup_other_company(name="Beta Servizi Srl")["company"]
        cls.beta_contact = cls.env["res.partner"].create(
            {"name": "Beta Servizi - Amministrazione", "parent_id": cls.beta.partner_id.id, "type": "invoice"}
        )

    def setUp(self):
        super().setUp()
        self._map(self.acc_consulting, self.n_con)
        self._rule("R-AMM", destination=self.amm, account=self.acc_consulting)

    def _require(self):
        if self._d2_missing:
            self.fail("D2 contract missing: %s" % ", ".join(sorted(self._d2_missing)))

    def _direct_line(self, partner):
        return self.env["account.analytic.line"].create({
            "name": "F2L direct", "account_id": self.amm.id, "amount": -10.0, "date": OCT_DAY,
            "company_id": self.company.id, "partner_id": partner.id,
        })

    def _post_queries(self, move):
        self.env.flush_all()
        self.env.invalidate_all()
        before = self.env.cr.sql_log_count
        move.with_user(self.accountant).action_post()
        self.env.flush_all()
        return self.env.cr.sql_log_count - before

    def test_ac13_bill_from_a_group_company_is_intragroup(self):
        # AC-13: Beta Servizi Srl bills Alfa 3,000.00 of administrative services, posted by Alfa's accountant who has
        # no access to Beta -> the line on AMM is intragroup with counterpart Beta Servizi Srl
        self._require()
        bill = self._bill(self.acc_consulting, AC13_AMOUNT, partner=self.beta.partner_id)
        self.assertRecordValues(self._suite(bill), [{
            "account_id": self.amm.id, "amount": -AC13_AMOUNT, "cmc_intragroup": True,
            "cmc_counterpart_company_id": self.beta.id,
        }])

    def test_bill_from_an_external_supplier_is_not_intragroup(self):
        # §5.3: only the companies of the group - an external consultant is not intragroup
        self._require()
        bill = self._bill(self.acc_consulting, AC13_AMOUNT, partner=self.partner_gamma)
        self.assertRecordValues(self._suite(bill), [{"cmc_intragroup": False, "cmc_counterpart_company_id": False}])

    def test_contact_of_a_group_company_is_intragroup(self):
        # §11: the partner is the company even when the bill names its invoicing address (commercial partner)
        self._require()
        bill = self._bill(self.acc_consulting, AC13_AMOUNT, partner=self.beta_contact)
        self.assertRecordValues(self._suite(bill), [{"cmc_intragroup": True, "cmc_counterpart_company_id": self.beta.id}])

    def test_own_company_is_not_intragroup(self):
        # §5.3: «verso aziende del gruppo» means another company - a line naming the company itself is not intragroup
        self._require()
        line = self._direct_line(self.company.partner_id)
        self.assertRecordValues(line, [{"cmc_intragroup": False, "cmc_counterpart_company_id": False}])

    def test_line_without_journal_item_follows_its_partner(self):
        # §11 «alla classificazione»: a line keyed by hand is marked like a booked one, and follows its partner
        self._require()
        line = self._direct_line(self.partner_gamma)
        self.assertFalse(line.cmc_intragroup)
        line.partner_id = self.beta.partner_id
        self.assertRecordValues(line, [{"cmc_intragroup": True, "cmc_counterpart_company_id": self.beta.id}])
        line.partner_id = self.partner_gamma
        self.assertRecordValues(line, [{"cmc_intragroup": False, "cmc_counterpart_company_id": False}])

    def test_reposted_bill_with_another_partner_is_no_longer_intragroup(self):
        # reclassification: the bill of Beta goes back to draft, takes an external supplier and is posted again
        self._require()
        bill = self._bill(self.acc_consulting, AC13_AMOUNT, partner=self.beta.partner_id)
        bill.with_user(self.accountant).button_draft()
        bill.with_user(self.accountant).partner_id = self.partner_gamma
        bill.with_user(self.accountant).action_post()
        self.assertRecordValues(self._suite(bill), [{"cmc_intragroup": False, "cmc_counterpart_company_id": False}])

    def test_manual_classification_keeps_the_intragroup_mark(self):
        # proposed DL: intragroup is a fact of the partner, not a classification choice - the Controller's forcing of
        # the nature leaves the mark in place
        self._require()
        bill = self._bill(self.acc_consulting, AC13_AMOUNT, partner=self.beta.partner_id)
        line = self._suite(bill)
        line.with_user(self.controller).cmc_cost_element_id = self.n_ond
        self.assertRecordValues(line, [{"cmc_cost_element_id": self.n_ond.id, "cmc_intragroup": True, "cmc_counterpart_company_id": self.beta.id}])

    def test_analyst_of_alfa_reads_the_counterpart(self):
        # AC-13 / §8.2: the Analyst of Alfa (no access to Beta) reads «Beta Servizi Srl» on the line
        self._require()
        bill = self._bill(self.acc_consulting, AC13_AMOUNT, partner=self.beta.partner_id)
        line = self._suite(bill)
        self.env.invalidate_all()
        [values] = line.with_user(self.analyst).read(["cmc_intragroup", "cmc_counterpart_company_id"])
        self.assertTrue(values["cmc_intragroup"])
        self.assertEqual(values["cmc_counterpart_company_id"], (self.beta.id, "Beta Servizi Srl"))

    def test_intragroup_cost_does_not_grow_with_the_lines(self):
        # access cost: a 60-line bill of Beta costs the same queries as a 60-line bill of an external supplier, give
        # or take a constant (no lookup of the group companies line by line)
        self._require()
        for partner in (self.partner_gamma, self.beta.partner_id):  # warm-up: caches of the posting path
            self._bill(self.acc_consulting, 10.0, partner=partner)
        external = self._bill(self.acc_consulting, 50.0, partner=self.partner_gamma, lines=60, post=False)
        group = self._bill(self.acc_consulting, 50.0, partner=self.beta.partner_id, lines=60, post=False)
        external_queries = self._post_queries(external)
        group_queries = self._post_queries(group)
        self.assertEqual(len(self._suite(group).filtered("cmc_intragroup")), 60, "precondition: the 60 lines are intragroup")
        self.assertLessEqual(group_queries - external_queries, 5)
