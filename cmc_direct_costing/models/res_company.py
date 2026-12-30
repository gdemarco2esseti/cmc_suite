from odoo import api, fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    cmc_margin_tolerance = fields.Float(
        string="Margin Statement Tolerance", default=1.0, digits=(16, 2),
        help="Difference between the classified total and the input total a direct costing run accepts.",
    )

    cmc_decision_approval_threshold = fields.Float(
        string="Second Approval Threshold", default=100000.0,
        help="Amount from which a decision needs a second approval: the differential result in absolute value, brought to the horizon when its source covers fewer months; for a mix, its total contribution.",
    )
    cmc_discount_rate = fields.Float(string="Discount Rate %", digits=(16, 4), help="Proposed on a replacement decision; 0 = none.")
    cmc_target_tax_rate = fields.Float(string="Tax Rate for Net Target Profit %", default=24.0, digits=(16, 2))
    cmc_cvr_mix_basis = fields.Selection(
        [("revenue", "By revenue"), ("quantity", "By quantity")], string="Sales Mix Basis", default="revenue", required=True)
    cmc_below_full_cost_threshold = fields.Float(
        string="Sales Below Full Cost Threshold %", default=10.0, digits=(16, 2),
        help="Share of the revenue of the month sold below the full cost beyond which the Controllers are warned.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        companies = super().create(vals_list)
        self._cmc_ensure_margin_schemes(companies)
        return companies

    @api.model
    def _cmc_ensure_margin_schemes(self, companies=None):
        """The simple and the evolved (product -> family) scheme of every company that lacks them."""
        # why sudo: configuration the system gives a company, whoever creates it or installs the module
        env = self.sudo().with_context(active_test=False).env
        companies = companies or env["res.company"].search([])
        Scheme, ObjectType = env["cmc.margin.scheme"], env["cmc.cost.object.type"]
        existing = {(company.id, kind) for company, kind in Scheme._read_group([("company_id", "in", companies.ids)], ["company_id", "scheme_type"])}
        # the source text is stored as en_US, the other languages are added by _cmc_translate_margin_schemes
        names = self._cmc_scheme_names("en_US")
        vals_list = []
        for company in companies:
            if (company.id, "simple") not in existing:
                vals_list.append({"name": names["simple"], "company_id": company.id, "scheme_type": "simple"})
            if (company.id, "evolved") in existing:
                continue
            levels = []
            for object_type in ("product", "product_family"):
                found = ObjectType.search([("company_id", "parent_of", company.id), ("object_type", "=", object_type)])
                levels.append(found.sorted(lambda rec: rec.company_id != company)[:1] or ObjectType.create(
                    {"company_id": company.id, "object_type": object_type}))
            vals_list.append({
                "name": names["evolved"], "company_id": company.id, "scheme_type": "evolved",
                "level_1_type_id": levels[0].id, "level_2_type_id": levels[1].id,
            })
        Scheme.with_context(lang="en_US").create(vals_list)
        self._cmc_translate_margin_schemes()

    @api.model
    def _cmc_scheme_names(self, lang):
        """{scheme type: name of the preloaded scheme} in the given language."""
        env = self.with_context(lang=lang).env
        return {"simple": env._("Simple direct costing"), "evolved": env._("Evolved direct costing (product - family)")}

    @api.model
    def _cmc_translate_margin_schemes(self):
        """Give the preloaded schemes their name in every installed language; a name a person changed stays."""
        source = self._cmc_scheme_names("en_US")
        # why sudo: the names the system gave, translated by the system
        schemes = self.sudo().with_context(active_test=False, lang="en_US").env["cmc.margin.scheme"].search(
            [("name", "in", list(source.values()))])
        for code, _language in self.env["res.lang"].get_installed():
            names = self._cmc_scheme_names(code)
            for scheme in schemes:
                english = source[scheme.scheme_type]
                if scheme.name == english and names[scheme.scheme_type] != english and scheme.with_context(lang=code).name == english:
                    scheme.update_field_translations("name", {code: names[scheme.scheme_type]})


class IrModuleModule(models.Model):
    _inherit = "ir.module.module"

    def _update_translations(self, filter_lang=None, overwrite=False):
        # the one step shared by a module update and by a language added later
        super()._update_translations(filter_lang, overwrite)
        self.env["res.company"]._cmc_translate_margin_schemes()


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_margin_tolerance = fields.Float(related="company_id.cmc_margin_tolerance", readonly=False)
    cmc_decision_approval_threshold = fields.Float(related="company_id.cmc_decision_approval_threshold", readonly=False)
    cmc_discount_rate = fields.Float(related="company_id.cmc_discount_rate", readonly=False)
    cmc_target_tax_rate = fields.Float(related="company_id.cmc_target_tax_rate", readonly=False)
    cmc_cvr_mix_basis = fields.Selection(related="company_id.cmc_cvr_mix_basis", readonly=False)
    cmc_below_full_cost_threshold = fields.Float(related="company_id.cmc_below_full_cost_threshold", readonly=False)
