"""Lot F10 in cmc_account, after the browser check: what opens behind a row, the summary by configuration, the period of the statement, the
name and the content of the xlsx.

Contract: docs/plans/2026-12-28-lotto-F-contract.md, "Addendum after the browser check", points 1 to 5. Fixed here where the contract
leaves it open:
- the message of the refusal is for journal items and holds for Direction, Analyst and Controller alike;
- a removal of the rows sent with the new dates (what the browser sends after the rows are emptied) is not a statement never computed:
  the write computes the new period;
- Export and Print stay usable while the rows are emptied, as the contract says "until Compute (or Print/Export, which save and
  recompute)"; on a statement never computed they are hidden or they compute, never an empty document;
- the company name is kept as it is, its trailing dot too: "Alfa Meccanica S.r.l. 2026-10.xlsx";
- a span of several months has both months in the name, a part of a month has its month.
"""

import base64
import io
from datetime import date

import openpyxl
from freezegun import freeze_time

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form
from odoo.tests.common import new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.cmc_base.models.cmc_utils import month_end
from odoo.addons.cmc_base.tests.f10_common import F10Mixin

from .e8_common import FIGURATIVE, OCT_LAST, E8Common
from .f2_01b_common import DEC, NOV, NOV_DAY, NOV_END, OCT, OCT_END
from .test_f3_statement_archive import NO_LIMIT, F3Common, TestF3StatementArchive

JOURNAL_ITEMS = r"^The journal items behind this row need the accounting rights: ask whoever keeps the accounts\.$"
STATEMENT_FORM = "cmc_account.view_cmc_coge_statement_form"
SUMMARY_FORM = "cmc_account.view_cmc_configuration_summary_form"
FULL = 282000.00  # FS-0109 §8.1


