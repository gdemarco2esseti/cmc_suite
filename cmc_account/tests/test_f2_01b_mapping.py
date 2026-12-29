"""FS-0101 RF-BAS-002/003 (DL-033, DL-036, DL-043, DL-047) - dated account mapping, completeness, proposal.

CONTRACT (docs/plans/2026-12-21-fase2-01-lotto-B.md §4.2)
- ``cmc.account.mapping``: company, account, outcome mapped/excluded, element, exclusion_reason, date_from/date_to,
  state proposed/confirmed, approved (+ by/on), active. Messages:
  «Choose the nature of a mapped account.», «Choose the reason of the exclusion.», «Only profit and loss accounts
  (costs and revenues) can be mapped.», «A figurative nature does not accept general ledger accounts: figurative costs
  are computed in management accounting (Figurative costs).» (AC-05), «The account %(account)s already has a mapping
  valid from %(date)s: close it before creating a new one.» (AC-04), «The period of %(month)s is closed for version
  %(version)s: the new mapping can apply from %(date)s.» (AC-10).
- ``action_approve()`` Controller only («Only a Controller can approve an exclusion.»), then the open months of the
  account are reclassified (DL-036). ``action_confirm()``. ``action_propose(company=None)`` («Load the starter nature
  plan first.»).
- ``cmc.cost.element.cmc_mapping_count``; archive refused «The nature %(code)s has %(count)s valid mapped accounts:
  close the mappings before archiving it.» (AC-12).
- ``account.account.cmc_cost_element_id`` = facade on the mapping valid today for env.company (DL-033).
- ``account.move.line._cmc_completeness(company, date_from, date_to)`` -> [{"account_id", "amount", "status"}] with
  status unmapped / to_approve / proposed; wizard ``cmc.mapping.completeness.wizard`` (``line_ids``, ``total_unmapped``).
- ``res.company.cmc_mapping_count`` (DL-035).

Actors: the Analyst plays the Contabile of the spec (DL-047: creates, proposes, confirms mappings, opens the
completeness check); the Controller approves exclusions and archives natures; the accountant without CdG rights posts.
"""

import re
from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import tagged
from odoo.tools.misc import format_date

from .f2_01b_common import CLOSED_OCT, JAN, NOV, OCT, OCT_DAY, OCT_END, F201bCommon

JUN = date(2026, 6, 1)
MAY_END = date(2026, 5, 31)


