"""FS-0810 acceptance (E8, Fase 1 «numeri giusti»): OIC 10 indirect cash flow with a fixed-asset disposal.

Source: docs/specifiche-2026-12/08_reporting_kpi_analisi_bilancio.md, §A.5 «Beta S.r.l.» (SP N-1 / N, CE N,
movements of N) and FS-0810 §5.1, §8.3, AC-04; gap_08 «Rendiconto OIC 10 sbagliato quando ci sono cessioni»
(today A 226.000 / B -250.000 instead of 216.000 / -240.000).

CONTRACT (binding for the developer)
- The disposal of the year is an integrative movement typed as ``cmc.fin.input`` of the year (FS-0810 §5.1
  «Cessioni: valore netto contabile e prezzo di realizzo»): code ``disposal_nbv`` (net book value of the assets
  sold) and ``disposal_proceeds`` (sale price). A missing code counts 0 (no disposal): the fixture of
  ``test_fin_engine`` (no disposal, no input) keeps oic_a1 162.000 / oic_b -60.000.
- ``cf_oic10``: oic_a1 = net_income + taxes + fin_charges - fin_income - (disposal_proceeds - disposal_nbv)
  (minus the gains, plus the losses); oic_b = -(investments) + disposal_proceeds, investments = (op_assets_nc -
  prev_op_assets_nc) + depreciation + disposal_nbv. oic_a2 / a3 / a / c / delta / check unchanged in form.

Fixture: Beta S.r.l. on company B, history import (AD-116; BS without the year result + P&L of the year),
N-1 = 2025, N = 2026; accounts mapped by explicit company rules (sequence 1), so neither the demo nor the
shipped Italian prefix rules decide. The gain (10.000) sits in an «other revenue» account mapped to
``extraordinary`` together with the 15.000 contingent loss (non recurring, FS-0808), as in the manual.
  Hand check (manual §8.3): row 1 = 166 + 64 + 45 - 5 - 10 = 260; row 2 = 260 + 60 + 160 = 480;
  row 3 = 480 - 70 - 100 + 50 - 10 + 20 = 370; A = 370 - 64 - 45 + 5 + (10 - 60) = 216;
  B = -(90 + 160 + 20) + 30 = -240; C = 70 + 146 - 166 = 50; A + B + C = 26 = 126 - 100 (thousands).
Variant with a LOSS (years 2022 / 2023, same company): the asset (nbv 20.000) is sold at 15.000: cash N 111.000,
  loss 5.000 instead of the gain, net income 151.000. Row 1 = 151 + 64 + 45 - 5 + 5 = 260, A = 216,
  B = -270 + 15 = -255, C = 70 + 131 - 151 = 50, total +11 = 111 - 100 (today row 1 255, A 211, B -250).
"""

from odoo import Command
from odoo.tests import tagged

from .common import FinAnalysisCommon

