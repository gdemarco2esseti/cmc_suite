"""Lot F3: the statement printed as PDF, and its copy kept at the close (FS-0110 §6, §8.3, AC-13).

Contract: docs/plans/2026-12-28-lotto-F-contract.md, F3. Fixed here where the contract leaves it open:
- report ``cmc_account.action_report_cmc_coge_statement`` (qweb-pdf on ``cmc.coge.statement``): inside ``div.page`` the company, the
  period, the extraction date and one ``<tr>`` per row of the statement: a ``<td>`` with the code, one with the name, the amount in the
  last ``<td>``, rows in the order of the screen (section, sequence), zero rows included;
- a button "Print" in the header of the form, beside "Export": the report action, or a method that returns it;
- the file of the close: an ``ir.attachment`` on the ``cmc.control.period`` (``res_model`` / ``res_id``), .xlsx, with the month as
  ``YYYY-MM`` in its name, its rows the same as ``action_export_xlsx`` of the statement of that month.
"""

import base64
import io
import re
from unittest.mock import patch

import openpyxl
from lxml import etree, html

from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests.common import new_test_user, tagged

from odoo.addons.cmc_base.models.cmc_utils import month_end

from .f2_01b_common import NOV, NOV_DAY, OCT, OCT_28, OCT_END, F201bCommon

