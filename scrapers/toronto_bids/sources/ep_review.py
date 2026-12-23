"""Exhibition Place decisions, submitted prices and the cancelled 2020 feeder tender."""

from functools import partial
from importlib import resources
from pathlib import Path
import tomllib

from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.models import AgencyBid, AgencySolicitation, BackgroundPdf
from toronto_bids.sources.reviewed import import_agency_rows, remove_orphan, retire_empty_meetings, verify_pdf

_BUYER = "exhibition-place"
_ITEM = "https://secure.toronto.ca/council/agenda-item.do?item="


def _report(doc, digest, item, date):
    url = f"https://www.toronto.ca/legdocs/mmis/{item[:4]}/ep/bgrd/backgroundfile-{doc}.pdf"
    return url, digest, item, date


REPORTS = {
    131392: _report(131392, "6083e99e51aee8198d0b21d00725e24a27eeb6a1e0cb00cff24e9f12c52ce038",
                    "2019.EP2.10", "2019-04-10"),
    139154: _report(139154, "868018af806d8e6816118a6f08a93c26a6f7e3f8d7501d13a240b0a453b3343d",
                    "2019.EP7.5", "2019-10-24"),
    157467: _report(157467, "363fdf60eced3f78ae72cc1103906ce7e275b43e92ca1a3e1fdd8f2ec12c05fc",
                    "2020.EP14.4", "2020-10-26"),
    # The report gives the April 14 delegated approval. The Board concurred June 16.
    167548: _report(167548, "035b9d923799294e0da4cb75cd9bc69f044220b6a64ca0c3387a5395d85246eb",
                    "2021.EP18.8", "2021-04-14"),
    172085: _report(172085, "c359dbfc9f450ecc9c8cf875669b2b2ca3e938358b68cdbcd0be39fcc0724bb4",
                    "2021.EP20.2", "2021-10-29"),
    248282: _report(248282, "8ee69c0bde3c2592cc20433783a0a74f3c1e7fedd39cca89af3e83131002ff7e",
                    "2024.EP11.7", "2024-09-13"),
    258335: _report(258335, "7e2946ed0e11dfb76916f85dfb080d915c040acb5d50042d9bd5c476aef95178",
                    "2025.EP18.12", "2025-09-22"),
}
_REVIEWS = tomllib.loads(
    resources.files("toronto_bids.data").joinpath("ep_decisions.toml").read_text(encoding="utf-8")
)
_LEGACY = _REVIEWS.pop("legacy")
for _n, _review in _REVIEWS.items():
    REPORTS[int(_n)] = _report(int(_n), _review["sha256"], _review["item"],
                               _review["date"].isoformat() if "date" in _review else None)
_KEYS = {value[:2]: doc for doc, value in REPORTS.items()}
_TENDERS = {
    139154: "EXP-19-085-98514", 157467: "EP101-2020", 167548: "EP101-2021", 172085: "EP102-2021",
}


def _housekeeping(doc, contract, available):
    # The amended decision names three providers sharing one annual budget.
    # The first staff report has the full bidder names. The supplement gives
    # the failed fair-wage check and repeats all four submissions.
    bidders = contract.get("bids", [])
    expected = ["Eco Living Cleaners", "GDI", "Kleenway", "Impact Cleaning Services"]
    if doc == 131329:
        expected[1:3] = ["GDI Services (Canada) LP", "Kleenway Services Inc."]
    if [b.get("supplier_name") for b in bidders] != expected or any(b.get("amount_raw") for b in bidders):
        raise RuntimeError("Reviewed housekeeping submissions changed for 2019.EP2.15")
    if doc == 131816 and available(*REPORTS[131329][:2], bids=True):
        return []
    if doc == 131816 or available(*REPORTS[131816][:2], bids=True, combined_with=REPORTS[131329][0]):
        bidders[0]["status"] = "non_compliant"
        for bidder in bidders[1:]:
            bidder["status"] = "compliant"
    contract["reference"] = "2019.EP2.15"
    contract["awards"] = [{"supplier_name": name} for name, _ in _REVIEWS["131816"]["awards"]]
    return [contract]


