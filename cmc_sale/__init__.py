from . import models


def post_init_hook(env):
    # why: the revenue lines posted before the bridge get their sales channel
    env["account.move.line"]._cmc_fill_revenue_team()