NO_LIMIT = 1e9
REPORT = "cmc_account.action_report_cmc_coge_statement"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CODES = {"A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "OTHER", "CTRL"}


class F3Common(F201bCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.acc_sales = cls.env["account.account"].with_company(cls.company).create(
            {"code": "70.01", "name": "Ricavi vendite", "account_type": "income"},
        )
        common = {"company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)]}
        cls.direction = new_test_user(
            cls.env, login="f3_direction", name="F3 Direzione", groups="base.group_user,cmc_base.group_cmc_direction", **common,
        )
        cls.outsider = new_test_user(cls.env, login="f3_outsider", name="F3 Senza CdG", groups="base.group_user", **common)

    def setUp(self):
        super().setUp()
        self._map(self.acc_consulting, self.n_con)
        self._map(self.acc_interest, reason="financial")
        self._rule("R-030", self.amm, sequence=30, account=self.acc_consulting)

    def _october(self):
        """October: 70,000.00 classified, 3,000.00 excluded, 1,500.00 in the queue, 400,000.00 of sales on COM."""
        self._bill(self.acc_consulting, 70000.00)
        self._bill(self.acc_interest, 3000.00)
        self._bill(self.acc_other, 1500.00)
        self._entry([(self.acc_sales, -400000.00, [(self.com, 100.0)])])

    def _statement(self, month=OCT, user=None):
        statement = self.env["cmc.coge.statement"].with_user(user or self.controller).create({
            "company_id": self.company.id, "date_from": month, "date_to": month_end(month),
        })
        statement._cmc_compute_lines()
        return statement

    @staticmethod
    def _screen(statement):
        """[(code, name, amount)] of the statement in the order of the screen."""
        lines = statement.line_ids.sorted(lambda line: (line.section, line.sequence))
        return [(line.code, line.name, round(line.amount, 2)) for line in lines]


@tagged("post_install", "-at_install")
class TestF3StatementPrint(F3Common):
    # ---- the printed document ------------------------------------------------------------------------------------------

    def _page(self, statement, user):
        """The ``div.page`` of the HTML of the report, rendered by ``user`` (no wkhtmltopdf)."""
        content, _type = self.env["ir.actions.report"].with_user(user)._render_qweb_html(REPORT, statement.ids)
        pages = html.fromstring(content).xpath("//div[contains(concat(' ', normalize-space(@class), ' '), ' page ')]")
        self.assertEqual(len(pages), 1, "one page block")
        return pages[0]

    def _number(self, text, user):
        lang = self.env["res.lang"]._lang_get(user.lang)
        text = text.replace("\u2011", "-").replace(lang.thousands_sep or "", "").replace(lang.decimal_point, ".")
        return round(float(re.sub(r"[^\d.-]", "", text)), 2)

    def _printed(self, page, user):
        rows = []
        for tr in page.xpath(".//tr[td]"):
            cells = [" ".join(td.text_content().split()) for td in tr.xpath("./td")]
            code = next((cell for cell in cells if cell in CODES), None)
            if code:
                name = max((cell for cell in cells[:-1] if cell != code), key=len)
                rows.append((code, name, self._number(cells[-1], user)))
        return rows

    def test_ac13_print_has_the_rows_of_the_screen(self):
        """FS-0110 §6 / AC-13: the print of October has every row and amount of the screen, costs and revenues, in its order."""
        self._october()
        statement = self._statement(user=self.analyst)
        screen = self._screen(statement)
        self.assertIn(("G", "Classified from the general ledger", 70000.00), screen, "precondition: the costs")
        self.assertIn(("G", "Classified from the general ledger", 400000.00), screen, "precondition: the revenues")
        self.assertEqual(self._printed(self._page(statement, self.analyst), self.analyst), screen)

    def test_print_keeps_the_sign_of_a_negative_row(self):
        """FS-0110 row F: a bill of October posted after its close: November prints F = -1,200.00."""
        self._close(OCT, threshold=NO_LIMIT)
        self._bill(self.acc_consulting, 300.00, day=NOV_DAY)
        self._bill(self.acc_consulting, 1200.00, day=OCT_28)
        statement = self._statement(NOV, user=self.analyst)
        printed = self._printed(self._page(statement, self.analyst), self.analyst)
        self.assertIn(("F", -1200.00), [(code, amount) for code, _name, amount in printed])

    def test_print_header_company_period_extraction_date(self):
        """FS-0110 AC-13: company, period and extraction date are in the document."""
        self._october()
        statement = self._statement(user=self.analyst)
        text = " ".join(self._page(statement, self.analyst).text_content().split())
        self.assertIn(self.company.name, text)
        for day in (OCT, OCT_END, fields.Date.today()):
            forms = {day.isoformat(), day.strftime("%d/%m/%Y"), day.strftime("%m/%d/%Y"), f"{day:%b} {day.day}, {day.year}"}
            self.assertTrue(any(form in text for form in forms), "%s is printed" % day)

    def test_direction_prints_too(self):
        """DL-121: Direction reads the statement, so she prints it."""
        self._october()
        statement = self._statement(user=self.direction)
        self.assertEqual(self._printed(self._page(statement, self.direction), self.direction), self._screen(statement))

    def test_print_button_beside_export(self):
        """Contract F3: the button "Print" of the form runs the report."""
        report = self.env.ref(REPORT)
        self.assertEqual((report.model, report.report_type), ("cmc.coge.statement", "qweb-pdf"))
        view = self.env.ref("cmc_account.view_cmc_coge_statement_form")
        Statement = self.env["cmc.coge.statement"].with_user(self.analyst)
        arch = etree.fromstring(Statement.get_views([(view.id, "form")])["views"]["form"]["arch"])
        buttons = arch.xpath("//header/button[@string='Print']")
        self.assertEqual(len(buttons), 1)
        if buttons[0].get("type") == "action":
            self.assertEqual(int(buttons[0].get("name")), report.id)
        else:
            action = getattr(self._statement(user=self.analyst), buttons[0].get("name"))()
            self.assertEqual((action["type"], action["report_name"]), ("ir.actions.report", report.report_name))

    def test_rows_follow_the_dates(self):
        """The print and the export carry the period in the header: a changed period never keeps the rows of the previous one."""
        self._october()
        statement = self._statement(OCT, user=self.analyst)
        self.assertNotEqual(self._screen(statement), self._screen(self._statement(NOV)), "precondition: the months differ")
        statement.write({"date_from": NOV, "date_to": month_end(NOV)})
        self.assertEqual(self._screen(statement), self._screen(self._statement(NOV)))


@tagged("post_install", "-at_install")
class TestF3StatementArchive(F3Common):
    # ---- the copy kept at the close --------------------------------------------------------------------------------------

    def _files(self, period):
        # why sudo: what the close left on the period is checked, whoever reads it (the rights are tested apart)
        return self.env["ir.attachment"].sudo().search(
            [("res_model", "=", "cmc.control.period"), ("res_id", "=", period.id)], order="id",
        )

    @staticmethod
    def _sheet(attachment):
        book = openpyxl.load_workbook(io.BytesIO(base64.b64decode(attachment.datas)), data_only=True)
        return [list(row) for row in book.worksheets[0].iter_rows(values_only=True)]

    def _exported(self, statement):
        action = statement.action_export_xlsx()
        return self._sheet(self.env["ir.attachment"].sudo().browse(int(re.search(r"/web/content/(\d+)", action["url"]).group(1))))

    @staticmethod
    def _table(sheet):
        """[(code, name, amount)] of a sheet: the rows whose second cell is a code of the statement."""
        return [(row[1], row[2], round(row[3], 2)) for row in sheet if row[1] in CODES]

    def _closed_october(self):
        self._october()
        period = self._close(OCT, threshold=NO_LIMIT)
        files = self._files(period)
        self.assertEqual(len(files), 1, "one file at the close")
        return period, files

    def test_close_attaches_the_statement_of_the_month(self):
        """FS-0110 §8.3: October closed by the Controller: one .xlsx on the period, the same sheet the export gives (company, period
        and extraction date included), the amounts of the statement."""
        _period, attachment = self._closed_october()
        self.assertEqual(attachment.mimetype, XLSX)
        self.assertRegex(attachment.name, r"2026-10.*\.xlsx$")
        statement = self._statement()
        self.assertEqual(self._table(self._sheet(attachment)), self._screen(statement))
        self.assertEqual(self._sheet(attachment), self._exported(statement), "one content builder: export and close")

    def test_close_reads_the_photograph(self):
        """Contract F3: the content is built when the month is already closed."""
        self._october()
        states = []
        Statement = self.env.registry["cmc.coge.statement"]
        compute = Statement._cmc_compute_lines

        def spy(statement):
            states.append((statement.date_from, statement.env["cmc.control.period"]._cmc_is_closed(statement.company_id, statement.date_from)))
            return compute(statement)

        with patch.object(Statement, "_cmc_compute_lines", spy):
            self._close(OCT, threshold=NO_LIMIT)
        self.assertEqual(states, [(OCT, True)])

    def test_close_never_calls_the_pdf(self):
        """Contract F3: no wkhtmltopdf inside the close: a broken PDF engine does not stop it, and the file is there."""
        Report = self.env.registry["ir.actions.report"]
        broken = AssertionError("PDF rendered inside the close")
        with patch.object(Report, "_render_qweb_pdf", side_effect=broken), patch.object(Report, "_run_wkhtmltopdf", side_effect=broken):
            period, _attachment = self._closed_october()
        self.assertEqual(period.state, "closed")

    def test_late_posting_does_not_change_the_file(self):
        """I1: a bill of October posted after the close moves F of the live statement, not the copy kept."""
        period, attachment = self._closed_october()
        kept = attachment.checksum
        self._bill(self.acc_consulting, 1200.00, day=OCT_28)
        self.assertIn(("F", 1200.00), [(code, amount) for code, _name, amount in self._screen(self._statement())])
        self.assertEqual(self._files(period).mapped("checksum"), [kept])

    def test_reopen_and_close_again_adds_a_second_file(self):
        """Contract F3: October reopened, a bill of 500.00 added, closed again: a second file with 70,500.00 in G; the first one
        stays with its 70,000.00."""
        period, first = self._closed_october()
        content = first.datas
        period.with_user(self.controller).action_reopen("Fattura mancante")
        self.assertEqual(self._files(period), first, "the reopening neither adds nor removes a file")
        self._bill(self.acc_consulting, 500.00)
        period.with_user(self.controller).action_close()
        files = self._files(period)
        self.assertEqual(len(files), 2)
        self.assertEqual((files[0], files[0].datas), (first, content), "the first file is kept as it was")
        name = "Classified from the general ledger"
        self.assertIn(("G", name, 70000.00), self._table(self._sheet(files[0])))
        self.assertIn(("G", name, 70500.00), self._table(self._sheet(files[1])))

    def test_months_closed_together_have_their_own_file(self):
        """Two months closed with one action: each period gets the statement of its month."""
        self._october()
        self._bill(self.acc_consulting, 900.00, day=NOV_DAY)
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        october, november = self._period(OCT), self._period(NOV)
        (october | november).with_user(self.controller).action_close()
        for period, month in ((october, OCT), (november, NOV)):
            with self.subTest(month=month):
                attachment = self._files(period)
                self.assertEqual(len(attachment), 1)
                self.assertEqual(self._table(self._sheet(attachment)), self._screen(self._statement(month)))

    def test_plan_version_period_has_no_file(self):
        """Contract F3: the statement is of the Actual: the close of a month of a budget keeps no file, that of the Actual does."""
        self._october()
        version = self.env["cmc.plan.version"].create({
            "name": "F3 Budget", "company_id": self.company.id, "date_from": OCT, "date_to": OCT_END,
        })
        budget = self.env["cmc.control.period"].create({"company_id": self.company.id, "date": OCT, "version_id": version.id})
        budget.with_user(self.controller).action_close()
        self.assertEqual(budget.state, "closed")
        self.assertFalse(self._files(budget))
        self.assertEqual(len(self._files(self._close(OCT, threshold=NO_LIMIT))), 1, "the Actual keeps its file")

    def test_who_reads_the_file(self):
        """FS-0110 §3: Direction and the Analyst open the copy of the period; a user outside the CdG does not."""
        _period, attachment = self._closed_october()
        for user in (self.direction, self.analyst):
            with self.subTest(user=user.login):
                self.assertTrue(attachment.with_user(user).read(["datas"])[0]["datas"])
        with self.assertRaises(AccessError):
            attachment.with_user(self.outsider).read(["datas"])