def _separate_prices(doc, evidence, bids):
    # The secondary column applies to specific bidders. A blank cell, including
    # a disqualification without a published price, creates no new observation.
    pairs = evidence["price_pairs"]
    claims = [[b.get("supplier_name"), b.get("amount_raw") or "", b.get("status")] for b in bids]
    if claims != [row[:3] for row in pairs]:
        raise RuntimeError(f"Reviewed Exhibition Place price table changed for {evidence['item']}")
    additional = []
    for bid, (name, base, status, price) in zip(bids, pairs, strict=True):
        if base:
            bid["lot"] = evidence.get("base_lot", "Base bid")
        if price:
            additional.append(dict(
                supplier_name=name, amount_raw=price, amount_basis="plus_HST", status=status,
                price_header=evidence["additional_header"], lot=evidence["additional_lot"],
                result_stage="Base bid (Phase 2)" if doc == 254716 else "Additional price",
            ))
    bids.extend(additional)


def _submissions(doc, evidence, bids):
    if "no_bids" in evidence:
        if [b.get("supplier_name") for b in bids] != evidence["proponents"] or any(b.get("amount_raw") for b in bids):
            raise RuntimeError(f"Reviewed Exhibition Place proponents changed for {evidence['item']}")
        bids.extend({"supplier_name": name, "status": "no_bid"} for name in evidence["no_bids"])
    if "submission" in evidence:
        # Prefer the price received over later adjustments, a negotiated sum,
        # a projected expenditure, or an award amount alone.
        name, old, new = evidence["submission"]
        matches = [b for b in bids if b.get("supplier_name") == name]
        if (len(matches) != 1 or matches[0].get("amount_raw") != (old or None)
                or ("submission_status" in evidence and matches[0].get("status") != evidence["submission_status"])):
            raise RuntimeError(f"Reviewed Exhibition Place submission changed for {evidence['item']}")
        matches[0].update(amount_raw=new or None, amount_basis=None, price_header=None)
    for bid in bids:
        if bid.get("amount_raw") and "header" in evidence:
            bid.update(amount_basis="plus_HST", price_header=evidence["header"])
        if doc == 254716:
            bid["result_stage"] = "Base bid (Phase 1)"
        elif doc == 287887 and bid.get("supplier_name") in (
            "360 Advanced Security Corporation", "CMS Electrical Group"
        ):
            bid["result_stage"] = "Adjusted base bid"
    if "price_pairs" in evidence:
        _separate_prices(doc, evidence, bids)


def _review_decision(doc, contracts, available):
    evidence = _REVIEWS[str(doc)]
    _, _, item, date = REPORTS[doc]
    if "exclude" in evidence:
        claims = [[c.get("reference") or "", a.get("supplier_name")]
                  for c in contracts for a in c.get("awards", [])]
        if claims != evidence["observations"] or any(c.get("bids") for c in contracts):
            raise RuntimeError(f"Reviewed Exhibition Place disclosure changed for {item}")
        return []

    if len(contracts) != 1:
        raise RuntimeError(f"Ambiguous Exhibition Place decision for {item}")
    contract = contracts[0]
    claims = [[a.get("supplier_name"), a.get("amount_raw") or ""] for a in contract.get("awards", [])]
    if claims != evidence["awards"] or contract.get("reference") != evidence.get("ref"):
        raise RuntimeError(f"Reviewed Exhibition Place award changed for {item}")
    bids = contract.get("bids", [])
    if "corroborates" in evidence:
        if bids and (doc != 226475 or len(bids) != 1 or bids[0].get("supplier_name") != "Optimus SBR"
                     or bids[0].get("amount_raw")):
            raise RuntimeError(f"Additional Exhibition Place submissions in {item}")
        original = evidence["corroborates"]
        claim, = _REVIEWS[str(original)]["awards"]
        return [] if available(*REPORTS[original][:2], award=claim) else contracts

    if date or "council" in evidence:
        contract["award_report_url"] = _ITEM + evidence.get("council", item)
    # A report date, tender deadline or multi-day Council session alone does
    # not identify an exact decision date.
    contract.update(decision_date=date, award_date=None)
    if doc in (131329, 131816):
        return _housekeeping(doc, contract, available)
    if doc in (165301, 165305):
        # Both reports print EPRFQ 2021-36024. These are different purchases.
        contract["reference"] = item
    if doc == 258607:
        # Ainsworth and Trade Electrical are listed only as site visitors.
        attendees = ["ShowTech Power and Lighting", "Ainsworth Inc.", "Trade Electrical Contractors"]
        if [b.get("supplier_name") for b in bids] != attendees or any(b.get("amount_raw") for b in bids):
            raise RuntimeError("Reviewed ShowTech site attendance changed for 2025.EP18.10")
        contract["bids"] = bids[:1]
    if doc == 291415:
        # The posted agenda gives three quotations and a recommendation only.
        contract["reference"] = item
        contract["awards"] = []
    if doc == 137219:
        # The proposal gives a fee. The Board's covering report confirms
        # retention of the consultant and the work, with no final fee.
        contract["award_report_url"] = "https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-137218.pdf"
        contract["awards"][0]["amount_raw"] = None
    if "qualified_amount" in evidence:
        contract["awards"][0]["amount_raw"] = evidence["qualified_amount"]
    if "award_lots" in evidence:
        for award, lot in zip(contract["awards"], evidence["award_lots"], strict=True):
            award["lot"] = lot
    _submissions(doc, evidence, contract.get("bids", []))
    return contracts


