"""Replay the City's reviewed bid tables without changing award-level claims."""

from copy import deepcopy
import json

import pytest

from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.sources.summary_review import review_contracts
from toronto_bids.store import db


def _form(number, upload, sha256):
    return {
        "document_number": number,
        "url": "https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/" + upload,
        "sha256": sha256,
    }


def _contract(names, reference, statuses=None):
    return {
        "reference": reference,
        "declared_submissions": len(names),
        "bids": [
            {"supplier_name": name, "status": statuses[i] if statuses else "not_stated"}
            for i, name in enumerate(names)
        ],
        "awards": [{"supplier_name": names[0], "amount_raw": "$1.00"}],
    }


def test_one_whole_tender_table_preserves_four_lot_awards(conn):
    row = _form("5344643057", "nknfhQL-1N8doO6sw783PA",
                "c942b69c69362024dbbb71c9d0182138f080989601203972c2772c78ce059f87")
    contracts = [
        _contract(["Rafat General Contractor Inc.", "Defina Haulage Ltd."], f"26TR-OM-{district}-TS")
        for district in ("610-TEY", "640-SC", "620-EY", "630-NY")
    ]
    original = deepcopy(contracts)
    result = review_contracts(row, contracts)
    assert contracts == original
    assert result[:4] == [dict(c, bids=[], declared_submissions=None) for c in contracts]
    assert result[4]["reference"] == "Doc5344643057"
    assert result[4]["declared_submissions"] == 2
    bids = result[4]["bids"]
    assert [b["amount_raw"] for b in bids] == ["$6,166,500.00", "$14,701,100.00"]
    assert all(b["price_header"] == "Bid Price (Excluding HST)" and b["amount_basis"] == "plus_HST" for b in bids)
    assert review_contracts(row, result) == result

    raw = json.dumps({"contracts": contracts})
    conn.execute("INSERT INTO background_pdf(url,kind,document_number,sha256) "
                 "VALUES (:url,'award_summary',:document_number,:sha256)", row)
    db.mark_extracted(conn, row["sha256"], EXTRACTOR_VERSION, raw)
    conn.execute("INSERT INTO bid (document_number, bidder_name_raw, source) "
                 "VALUES ('5344643057', 'Defina Haulage Ltd.', 'award_summary')")
    for _ in range(2):
        assert backfill_from_extraction(conn, "award_summary")["bids_written"] == 2
        stored = conn.execute("SELECT bidder_name_raw, bid_price_numeric, hst_basis FROM bid ORDER BY 1")
        assert list(map(tuple, stored)) == [
            ("Defina Haulage Ltd.", 14701100, "excluding"),
            ("Rafat General Contractor Inc.", 6166500, "excluding"),
        ]
        assert db.get_extraction(conn, row["sha256"], EXTRACTOR_VERSION) == raw

    contracts[1]["bids"][1]["supplier_name"] = "Different bidder"
    assert review_contracts(row, contracts) == contracts


def test_rfp_retains_four_initial_bid_prices_within_eight_listed_bidders():
    row = _form("4898583303", "FKPCFKSXFFcIS4k-Bflhlg",
                "6695ba50c58750e2e2060ee724694f3716eedc74c7153ca734dd69e05237b62f")
    names = [
        "COSAR GCPM", "Active Mechanical", "Index Construction", "The South-Central Inc",
        "Rutherford Contracting", "Canada Construction", "TransCanada Construction",
        "Kermodei Construction Company Ltd",
    ]
    statuses = ["compliant"] * 4 + ["disqualified"] * 3 + ["non_compliant"]
    contracts = []
    for i, suffix in enumerate(("153- Active Mechanical", "154-COSAR GCPM", "155- Index Construction", "156-South Central Inc")):
        contract = _contract(names, "24-PFR-" + suffix, statuses)
        selected = (1, 0, 2, 3)[i]
        amount = "$19,500,000.00" if i < 2 else "$4,875,000.00"
        contract["bids"][selected].update(amount_raw=amount, amount_basis="net_of_taxes")
        contract["awards"] = [{"supplier_name": names[selected], "amount_raw": amount}]
        contracts.append(contract)
    result = review_contracts(row, contracts)
    assert [c["awards"] for c in result[:4]] == [c["awards"] for c in contracts]
    bids = [b for c in result for b in c["bids"]]
    assert [b["supplier_name"] for b in bids] == names
    assert [b["status"] for b in bids] == statuses
    assert [b.get("amount_raw") for b in bids] == ["$19,500,000.00"] * 2 + ["$4,875,000.00"] * 2 + [None] * 4
    assert all(b["price_header"] == "Supplier Bid Price (Initial Value)" for b in bids[:4])
    assert all(b["amount_basis"] == "net_of_taxes" for b in bids[:4])
    assert review_contracts(row, result) == result
    contracts[0]["bids"][1]["amount_raw"] = "$9.00"
    assert review_contracts(row, contracts) == contracts


