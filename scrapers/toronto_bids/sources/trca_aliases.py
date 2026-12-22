"""TRCA decisions that resolve an earlier heading or distinguish a separate call."""

from importlib import resources
import tomllib

from toronto_bids.extract import EXTRACTOR_VERSION, cached_contracts
from toronto_bids.models import AgencySolicitation
from toronto_bids.sources.reviewed import retire_empty_alias
from toronto_bids.store import db

_DATA = tomllib.loads(resources.files("toronto_bids.data").joinpath("trca_aliases.toml").read_text("utf-8"))
DOCUMENTS = {int(n): d for n, d in _DATA["documents"].items()}
CLAIMS = _DATA["claims"]
_INDEX = {(d["url"], d["sha256"]): n for n, d in DOCUMENTS.items()}
_SOURCE = "trca_board"


def _held(conn, number):
    doc = DOCUMENTS[number]
    return conn.execute(
        """SELECT p.url, p.sha256, e.result_json FROM background_pdf p
           LEFT JOIN extraction_cache e ON e.sha256=p.sha256 AND e.extractor_version=?
           WHERE p.url=? AND p.sha256=? AND p.kind='agency_board' AND p.http_status IS NULL""",
        (EXTRACTOR_VERSION, doc["url"], doc["sha256"]),
    ).fetchone()


def _claim(key, contracts):
    """Match the recorded call and supplier claims before replacing their interpretation."""
    expected = CLAIMS[key]
    index = expected["slot"] - 1
    if index >= len(contracts):
        return None
    contract = contracts[index]
    for field in ("reference", "title", "decision_date", "award_date", "posted_date", "closed_date"):
        if contract.get(field) != expected.get(field):
            return None
    if "declared_submissions" in expected and contract.get("declared_submissions") != expected["declared_submissions"]:
        return None
    source = CLAIMS[expected.get("repeated_table", key)]
    for role in ("bids", "awards"):
        observed = [[a["supplier_name"], a.get("amount_raw")] for a in contract.get(role, [])]
        if observed != [[a[0], a[1] if len(a) == 2 else None] for a in source.get(role, [])]:
            return None
    return contract


def _active(conn, key):
    row = _held(conn, CLAIMS[key]["document"])
    return row and row["result_json"] is not None and _claim(key, cached_contracts(row))


def _url(key):
    return DOCUMENTS[CLAIMS[key]["document"]]["url"]


def _prior_ref(key):
    return f"{_url(key)}#{CLAIMS[key]['slot']}"


def _pending(conn, key):
    """The URL awaits extraction and its last reviewed cache entry is still available."""
    doc = DOCUMENTS[CLAIMS[key]["document"]]
    row = conn.execute(
        """SELECT p.url, prior.result_json FROM background_pdf p
           JOIN extraction_cache prior ON prior.sha256=? AND prior.extractor_version=?
           WHERE p.url=? AND p.kind='agency_board' AND p.http_status IS NULL
             AND NOT EXISTS (SELECT 1 FROM extraction_cache current
                             WHERE current.sha256=p.sha256 AND current.extractor_version=?)""",
        (doc["sha256"], EXTRACTOR_VERSION, doc["url"], EXTRACTOR_VERSION),
    ).fetchone()
    return row and _claim(key, cached_contracts(row))


def _stored(conn, key, ref, role="awards"):
    """Check the exact retained role on this call, never a neighbour on the same agenda."""
    spec = CLAIMS[key]
    source = CLAIMS[spec.get("repeated_table", key)]
    if role == "awards":
        pooled = key in ("subscriptions", "fence")
        expected = {(a[0], None if pooled or len(a) == 1 else a[1]) for a in source[role]}
        rows = conn.execute(
            """SELECT supplier_name_raw, award_amount FROM agency_award
               WHERE buyer_id=(SELECT id FROM buyer WHERE slug='trca') AND source=? AND native_ref=?
                 AND report_url=? AND staff_report_url IS NULL AND award_date IS ?""",
            (_SOURCE, ref, _url(key), spec.get("decision_date")),
        )
    else:
        expected = ({(name, None) for name in source[role]} if role == "applications"
                    else {(b[0], b[1] if len(b) > 1 else None) for b in source[role]})
        rows = conn.execute(
            """SELECT bidder_name_raw, bid_price FROM agency_bid
               WHERE buyer_id=(SELECT id FROM buyer WHERE slug='trca') AND source=? AND native_ref=?
                 AND report_url=? AND (? != 'applications' OR result_stage='prequalification')""",
            (_SOURCE, ref, _url(key), role),
        )
    return expected <= set(map(tuple, rows))


def _available(conn, key, ref, role="awards"):
    return _active(conn, key) or (_pending(conn, key) and _stored(conn, key, ref, role))