def _walkway(contracts):
    # Page 6 reports two applications and one pass. Only the firm invited
    # to tender is named. Its October price belongs to the later stage.
    if len(contracts) != 2:
        raise RuntimeError("Expected tender and consultancy amendment for 2019.EP7.5")
    tender, amendment = contracts
    name = "EllisDon Civil Limited"
    # Check both entries before modifying either. A partial extraction would
    # otherwise retire the separate NORR amendment during the same rebuild.
    expected = {
        "reference": _TENDERS[139154], "solicitation_type": "RFT",
        "title": "Construction of the Beanfield Centre Elevated Pedestrian Walkway connecting Beanfield Centre and Hotel X",
        "stage": "prequalification_then_tender", "prequalified": [], "invited_to_tender": [name],
        "documents_taken": 7, "declared_submissions": 2, "declared_compliant": 1, "closed_date": "2019-10-15",
        "bids": [dict(supplier_name=name, amount_raw="$4,365,534", amount_basis="net_of_taxes",
                      status="compliant", rank=1)],
        "awards": [dict(supplier_name=name, amount_raw="$4,365,534.00", amount_basis="net_of_taxes",
                        value_confidential=False, contingency_raw=None)],
    }
    if (any(tender.get(key) != value for key, value in expected.items())
            or tender.get("posted_date") not in ("2019-08-21", "2019-09-16")):
        raise RuntimeError("Reviewed Exhibition Place tender changed for 2019.EP7.5")
    consultancy = {
        "reference": "unknown", "solicitation_type": "unknown", "stage": "single_stage",
        "title": ("Additional consultancy services for construction administration, project management "
                  "and construction of the Pedestrian Walkway Connection"),
        "prequalified": [], "invited_to_tender": [], "bids": [],
        "declared_submissions": None, "declared_compliant": None, "posted_date": None, "closed_date": None,
        "awards": [dict(supplier_name="NORR Architects & Engineers Limited", amount_raw="$161,150.00",
                        amount_basis="unknown", value_confidential=False, contingency_raw=None)],
    }
    if any(amendment.get(key) != value for key, value in consultancy.items()):
        raise RuntimeError("Reviewed Exhibition Place amendment changed for 2019.EP7.5")
    bids = tender["bids"]
    tender["posted_date"] = "2019-09-16"  # August 21 was prequalification.
    bids.append({
        "supplier_name": name, "amount_raw": None, "status": "not_stated",
        "lot": "Prequalification", "result_stage": "Prequalification passed",
    })


