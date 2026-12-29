"""Lot E5 in cmc_mrp: work orders become a suite-owned zero-sum pair at MO done (FS-0108 AC-02, AC-03, AC-14; AD-204, AD-206).

Contract: docs/plans/2026-12-21-lotto-E5-contract.md §1-§3, §6. Everything runs the real flow as the Production user (no CdG
group): duration logged on the work order, ``button_mark_done``; nothing of the pair is built by hand.
"""

from dateutil.relativedelta import relativedelta

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import new_test_user, tagged

from odoo.addons.cmc_base.models.cmc_utils import month_end, month_start

from .e5_common import ABSORBED_XMLID, INTERNAL_XMLID, MACHINE_HOURS_XMLID, NO_LIMIT, E5Common

RELOCATION_LOCK = r"Lines posted by a run change only by computing or resetting it"


@tagged("post_install", "-at_install")
class TestE5WorkorderPair(E5Common):
    # ---- 1. configuration ---------------------------------------------------------------------------------------------

    def test_config_workcenter_center_written_by_the_controller(self):
        """FS-0108 §3 / §5.2: the Controller links «Linea montaggio» to its cost centre (contract §1)."""
        self.wc_test.with_user(self.controller).cmc_center_id = self.man
        self.assertEqual(self.wc_test.cmc_center_id, self.man)

    def test_config_workcenter_center_refused_to_production_manager(self):
        """FS-0108 §3: linking work centres to cost centres is CdG configuration; a Production manager without CdG groups
        cannot write it (contract §1, field ``groups``)."""
        self.assertFalse(self.production_manager.has_group("cmc_base.group_cmc_user"), "precondition: no CdG group")
        with self.assertRaises(AccessError):
            self.wc_test.with_user(self.production_manager).write({"cmc_center_id": self.man.id})

    def test_config_workcenter_center_of_another_company_refused(self):
        """ADR NFR multi-company: the cost centre of a work centre belongs to the work centre's company (check_company)."""
        beta = self.setup_other_company(name="E5 Gamma")["company"]
        foreign = self.env["account.analytic.account"].create(
            {"name": "E5 Gamma MON", "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": beta.id}
        )
        with self.assertRaisesRegex(UserError, "company inconsistencies"):
            self.wc_test.sudo().write({"cmc_center_id": foreign.id})

    def test_config_labour_source_default_timesheet(self):
        """FS-0108 §6 «fonte delle ore di manodopera (Fogli ore / Operatori di produzione)», one per company (contract §1)."""
        self.assertEqual(self.company.cmc_labour_source, "timesheet")
        selection = dict(self.env["res.company"]._fields["cmc_labour_source"].selection)
        self.assertEqual(set(selection), {"timesheet", "operator"})

    # ---- 2. AC-02 the pair --------------------------------------------------------------------------------------------

    def test_ac02_pair_at_mo_done(self):
        """FS-0108 AC-02: 12 hours on «Linea montaggio» at 45.00 €/h, centre MON: the MO receives 540.00 «Lavorazioni interne»,
        MON −540.00 «Lavorazioni assorbite» (analytic sign: +540.00 relief), 12 hours on both legs."""
        mo = self._done_mo([(self.wc_line, 60.0)], [720.0])
        wo = mo.workorder_ids
        internal, absorbed = self._ref(INTERNAL_XMLID), self._ref(ABSORBED_XMLID)
        product_object = mo.sudo()._cmc_product_object_ids()[mo.id]
        day = mo.date_finished.date()
        self.assertRecordValues(self._legs(wo), [
            {"account_id": self.prd.id, "amount": -540.0, "unit_amount": 12.0, "cmc_cost_element_id": internal.id,
             "cmc_cost_object_id": product_object, "cmc_workorder_id": wo.id, "cmc_is_relocation": True, "date": day,
             "company_id": self.company.id},
            {"account_id": self.mon.id, "amount": 540.0, "unit_amount": 12.0, "cmc_cost_element_id": absorbed.id,
             "cmc_cost_object_id": False, "cmc_workorder_id": wo.id, "cmc_is_relocation": True, "date": day,
             "company_id": self.company.id},
        ])

    def test_ac02_object_leg_is_direct_variable_and_counter_leg_in_cost_base(self):
        """FS-0108 AC-02 / contract §2: the processing is a direct variable cost of the order; the relief stays in the cost base
        (it lowers MON), so both legs carry a behaviour."""
        legs = self._legs(self._done_mo([(self.wc_line, 60.0)], [720.0]).workorder_ids)
        self.assertRecordValues(legs[:1], [{"cmc_behavior": "variable", "cmc_directness": "direct"}])
        self.assertTrue(legs[1].cmc_behavior, "the counter leg is classified")

    def test_ac02_pair_sums_to_zero(self):
        """FS-0108 AC-02 «la somma è 0,00» / §11 «trasferimenti a somma zero», on two work orders of one MO."""
        mo = self._done_mo([(self.wc_line, 60.0), (self.wc_line, 30.0)], [720.0, 90.0])
        legs = self._legs(mo.workorder_ids)
        self.assertEqual(len(legs), 4, "one pair per work order")
        self.assertAlmostEqual(sum(legs.mapped("amount")), 0.0, places=2)
        self.assertAlmostEqual(-sum(legs.filtered(lambda line: line.amount < 0).mapped("amount")), 540.0 + 67.5, places=2)

    def test_ac02_amount_is_core_workorder_cost(self):
        """FS-0108 §2 «ore × costo orario del centro di lavoro (core)»: the pair takes the core cost of the work order."""
        mo = self._done_mo([(self.wc_line, 60.0)], [100.0])
        wo = mo.workorder_ids.sudo()
        legs = self._legs(wo)
        self.assertAlmostEqual(legs[1].amount, self.company.currency_id.round(wo._cal_cost()), places=2)

    def test_ac02_machine_hours_measure(self):
        """FS-0108 AC-02 «la misura ore macchina di ottobre aumenta di 12» / FS-0104: the machine hours of MON in the month."""
        self._done_mo([(self.wc_line, 60.0)], [720.0])
        driver = self._ref(MACHINE_HOURS_XMLID)
        Measure = self.env["cmc.measure.quantity"].sudo()
        Measure._cmc_refresh_feeders(self.month, self.month_end, company=self.company, keys=["mrp_machine_hours"])
        measures = Measure.search([
            ("driver_id", "=", driver.id), ("company_id", "=", self.company.id), ("version_id", "=", False),
            ("date", ">=", self.month), ("date", "<=", self.month_end),
        ])
        self.assertRecordValues(measures, [{"center_id": self.mon.id, "quantity": 12.0}])

    def test_ac02_idempotent(self):
        """Contract §2: syncing a done work order again books nothing twice."""
        wo = self._done_mo([(self.wc_line, 60.0)], [720.0]).workorder_ids
        before = self._legs(wo)
        wo.sudo()._cmc_sync_processing_pair()
        self.assertEqual(self._legs(wo), before)

    def test_mo_without_cmc_center_books_no_pair(self):
        """Contract §2: an MO without CdG centre is outside CMC product costing (as its materials): no pair, no anomaly."""
        mo = self._done_mo([(self.wc_line, 60.0)], [720.0], center=False)
        self.assertFalse(self._legs(mo.workorder_ids))
        self.assertFalse(self._anomalies(mo.workorder_ids))

    def test_legs_are_not_editable_by_hand(self):
        """Contract §2: the legs are relocation postings; even the Controller cannot change them by hand."""
        leg = self._legs(self._done_mo([(self.wc_line, 60.0)], [720.0]).workorder_ids)[:1]
        with self.assertRaisesRegex(UserError, RELOCATION_LOCK):
            leg.with_user(self.controller).write({"amount": -1.0})

    # ---- 3. AC-03 work centre without cost centre ---------------------------------------------------------------------

    def test_ac03_workcenter_without_center_goes_to_anomalies(self):
        """FS-0108 AC-03: 3 hours on «Collaudo» without cost centre: nothing transferred, the queue says
        "Il centro di lavoro Collaudo non ha centro di costo: 3 ore non trasferite"; the Production user gets no error."""
        mo = self._done_mo([(self.wc_test, 60.0)], [180.0])
        wo = mo.workorder_ids
        self.assertFalse(self._legs(wo), "the hours are not transferred")
        self.assertRecordValues(self._anomalies(wo), [{
            "kind": "missing_workcenter_center", "company_id": self.company.id, "quantity": 3.0, "amount": 90.0,
            "name": "The work center Collaudo has no cost center: 3.00 hours not transferred", "active": True,
            "date": mo.date_finished.date(),
        }])

    def test_ac03_anomaly_opens_the_work_order(self):
        """FS-0108 AC-03 (lotto E5, DL-214): the Analyst who works the anomaly opens the work order to correct."""
        wo = self._done_mo([(self.wc_test, 60.0)], [180.0]).workorder_ids
        action = self._anomalies(wo).with_user(self.analyst).action_open_source()
        self.assertEqual((action["res_model"], action["res_id"]), ("mrp.workorder", wo.id))
        wo.with_user(self.analyst).check_access("read")
        wo.with_user(self.analyst).read(["name", "workcenter_id", "production_id", "duration"])

    def test_ac03_anomaly_updated_not_duplicated(self):
        """Contract §2: the duration of the «Collaudo» work order goes from 3 to 4 hours after done: one anomaly, updated."""
        wo = self._done_mo([(self.wc_test, 60.0)], [180.0]).workorder_ids
        wo.with_user(self.production_user).duration = 240.0
        self.assertRecordValues(self._anomalies(wo), [{
            "quantity": 4.0, "amount": 120.0, "name": "The work center Collaudo has no cost center: 4.00 hours not transferred",
        }])

    def test_ac03_center_on_one_workcenter_only(self):
        """FS-0108 AC-02 + AC-03 in one MO: «Linea montaggio» transfers, «Collaudo» goes to the anomalies."""
        mo = self._done_mo([(self.wc_line, 60.0), (self.wc_test, 60.0)], [720.0, 180.0])
        line_wo = mo.workorder_ids.filtered(lambda wo: wo.workcenter_id == self.wc_line)
        test_wo = mo.workorder_ids - line_wo
        self.assertEqual(self._legs(mo.workorder_ids).cmc_workorder_id, line_wo)
        self.assertEqual(len(self._anomalies(test_wo)), 1)
        self.assertFalse(self._anomalies(line_wo))

    # ---- 4. AC-14 labour source ---------------------------------------------------------------------------------------

    def test_ac14_operator_hours_only_a_measure_with_timesheet_source(self):
        """FS-0108 AC-14: source «Fogli ore», 6 hours of operator: no labour amount from the work order (labour comes from
        FS-0107), only the work-centre rate is transferred, and the 6 hours are a measure."""
        self.assertEqual(self.company.cmc_labour_source, "timesheet")
        mo = self._done_mo([(self.wc_line, 60.0)], [360.0])
        wo = mo.workorder_ids
        legs = self._legs(wo)
        self.assertEqual(set(legs.mapped("amount")), {-270.0, 270.0}, "6 h × 45.00, the work-centre rate only")
        mod = self.env.ref("cmc_base.cmc_element_mod")
        self.assertFalse(legs.filtered(lambda line: line.cmc_cost_element_id == mod), "no labour (MOD) from a work order")
        Measure = self.env["cmc.measure.quantity"].sudo()
        Measure._cmc_refresh_feeders(self.month, self.month_end, company=self.company, keys=["mrp_machine_hours"])
        measure = Measure.search([
            ("driver_id", "=", self._ref(MACHINE_HOURS_XMLID).id), ("company_id", "=", self.company.id),
            ("center_id", "=", self.mon.id), ("date", ">=", self.month), ("date", "<=", self.month_end),
        ])
        self.assertEqual(measure.quantity, 6.0)

    # ---- 5. core work-centre lines (AD-204) ---------------------------------------------------------------------------

    def _core_lines(self, mo):
        lines = mo.workorder_ids.sudo().wc_analytic_account_line_ids
        self.assertTrue(lines, "precondition: core booked its work-centre line (the work centre has a distribution)")
        return lines

    def test_ad204_core_line_out_of_cost_base_without_write(self):
        """AD-204: the core work-centre line leaves the cost base by predicate, never by a flag written on it."""
        mo = self._done_mo([(self.wc_line, 60.0)], [720.0])
        core = self._core_lines(mo)
        self.assertAlmostEqual(sum(core.mapped("amount")), -540.0, places=2)
        self.assertFalse(self._in_cost_base(core), "the core line is not a cost of the suite")
        self.assertFalse(any(core.mapped("cmc_excluded")), "no flag written on the core line")

    def test_ad204_mon_counts_the_relief_only(self):
        """AD-204 «niente conta due volte»: MON holds the core line (cost 540.00) and the relief of the pair (−540.00); with the core
        line out of the base the cost of MON is −540.00 (the relief), not 0.00."""
        self._done_mo([(self.wc_line, 60.0)], [720.0])
        cost = self.mon._cmc_cost_groups(self.month, self.month_end, company=self.company)
        self.assertAlmostEqual(cost.get(self.mon.id, 0.0), -540.0, places=2)

    def test_ad204_core_line_not_in_other(self):
        """AD-204 / FS-0110 row OTHER: neither the core line nor the legs are «other analytic lines without accounting»."""
        mo = self._done_mo([(self.wc_line, 60.0)], [720.0])
        statement = self.env["cmc.coge.statement"].with_user(self.analyst).create(
            {"company_id": self.company.id, "date_from": self.month, "date_to": self.month_end}
        )
        statement._cmc_compute_lines()
        other = statement.line_ids.filtered(lambda line: line.code == "OTHER")
        found = self.env["account.analytic.line"].sudo().with_context(active_test=False).search(other.action_open_lines()["domain"])
        self.assertFalse(found & (self._core_lines(mo) | self._legs(mo.workorder_ids)))
        self.assertAlmostEqual(other.amount, 0.0, places=2)

    def test_dl213_core_line_stays_in_base_without_workcenter_center(self):
        """DL-213: a work centre without CdG centre has no pair: its core line stays in the cost base (as before E5) and the
        anomaly is raised; with the centre (wc_line) the pair replaces the core line."""
        # FS-0108 (lotto E5)
        plain = self.env["mrp.workcenter"].sudo().create({
            "name": "E5 Senza centro", "costs_hour": 45.0, "company_id": self.company.id, "analytic_distribution": {str(self.mon.id): 100},
        })
        mo = self._done_mo([(plain, 60.0), (self.wc_line, 60.0)], [720.0, 720.0])
        plain_wo = mo.workorder_ids.filtered(lambda wo: wo.workcenter_id == plain)
        line_wo = mo.workorder_ids - plain_wo
        plain_core, line_core = plain_wo.sudo().wc_analytic_account_line_ids, line_wo.sudo().wc_analytic_account_line_ids
        self.assertTrue(plain_core and line_core, "precondition: core booked both lines")
        self.assertEqual(self._in_cost_base(plain_core), plain_core, "no pair: the core line is still a cost of the suite")
        self.assertFalse(self._in_cost_base(line_core), "the pair replaces the core line")
        self.assertFalse(self._legs(plain_wo))
        self.assertEqual(len(self._anomalies(plain_wo)), 1)
        self.assertEqual(len(self._legs(line_wo)), 2)

    # ---- 5b. the pair is decided once (DL-215, RN-110, RN-111) ---------------------------------------------------------
    # FS-0108 (lotto E5) RN-110/RN-111

    def _plain_workcenter(self):
        return self.env["mrp.workcenter"].sudo().create({
            "name": "E5 Senza centro", "costs_hour": 45.0, "company_id": self.company.id, "analytic_distribution": {str(self.mon.id): 100},
        })

    def _mon_cost(self, month=None):
        month = month or self.month
        return self.mon._cmc_cost_groups(month, month_end(month), company=self.company).get(self.mon.id, 0.0)

    def test_rn110_center_set_later_moves_nothing(self):
        """RN-110: no centre on the work centre at done, month closed, the Controller sets the centre: the closed month is
        unchanged, no late pair, the core line stays in the base and the anomaly stays."""
        mo = self._done_mo([(self._plain_workcenter(), 60.0)], [720.0])
        wo = mo.workorder_ids
        self._close(self.month, threshold=NO_LIMIT)
        before = self._mon_cost()
        self.assertAlmostEqual(before, 540.0, places=2, msg="precondition: the core line is the cost of MON")
        wo.workcenter_id.with_user(self.controller).cmc_center_id = self.mon
        wo.with_user(self.production_user).duration = 720.0
        self.assertAlmostEqual(self._mon_cost(), before, places=2)
        self.assertFalse(self._legs(wo), "no late pair")
        self.assertEqual(len(self._anomalies(wo).filtered("active")), 1)
        self.assertTrue(self._in_cost_base(wo.sudo().wc_analytic_account_line_ids))

    def test_rn110_center_removed_later_delta_on_the_booked_accounts(self):
        """RN-110: pair posted, centre removed from the work centre, month closed, duration 12 -> 18 h: the delta legs go to the
        accounts of the booked legs, the core line stays out of the base, nothing is counted twice."""
        mo = self._done_mo([(self.wc_line, 60.0)], [720.0])
        wo, day = mo.workorder_ids, mo.date_finished.date()
        booked = self._legs(wo)
        self._close(month_start(day), threshold=NO_LIMIT)
        self.wc_line.with_user(self.controller).cmc_center_id = False
        wo.with_user(self.production_user).duration = 1080.0
        delta = self._legs(wo) - booked
        self.assertRecordValues(delta, [
            {"account_id": self.prd.id, "amount": -270.0, "unit_amount": 6.0},
            {"account_id": self.mon.id, "amount": 270.0, "unit_amount": 6.0},
        ])
        self.assertFalse(self._in_cost_base(wo.sudo().wc_analytic_account_line_ids), "the core line stays out of the base")
        self.assertAlmostEqual(sum(self._legs(wo).mapped("amount")), 0.0, places=2)

    def test_rn111_core_line_without_pair_in_closed_month_follows_the_first_open_month(self):
        """RN-111 / RN-107: no pair, month closed, the Production user raises the duration 12 -> 18 h: no error, the closed core
        line is not rewritten, the difference (-270.00) is a line of the first open month."""
        mo = self._done_mo([(self._plain_workcenter(), 60.0)], [720.0])
        wo, day = mo.workorder_ids, mo.date_finished.date()
        core = wo.sudo().wc_analytic_account_line_ids
        self._close(month_start(day), threshold=NO_LIMIT)
        closed_total = self._mon_cost()
        wo.with_user(self.production_user).duration = 1080.0
        self.assertRecordValues(core, [{"amount": -540.0, "date": core.date}])
        self.assertAlmostEqual(self._mon_cost(), closed_total, places=2, msg="the closed month is frozen")
        added = wo.sudo().wc_analytic_account_line_ids - core
        next_month = month_start(day) + relativedelta(months=1)
        self.assertRecordValues(added, [{"amount": -270.0, "unit_amount": 6.0, "date": next_month, "cmc_competence_date": day}])
        self.assertFalse(self._legs(wo))

    def test_rn110_mo_center_filled_after_done_moves_nothing(self):
        """RN-110: the MO had no centre at done (nothing posted): the centre filled later brings no late pair."""
        mo = self._done_mo([(self.wc_line, 60.0)], [720.0], center=False)
        wo = mo.workorder_ids
        self.assertFalse(self._legs(wo), "precondition: nothing at done")
        before = self._mon_cost()
        mo.sudo().cmc_center_id = self.prd
        wo.with_user(self.production_user).duration = 720.0
        self.assertFalse(self._legs(wo))
        self.assertAlmostEqual(self._mon_cost(), before, places=2)
        self.assertTrue(self._in_cost_base(wo.sudo().wc_analytic_account_line_ids))

    # ---- 6. recompute after done (invariant «mrp.workorder», AD-206) -------------------------------------------------

    def test_recompute_open_month(self):
        """Invariant «mrp.workorder»: the duration of a done work order goes from 12 to 18 hours while the month is open: the pair
        is rewritten (810.00), still one pair."""
        wo = self._done_mo([(self.wc_line, 60.0)], [720.0]).workorder_ids
        wo.with_user(self.production_user).duration = 1080.0
        self.assertRecordValues(self._legs(wo), [
            {"account_id": self.prd.id, "amount": -810.0, "unit_amount": 18.0},
            {"account_id": self.mon.id, "amount": 810.0, "unit_amount": 18.0},
        ])

    def test_recompute_closed_month_delta_in_first_open_month(self):
        """AD-206 / I1: the month of the MO is closed; the Production user raises the duration from 12 to 18 hours: no error, the
        closed pair is untouched, a delta pair of ±270.00 lands on the first day of the next month with competence = done date."""
        mo = self._done_mo([(self.wc_line, 60.0)], [720.0])
        wo, day = mo.workorder_ids, mo.date_finished.date()
        closed_legs = self._legs(wo)
        before = closed_legs.read(["date", "amount", "account_id", "unit_amount"])
        self._close(month_start(day), threshold=NO_LIMIT)
        wo.with_user(self.production_user).duration = 1080.0
        self.assertEqual(closed_legs.read(["date", "amount", "account_id", "unit_amount"]), before, "the closed month is frozen")
        delta = self._legs(wo) - closed_legs
        next_month = month_start(day) + relativedelta(months=1)
        self.assertRecordValues(delta, [
            {"account_id": self.prd.id, "amount": -270.0, "unit_amount": 6.0, "date": next_month, "cmc_competence_date": day},
            {"account_id": self.mon.id, "amount": 270.0, "unit_amount": 6.0, "date": next_month, "cmc_competence_date": day},
        ])

    def test_mo_done_in_closed_month_lands_in_first_open_month(self):
        """AD-206: the current month is already closed when the Production user logs the hours and closes the MO: no controlling
        error on the shop floor (core books its own line too), the pair lands in the first open month."""
        self._close(self.month, threshold=NO_LIMIT)
        mo = self._done_mo([(self.wc_line, 60.0)], [720.0])
        next_month = self.month + relativedelta(months=1)
        self.assertRecordValues(self._legs(mo.workorder_ids), [
            {"amount": -540.0, "date": next_month, "cmc_competence_date": mo.date_finished.date()},
            {"amount": 540.0, "date": next_month, "cmc_competence_date": mo.date_finished.date()},
        ])

    # ---- 7. rights ----------------------------------------------------------------------------------------------------

    def test_rights_production_user_closes_the_mo(self):
        """FS-0108 §3 «Responsabile di produzione: completa gli ordini (core)»: without any CdG or accounting group he closes an MO
        with both work centres; the pair and the anomaly are booked for him."""
        user = self.production_user
        self.assertFalse(user.has_group("cmc_base.group_cmc_user"), "precondition: no CdG group")
        self.assertFalse(user.has_group("account.group_account_invoice"), "precondition: no accounting group")
        mo = self._done_mo([(self.wc_line, 60.0), (self.wc_test, 60.0)], [720.0, 180.0], user=user)
        self.assertEqual(len(self._legs(mo.workorder_ids)), 2)
        self.assertEqual(len(self._anomalies(mo.workorder_ids)), 1)

    # ---- 8. multi-company ---------------------------------------------------------------------------------------------

    def test_multi_company_pair_on_the_mo_company(self):
        """ADR NFR multi-company: an MO of Beta relieves Beta's centre with Beta's company on both legs."""
        beta = self.setup_other_company(name="E5 Beta")["company"]
        Center = self.env["account.analytic.account"]
        beta_mon = Center.create({"name": "E5 Beta MON", "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": beta.id})
        beta_prd = Center.create({"name": "E5 Beta PRD", "plan_id": self.plan.id, "cmc_center_type": "final", "company_id": beta.id})
        self._e5_warehouse(beta)
        beta_wc = self.env["mrp.workcenter"].sudo().create({"name": "E5 Beta linea", "costs_hour": 50.0, "company_id": beta.id,
            # FS-0108 (lotto E5): the Beta work centre needs the calendar of its own company
            "resource_calendar_id": beta.resource_calendar_id.id,
        })
        beta_wc.cmc_center_id = beta_mon
        beta_user = new_test_user(
            self.env, login="e5_beta_production", name="E5 Beta produzione", groups="base.group_user,mrp.group_mrp_user",
            company_id=beta.id, company_ids=[Command.set(beta.ids)],
        )
        mo = self._done_mo([(beta_wc, 60.0)], [120.0], center=beta_prd, user=beta_user, company=beta)
        self.assertRecordValues(self._legs(mo.workorder_ids), [
            {"company_id": beta.id, "account_id": beta_prd.id, "amount": -100.0},
            {"company_id": beta.id, "account_id": beta_mon.id, "amount": 100.0},
        ])
        alpha = self.env["account.analytic.line"].sudo().search([
            ("company_id", "=", self.company.id), ("cmc_workorder_id", "!=", False),
            ("date", ">=", self.month), ("date", "<=", month_end(self.month)),
        ])
        self.assertFalse(alpha, "nothing of Beta lands in Alfa")