@tagged("post_install", "-at_install")
class TestF201bMapping(F201bCommon):
    """FS-0101: every movimented P&L account is mapped on a nature or excluded with a reason."""

    @property
    def Mapping(self):
        # a property: setUpClass must not need the model (red per test, not per class)
        return self.env["cmc.account.mapping"]

    def _completeness(self, user=None):
        rows = self.env["account.move.line"].with_user(user or self.analyst)._cmc_completeness(self.company, OCT, OCT_END)
        return {row["account_id"]: row for row in rows}

    # ---- validations ------------------------------------------------------------------------------

    def test_mapped_needs_a_nature(self):
        # §5.2: «Natura» mandatory when «Mappato»
        with self.assertRaisesRegex(ValidationError, r"Choose the nature of a mapped account\."):
            self.Mapping.with_user(self.analyst).create(
                {"company_id": self.company.id, "account_id": self.acc_other.id, "outcome": "mapped", "date_from": JAN}
            )

    def test_excluded_needs_a_reason(self):
        # §5.2: «Motivo di esclusione» mandatory when «Escluso»
        with self.assertRaisesRegex(ValidationError, r"Choose the reason of the exclusion\."):
            self.Mapping.with_user(self.analyst).create(
                {"company_id": self.company.id, "account_id": self.acc_loss.id, "outcome": "excluded", "date_from": JAN}
            )

    def test_balance_sheet_account_refused(self):
        # §7.2: «Si mappano solo conti economici (costi e ricavi)»
        with self.assertRaisesRegex(ValidationError, r"Only profit and loss accounts \(costs and revenues\) can be mapped\."):
            self._map(self.acc_bank, self.n_ond, user=self.analyst)

    def test_ac05_figurative_nature_refuses_accounts(self):
        # FS-0101 AC-05: 61.05 Fitti passivi on «Affitto figurativo» is refused
        with self.assertRaisesRegex(
            ValidationError,
            r"A figurative nature does not accept general ledger accounts: figurative costs are computed in management "
            r"accounting \(Figurative costs\)\.",
        ):
            self._map(self.acc_rent, self.n_fig, user=self.analyst)

    # ---- AC-04 overlap ------------------------------------------------------------------------------

    def test_ac04_overlapping_mapping_refused(self):
        # FS-0101 AC-04: 60.01 on N.MAT.01 from 01/01/2026 open-ended; N.MAT.02 from 01/06/2026 is refused
        self._map(self.acc_materials, self.n_mat, user=self.analyst)
        message = r"The account 60\.01 Acquisti materie prime already has a mapping valid from %s: close it before creating a new one\." % (
            re.escape(format_date(self.env, JAN))
        )
        with self.assertRaisesRegex(ValidationError, message):
            self._map(self.acc_materials, self.n_mat2, date_from=JUN, user=self.analyst)

    def test_ac04_closed_mapping_then_new_one(self):
        # FS-0101 AC-04: «chiudi quella esistente prima di crearne una nuova»
        old = self._map(self.acc_materials, self.n_mat, user=self.analyst)
        old.with_user(self.analyst).date_to = MAY_END
        new = self._map(self.acc_materials, self.n_mat2, date_from=JUN, user=self.analyst)
        picked = self.Mapping._cmc_mappings_for(self.company, self.acc_materials)[self.acc_materials.id]
        self.assertEqual(self.Mapping._cmc_pick(picked, date(2026, 3, 1)), old)
        self.assertEqual(self.Mapping._cmc_pick(picked, OCT_DAY), new)
        self.assertFalse(self.Mapping._cmc_pick(picked, date(2025, 12, 31)))

    def test_ac04_overlap_is_per_company(self):
        # DL-033: account.account is shared in v19; a mapping of another company does not overlap
        self._map(self.acc_materials, self.n_mat, user=self.analyst)
        other = self.setup_other_company(name="F2B map other")["company"]
        # why sudo: the shared account is opened to the second company by its accounting administrator
        self.acc_materials.sudo().with_company(other).code = "60.01"
        self.acc_materials.sudo().company_ids |= other
        nature = self.env["cmc.cost.element"].create({"name": "Materie B", "code": "N.MAT.01", "company_id": other.id})
        mapping = self.Mapping.create({
            "company_id": other.id, "account_id": self.acc_materials.id, "outcome": "mapped", "element_id": nature.id,
            "date_from": JAN,
        })
        self.assertEqual(mapping.company_id, other)

    # ---- AC-03 / AC-06 completeness -----------------------------------------------------------------

    def test_ac03_completeness_lists_the_unmapped_account(self):
        # FS-0101 AC-03: 4 movimented cost accounts, 3 mapped or excluded, 66.99 with 1,500.00 unmapped -> 1 account
        self._map(self.acc_consulting, self.n_con, user=self.analyst)
        self._map(self.acc_energy, self.n_ene, user=self.analyst)
        self._map(self.acc_interest, reason="financial")
        self._bill(self.acc_consulting, 2000.00)
        self._bill(self.acc_energy, 14000.00)
        self._bill(self.acc_interest, 3000.00)
        self._bill(self.acc_other, 1500.00)
        rows = self._completeness()
        self.assertEqual(list(rows), [self.acc_other.id])
        self.assertAlmostEqual(rows[self.acc_other.id]["amount"], 1500.00, places=2)
        self.assertEqual(rows[self.acc_other.id]["status"], "unmapped")

    def test_ac03_completeness_wizard_total(self):
        # FS-0101 AC-03: the report opened by the Contabile shows the total «non mappato» 1,500.00
        self._map(self.acc_consulting, self.n_con, user=self.analyst)
        self._bill(self.acc_consulting, 2000.00)
        self._bill(self.acc_other, 1500.00)
        wizard = self.env["cmc.mapping.completeness.wizard"].with_user(self.analyst).create(
            {"company_id": self.company.id, "date": OCT}
        )
        self.assertEqual(len(wizard.line_ids), 1)
        self.assertRecordValues(wizard.line_ids, [{"account_id": self.acc_other.id, "amount": 1500.00, "status": "unmapped"}])
        self.assertAlmostEqual(wizard.total_unmapped, 1500.00, places=2)
        action = wizard.line_ids.with_user(self.analyst).action_map()
        self.assertEqual(action["res_model"], "cmc.account.mapping")
        self.assertEqual(action["context"].get("default_account_id"), self.acc_other.id)

    def test_completeness_reads_the_mapping_valid_at_the_posting_date(self):
        # FS-0101 §7.1 #5: «senza mappatura valida alla data della registrazione» - 66.99 mapped from 16/10 only
        self._map(self.acc_other, self.n_ond, date_from=date(2026, 10, 16), user=self.analyst)
        self._bill(self.acc_other, 500.00, day=date(2026, 10, 10))
        self._bill(self.acc_other, 700.00, day=date(2026, 10, 20))
        rows = self._completeness()
        self.assertAlmostEqual(rows[self.acc_other.id]["amount"], 500.00, places=2)

    def test_completeness_flags_proposed_mappings(self):
        # FS-0101 §7.1 #2: a proposal is not a mapping until the Contabile confirms it
        self._map(self.acc_consulting, self.n_con, user=self.analyst)
        self._map(self.acc_other, self.n_ond, state="proposed", user=self.analyst)
        self._bill(self.acc_other, 1500.00)
        self.assertEqual(self._completeness()[self.acc_other.id]["status"], "proposed")

    def test_ac06_exclusion_to_approve_then_approved(self):
        # FS-0101 AC-06: 75.01 Minusvalenze 2,000.00 excluded «Straordinario/neutrale», not approved -> «da approvare»;
        # after the Controller approves it, not listed any more and among the excluded in the totals
        self._map(self.acc_consulting, self.n_con, user=self.analyst)
        exclusion = self._map(self.acc_loss, reason="extraordinary", approve=False, user=self.analyst)
        bill = self._bill(self.acc_loss, 2000.00)
        rows = self._completeness()
        self.assertAlmostEqual(rows[self.acc_loss.id]["amount"], 2000.00, places=2)
        self.assertEqual(rows[self.acc_loss.id]["status"], "to_approve")
        self.assertTrue(self._queue(bill), "DL-036: an exclusion not approved is an unmapped account (queue)")

        exclusion.with_user(self.controller).action_approve()
        self.assertRecordValues(exclusion, [{"approved": True, "approved_by_id": self.controller.id}])
        self.assertTrue(exclusion.approved_on)
        self.assertNotIn(self.acc_loss.id, self._completeness())
        self.assertFalse(self._queue(bill), "DL-036: approving reclassifies the open months at once")
        totals = self.env["account.move.line"].with_user(self.controller)._cmc_classification_totals(self.company, OCT, OCT_END)
        self.assertAlmostEqual(totals["excluded"].get("extraordinary", 0.0), 2000.00, places=2)

    def test_ac06_analyst_cannot_approve(self):
        # FS-0101 §3 / DL-047: only the Controller approves an exclusion
        exclusion = self._map(self.acc_loss, reason="extraordinary", approve=False, user=self.analyst)
        with self.assertRaisesRegex(AccessError, r"Only a Controller can approve an exclusion\."):
            exclusion.with_user(self.analyst).action_approve()
        self.assertFalse(exclusion.approved)

    def test_accountant_without_cdg_cannot_map(self):
        # §5.1: the mapping is CdG configuration, not visible to accounting-only users
        with self.assertRaises(AccessError):
            self._map(self.acc_other, self.n_ond, user=self.accountant)

    # ---- AC-10 closed period --------------------------------------------------------------------------

    def test_ac10_mapping_from_closed_month_refused(self):
        # FS-0101 AC-10: October closed, November open; 66.99 mapped from 01/10/2026 -> refused, «può valere dal 01/11/2026»
        self._close(OCT)
        message = (
            r"The period of October 2026 is closed for version Actual: the new mapping can apply from %s\."
            % re.escape(format_date(self.env, NOV))
        )
        with self.assertRaisesRegex(UserError, message):
            self._map(self.acc_other, self.n_ond, date_from=OCT, user=self.analyst)
        mapping = self._map(self.acc_other, self.n_ond, date_from=NOV, user=self.analyst)
        self.assertEqual(mapping.date_from, NOV)

    def test_ac10_changing_a_mapping_that_covers_a_closed_month_refused(self):
        # FS-0101 US-05: «senza cambiare i periodi chiusi» - the nature of a mapping valid in October cannot change
        mapping = self._map(self.acc_other, self.n_ond, user=self.analyst)
        self._close(OCT)
        with self.assertRaisesRegex(UserError, CLOSED_OCT):
            mapping.with_user(self.analyst).write({"element_id": self.n_con.id})
        self.assertEqual(mapping.element_id, self.n_ond)

    # ---- AC-12 archive -----------------------------------------------------------------------------

    def test_ac12_nature_with_three_mapped_accounts_not_archivable(self):
        # FS-0101 AC-12: N.MAT.01 with 3 open mappings -> «La natura N.MAT.01 ha 3 conti mappati validi»
        for account in (self.acc_materials, self.acc_stock_change, self.acc_energy):
            self._map(account, self.n_mat)
        self.assertEqual(self.n_mat.cmc_mapping_count, 3)
        message = r"The nature N\.MAT\.01 has 3 valid mapped accounts: close the mappings before archiving it\."
        with self.assertRaisesRegex(UserError, message):
            self.n_mat.with_user(self.controller).action_archive()
        with self.assertRaisesRegex(UserError, message):
            self.n_mat.with_user(self.controller).write({"active": False})
        self.assertTrue(self.n_mat.active)

    def test_ac12_nature_archivable_once_mappings_are_closed(self):
        # FS-0101 §11: only VALID mappings block the archive
        self._map(self.acc_materials, self.n_mat, date_from=date(2025, 1, 1), date_to=date(2025, 12, 31))
        self.assertEqual(self.n_mat.cmc_mapping_count, 0)
        self.n_mat.with_user(self.controller).action_archive()
        self.assertFalse(self.n_mat.active)

    # ---- facade (DL-033) ------------------------------------------------------------------------------

    def test_account_facade_creates_a_mapping(self):
        # DL-033: the old field on the account writes a confirmed mapping of env.company, from 01/01/2000
        # the facade is written where the account form is: by an accounting administrator (accountman)
        account = self.acc_other.with_company(self.company)
        account.cmc_cost_element_id = self.n_ond
        mapping = self.Mapping.search([("account_id", "=", self.acc_other.id), ("company_id", "=", self.company.id)])
        self.assertRecordValues(mapping, [{
            "outcome": "mapped", "element_id": self.n_ond.id, "state": "confirmed", "date_from": date(2000, 1, 1),
            "date_to": False,
        }])
        self.assertEqual(account.cmc_cost_element_id, self.n_ond)

    def test_account_facade_is_per_company(self):
        # DL-033: another company reads its own mapping (none here), not this company's
        self._map(self.acc_other, self.n_ond)
        other = self.setup_other_company(name="F2B facade other")["company"]
        self.assertEqual(self.acc_other.with_company(self.company).cmc_cost_element_id, self.n_ond)
        self.assertFalse(self.acc_other.with_company(other).cmc_cost_element_id)

    def test_account_facade_change_keeps_one_valid_mapping(self):
        # DL-033: changing the nature closes the open mapping and opens a new one
        # the facade is written where the account form is: by an accounting administrator (accountman)
        account = self.acc_other.with_company(self.company)
        account.cmc_cost_element_id = self.n_ond
        account.cmc_cost_element_id = self.n_con
        mappings = self.Mapping.search([("account_id", "=", self.acc_other.id), ("company_id", "=", self.company.id)])
        self.assertEqual(len(mappings.filtered(lambda m: not m.date_to)), 1)
        self.assertEqual(account.cmc_cost_element_id, self.n_con)

    def test_company_mapping_count(self):
        # DL-035: the counter that switches the engine on
        self.assertEqual(self.company.cmc_mapping_count, 0)
        mapping = self._map(self.acc_other, self.n_ond)
        self.assertEqual(self.company.cmc_mapping_count, 1)
        mapping.unlink()
        self.assertEqual(self.company.cmc_mapping_count, 0)

    # ---- proposal (DL-043) -------------------------------------------------------------------------------

    def test_propose_mapping_from_l10n_it_prefixes(self):
        # FS-0101 §6 / §7.1 #2: «Proponi mappatura» on 4101/4204/4401/5202/4920 after the starter plan
        Account = self.env["account.account"].with_company(self.company)
        acc = {code: Account.create({"code": code, "name": "F2B %s" % code, "account_type": "expense"})
               for code in ("4101", "4204", "4401", "5202", "4920")}
        self.env["cmc.cost.element"].with_user(self.controller).action_load_starter_plan()
        self.Mapping.with_user(self.analyst).action_propose()
        proposals = self.Mapping.search([("account_id", "in", [a.id for a in acc.values()]), ("company_id", "=", self.company.id)])
        by_code = {m.account_id.code: m for m in proposals}
        self.assertEqual(set(by_code), set(acc))
        self.assertEqual(set(proposals.mapped("state")), {"proposed"})
        self.assertEqual(by_code["4101"].element_id.cmc_economic_class, "materials")
        self.assertEqual(by_code["4204"].element_id.cmc_economic_class, "services")
        self.assertEqual(by_code["4401"].element_id.cmc_economic_class, "personnel")
        self.assertRecordValues(by_code["5202"], [{"outcome": "excluded", "exclusion_reason": "financial"}])
        self.assertRecordValues(by_code["4920"], [{"outcome": "excluded", "exclusion_reason": "extraordinary"}])
        self.assertEqual(proposals.element_id.company_id, self.company, "natures are looked up in the company")

    def test_propose_skips_mapped_accounts_and_confirm(self):
        # §7.1 #2-3: only accounts without a mapping get a proposal; the Contabile confirms them
        Account = self.env["account.account"].with_company(self.company)
        acc = Account.create({"code": "4204", "name": "F2B 4204", "account_type": "expense"})
        self._map(self.acc_other, self.n_ond)
        self.env["cmc.cost.element"].with_user(self.controller).action_load_starter_plan()
        self.Mapping.with_user(self.analyst).action_propose()
        self.assertEqual(self.Mapping.search_count([("account_id", "=", self.acc_other.id)]), 1)
        proposal = self.Mapping.search([("account_id", "=", acc.id), ("company_id", "=", self.company.id)])
        proposal.with_user(self.analyst).action_confirm()
        self.assertEqual(proposal.state, "confirmed")

    def test_propose_needs_the_starter_plan(self):
        # DL-043: the proposal looks the natures up by code
        with self.assertRaisesRegex(UserError, r"Load the starter nature plan first\."):
            self.Mapping.with_user(self.analyst).action_propose()

