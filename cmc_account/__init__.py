from . import models
from . import wizard


def post_init_hook(env):
    # why: the posted lines that predate the module get their control month (DL-067)
    env["account.move.line"]._cmc_fill_home_months()
    env["cmc.gl.month.balance"]._cmc_photograph_closed_months()