def review_contracts(row, contracts, *, available):
    if row["url"] == REPORTS[139154][0]:
        # A replacement extraction must not silently erase either stage.
        available(*REPORTS[139154][:2])
        _walkway(contracts)
    doc = _KEYS.get((row["url"], row["sha256"]))
    if doc is None:
        return contracts
    if str(doc) in _REVIEWS:
        return _review_decision(doc, contracts, available)
    if doc == 258335:
        # Negotiated billboard licence and its predecessor. The amount is revenue.
        return []
    _, _, item, date = REPORTS[doc]
    for index, contract in enumerate(contracts):
        awards = contract.get("awards", [])
        supplier = awards[0].get("supplier_name") if len(awards) == 1 else None
        if doc in _TENDERS and normalize_agency_reference(_BUYER, contract.get("reference")) == _TENDERS[doc]:
            for bid in contract.get("bids", []):
                if bid.get("amount_raw"):
                    bid["amount_basis"] = "plus_HST"
                    bid["price_header"] = "Tender Price Received" if doc in (139154, 157467) else "Bid Price Received"
        elif doc in (131392, 139154) and supplier == "NORR Architects & Engineers Limited":
            # The October decision explicitly amends the April agreement.
            contract["reference"] = REPORTS[131392][0]
            if doc == 139154 and awards[0].get("amount_raw") == "$161,150.00":
                awards[0]["amount_raw"] = "estimated cost of $161,150.00"
        elif doc == 172085 and supplier == "original consultant" and not contract.get("bids"):
            contracts[index] = {}
            continue
        elif doc == 248282 and supplier == "GES Canada Limited":
            contract["bids"] = [
                bid for bid in contract.get("bids", [])
                if bid.get("supplier_name") != "Not stated" or bid.get("amount_raw")
            ]
        else:
            continue
        contract.update(decision_date=date, award_report_url=_ITEM + item)
    return contracts


def _retire_reviewed_keys(conn, buyer_id):
    for key, (ref, title) in _LEGACY.items():
        # Generic labels such as "RFQ" also occur on unrelated projects.
        if conn.execute(
            """SELECT 1 FROM agency_solicitation WHERE buyer_id=? AND native_ref=? AND title=?
                 AND source='ep_board' AND status='awarded' AND posted_date IS NULL
                 AND closing_date IS NULL AND portal_url IS NULL""",
            (buyer_id, ref, title),
        ).fetchone():
            remove_orphan(conn, buyer_id, "ep_board", ref, *REPORTS[int(key)][:2])

    for key, report in _REVIEWS.items():
        doc = int(key)
        url, digest, item, _ = REPORTS[doc]
        if "exclude" in report:
            for ref, _ in report["observations"]:
                old = normalize_agency_reference(_BUYER, ref)
                for candidate in [old] if old else [url, item]:
                    remove_orphan(conn, buyer_id, "ep_board", candidate, url, digest)
        elif "corroborates" in report or doc in (131329, 131816):
            remove_orphan(conn, buyer_id, "ep_board", url, url, digest)
            if "corroborates" in report:
                remove_orphan(conn, buyer_id, "ep_board", item, url, digest)
        elif doc in (165301, 165305):
            remove_orphan(conn, buyer_id, "ep_board", report["ref"], url, digest)
        elif "old_title" in report:
            conn.execute(
                """UPDATE agency_solicitation AS s SET title=?
                   WHERE buyer_id=? AND source='ep_board' AND native_ref=? AND title=?
                     AND EXISTS (SELECT 1 FROM agency_award a JOIN background_pdf p ON p.url=a.staff_report_url
                                 WHERE a.buyer_id=s.buyer_id AND a.native_ref=s.native_ref AND a.source=s.source
                                   AND p.url=? AND p.sha256=? AND p.http_status IS NULL)""",
                (report["title"], buyer_id, normalize_agency_reference(_BUYER, report["ref"]),
                 report["old_title"], url, digest),
            )


