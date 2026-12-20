from odoo import models


class CmcCenterCostReport(models.Model):
    _inherit = "cmc.center.cost.report"

    # why: the SQL view is compiled in init(), which runs only for the models of the module being loaded.
    # Taking part in the model makes it rebuild once the cost base override of this module is in the registry.
