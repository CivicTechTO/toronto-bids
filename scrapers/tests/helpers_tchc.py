"""Fill the rest of a reviewed PAC schedule in tests for other purchases."""


def include_site_selections(contracts, doc):
    contracts.extend({} for _ in range(doc["count"] - len(contracts)))
    for slot, _, ref, kind, date, submitted, _, status, title, lines in doc["sites"]:
        awards = [dict(supplier_name=n, amount_raw=a, amount_basis="net_of_taxes", value_confidential=False) for n, a, _ in lines]
        contracts[slot - 1] = dict(
            reference=ref, solicitation_type=kind, stage="single_stage", title=title, decision_date=date,
            declared_submissions=submitted, bids=[dict(a, status=status) for a in awards], awards=awards,
        )