@tagged("post_install", "-at_install")
class TestF10DrillDown(F10Mixin, F3Common):
    """Point 1."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.keeper = new_test_user(
            cls.env, login="f10_keeper", name="F10 Controller contabile",
            groups="base.group_user,cmc_base.group_cmc_manager,account.group_account_invoice",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )
        cls.readers = (cls.direction, cls.analyst, cls.controller)

    @staticmethod
    def _row(statement, code, section="cost"):
        return statement.line_ids.filtered(lambda line: (line.section, line.code) == (section, code))[:1]

    def test_analytic_rows_open_the_cost_list(self):
        """Point 1: every row made of analytic lines opens in the cost list, for each profile that reads the statement."""
        self._october()
        for user in self.readers:
            rows = self._statement(user=user).line_ids.filtered(lambda line: line.res_model == "account.analytic.line")
            self.assertIn("G", rows.mapped("code"), "precondition")
            for row in rows:
                with self.subTest(user=user.login, row=row.code, section=row.section):
                    action = row.action_open_lines()
                    self._assert_cost_list(action, user)
                    self.assertEqual(action["name"], row.name)
        action = self._row(self._statement(user=self.analyst), "G").action_open_lines()
        self.assertEqual(-sum(self._records(action, self.analyst).mapped("amount")), 70000.00)

    def test_journal_items_refused_without_accounting_rights(self):
        """Point 1: rows A and B are journal items: who has no accounting rights gets the message, not an access error, and the rights
        stay what they are."""
        self._october()
        for user in self.readers:
            statement = self._statement(user=user)
            for code in ("A", "B"):
                with self.subTest(user=user.login, row=code):
                    row = self._row(statement, code)
                    self.assertEqual(row.res_model, "account.move.line", "precondition")
                    with self.assertRaisesRegex(UserError, JOURNAL_ITEMS):
                        row.action_open_lines()
                    self.assertFalse(self.env["account.move.line"].with_user(user).has_access("read"))

    def test_journal_items_open_with_accounting_rights(self):
        """Point 1: a Controller who also keeps the accounts opens row A and reads its journal items: 74,500.00."""
        self._october()
        row = self._row(self._statement(user=self.keeper), "A")
        action = row.action_open_lines()
        self.assertEqual((action["type"], action["res_model"]), ("ir.actions.act_window", "account.move.line"))
        items = self._records(action, self.keeper).with_user(self.keeper)
        self.assertEqual((sum(items.mapped("balance")), row.amount), (74500.00, 74500.00))

    def test_queue_row_still_opens(self):
        """Point 1 changes only analytic lines and journal items: row D opens the queue, 1,500.00."""
        self._october()
        action = self._row(self._statement(user=self.analyst), "D").action_open_lines()
        self.assertEqual(action["res_model"], "cmc.unclassified.item")
        self.assertEqual(sum(self._records(action, self.analyst).mapped("amount")), 1500.00)

    def test_quality_check_on_journal_items(self):
        """Point 1: QC-16 (revenues without a product) is made of journal items: the message for the Analyst and the Controller, the
        items for who keeps the accounts."""
        self._october()
        period = self._period(OCT)
        period.with_user(self.analyst).action_cmc_run_quality_checks()
        result = period.quality_result_ids.filtered(lambda r: r.code == "QC-16")
        self.assertEqual((result.state, result.res_model), ("warning", "account.move.line"), "precondition")
        for user in (self.analyst, self.controller):
            with self.subTest(user=user.login), self.assertRaisesRegex(UserError, JOURNAL_ITEMS):
                result.with_user(user).action_open_lines()
        items = self._records(result.with_user(self.keeper).action_open_lines(), self.keeper)
        self.assertEqual(items.mapped("account_id"), self.acc_sales)


@tagged("post_install", "-at_install")
class TestF10Summary(F10Mixin, E8Common):
    """Points 1 and 2."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.direction = new_test_user(
            cls.env, login="f10_direction", name="F10 Direzione", groups="base.group_user,cmc_base.group_cmc_direction",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )

    def _october_summary(self, user):
        return self.env["cmc.configuration.summary"].with_user(user).create({"company_id": self.company.id, "date_from": OCT, "date_to": OCT_LAST})

    def _october(self):
        """FS-0109 §8: 282,000.00 of cost and the three figuratives of the generator."""
        self._october_costs()
        self._october_settings()
        self._generate_as_analyst()

    def test_buttons_on_the_form_and_not_on_the_rows(self):
        """Point 2: «Full cost lines» and «Figurative cost lines» are buttons of the form, that saves before it runs them."""
        for user in (self.direction, self.analyst, self.controller):
            with self.subTest(user=user.login):
                arch = self._arch("cmc.configuration.summary", user, view_id=self.env.ref(SUMMARY_FORM).id)
                self.assertFalse(arch.xpath("//field[@name='line_ids']//button"), "no button on a row")
                buttons = {node.get("name"): (node.get("string"), node.get("type")) for node in arch.xpath("//button[not(ancestor::field)]")}
                self.assertEqual(buttons.get("action_open_full"), ("Full cost lines", "object"))
                self.assertEqual(buttons.get("action_open_figurative"), ("Figurative cost lines", "object"))

    def test_methods_open_the_lines_of_the_row(self):
        """Points 1 and 2: 282,000.00 and 10,166.67 in the cost list, read with the rights of each profile."""
        self._october()
        for user in (self.direction, self.analyst, self.controller):
            summary = self._october_summary(user)
            for method, amount in (("action_open_full", FULL), ("action_open_figurative", FIGURATIVE)):
                with self.subTest(user=user.login, method=method):
                    action = getattr(summary, method)()
                    self._assert_cost_list(action, user)
                    self.assertEqual(self._cost(self._records(action, user)), amount)

    def test_row_method_opens_the_cost_list(self):
        """Point 1: the method of the row stays and opens the same list."""
        self._october()
        for row in self._october_summary(self.direction).line_ids.filtered("res_model"):
            with self.subTest(row=row.code):
                self._assert_cost_list(row.action_open_lines(), self.direction)

    def test_changed_dates_open_the_new_period(self):
        """Point 2: October moved to November on screen, then the button: the form saves and the lines are those of November."""
        self._october()
        self.env["account.analytic.line"].create({
            "name": "F10 novembre", "account_id": self.amm.id, "amount": -1000.00, "date": NOV_DAY, "company_id": self.company.id,
            "cmc_cost_element_id": self.n_con.id, "cmc_behavior": "fixed",
        })
        with Form(self._october_summary(self.direction), view=SUMMARY_FORM) as form:
            form.date_to = NOV_END
            form.date_from = NOV
        summary = form.record
        self.assertEqual(self._cost(self._records(summary.action_open_full(), self.direction)), 1000.00)
        self.assertFalse(self._records(summary.action_open_figurative(), self.direction))


