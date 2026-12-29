"""Lot E1 - FS-0103 US-06 / AC-11 configuration: which cost objects the company analyses and where the suite reads them.

CONTRACT: docs/plans/2026-12-21-lotto-E1-contract.md §3 - ``cmc.cost.object.type`` (company_id, object_type, active,
source plan / attribute, plan_id, read_rule), defaults of FS-0103 §5.3 proposed from the type.

The reading itself (revenue by customer without an analytic account per customer, AC-11 «Rossi Spa 12.000,00») is the
revenue routing of sub-lot E7 (DL-200): here only the configuration it reads.
"""

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from .f2_01_common import F201Mixin


@tagged("post_install", "-at_install")
class TestE1CostObjectType(F201Mixin, TransactionCase):
    """FS-0103 US-06: analyse by product, customer, channel and job without thousands of analytic accounts."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._f201_setup("E1O")
        cls.projects = cls.env.ref("analytic.analytic_plan_projects")
        # cmc_direct_costing (FS-0301 §6) gives every company the types of its margin schemes: these tests start unconfigured
        if "cmc.margin.scheme" in cls.env:
            cls.env["cmc.margin.scheme"].search([("company_id", "=", cls.company.id)]).unlink()
        cls.env["cmc.cost.object.type"].with_context(active_test=False).search([("company_id", "=", cls.company.id)]).unlink()
        cls.refused = new_test_user(
            cls.env, login="e1o_refused", name="E1O no CdG", groups="base.group_user",
            company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
        )

    def _type(self, object_type, user=None, **vals):
        return self.env["cmc.cost.object.type"].with_user(user or self.manager).create(
            {"company_id": self.company.id, "object_type": object_type, **vals}
        )

    def test_ac11_object_types(self):
        """FS-0103 §5.3: the eleven types of cost object."""
        keys = dict(self.env["cmc.cost.object.type"]._fields["object_type"].selection)
        self.assertEqual(set(keys), {
            "product", "product_family", "job", "project", "customer", "channel", "area", "agent", "production_order",
            "business_line", "service",
        })

    def test_ac11_customer_read_from_the_partner_of_the_line(self):
        """FS-0103 AC-11: Cliente active with source «partner della riga» - no analytic plan."""
        customer = self._type("customer")
        self.assertRecordValues(customer, [{
            "active": True, "source": "attribute", "read_rule": "partner", "plan_id": False,
        }])

    def test_ac12_job_read_from_the_projects_plan(self):
        """FS-0103 AC-12: Commessa has source the core plan «Progetti»."""
        job = self._type("job")
        self.assertRecordValues(job, [{"source": "plan", "plan_id": self.projects.id, "read_rule": False}])

    def test_default_sources_of_the_spec(self):
        """FS-0103 §5.3 «Default proposti»."""
        expected = {
            "product": "product", "product_family": "product_category", "channel": "sales_team", "area": "partner_area",
            "agent": "salesperson", "production_order": "production_document",
        }
        for object_type, rule in expected.items():
            with self.subTest(object_type=object_type):
                self.assertRecordValues(self._type(object_type), [{"source": "attribute", "read_rule": rule}])

    def test_default_can_be_overridden(self):
        """FS-0103 §5.3: «Controller (con proposta di default)»: the proposal is editable."""
        channel = self._type("channel", read_rule="partner")
        self.assertEqual(channel.read_rule, "partner")

    def test_plan_source_needs_a_plan(self):
        """FS-0103 §5.3: «Piano analitico: se Fonte = piano»."""
        with self.assertRaisesRegex(ValidationError, r"Indicate the analytic plan of the cost object type\."), self.env.cr.savepoint():
            self._type("business_line")

    def test_attribute_source_needs_a_rule(self):
        """FS-0103 §5.3: «Regola di lettura: se Fonte = attributo»."""
        with self.assertRaisesRegex(ValidationError, r"Indicate the read rule of the cost object type\."), self.env.cr.savepoint():
            self._type("customer", read_rule=False)

    def test_one_configuration_per_type_and_company(self):
        """FS-0103 §5.3: one configuration per type in a company."""
        self._type("customer")
        with mute_logger("odoo.sql_db"), self.assertRaises(Exception), self.cr.savepoint():
            self._type("customer")
            self.env.flush_all()

    def test_deactivated_type(self):
        """FS-0103 §5.3 «Attivo»: the company does not analyse by this object."""
        agent = self._type("agent", active=False)
        self.assertFalse(self.env["cmc.cost.object.type"].search([("id", "=", agent.id)]))

    # ---- rights and companies -------------------------------------------------------------------------------------

    def test_analyst_reads_but_does_not_create(self):
        """FS-0103 §3: the Controller configures the types, the Analyst consults."""
        customer = self._type("customer")
        self.assertEqual(customer.with_user(self.analyst).read_rule, "partner")
        with self.assertRaises(AccessError):
            self._type("product", user=self.analyst)

    def test_user_without_cdg_refused(self):
        """DL-108: an internal user without CdG groups does not read the configuration."""
        self._type("customer")
        with self.assertRaises(AccessError):
            self.env["cmc.cost.object.type"].with_user(self.refused).search([])

    def test_other_company_does_not_see_the_configuration(self):
        """DL-003: configuration rule parent_of."""
        customer = self._type("customer")
        other = self.env["res.company"].create({"name": "E1O sister"})
        outsider = new_test_user(
            self.env, login="e1o_outsider", groups="base.group_user,cmc_base.group_cmc_user",
            company_id=other.id, company_ids=[Command.set(other.ids)],
        )
        # the outsider may hold types of his own company, never one of this company
        seen = self.env["cmc.cost.object.type"].with_user(outsider).search([])
        self.assertNotIn(customer, seen)
        self.assertNotIn(self.company, seen.sudo().company_id)