# code: (name, account type, scheme xmlid, line code)
BETA_ACCOUNTS = {
    "BTIMM": ("Beta intangible assets", "asset_non_current", "scheme_bs_functional", "intangible"),
    "BTMAT": ("Beta tangible assets", "asset_fixed", "scheme_bs_functional", "tangible"),
    "BTPAR": ("Beta equity investments", "asset_non_current", "scheme_bs_functional", "fin_assets_nc"),
    "BTDEP": ("Beta guarantee deposits", "asset_non_current", "scheme_bs_functional", "other_op_nc"),
    "BTRMP": ("Beta raw materials", "asset_current", "scheme_bs_functional", "inv_raw"),
    "BTRPF": ("Beta finished goods", "asset_current", "scheme_bs_functional", "inv_finished"),
    "BTCLI": ("Beta trade receivables", "asset_receivable", "scheme_bs_functional", "receivables"),
    "BTCTR": ("Beta tax receivables", "asset_current", "scheme_bs_functional", "other_op_c"),
    "BTRAT": ("Beta prepayments", "asset_prepayments", "scheme_bs_functional", "other_op_c"),
    "BTBNK": ("Beta cash", "asset_cash", "scheme_bs_functional", "cash"),
    "BTCAP": ("Beta share capital", "equity", "scheme_bs_functional", "equity"),
    "BTRIS": ("Beta reserves", "equity", "scheme_bs_functional", "equity"),
    "BTFRS": ("Beta risk provisions", "liability_non_current", "scheme_bs_functional", "op_liab_nc"),
    "BTTFR": ("Beta severance fund", "liability_non_current", "scheme_bs_functional", "op_liab_nc"),
    "BTSOC": ("Beta shareholder loans", "liability_non_current", "scheme_bs_functional", "fin_debt_nc"),
    "BTMUT": ("Beta long-term bank loans", "liability_non_current", "scheme_bs_functional", "fin_debt_nc"),
    "BTBCC": ("Beta short-term bank debt", "liability_current", "scheme_bs_functional", "fin_debt_c"),
    "BTFOR": ("Beta trade payables", "liability_payable", "scheme_bs_functional", "payables"),
    "BTTRB": ("Beta tax payables", "liability_current", "scheme_bs_functional", "other_op_liab_c"),
    "BTPRV": ("Beta social security payables", "liability_current", "scheme_bs_functional", "other_op_liab_c"),
    "BTDIP": ("Beta payables to employees", "liability_current", "scheme_bs_functional", "other_op_liab_c"),
    "BTRIC": ("Beta sales", "income", "scheme_pl_value_added", "revenue"),
    "BTVPF": ("Beta change in finished goods", "income_other", "scheme_pl_value_added", "fg_inv_change"),
    "BTARI": ("Beta other revenue", "income_other", "scheme_pl_value_added", "other_revenue"),
    "BTPLU": ("Beta gain on disposal", "income_other", "scheme_pl_value_added", "extraordinary"),
    "BTMIN": ("Beta loss on disposal", "expense", "scheme_pl_value_added", "extraordinary"),
    "BTACQ": ("Beta raw material purchases", "expense_direct_cost", "scheme_pl_value_added", "purchases"),
    "BTVMP": ("Beta change in raw materials", "expense", "scheme_pl_value_added", "raw_inv_change"),
    "BTSER": ("Beta services", "expense", "scheme_pl_value_added", "services"),
    "BTGOD": ("Beta leases and rentals", "expense", "scheme_pl_value_added", "services"),
    "BTPER": ("Beta wages and social charges", "expense", "scheme_pl_value_added", "personnel"),
    "BTTFA": ("Beta severance accrual", "expense", "scheme_pl_value_added", "severance"),
    "BTAMM": ("Beta depreciation", "expense_depreciation", "scheme_pl_value_added", "depreciation"),
    "BTODI": ("Beta sundry expenses", "expense", "scheme_pl_value_added", "other_expenses"),
    "BTSOP": ("Beta contingent loss", "expense", "scheme_pl_value_added", "extraordinary"),
    "BTPFI": ("Beta financial income", "income_other", "scheme_pl_value_added", "fin_income"),
    "BTOFI": ("Beta interest expense", "expense", "scheme_pl_value_added", "fin_charges"),
    "BTIMP": ("Beta income taxes", "expense", "scheme_pl_value_added", "taxes"),
}
# balance sheet without the year result (natural sign, debit positive), manual §A.5
BS_PREV = {
    "BTIMM": 60000, "BTMAT": 900000, "BTPAR": 40000, "BTDEP": 20000, "BTRMP": 150000, "BTRPF": 200000, "BTCLI": 800000,
    "BTCTR": 50000, "BTRAT": 10000, "BTBNK": 100000, "BTCAP": -200000, "BTRIS": -400000, "BTFRS": -30000, "BTTFR": -150000,
    "BTSOC": -50000, "BTMUT": -400000, "BTBCC": -250000, "BTFOR": -600000, "BTTRB": -60000, "BTPRV": -40000, "BTDIP": -50000,
}
BS_N = {
    "BTIMM": 50000, "BTMAT": 1000000, "BTPAR": 40000, "BTDEP": 20000, "BTRMP": 180000, "BTRPF": 240000, "BTCLI": 900000,
    "BTCTR": 60000, "BTRAT": 10000, "BTBNK": 126000, "BTCAP": -200000, "BTRIS": -480000, "BTFRS": -30000, "BTTFR": -160000,
    "BTSOC": -50000, "BTMUT": -420000, "BTBCC": -300000, "BTFOR": -650000, "BTTRB": -70000, "BTPRV": -45000, "BTDIP": -55000,
}
PL_N = {
    "BTRIC": -5000000, "BTVPF": -40000, "BTARI": -20000, "BTPLU": -10000, "BTACQ": 2300000, "BTVMP": -30000,
    "BTSER": 1150000, "BTGOD": 120000, "BTPER": 1000000, "BTTFA": 60000, "BTAMM": 160000, "BTODI": 25000, "BTSOP": 15000,
    "BTPFI": -5000, "BTOFI": 45000, "BTIMP": 64000,
}
# N-1: only its result (100.000) is known; one revenue row closes the trial balance
PL_PREV = {"BTRIC": -100000}
# loss variant: sold at 15.000 instead of 30.000 -> cash 111.000, loss 5.000 instead of the gain 10.000
BS_N_LOSS = {**BS_N, "BTBNK": 111000}
PL_N_LOSS = {**{code: amount for code, amount in PL_N.items() if code != "BTPLU"}, "BTMIN": 5000}

GAIN = (2025, 2026)
LOSS = (2022, 2023)


