"""Lot F9: the statement kept at the close can be reached from the period (RN-140; FS-0110 §8.3).

Contract: docs/plans/2026-12-28-lotto-F-contract.md, "Addendum after ronin", F9: ``cmc.control.period.cmc_statement_attachment_ids``
(computed, readonly), the xlsx kept on the period, newest first, and a page "Statements kept at the close" on the form, hidden when
empty. Fixed here where the contract leaves it open:
- the page is a ``<page>`` with that title, its list shows ``name`` and ``create_date`` and a way to download: the content (``datas`` or
  ``raw``), a button, or a widget on the name;
- newest first is by id: two closes of one transaction have the same ``create_date``.
The files are made by the real close. An attachment of another kind on the period is not tested: the period has no chatter, so no
screen puts one there.
"""

from lxml import etree

from odoo.tests import Form, tagged
from odoo.tools.safe_eval import safe_eval

from .f2_01b_common import NOV, OCT, OCT_END
from .test_f3_statement_archive import NO_LIMIT, F3Common

FIELD = "cmc_statement_attachment_ids"
PAGE = "Statements kept at the close"


@tagged("post_install", "-at_install")
class TestF9KeptStatement(F3Common):
    def _files(self, period):
        # why sudo: what the close left on the period, whoever reads it
        return self.env["ir.attachment"].sudo().search(
            [("res_model", "=", "cmc.control.period"), ("res_id", "=", period.id)], order="id",
        )

    def _kept(self, period, user=None):
        self.assertIn(FIELD, period._fields, "cmc.control.period.%s is missing" % FIELD)
        period.invalidate_recordset()
        return period.with_user(user or self.analyst)[FIELD]

    def _closed_twice(self):
        """October closed, reopened, a bill added, closed again: (period, first file, second file)."""
        self._october()
        period = self._close(OCT, threshold=NO_LIMIT)
        first = self._files(period)
        period.with_user(self.controller).action_reopen("Fattura mancante")
        self._bill(self.acc_consulting, 500.00)
        period.with_user(self.controller).action_close()
        second = self._files(period) - first
        self.assertEqual((len(first), len(second)), (1, 1), "precondition: one file per close")
        return period, first, second

    # ---- the field ----------------------------------------------------------------------------------------------------

    def test_field_definition(self):
        """Contract F9: computed, readonly, attachments."""
        field = self.env["cmc.control.period"]._fields.get(FIELD)
        self.assertTrue(field, "cmc.control.period.%s is missing" % FIELD)
        self.assertEqual((field.comodel_name, field.readonly, bool(field.compute)), ("ir.attachment", True, True))

    def test_close_reopen_close(self):
        """Contract F9: one file after the close, the same after the reopening, two after the second close, newest first."""
        self._october()
        period = self._close(OCT, threshold=NO_LIMIT)
        first = self._files(period)
        self.assertEqual(self._kept(period).ids, first.ids)
        period.with_user(self.controller).action_reopen("Fattura mancante")
        self.assertEqual(self._kept(period).ids, first.ids, "the reopening keeps the file")
        self._bill(self.acc_consulting, 500.00)
        period.with_user(self.controller).action_close()
        second = self._files(period) - first
        self.assertEqual(self._kept(period).ids, [second.id, first.id])

    def test_each_period_has_its_own(self):
        """Two months closed together, read together: each one has its file."""
        self._october()
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        periods = self._period(OCT) | self._period(NOV)
        periods.with_user(self.controller).action_close()
        expected = [self._files(period).ids for period in periods]
        self.assertEqual([len(ids) for ids in expected], [1, 1], "precondition")
        self._kept(periods[0])
        periods.invalidate_recordset()
        self.assertEqual([period[FIELD].ids for period in periods.with_user(self.analyst)], expected)

    def test_period_never_closed_has_none(self):
        """Contract F9: an open month, a closed month of a budget and a period not saved yet have no file; the closed one beside them has."""
        self._october()
        closed = self._close(OCT, threshold=NO_LIMIT)
        self.assertTrue(self._kept(closed), "the closed month has its file")
        self.assertFalse(self._kept(self._period(NOV)))
        version = self.env["cmc.plan.version"].create({
            "name": "F9 Budget", "company_id": self.company.id, "date_from": OCT, "date_to": OCT_END,
        })
        budget = self.env["cmc.control.period"].create({"company_id": self.company.id, "date": OCT, "version_id": version.id})
        budget.with_user(self.controller).action_close()
        self.assertFalse(self._kept(budget))
        self.assertFalse(self.env["cmc.control.period"].with_user(self.controller).new({"date": NOV})[FIELD])
        with Form(self.env["cmc.control.period"].with_user(self.controller), view="cmc_base.view_cmc_control_period_form") as form:
            form.date = NOV.replace(month=12)

    # ---- the page -----------------------------------------------------------------------------------------------------

    def _page(self, user):
        view = self.env.ref("cmc_base.view_cmc_control_period_form")
        views = self.env["cmc.control.period"].with_user(user).with_context(lang="en_US").get_views([(view.id, "form")])
        pages = etree.fromstring(views["views"]["form"]["arch"]).xpath("//page[@string='%s']" % PAGE)
        self.assertEqual(len(pages), 1, "the page «%s» is in the form of %s" % (PAGE, user.login))
        return pages[0]

    def test_page_for_every_profile_of_the_form(self):
        """RN-140: Direction, Analyst and Controller have the page, read its rows as the web client does and open both files."""
        period, first, second = self._closed_twice()
        for user in (self.direction, self.analyst, self.controller):
            with self.subTest(user=user.login):
                nodes = self._page(user).xpath(".//field[@name='%s']" % FIELD)
                self.assertEqual(len(nodes), 1, "the page lists the files")
                columns = {node.get("name"): node for node in nodes[0].xpath(".//list//field") if node.get("column_invisible") not in ("True", "1")}
                self.assertLessEqual({"name", "create_date"}, set(columns))
                self.assertTrue(
                    {"datas", "raw"} & set(columns) or nodes[0].xpath(".//list//button") or columns["name"].get("widget"), "a way to download",
                )
                period.invalidate_recordset()
                self.env["ir.attachment"].invalidate_model()
                rows = period.with_user(user).web_read({FIELD: {"fields": {"name": {}, "create_date": {}}}})[0][FIELD]
                self.assertEqual([row["id"] for row in rows], [second.id, first.id])
                self.assertTrue(all(row["name"].endswith(".xlsx") and row["create_date"] for row in rows))
                for attachment in first | second:
                    self.assertTrue(attachment.with_user(user).raw.startswith(b"PK"), "the user downloads the file")

    def test_page_hidden_when_empty(self):
        """Contract F9: the page is hidden when the period has no file, shown when it has one."""
        self._october()
        period = self._close(OCT, threshold=NO_LIMIT)
        condition = self._page(self.analyst).get("invisible")
        self.assertTrue(condition, "the page has a condition")
        for ids, hidden in ((self._kept(period).ids, False), (self._kept(self._period(NOV)).ids, True)):
            with self.subTest(files=len(ids)):
                self.assertEqual(bool(safe_eval(condition, {FIELD: ids, "state": "closed", "version_id": False, "id": period.id})), hidden)

    # ---- access cost --------------------------------------------------------------------------------------------------

    def test_many_periods_cost_the_queries_of_two(self):
        """NFR: reading the files of 10 closed months costs the queries of 2 (+2 noise)."""
        self.company.sudo().cmc_unclassified_threshold = NO_LIMIT
        periods = self.env["cmc.control.period"]
        for month in range(1, 11):
            periods |= self._period(OCT.replace(month=month))
        periods.with_user(self.controller).action_close()
        self.assertTrue(all(len(self._files(period)) == 1 for period in periods), "precondition")

        def queries(records):
            self._kept(records[0])
            self.env.flush_all()
            self.env.invalidate_all()
            before = self.cr.sql_log_count
            found = [period[FIELD].ids for period in records.with_user(self.analyst)]
            self.assertEqual([len(ids) for ids in found], [1] * len(records))
            return self.cr.sql_log_count - before

        queries(periods[:2])
        few = queries(periods[:2])
        many = queries(periods)
        self.assertLessEqual(many, few + 2, "10 periods must cost the queries of 2")
