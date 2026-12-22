"""Apply verified bid tables to City backfills, leaving cached claims intact."""

from toronto_bids.sources.award_summary import _UPLOAD

_FORMS = {
    "5344643057": ("nknfhQL-1N8doO6sw783PA", "c942b69c69362024dbbb71c9d0182138f080989601203972c2772c78ce059f87"),
    "4898583303": ("FKPCFKSXFFcIS4k-Bflhlg", "6695ba50c58750e2e2060ee724694f3716eedc74c7153ca734dd69e05237b62f"),
    "5593828804": ("032Q7oJ7TOrgyQxQpN0C9Q", "d22ef7a2cb3a4524afe4e8533f2ed8c785c4dc886c5b5cb94128810ec4f616c0"),
    "5225334319": ("5f-ziP9b9F-9mHmgEw1WrA", "00c7929c2748fc4fbf044eca30ccfa942d1bd48dc633cd9ed23760336963c922"),
    "5388672059": ("724IhaE7imnBuFfKkfte-w", "acd8ab46a2307507bbfe35d36c0c7a3bda9d310d023d2c4d176e092281527e30"),
    "5646005967": ("prrea2Hmw_tOUy9es5b-yg", "f9a569b5237eade82035db14baf82dd5697543a279bf5b3dffa67b1274429f73"),
}
_INITIAL_PRICE = "Supplier Bid Price (Initial Value)"

# Page 2, row 8, marked non-compliant on both forms. Another upload for
# Doc5646005967 has a distinct price for the same supplier on 26TW-CPI-10PCU.
_EIGHTH_BIDS = {
    "5388672059": ("Doc5388672059", "Denys Petika Management, Administration, Consulting Inc. (Denys Petika)", "$40,336,703.70"),
    "5646005967": ("26TW-CPI-09PCU", "Hi-Bims Civil and Industrial Engineering Company Limited", "$102,763,000.00"),
}


def _priced(bid, amount, suffix=""):
    return dict(bid, amount_raw=amount, amount_basis="plus_HST", price_header="Bid Price (Excluding HST)" + suffix)


def _whole_tender(number, contracts):
    # Four district awards share a single bid table (p. 3). The RFP lists
    # eight bidders (p. 2) with four initial bid prices in section 2 (p. 1).
    if len(contracts) != 4:
        return contracts
    if number == "5344643057":
        names = ["Rafat General Contractor Inc.", "Defina Haulage Ltd."]
        expected = [{}] * 4
    else:
        names = [
            "COSAR GCPM", "Active Mechanical", "Index Construction", "The South-Central Inc",
            "Rutherford Contracting", "Canada Construction", "TransCanada Construction",
            "Kermodei Construction Company Ltd",
        ]
        expected = [
            {"Active Mechanical": "$19,500,000.00"},
            {"COSAR GCPM": "$19,500,000.00"},
            {"Index Construction": "$4,875,000.00"},
            {"The South-Central Inc": "$4,875,000.00"},
        ]

    bids = contracts[0].get("bids", [])
    statuses = [b.get("status") for b in bids]
    priced = {}
    for contract, prices in zip(contracts, expected):
        table = contract.get("bids", [])
        if (contract.get("declared_submissions") != len(names)
                or [b.get("supplier_name") for b in table] != names
                or [b.get("status") for b in table] != statuses
                or any(b.get("amount_raw") != prices.get(b["supplier_name"]) for b in table)):
            return contracts
        for bid in table:
            if bid.get("amount_raw"):
                priced[bid["supplier_name"]] = dict(bid, price_header=_INITIAL_PRICE)

    if number == "5344643057":
        bids = [_priced(bids[0], "$6,166,500.00"), _priced(bids[1], "$14,701,100.00")]
    else:
        bids = [priced.get(b["supplier_name"], b) for b in bids]
    lots = [dict(c, bids=[], declared_submissions=None) for c in contracts]
    return lots + [{"reference": "Doc" + number, "declared_submissions": len(bids), "bids": bids}]


def reviewed_contracts(row):
    """Read the original cache, then apply City corrections only to the in-memory copy."""
    from toronto_bids.extract import cached_contracts
    from toronto_bids.sources.award_summary import review_unnamed_bids

    contracts = cached_contracts(row)
    review_unnamed_bids(row, contracts)
    return review_contracts(row, contracts)


def review_contracts(row, contracts):
    """Require the exact reviewed upload and original bid claims before amending a table."""
    number = row["document_number"]
    form = _FORMS.get(number)
    if not form or row["url"] != _UPLOAD + form[0] or row["sha256"] != form[1]:
        return contracts
    if number in ("5344643057", "4898583303"):
        return _whole_tender(number, contracts)
    if len(contracts) != 1:
        return contracts
    contract = contracts[0]
    bids = contract.get("bids", [])
    if contract.get("declared_submissions") != len(bids):
        return contracts
    if number in _EIGHTH_BIDS:
        ref, name, amount = _EIGHTH_BIDS[number]
        if (contract.get("reference") != ref or len(bids) != 8 or bids[-1].get("supplier_name") != name
                or bids[-1].get("status") != "non_compliant" or bids[-1].get("amount_raw") is not None):
            return contracts
        return [dict(contract, bids=[*bids[:-1], _priced(bids[-1], amount)])]

    if contract.get("reference") != "Doc" + number:
        return contracts
    if number == "5225334319":
        # Page 2 prefixes every name with its row number. Sections 2 and 3
        # on page 1 agree on the initial price for the supplier in row 7.
        if (len(bids) != 9 or bids[6].get("status") != "compliant"
                or bids[6].get("supplier_name") != "7.ONLINE ENTERPRISES, INC. DBA ONLINE BUSINESS SYSTEMS"
                or any(b.get("amount_raw") is not None or not b["supplier_name"].startswith(f"{i}.")
                       for i, b in enumerate(bids, 1))):
            return contracts
        named = [dict(b, supplier_name=b["supplier_name"].split(".", 1)[1]) for b in bids]
        named[6].update(amount_raw="$120,280.00", amount_basis="net_of_taxes", price_header=_INITIAL_PRICE)
        return [dict(contract, bids=named)]

    # Doc5593828804, p. 2. Each "No Bid" is for the other alternative.
    names = ["Stormfisher Environmental Ltd.", "GFL Environmental Inc.", "Convertus Canada Ltd.",
             "Envest Corp./Seacliff Renewables LP"]
    amounts = ["$2,433,750.00", "$3,100,000.00", "$4,495,500.00", "$4,687,500.00"]
    if ([b.get("supplier_name") for b in bids] != names
            or [b.get("amount_raw") for b in bids] != [amounts[0], None, None, None]
            or [b.get("status") for b in bids] != ["compliant", "no_bid", "no_bid", "no_bid"]):
        return contracts
    priced = [_priced(bids[0], amounts[0], " - Alternate Bid 1")]
    priced.extend(_priced(dict(b, status="not_stated"), amount, " - Alternate Bid 2")
                  for b, amount in zip(bids[1:], amounts[1:]))
    return [dict(contract, bids=priced)]
