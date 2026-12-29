from . import models


def post_init_hook(env):
    env["cmc.decision"]._cmc_assign_approvers()