@tagged("post_install", "-at_install")
class TestF10StatementPeriod(F10Mixin, F3Common):
    """Point 3."""

    # the readers of the file, borrowed from the tests of F3
    _sheet = staticmethod(TestF3StatementArchive._sheet)
    _table = staticmethod(TestF3StatementArchive._table)
    _exported = TestF3StatementArchive._exported

    def setUp(self):
        super().setUp()
        self._october()
        self._bill(self.acc_consulting, 900.00, day=NOV_DAY)
        self.november = self._screen(self._statement(NOV))

    def _on_screen(self, statement):
        return Form(statement, view=STATEMENT_FORM)

    def _to_november(self, form):
        form.date_to = NOV_END
        form.date_from = NOV

    def _hidden(self, form, button):
        """Whether the browser hides `button` with the values now on screen."""
        nodes = self._arch("cmc.coge.statement", self.analyst, view_id=self.env.ref(STATEMENT_FORM).id).xpath("//header/button[@string='%s']" % button)
        self.assertEqual(len(nodes), 1)
        values = {name: list(value) if name == "line_ids" else value for name, value in form._values.items()}
        return bool(safe_eval(nodes[0].get("invisible") or "False", values))

    def test_changed_period_empties_the_rows(self):
        """Point 3: a new start or a new end on screen: no row is left under a header that is not theirs."""
        for name, day in (("date_from", date(2026, 10, 5)), ("date_to", NOV_END)):
            with self.subTest(changed=name):
                form = self._on_screen(self._statement(user=self.analyst))
                self.assertTrue(len(form.line_ids), "precondition: the rows of October")
                setattr(form, name, day)
                self.assertEqual(len(form.line_ids), 0)

    def test_saving_the_changed_period_computes_it(self):
        """Point 3: the browser saves before Export and Print: the statement has the rows of November."""
        form = self._on_screen(self._statement(user=self.analyst))
        self._to_november(form)
        self.assertEqual(len(form.line_ids), 0, "emptied on screen")
        statement = form.save()
        self.assertEqual(self._screen(statement), self.november)
        self.assertEqual(self._table(self._exported(statement)), self.november, "and the file too")

    def test_write_with_the_rows_removed(self):
        """Point 3: the new dates and the removal of the rows in one write: the rows of the new period, whatever the command."""
        removals = {
            "delete": lambda rows: [Command.delete(row.id) for row in rows],
            "clear": lambda rows: [Command.clear()],
            "set": lambda rows: [Command.set([])],
            "unlink": lambda rows: [Command.unlink(row.id) for row in rows],
        }
        for name, commands in removals.items():
            with self.subTest(removal=name):
                statement = self._statement(user=self.analyst)
                old = statement.line_ids
                statement.write({"date_from": NOV, "date_to": NOV_END, "line_ids": commands(old)})
                self.assertEqual(self._screen(statement), self.november)
                self.assertFalse(old.exists(), "the rows of October are gone")

    def test_never_computed_stays_empty(self):
        """Point 3: a statement nobody computed has no rows after a change of period, by write or on screen."""
        Statement = self.env["cmc.coge.statement"].with_user(self.analyst)
        statement = Statement.create({"company_id": self.company.id, "date_from": OCT, "date_to": OCT_END})
        statement.write({"date_from": NOV, "date_to": NOV_END})
        self.assertFalse(statement.line_ids)
        statement.write({"date_to": month_end(DEC), "line_ids": [Command.clear()]})
        self.assertFalse(statement.line_ids)
        with self._on_screen(Statement) as form:
            self._to_november(form)
            self.assertEqual(len(form.line_ids), 0)
        self.assertFalse(form.record.line_ids)

    def test_export_and_print_usable_while_emptied(self):
        """Point 3: with the rows emptied, Export and Print are there; on a statement never computed they give no empty document."""
        form = self._on_screen(self._statement(user=self.analyst))
        self._to_november(form)
        self.assertEqual(len(form.line_ids), 0, "emptied on screen")
        for button in ("Export", "Print"):
            with self.subTest(button=button):
                self.assertFalse(self._hidden(form, button))
        fresh = self._on_screen(self.env["cmc.coge.statement"].with_user(self.analyst))
        if not self._hidden(fresh, "Export"):
            self.assertTrue(self._table(self._exported(fresh.save())), "the export computes what nobody computed")


