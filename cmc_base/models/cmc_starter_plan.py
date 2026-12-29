from odoo.tools.translate import LazyTranslate

_lt = LazyTranslate(__name__)

# (code, name, economic class, default imputation, default traceability): the starter plan of FS-0101 §6 (DL-043)
STARTER_PLAN = (
    ("N.MAT.01", _lt("Direct raw materials"), "materials", "direct", "special"),
    ("N.MAT.02", _lt("Indirect raw materials"), "materials", "indirect", "common"),
    ("N.MAT.03", _lt("Consumables"), "materials", "indirect", "common"),
    ("N.MAT.04", _lt("Goods and packaging"), "materials", "indirect", "common"),
    ("N.PER.01", _lt("Direct personnel"), "personnel", "direct", "special"),
    ("N.PER.02", _lt("Indirect personnel"), "personnel", "indirect", "common"),
    ("N.PER.03", _lt("Administrative and sales personnel"), "personnel", "indirect", "common"),
    ("N.SER.01", _lt("External processing"), "services", "direct", "special"),
    ("N.SER.02", _lt("Energy and utilities"), "services", "indirect", "common"),
    ("N.SER.03", _lt("Maintenance"), "services", "indirect", "common"),
    ("N.SER.04", _lt("Transport and logistics"), "services", "indirect", "common"),
    ("N.SER.05", _lt("Consulting and professional services"), "services", "indirect", "common"),
    ("N.SER.06", _lt("Commissions and marketing"), "services", "indirect", "special"),
    ("N.GOD.01", _lt("Rents"), "third_party_assets", "indirect", "common"),
    ("N.GOD.02", _lt("Rentals and leasing"), "third_party_assets", "indirect", "common"),
    ("N.AMM.01", _lt("Depreciation of tangible assets"), "depreciation", "indirect", "common"),
    ("N.AMM.02", _lt("Amortization of intangible assets"), "depreciation", "indirect", "common"),
    ("N.ONE.01", _lt("Other operating charges"), "other_charges", "indirect", "common"),
    ("N.ONE.02", _lt("Indirect taxes and duties"), "other_charges", "indirect", "common"),
    ("N.ONE.03", _lt("Provisions"), "other_charges", "indirect", "common"),
    ("N.FIG.01", _lt("Interest on own capital"), "figurative", "indirect", "common"),
    ("N.FIG.02", _lt("Figurative rent"), "figurative", "indirect", "common"),
    ("N.FIG.03", _lt("Figurative owner compensation"), "figurative", "indirect", "common"),
    ("N.RIC.01", _lt("Core revenue"), "core_revenue", "indirect", "common"),
    ("N.RIC.02", _lt("Ancillary revenue"), "core_revenue", "indirect", "common"),
    ("N.RIC.03", _lt("Other revenue and income"), "other_revenue", "indirect", "common"),
)

# (nature code, behavior, driver code): the default behaviors of FS-0102 §6; the two drivers come with cmc_mrp
STARTER_BEHAVIORS = (
    ("N.MAT.01", "variable", "MRP_PRODUCED_QTY"),
    ("N.GOD.01", "fixed", None),
    ("N.SER.02", "semi_variable", "MRP_MACHINE_HOURS"),
)