def cleanup_solicitations(conn, buyer_id):
    retire_empty_meetings(conn, buyer_id, "ep_board", "EP")
    _retire_reviewed_keys(conn, buyer_id)
    url, digest, item, _ = REPORTS[291415]
    conn.execute(
        """UPDATE agency_solicitation AS s SET status=NULL
           WHERE buyer_id=? AND source='ep_board' AND native_ref=? AND status='awarded'
             AND EXISTS (SELECT 1 FROM agency_bid b JOIN background_pdf p ON p.url=b.report_url
                         WHERE b.buyer_id=s.buyer_id AND b.native_ref=s.native_ref AND b.source=s.source
                           AND p.url=? AND p.sha256=? AND p.http_status IS NULL)
             AND NOT EXISTS (SELECT 1 FROM agency_award a
                             WHERE a.buyer_id=s.buyer_id AND a.native_ref=s.native_ref)""",
        (buyer_id, item, url, digest),
    )
    for doc, suffix in ((139154, "#2"), (172085, "#2"), (258335, "#1"), (258335, "EXISTING AGREEMENT")):
        url, digest = REPORTS[doc][:2]
        ref = url + suffix if suffix.startswith("#") else suffix
        remove_orphan(conn, buyer_id, "ep_board", ref, url, digest)
    # Use the p. 1 heading for both the old clipped title and the cached summary.
    heading = "North Corridor, East and West Garage, and Loading Dock Ramps Retrofit at Enercare Centre"
    for doc, field, old, new in (
        (139154, "posted_date", "2019-08-21", "2019-09-16"),
        (172085, "title", "Executive Officer in approving the award of Contract No. 21-076-17697 (RFT No.", heading),
        (172085, "title", "Structural and electrical repairs/retrofits of the north corridor, east and west garage "
         "ramps, east loading dock ramps #1 and #20, and east pedestrian ramp at Enercare Centre", heading),
    ):
        conn.execute(
            f"""UPDATE agency_solicitation AS s SET {field}=?
                WHERE buyer_id=? AND source='ep_board' AND native_ref=? AND {field}=?
                  AND EXISTS (SELECT 1 FROM agency_bid b JOIN background_pdf p ON p.url=b.report_url
                              WHERE b.buyer_id=s.buyer_id AND b.native_ref=s.native_ref AND b.source=s.source
                                AND p.url=? AND p.sha256=? AND p.http_status IS NULL)""",
            (new, buyer_id, _TENDERS[doc], old, *REPORTS[doc][:2]),
        )


RESULTS_ROOT = "https://www.explace.on.ca/wp-content/uploads/2020/12/"
_TABULATION = "Results-for-EP-102-High-Voltage-Feeders-Replacement.pdf"
RESULT_FILES = {
    _TABULATION: "0bcbc4991e3ddf18674467725c66643935076110cf2cba95d82ae1a6e86a4dbe",
    "Addendum-No-6-EP102-2020-high-voltage-feeders.pdf":
        "cde2c243a7f8a2dde906720c5d97c25c11ff9d995088c21c497e4e98af7c10c3",
    "Cancellation-Tender-102-2020-High-Voltage-Feeders.pdf":
        "447ed24aa16b95e73c1aade8d32b245500efd32c2b6440cf13306c362bc6b1d6",
}


def import_results(conn, data_dir):
    """Record the publisher's three submitted prices with the cancellation and no award."""
    buyer = conn.execute("SELECT id FROM buyer WHERE slug=?", (_BUYER,)).fetchone()
    if not buyer:
        raise ValueError("The Exhibition Place buyer is missing")
    source, ref = "ep_results", "EP102-2020"
    documents = []
    for filename, digest in RESULT_FILES.items():
        path = Path(data_dir) / "agencies/ep" / (digest + ".pdf")
        verify_pdf(path, digest)
        url = RESULTS_ROOT + filename
        held = conn.execute(
            "SELECT kind, sha256, http_status FROM background_pdf WHERE url=?", (url,)
        ).fetchone()
        if not held:
            documents.append(BackgroundPdf(url, kind=source, sha256=digest, local_path=str(path)))
        elif tuple(held) != (source, digest, None):
            raise ValueError(f"Conflicting Exhibition Place evidence at {url}")
    solicitation = AgencySolicitation(
        buyer[0], ref, title="High Voltage Feeders Replacement at Exhibition Place",
        status="cancelled", closing_date="2020-04-01", source=source,
    )
    bids = [
        AgencyBid(buyer[0], ref, name, price, source=source, report_url=RESULTS_ROOT + _TABULATION,
                  price_header="Tendered Price", status="not_stated", result_stage="Tender submissions")
        for name, price in (("KPC Power Electrical Ltd.", "$1,945,874.00"),
                            ("Ainsworth Power Systems", "$1,726,244.00"),
                            ("W.S. Nicholls Construction Inc.", "$983,350.00"))
    ]
    return import_agency_rows(conn, buyer[0], documents,
                              {"agency_solicitation": [solicitation], "agency_bid": bids, "agency_award": []},
                              partial(normalize_agency_reference, _BUYER))
