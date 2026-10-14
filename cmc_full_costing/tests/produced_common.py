"""M53: the standard prime cost is a unit price x the produced quantity, so a run needs a produced measure."""


def produced_measure(env, products, day, company=None, quantity=1.0):
    """A statistical measure with `quantity` produced of each product on `day`; returns the driver."""
    company = company or env.company
    driver = env["cmc.cost.driver"].create({
        "name": "Produced (fixture)", "code": "FXPQ", "measure_kind": "statistical",
        "measure_type": "transaction", "company_id": company.id,
    })
    objects = env["cmc.cost.object"]._cmc_ensure_objects(products, company=company)
    env["cmc.measure.quantity"].create([
        {"driver_id": driver.id, "date": day, "company_id": company.id, "cost_object_id": obj.id, "quantity": quantity}
        for obj in objects
    ])
    return driver