def _truck_bids(conn, key, contract):
    # The committee voted on a recommendation. A134/25 is the Board award.
    contract["awards"] = []
    if key == "trucks_committee" or (key == "trucks_bundle" and _available(conn, "trucks", "10042722-01", "bids")):
        contract["bids"] = []
    else:
        for bid in contract["bids"]:
            bid.update(price_header="Fee (Plus HST)", amount_basis="plus_HST")
        contract["bids"][0]["status"] = "compliant"


def _trail(conn, key, contract, contracts):
    # The July posting was for qualification. Six firms received the November tender.
    contract["posted_date"] = "2020-11-25"
    for bid in contract["bids"]:
        bid.update(result_stage="tender", price_header="TOTAL TENDER AMOUNT (Plus HST)")
    if key == "trail_minutes":
        for role in ("bids", "awards"):
            if _available(conn, "trail", "10033680", role):
                contract[role] = []
        if _available(conn, "trail", _url("qualification"), "applications"):
            return
    if key == "trail" and _active(conn, "trail_minutes"):
        contract["title"] = CLAIMS["trail_minutes"]["title"]  # Retain the Section 5 qualifier.
    original = _active(conn, "qualification")
    if not original and _pending(conn, "qualification") and _stored(conn, key, _url("qualification"), "applications"):
        original = CLAIMS["qualification"]
    if original and contract.get("prequalified") == CLAIMS["trail"]["applications"]:
        contracts.append({
            "reference": _url("qualification"), "title": "RFPQ – " + original["title"],
            "posted_date": original["posted_date"], "closed_date": original["closed_date"],
            "bids": [{"supplier_name": name, "result_stage": "prequalification"}
                     for name in CLAIMS["trail"]["applications"]],
        })


def _roster(conn, key, contract):
    # One shared amount per table row. No supplier allocation is published.
    for award in contract["awards"]:
        award["amount_raw"] = None
    if key in ("it_2021", "it_2022"):
        if (_available(conn, "subscriptions", "10034756")
                or (_pending(conn, "subscriptions") and _stored(conn, "subscriptions", _prior_ref("subscriptions")))):
            contract["awards"] = []
        return
    if key == "fence":
        if not (_held(conn, 16646) or _held(conn, 16697)):
            return
        ref, checks = "10036565", ("fence_extension",)
    else:
        ref, checks = "10034756", ("it_extension", "it_motion", "it_2022")
    # A pending corroborating report can preserve an existing attribution.
    # It can never establish a new one or supply additional names or prices.
    if all(_active(conn, k) or (_pending(conn, k) and _stored(conn, key, ref)) for k in checks):
        contract["reference"] = ref


def review_contracts(row, contracts, conn):
    """Apply the reviewed evidence in place, leaving all unrelated list positions intact."""
    doc = _INDEX.get((row["url"], row["sha256"]))
    if not doc or not _held(conn, doc):
        return
    for key, spec in CLAIMS.items():
        if spec["document"] != doc or not (contract := _claim(key, contracts)):
            continue
        if key in ("trucks", "trucks_committee", "trucks_bundle"):
            _truck_bids(conn, key, contract)
        elif key in ("trail", "trail_minutes"):
            _trail(conn, key, contract, contracts)
        elif key == "trail_recap" and any(_available(conn, k, "10033680") for k in ("trail", "trail_minutes")):
            contract["awards"] = []
        elif key in ("subscriptions", "it_2021", "it_2022", "fence"):
            _roster(conn, key, contract)
        elif key == "unionville_minutes" and _available(conn, "unionville", _url("unionville")):
            contract["awards"] = []
        elif key == "support_minutes":
            for role in ("bids", "awards"):
                if _available(conn, "support", "10035248", role):
                    contract[role] = []
        elif key in ("support_2021", "support_2022") and any(
            _available(conn, k, "10035248") for k in ("support", "support_minutes")
        ):
            contract["awards"] = []


def _heading(conn, buyer_id, ref, title, closed=None):
    """Keep a documented call with no named facts. Do not update an existing heading."""
    existing = conn.execute(
        """SELECT source, title, closing_date FROM agency_solicitation
           WHERE buyer_id=? AND native_ref=?""", (buyer_id, ref)
    ).fetchone()
    if existing:
        return tuple(existing) == (_SOURCE, title, closed)
    db.upsert_row(conn, AgencySolicitation(
        buyer_id, ref, title=title, closing_date=closed, source=_SOURCE,
    ), overwrite=False)
    return True