@tagged("post_install", "-at_install")
class TestF10StatementFile(F3Common):
    """Points 4 and 5."""

    _sheet = staticmethod(TestF3StatementArchive._sheet)
    _files = TestF3StatementArchive._files

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.lang"]._activate_lang("it_IT")
        cls.company.sudo().name = "Alfa Meccanica S.r.l."
        cls.italian = new_test_user(
            cls.env, login="f10_italian", name="F10 Controller italiano", groups="base.group_user,cmc_base.group_cmc_manager",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)], lang="it_IT", tz="Europe/Rome",
        )

    def _as(self, records, user):
        """`records` as the browser of `user` reads them: its language and its time zone are in the context."""
        return records.with_user(user).with_context(lang=user.lang, tz=user.tz)

    def _export(self, date_from, date_to, user=None):
        user = user or self.analyst
        statement = self._as(self.env["cmc.coge.statement"], user).create({"company_id": self.company.id, "date_from": date_from, "date_to": date_to})
        statement.action_compute()
        attachment_id = int(statement.action_export_xlsx()["url"].split("/web/content/")[1].split("?")[0])
        # why sudo: the file is checked, not the rights on it
        return self.env["ir.attachment"].sudo().browse(attachment_id)

    # ---- point 4: names -------------------------------------------------------------------------------------------------

    def test_name_of_the_export(self):
        """Point 4: company, month, and the last month when it is another one."""
        for date_from, date_to, name in (
            (OCT, OCT_END, "Alfa Meccanica S.r.l. 2026-10.xlsx"),
            (date(2026, 10, 5), date(2026, 10, 20), "Alfa Meccanica S.r.l. 2026-10.xlsx"),
            (OCT, NOV_END, "Alfa Meccanica S.r.l. 2026-10_2026-11.xlsx"),
            (NOV, date(2027, 1, 31), "Alfa Meccanica S.r.l. 2026-11_2027-01.xlsx"),
        ):
            with self.subTest(name=name, date_to=date_to):
                self.assertEqual(self._export(date_from, date_to).name, name)

    def test_amount_column_is_wide_enough(self):
        """Excel shows #### for an amount wider than its column: the fourth holds "-999.999.999,00"."""
        book = openpyxl.load_workbook(io.BytesIO(base64.b64decode(self._export(OCT, OCT_END).datas)))
        widths = [column.width for column in book.worksheets[0].column_dimensions.values() if column.min <= 4 <= column.max]
        self.assertTrue(widths, "column D keeps the default width")
        self.assertGreaterEqual(widths[0], 16)

    def test_name_keeps_the_dots_of_the_company(self):
        """Point 4: the dots inside the name stay, with or without a final one."""
        self.company.sudo().name = "A.B. Meccanica"
        self.assertEqual(self._export(OCT, OCT_END).name, "A.B. Meccanica 2026-10.xlsx")

    def test_two_closes_two_names(self):
        """Point 4: October closed at 23:30 UTC of 3 November, 00.30 of the 4th in Rome, reopened and closed again at 10.05: the name has
        the date and time of the close where the user is."""
        self._october()
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        period = self._as(self._period(OCT), self.italian)
        with freeze_time("2026-11-03 23:30:00"):
            period.action_close()
        with freeze_time("2026-11-04 09:05:00"):
            period.action_reopen("Fattura mancante")
            period.action_close()
        self.assertEqual(self._files(period).mapped("name"), [
            "Alfa Meccanica S.r.l. 2026-10 (2026-11-04 00.30).xlsx", "Alfa Meccanica S.r.l. 2026-10 (2026-11-04 10.05).xlsx",
        ])

    def test_months_closed_together_two_names(self):
        """Point 4: two months closed with one click have the same time and their own month."""
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        october, november = self._period(OCT), self._period(NOV)
        with freeze_time("2026-12-02 09:05:00"):
            self._as(october | november, self.italian).action_close()
        self.assertEqual((self._files(october) | self._files(november)).mapped("name"), [
            "Alfa Meccanica S.r.l. 2026-10 (2026-12-02 10.05).xlsx", "Alfa Meccanica S.r.l. 2026-11 (2026-12-02 10.05).xlsx",
        ])

    # ---- point 5: content ------------------------------------------------------------------------------------------------

    def _assert_italian(self, sheet):
        header = [row[0] for row in sheet[:4]]
        self.assertTrue(header[0].startswith("Riconciliazione "), header[0])
        self.assertIn("01/10/2026 - 31/10/2026", header[0])
        self.assertEqual(header[1:], ["Azienda: Alfa Meccanica S.r.l.", "Periodo: 01/10/2026 - 31/10/2026", "Data di estrazione: 04/11/2026"])
        self.assertEqual(sheet[5][:4], ["Sezione", "Codice", "Descrizione", "Importo"])
        text = " ".join(str(cell) for row in sheet for cell in row)
        self.assertNotRegex(text, r"\d{4}-\d{2}-\d{2}", "no ISO date")

    def test_export_in_italian(self):
        """Point 5: an Italian user reads headers, period and extraction date in her language and format."""
        self._october()
        with freeze_time("2026-11-04 09:05:00"):
            attachment = self._export(OCT, OCT_END, user=self.italian)
        self._assert_italian(self._sheet(attachment))

    def test_kept_copy_in_italian(self):
        """Point 5: the copy of the close has the same content, in the language of who closes."""
        self._october()
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        period = self._period(OCT)
        with freeze_time("2026-11-04 09:05:00"):
            self._as(period, self.italian).action_close()
        self._assert_italian(self._sheet(self._files(period)))

    def test_export_in_english(self):
        """Point 5: the same file for an American user: month first."""
        with freeze_time("2026-11-04 09:05:00"):
            sheet = self._sheet(self._export(OCT, OCT_END))
        self.assertEqual([row[0] for row in sheet[1:4]], [
            "Company: Alfa Meccanica S.r.l.", "Period: 10/01/2026 - 10/31/2026", "Extraction date: 11/04/2026",
        ])
