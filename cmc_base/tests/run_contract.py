"""K2 / AD-125 - helper of the run output contract (not collected by the loader: the name is not ``test_*``).

Every CMC run declares as ``_cmc_output_fields`` the stored header fields its engine writes. A stored,
read-only, non-computed, non-related field that is neither an input, nor editable when done, nor a declared
output is a header total that a client could still write over RPC on a draft run (AD-125).

Usage, one test per module that owns runs::

    self.assertEqual(undeclared_run_outputs(self.env, "cmc_xxx"), [])
"""

# log columns and the lifecycle state are never outputs of an engine
_IGNORED_FIELDS = frozenset({"id", "state", "create_uid", "create_date", "write_uid", "write_date"})


def _run_models(env):
    """Concrete models inheriting cmc.run.mixin, directly or through another mixin (scenario mixin included)."""
    mixin_class = type(env["cmc.run.mixin"])
    for name in sorted(env.registry):
        model = env[name]
        if model._abstract or name == "cmc.run.mixin":
            continue
        if issubclass(type(model), mixin_class):
            yield model


def undeclared_run_outputs(env, module):
    """``["model.field", ...]``: stored read-only engine fields of `module` missing from the run declarations.

    Checked fields: ``field._module == module``, ``store`` and ``readonly``, neither ``related`` nor
    ``compute``, absent from ``_cmc_input_fields``, ``_cmc_editable_when_done``, ``_cmc_output_fields`` (and
    ``_cmc_result_fields``), other than ``state``, ``id`` and the log columns."""
    missing = []
    for model in _run_models(env):
        # why the result One2many too: write() of the mixin already refuses them like the outputs
        declared = (
            set(model._cmc_extended("_cmc_input_fields")) | set(model._cmc_extended("_cmc_editable_when_done"))
            | set(model._cmc_extended("_cmc_output_fields")) | set(model._cmc_result_fields)
        )
        for fname, field in model._fields.items():
            if (
                field._module != module
                or not field.store
                or not field.readonly
                or field.related
                or field.compute
                or fname in _IGNORED_FIELDS
                or fname in declared
            ):
                continue
            missing.append(f"{model._name}.{fname}")
    return sorted(missing)