def cleanup_solicitations(conn, buyer_id, rows):
    """Retire a reviewed heading only after checking its source and any replacement."""
    docs = {_INDEX.get((r["url"], r["sha256"])) for r in rows}
    active = {k for k, spec in CLAIMS.items() if spec["document"] in docs and _active(conn, k)}

    def retire(key, ref=None):
        if key in active:
            retire_empty_alias(conn, buyer_id, _SOURCE, ref or _prior_ref(key), CLAIMS[key]["title"])

    def awarded(key, ref):
        return key in active and _stored(conn, key, ref)

    # Recorded approvals to use Ontario arrangements incurred no direct cost.
    if {"propane", "propane_motion"} <= active:
        retire("propane_committee", "TENDER 15492")
        retire("propane_motion", "PROVINCE OF ONTARIO VOR TENDER 15492")
        if awarded("trucks_motion", "10042722-01"):
            # The former extractor carried the next item's truncated RFQ onto propane.
            retire_empty_alias(conn, buyer_id, _SOURCE, "10042722",
                               "ADOPTION OF PROVINCIAL VENDOR OF RECORD ARRANGEMENT TENDER 15492 "
                               "FOR SUPPLY AND DELIVERY OF BULK PROPANE RFP No. 10043769")
    if "fleet" in active:
        retire("fleet_motion", "20997")
    if active & {"trucks", "trucks_bundle", "trucks_committee"}:
        if not _held(conn, CLAIMS["trucks_motion"]["document"]):
            # An isolated staff report may be the only record left after a
            # prior replay. An empty award sweep preserves unrelated evidence.
            motion = CLAIMS["trucks_motion"]
            conn.execute(
                """DELETE FROM agency_award WHERE buyer_id=? AND source=? AND native_ref='10042722-01'
                   AND report_url=? AND staff_report_url IS NULL AND award_date=?
                   AND supplier_name_raw=? AND award_amount=?""",
                (buyer_id, _SOURCE, _url("trucks_motion"), motion["decision_date"], *motion["awards"][0]),
            )
        conn.execute(
            """UPDATE agency_solicitation SET status=NULL
               WHERE buyer_id=? AND source=? AND native_ref='10042722-01' AND title=?
                 AND status='awarded' AND portal_url IS NULL
                 AND NOT EXISTS (SELECT 1 FROM agency_award WHERE buyer_id=? AND native_ref='10042722-01')""",
            (buyer_id, _SOURCE, CLAIMS["trucks"]["title"], buyer_id),
        )

    if awarded("unionville", _url("unionville")):
        retire("unionville_minutes", "unknown")
        retire("unionville_minutes")
    if awarded("investment", _prior_ref("investment")):
        retire("investment", "not stated")
    if awarded("support", "10035248") or awarded("support_minutes", "10035248"):
        conn.execute(
            """UPDATE agency_solicitation SET title=? WHERE buyer_id=? AND source=? AND native_ref='10035248'
               AND title='MID HUMBER GAP MUNICIPAL CLASS ENVIRONMENTAL ASSESSMENT'
               AND posted_date='2020-12-14' AND closing_date='2021-01-22' AND portal_url IS NULL""",
            (CLAIMS["support"]["title"], buyer_id, _SOURCE),
        )
        retire("planning", "RFP")
        retire("support_2021")
        retire("support_2022")

    if {"water", "water_minutes"} <= active:
        # Delegated authority to tender, no evidence of release or award under this number.
        _heading(conn, buyer_id, "10034683", CLAIMS["water"]["title"])
    if "eoi" in active:
        spec = CLAIMS["eoi"]
        if _heading(conn, buyer_id, _prior_ref("eoi"),
                    spec["reference"] + " – " + spec["title"], spec["closed_date"]):
            retire("eoi", spec["reference"].upper())

    if active & {"trail", "trail_minutes"}:
        conn.execute(
            """UPDATE agency_solicitation SET posted_date='2020-11-25'
               WHERE buyer_id=? AND source=? AND native_ref='10033680' AND title IN (?, ?)
                 AND posted_date='2020-07-23' AND closing_date='2020-12-21' AND portal_url IS NULL""",
            (buyer_id, _SOURCE, CLAIMS["trail"]["title"], CLAIMS["trail_minutes"]["title"]),
        )
        if any(_stored(conn, k, _url("qualification"), "applications") for k in ("trail", "trail_minutes")):
            retire("qualification", "RFPQ")

    for key, extension, ref in (("subscriptions", "it_extension", "10034756"),
                                ("fence", "fence_extension", "10036565")):
        if extension in active and awarded(key, ref):
            conn.execute(
                """UPDATE agency_solicitation SET title=? WHERE buyer_id=? AND source=? AND native_ref=?
                   AND title=? AND posted_date IS NULL AND closing_date IS NULL AND portal_url IS NULL""",
                (CLAIMS[key]["title"], buyer_id, _SOURCE, ref, CLAIMS[extension]["title"]),
            )
            retire(key)
    if awarded("subscriptions", "10034756") or awarded("subscriptions", _prior_ref("subscriptions")):
        retire("it_2021")
        retire("it_2022")
