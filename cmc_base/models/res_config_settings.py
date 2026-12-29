from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cmc_measure_carry_forward = fields.Boolean(related="company_id.cmc_measure_carry_forward", readonly=False)
    cmc_measure_due_workday = fields.Integer(related="company_id.cmc_measure_due_workday", readonly=False)
    cmc_practical_capacity_percent = fields.Float(related="company_id.cmc_practical_capacity_percent", readonly=False)
    cmc_peak_months = fields.Integer(related="company_id.cmc_peak_months", readonly=False)
    cmc_model_review_date = fields.Date(related="company_id.cmc_model_review_date", readonly=False)
    cmc_model_review_threshold = fields.Float(related="company_id.cmc_model_review_threshold", readonly=False)
    cmc_cost_function_min_months = fields.Integer(related="company_id.cmc_cost_function_min_months", readonly=False)
    cmc_cost_function_r2_threshold = fields.Float(related="company_id.cmc_cost_function_r2_threshold", readonly=False)
    cmc_figurative_in_responsibility = fields.Boolean(related="company_id.cmc_figurative_in_responsibility", readonly=False)
    cmc_closing_method = fields.Selection(related="company_id.cmc_closing_method", readonly=False, required=True)
    cmc_closing_tolerance = fields.Float(related="company_id.cmc_closing_tolerance", readonly=False)