def test_no_bid_on_one_alternative_preserves_the_other_bid():
    row = _form("5593828804", "032Q7oJ7TOrgyQxQpN0C9Q",
                "d22ef7a2cb3a4524afe4e8533f2ed8c785c4dc886c5b5cb94128810ec4f616c0")
    names = ["Stormfisher Environmental Ltd.", "GFL Environmental Inc.", "Convertus Canada Ltd.",
             "Envest Corp./Seacliff Renewables LP"]
    contract = _contract(names, "Doc5593828804", ["compliant", "no_bid", "no_bid", "no_bid"])
    contract["bids"][0]["amount_raw"] = "$2,433,750.00"
    result = review_contracts(row, [contract])
    bids = result[0]["bids"]
    assert [b["status"] for b in bids] == ["compliant"] + ["not_stated"] * 3
    assert [b["amount_raw"] for b in bids] == ["$2,433,750.00", "$3,100,000.00", "$4,495,500.00", "$4,687,500.00"]
    assert [b["price_header"] for b in bids] == [
        f"Bid Price (Excluding HST) - Alternate Bid {n}" for n in (1, 2, 2, 2)
    ]
    assert all(b["amount_basis"] == "plus_HST" for b in bids)
    assert review_contracts(row, result) == result


def test_numbered_supplier_rows_match_the_initial_price_on_page_one():
    row = _form("5225334319", "5f-ziP9b9F-9mHmgEw1WrA",
                "00c7929c2748fc4fbf044eca30ccfa942d1bd48dc633cd9ed23760336963c922")
    names = [
        "Active Risk Management Solutions and Services LLC-FZ", "AMPCUS CYBER INC.", "BELL CANADA",
        "CONTROL GAP", "KERSON WALLAW CONSULTING FIRM INC", "MNP DIGITAL INC",
        "ONLINE ENTERPRISES, INC. DBA ONLINE BUSINESS SYSTEMS", "RICHTER ADVISORY GROUP INC",
        "TELUS COMMUNICATIONS INC.",
    ]
    contract = _contract([f"{i}.{name}" for i, name in enumerate(names, 1)], "Doc5225334319")
    contract["bids"][6]["status"] = "compliant"
    result = review_contracts(row, [contract])
    bids = result[0]["bids"]
    assert [b["supplier_name"] for b in bids] == names
    assert [(b["supplier_name"], b["amount_raw"]) for b in bids if b.get("amount_raw")] == [
        (names[6], "$120,280.00")
    ]
    assert bids[6]["price_header"] == "Supplier Bid Price (Initial Value)"
    assert bids[6]["amount_basis"] == "net_of_taxes"
    assert review_contracts(row, result) == result
    contract["bids"][6]["supplier_name"] = "7.Different bidder"
    assert review_contracts(row, [contract]) == [contract]


@pytest.mark.parametrize(("row", "reference", "name", "amount"), [
    (_form("5388672059", "724IhaE7imnBuFfKkfte-w",
           "acd8ab46a2307507bbfe35d36c0c7a3bda9d310d023d2c4d176e092281527e30"),
     "Doc5388672059", "Denys Petika Management, Administration, Consulting Inc. (Denys Petika)", "$40,336,703.70"),
    (_form("5646005967", "prrea2Hmw_tOUy9es5b-yg",
           "f9a569b5237eade82035db14baf82dd5697543a279bf5b3dffa67b1274429f73"),
     "26TW-CPI-09PCU", "Hi-Bims Civil and Industrial Engineering Company Limited", "$102,763,000.00"),
])
def test_non_compliant_bid_has_a_printed_price_only_on_the_reviewed_form(row, reference, name, amount):
    contract = _contract([f"Supplier {i}" for i in range(7)] + [name], reference,
                         ["compliant"] * 7 + ["non_compliant"])
    for field in ("url", "sha256", "document_number"):
        assert review_contracts({**row, field: "different"}, [contract]) == [contract]
    other = dict(contract, reference="26TW-CPI-10PCU")
    assert review_contracts(row, [other]) == [other]
    result = review_contracts(row, [contract])[0]
    assert result["bids"][:7] == contract["bids"][:7]
    assert result["bids"][-1] == {
        "supplier_name": name, "status": "non_compliant", "amount_raw": amount,
        "amount_basis": "plus_HST", "price_header": "Bid Price (Excluding HST)",
    }
    contract["bids"][-1]["amount_raw"] = "$172,582,000.00"
    assert review_contracts(row, [contract]) == [contract]