@tagged("post_install", "-at_install")
class TestAccFs0810Oic10Disposal(FinAnalysisCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.company_b
        Account = cls.env["account.account"].with_company(company)
        cls.beta = {
            code: Account.create({"code": code, "name": name, "account_type": account_type, "company_ids": [Command.set(company.ids)]})
            for code, (name, account_type, _scheme, _line) in BETA_ACCOUNTS.items()
        }
        cls.env["cmc.fin.mapping.rule"].create([{
            "scheme_id": cls.schemes[scheme].id, "company_id": company.id, "sequence": 1,
            "account_id": cls.beta[code].id, "line_id": cls._line(cls.schemes[scheme], line).id,
        } for code, (_name, _type, scheme, line) in BETA_ACCOUNTS.items()])
        History = cls.env["cmc.fin.history"]
        for year, balances in (
            (GAIN[0], BS_PREV | PL_PREV), (GAIN[1], BS_N | PL_N), (LOSS[0], BS_PREV | PL_PREV), (LOSS[1], BS_N_LOSS | PL_N_LOSS),
        ):
            assert not sum(balances.values()), "trial balance of %s must sum to 0" % year
            History.create([{"company_id": company.id, "year": year, "account_id": cls.beta[code].id, "balance": balance}
                            for code, balance in balances.items()])
        # the integrative movements of N (FS-0810 §5.1): disposal net book value and sale price
        cls.env["cmc.fin.input"].create([
            {"company_id": company.id, "year": GAIN[1], "code": "disposal_nbv", "value": 20000.0},
            {"company_id": company.id, "year": GAIN[1], "code": "disposal_proceeds", "value": 30000.0},
            {"company_id": company.id, "year": LOSS[1], "code": "disposal_nbv", "value": 20000.0},
            {"company_id": company.id, "year": LOSS[1], "code": "disposal_proceeds", "value": 15000.0},
        ])
        schemes = [cls.schemes[xid].id for xid in ("scheme_bs_functional", "scheme_pl_value_added", "scheme_cf_functional", "scheme_cf_oic10")]
        Run = cls.env["cmc.fin.analysis"].with_company(company)
        cls.beta_runs = {}
        for key, (year_from, year_to) in (("gain", GAIN), ("loss", LOSS)):
            run = Run.create({
                "name": "Beta %s" % key, "company_id": company.id, "year_from": year_from, "year_to": year_to,
                "scheme_ids": [Command.set(schemes)],
            })
            run.action_compute()
            cls.beta_runs[key] = run

    def test_fs0810_precondition_beta_reproduced(self):
        # FS-0810 AC-01 (green today, guards the fixture): the functional cash flow of Beta matches the manual
        self.assertValues(self.beta_runs["gain"], GAIN[1], {
            "net_income": 166000, "mon": 275000, "cf_gross_self_financing": 435000, "cf_net_self_financing": 371000,
            "cf_fcoc": 271000, "cf_fco": 21000, "cf_ordinary": 26000, "cf_debt_service": 21000, "cf_fcfe": 46000,
            "cf_cash_change": 26000, "cf_check": 0,
        })

    def test_fs0810_ac04_rows_1_2_3_without_the_gain(self):
        # FS-0810 AC-04 / §8.3: row 1 = 260.000 (gain 10.000 out of the operating flow), row 2 = 480.000, row 3 = 370.000
        self.assertValues(self.beta_runs["gain"], GAIN[1], {"oic_a1": 260000, "oic_a2": 480000, "oic_a3": 370000})

    def test_fs0810_ac04_operating_flow_a(self):
        # FS-0810 AC-04: A = 216.000 (today 226.000: the gain stays in A)
        self.assertValues(self.beta_runs["gain"], GAIN[1], {"oic_a": 216000})

    def test_fs0810_ac04_investing_flow_b_reads_the_sale_price(self):
        # FS-0810 AC-04 / §8.3: B = - investments 270.000 + sale price 30.000 = -240.000 (today -250.000: book value)
        self.assertValues(self.beta_runs["gain"], GAIN[1], {"oic_b": -240000})

    def test_fs0810_ac04_financing_and_total(self):
        # FS-0810 AC-04: C = +50.000, A + B + C = +26.000 = change in cash, check 0
        self.assertValues(self.beta_runs["gain"], GAIN[1], {"oic_c": 50000, "oic_delta": 26000, "oic_check": 0})

    def test_fs0810_loss_on_disposal_added_back_to_a(self):
        # FS-0810 §8.3 «+/- plus/minusvalenze» (built case): a 5.000 loss is added back to row 1, B takes the 15.000
        # sale price: row 1 260.000, A 216.000, B -255.000, C 50.000, total +11.000
        self.assertValues(self.beta_runs["loss"], LOSS[1], {
            "net_income": 151000, "oic_a1": 260000, "oic_a": 216000, "oic_b": -255000, "oic_c": 50000,
            "oic_delta": 11000, "oic_check": 0,
        })
