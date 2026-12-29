from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    # why: an update cannot change the model of an external ID; this one becomes a server action
    action = env.ref("cmc_stock.action_cmc_stock_consumption", raise_if_not_found=False)
    if action and action._name == "ir.actions.act_window":
        # the unlink takes the ir_model_data row with it
        action.unlink()
