"""Independent decisions, delegated authority and submitted prices in current TTC records."""

import json
from importlib import resources
import tomllib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import AgencyAward, AgencySolicitation, BackgroundPdf
from toronto_bids.store import db


_DOCS = {int(n): v for n, v in tomllib.loads(
    resources.files("toronto_bids.data").joinpath("ttc_tmmis_review.toml").read_text("utf-8")
).items()}


def _cache(conn, doc, *, digest=None, change=None):
    data = _DOCS[doc]
    url = data["url"]
    digest = digest or data["sha256"]
    contracts = [
        {"title": f"{doc} item {index}", "reference": ref or None, "awards": [
            {"supplier_name": name, "amount_raw": price or None, "value_confidential": data.get("confidential", False)}
            for slot, name, price in data["awards"] if slot == index
        ]}
        for index, ref in enumerate(data["references"], 1)
    ]
    contracts[0]["bids"] = [
        {"supplier_name": name, "amount_raw": price or None, "status": status,
         "amount_basis": "including_HST" if price else None}
        for name, price, status in data.get("bids", [])
    ]
    if change:
        change(contracts)
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    return url


def _replay(conn):
    return backfill_from_extraction(conn, "ttc_tmmis")


def _get(conn, table):
    return [tuple(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY 1")]


def test_ttc_approved_limits_and_negotiations_are_not_bid_prices(conn):
    seed_buyers(conn)
    for doc in (253276, 253278, 254393, 254395, 254414, 285843):
        _cache(conn, doc)
    raw = _get(conn, "extraction_cache")
    for _ in range(2):
        _replay(conn)
        rows = list(conn.execute("SELECT * FROM agency_bid"))
        assert len(rows) == 28
        assert all(r["bid_price"] is None and r["hst_basis"] is None for r in rows)
        bids = {r["bidder_name_raw"]: r for r in rows}
        assert bids["Petro-Canada Lubricants Inc."]["status"] == "compliant"
        assert bids["Univar Solutions Canada"]["status"] == "non_compliant"
        assert bids["Birlasoft"]["result_stage"].startswith("Stage II ")
        assert bids["Infosys Public Services"]["result_stage"].startswith("Stage IV ")
        assert bids["Kenaidan Murphy Joint Venture (KMJV)"]["status"] == "compliant"
        assert bids["Overland Custom Coach (2007) Inc. / Woodall Nicholson Group (Overland)"]["status"] == "withdrawn"
        assert bids["Damera Bus Sales Canada Corp (Damera)"]["result_stage"].startswith("Stage 3 ")
        assert bids["Left Turn Advancement (LTA)."]["status"] == "not_stated"
        awards = list(conn.execute("SELECT * FROM agency_award"))
        assert len(awards) == 9
        assert all(a["staff_report_url"] and a["report_url"].startswith("https://secure.toronto.ca/") for a in awards)
        assert {a["award_amount_numeric"] for a in awards if a["report_url"].endswith(("TTC3.17", "TTC3.18"))} == {
            4135195, 116166, 234166, 2657000,
        }
    assert _get(conn, "extraction_cache") == raw


def test_ttc_distinguishes_advertising_stages_and_revokes_prior_award_status(conn):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    url = _cache(conn, 260684)
    db.upsert_row(conn, AgencySolicitation(buyer, "R01AD25638", status="awarded", source="ttc_tmmis_board"),
                  overwrite=False)
    db.upsert_row(conn, AgencyAward(buyer, "R01AD25638", "adtrackmedia Canada LP",
                                   report_url=url, source="ttc_tmmis_board"), overwrite=False)
    for _ in range(2):
        _replay(conn)
        assert not _get(conn, "agency_award")
        assert dict(conn.execute("SELECT native_ref,status FROM agency_solicitation")) == {
            "R01AD25638": None, "R01AD22728": None,
        }
        assert set(map(tuple, conn.execute(
            "SELECT native_ref,bidder_name_raw,result_stage FROM agency_bid"
        ))) == {
            ("R01AD22728", "Pattison", "Request for information"),
            ("R01AD22728", "adtrackmedia", "Request for information"),
            ("R01AD25638", "adtrackmedia Canada LP", "Advance contract award notice"),
        }


def test_ttc_budget_and_unnamed_allowances_do_not_become_supplier_awards(conn):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    budget = _cache(conn, 257222)
    clothing = _cache(conn, 258222)
    for ref, title in [(budget, "257222 item 1"), (clothing + "#5", "258222 item 5"),
                       (clothing + "#6", "Manually corrected")]:
        db.upsert_row(conn, AgencySolicitation(buyer, ref, title, status="awarded", source="ttc_tmmis_board"),
                      overwrite=False)
    _replay(conn)
    refs = {r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")}
    assert budget not in refs and clothing + "#5" not in refs and clothing + "#6" in refs
    awards = list(conn.execute("SELECT * FROM agency_award"))
    assert len(awards) == 4 and all(a["award_date"] == "2025-09-10" for a in awards)
    assert {a["award_amount_numeric"] for a in awards} == {1345000, 9978000, 228000, 4854000}
    assert {a["supplier_name_raw"] for a in awards} == {"The Uniform Experts", "Mark’s Work Warehouse"}


@pytest.mark.parametrize("full", [False, True])
def test_ttc_repeated_awards_keep_the_original_decision_and_bids(conn, full):
    seed_buyers(conn)
    for doc in (254422, 264670, 253379, 254430, 256387, 287280):
        _cache(conn, doc)
    if full:
        for doc in (252205, 252232, 257192, 253278):
            _cache(conn, doc)
    for _ in range(2):
        _replay(conn)
        for ref, name, date, amount in (
            ("GR1-59", "Maystar General Contractors Inc.", "2025-01-27", 15029000),
            ("J35-13", "Clearway Construction Inc.", "2025-06-05", 28667286.40 if full else None),
            ("C82PB24097", "Kenaidan Murphy Joint Venture", "2025-02-24", 154600000),
        ):
            assert list(map(tuple, conn.execute(
                "SELECT supplier_name_raw, award_date, award_amount_numeric FROM agency_award WHERE native_ref=?",
                (ref,),
            ))) == [(name, date, amount)]
        assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == (9 if full else 0)
        if full:
            assert tuple(conn.execute(
                "SELECT bid_price,bid_price_numeric FROM agency_bid WHERE bidder_name_raw='EllisDon Civil Ltd.'"
            ).fetchone()) == ("$36,710.407.18", None)
            assert all(r[0] for r in conn.execute(
                "SELECT price_header FROM agency_bid WHERE native_ref IN ('GR1-59','W45-8')"
            ))


@pytest.mark.parametrize("doc", [252205, 253278, 257192])
def test_ttc_pending_primary_retains_the_actual_approval(conn, doc):
    seed_buyers(conn)
    for number in (252205, 254422, 253278, 287280, 257192, 264670):
        _cache(conn, number)
    _replay(conn)

    def claims():
        return list(conn.execute(
            "SELECT id, native_ref,supplier_name_raw,award_date,award_amount,report_url,staff_report_url "
            "FROM agency_award ORDER BY id"
        ))

    before = claims()
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (_DOCS[doc]["url"],))
    _replay(conn)
    assert claims() == before


@pytest.mark.parametrize("alter", [
    lambda cs: cs[0].update(reference="OTHER"),
    lambda cs: cs[0]["bids"][0].update(amount_raw="$7"),
    lambda cs: cs[0]["awards"][1].update(supplier_name="A different supplier"),
    lambda cs: cs.append({}),
])
def test_ttc_new_extraction_requires_review_before_any_removal(conn, alter):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    url = _cache(conn, 254395, change=alter)
    db.upsert_row(conn, AgencyAward(buyer, "prior", "Held award", report_url=url, source="ttc_tmmis_board"),
                  overwrite=False)
    before = _get(conn, "agency_award")
    with pytest.raises(RuntimeError, match="254395"):
        _replay(conn)
    assert _get(conn, "agency_award") == before


def test_ttc_cleaning_bid_evidence_comes_from_the_replacement_note(conn):
    from toronto_bids.sources.ttc_tmmis_review import _CLEANING

    buyer = seed_buyers(conn)["toronto-transit-commission"]
    url, digest = _CLEANING
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": [
        {"reference": "T62CZ25297", "decision_date": "2026-02-24", "declared_submissions": 6, "bids": [],
         "awards": [{"supplier_name": "TBM SERVICE GROUP INC.", "amount_raw": "$19,540,000"}]},
        {"reference": "T11PB25867", "declared_submissions": 5, "bids": [],
         "awards": [{"supplier_name": "MAYSTAR GENERAL CONTRACTORS INC.", "amount_raw": "$5,283,880"}]},
    ]}))
    for _ in range(2):
        _replay(conn)
        assert set(map(tuple, conn.execute(
            "SELECT buyer_id, native_ref,bidder_name_raw,bid_price,report_url FROM agency_bid"
        ))) == {
            (buyer, "T62CZ25297", "Cheema Cleaning Services Ltd.", None, url),
            (buyer, "T62CZ25297", "TBM SERVICE GROUP INC.", None, url),
        }
        assert len(_get(conn, "agency_award")) == 2


def test_ttc_hydro_requires_both_original_documents_and_preserves_legal_changes(conn):
    from toronto_bids.sources import ttc_tmmis_review as review

    seed_buyers(conn)
    url = _cache(conn, 287280)
    for i, (link, digest, kind) in enumerate([review._HYDRO_DECISION, review._HYDRO_OFFER]):
        db.upsert_row(conn, BackgroundPdf(link, kind=kind, sha256=digest), overwrite=False)
        _replay(conn)
        hydro = conn.execute(
            "SELECT * FROM agency_award WHERE supplier_name_raw='Toronto Hydro Electric System Limited'"
        ).fetchone()
        if i == 0:
            assert (hydro["native_ref"], hydro["award_amount"]) == (url + "#4", None)
        else:
            assert hydro["native_ref"] == "THO2022-00035C"
            assert hydro["award_amount_numeric"] == 5666370.79
            assert hydro["report_url"] == review._HYDRO_DECISION[0] and hydro["staff_report_url"] == url
            assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref=?", (url + "#4",)).fetchone()
        assert set(map(tuple, conn.execute(
            "SELECT award_amount, award_date FROM agency_award WHERE supplier_name_raw LIKE 'Blake,%'"
        ))) == {("$1.695 million", "2022-05-01"), ("$1 million", None)}
    conn.execute("UPDATE background_pdf SET sha256='new' WHERE url=?", (review._HYDRO_DECISION[0],))
    _replay(conn)
    assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref='THO2022-00035C'").fetchone()
    assert not conn.execute("SELECT 1 FROM agency_award WHERE award_amount_numeric=5666370.79").fetchone()


@pytest.mark.parametrize("changed", ["_HYDRO_DECISION", "_HYDRO_OFFER"])
def test_hydro_originals_change_while_the_history_is_pending(conn, changed):
    from toronto_bids.sources import ttc_tmmis_review as review

    seed_buyers(conn)
    _cache(conn, 252205)
    url = _cache(conn, 287280)
    for link, digest, kind in (review._HYDRO_DECISION, review._HYDRO_OFFER):
        db.upsert_row(conn, BackgroundPdf(link, kind=kind, sha256=digest), overwrite=False)
    _replay(conn)
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url IN (?,?)",
                 (url, getattr(review, changed)[0]))
    for _ in range(2):
        _replay(conn)
        assert list(map(tuple, conn.execute(
            """SELECT native_ref, award_amount, award_amount_numeric, report_url, staff_report_url
               FROM agency_award WHERE supplier_name_raw='Toronto Hydro Electric System Limited'"""
        ))) == [(url + "#4", None, None, url, None)]
        assert dict(conn.execute("SELECT native_ref, status FROM agency_solicitation"))[url + "#4"] == "awarded"
        assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref='THO2022-00035C'").fetchone()


@pytest.mark.parametrize("replacement, stored_date, retire", [
    (True, "2025-02-24", True), (True, "2025-03-11", False), (False, "2025-02-24", False),
])
def test_ttc_pending_legacy_recap_retired_only_with_confirmed_purchase(conn, replacement, stored_date, retire):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    url = _cache(conn, 254430, change=lambda cs: cs[0].update(decision_date="2025-02-24"))
    if replacement:
        _cache(conn, 253278)
    else:
        _cache(conn, 252232)
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (url,))
    db.upsert_row(conn, AgencySolicitation(buyer, url, "254430 item 1", status="awarded",
                                          source="ttc_tmmis_board"), overwrite=False)
    db.upsert_row(conn, AgencyAward(buyer, url, "Kenaidan Murphy Joint Venture (KMJV)", award_date=stored_date,
                                   report_url=url, source="ttc_tmmis_board"), overwrite=False)
    for _ in range(2):
        _replay(conn)
        for table in ("agency_solicitation", "agency_award"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE native_ref=?", (url,)).fetchone()[0] == int(
                not retire
            )


def _sap(conn):
    seed_buyers(conn)
    return _cache(conn, 254393, change=lambda contracts: contracts[0].update(
        posted_date="2023-11-03", closed_date="2024-01-29",
        title="SAP Procurement, Materials/Warehouse, and Finance Implementation and Support Services",
    ))


_SAP_URL = "https://www.toronto.ca/legdocs/mmis/2025/ttc/bgrd/backgroundfile-254394.pdf"
_SAP_SHA = "5fcc43ba88be599718100eee1199991c245a3d553b3c671f90fd8e6f4828a88b"


@pytest.mark.parametrize("change", ["sha256='new'", "http_status=403", "kind='other'"])
def test_sap_reference_tracks_verified_fairness_report(conn, change):
    url = _sap(conn)
    raw = _get(conn, "extraction_cache")

    def check(ref):
        _replay(conn)
        assert [r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")] == [ref]
        rows = conn.execute("SELECT native_ref, bid_price FROM agency_bid").fetchall()
        assert list(map(tuple, rows)) == [(ref, None)] * 4
        assert list(map(tuple, conn.execute(
            "SELECT native_ref, staff_report_url, award_amount_numeric FROM agency_award"
        ))) == [(ref, url, 20256000)]
        assert _get(conn, "extraction_cache") == raw

    check(url)
    db.upsert_row(conn, BackgroundPdf(_SAP_URL, kind="agency_board", sha256=_SAP_SHA), overwrite=False)
    check("P25SY23276")
    check("P25SY23276")
    conn.execute(f"UPDATE background_pdf SET {change} WHERE url=?", (_SAP_URL,))
    check(url)


def test_sap_preserves_edited_heading_and_rejects_conflicting_reference(conn):
    url = _sap(conn)
    _replay(conn)
    conn.execute("UPDATE agency_solicitation SET title='Curated title' WHERE native_ref=?", (url,))
    db.upsert_row(conn, BackgroundPdf(_SAP_URL, kind="agency_board", sha256=_SAP_SHA), overwrite=False)
    _replay(conn)
    assert conn.execute("SELECT title FROM agency_solicitation WHERE native_ref=?", (url,)).fetchone()[0] == "Curated title"
    assert {r[0] for r in conn.execute("SELECT native_ref FROM agency_bid")} == {"P25SY23276"}
    conn.execute("UPDATE agency_solicitation SET closing_date='2030-01-01' WHERE native_ref='P25SY23276'")
    with pytest.raises(RuntimeError, match="P25SY23276"):
        _replay(conn)
    assert len(_get(conn, "agency_bid")) == 4


def test_sap_key_changes_keep_existing_supplier_links_and_row_identity(conn):
    from toronto_bids.linking.supplier import build_supplier_dimension

    url = _sap(conn)
    _replay(conn)
    build_supplier_dimension(conn)
    conn.commit()

    def retained():
        return [
            rows
            for table in ("agency_bid", "agency_award")
            for rows in map(tuple, conn.execute(f"SELECT id, supplier_id, first_seen FROM {table} ORDER BY id"))
        ]

    before = retained()
    assert len(before) == 5 and all(supplier for _, supplier, _ in before)
    db.upsert_row(conn, BackgroundPdf(_SAP_URL, kind="agency_board", sha256=_SAP_SHA), overwrite=False)
    for ref in ("P25SY23276", url):
        for _ in range(2):
            _replay(conn)
            assert {r[0] for r in conn.execute("SELECT native_ref FROM agency_award")} == {ref}
            assert retained() == before
        conn.execute("UPDATE background_pdf SET http_status=403 WHERE url=?", (_SAP_URL,))


def test_sap_reference_conflict_rolls_back_all_key_changes(conn):
    url = _sap(conn)
    _replay(conn)
    db.upsert_row(conn, BackgroundPdf(_SAP_URL, kind="agency_board", sha256=_SAP_SHA), overwrite=False)
    conn.execute("""INSERT INTO agency_award(buyer_id,native_ref,source,supplier_name_raw,report_url)
                    SELECT buyer_id, 'P25SY23276', source, 'Unrelated supplier', 'unrelated'
                    FROM agency_award WHERE native_ref=?""", (url,))
    conn.commit()
    before = [_get(conn, t) for t in ("agency_solicitation", "agency_bid", "agency_award")]
    with pytest.raises(RuntimeError, match="P25SY23276"):
        _replay(conn)
    assert [_get(conn, t) for t in ("agency_solicitation", "agency_bid", "agency_award")] == before


@pytest.mark.parametrize("modified", ["title='Bus garage work'", "portal_url='unverified'"])
def test_sap_does_not_adopt_an_unrelated_heading_with_coincident_dates(conn, modified):
    url = _sap(conn)
    _replay(conn)
    db.upsert_row(conn, BackgroundPdf(_SAP_URL, kind="agency_board", sha256=_SAP_SHA), overwrite=False)
    conn.execute("""
        INSERT INTO agency_solicitation(buyer_id,native_ref,source,title,posted_date,closing_date)
        SELECT buyer_id, 'P25SY23276', source, title, posted_date, closing_date
        FROM agency_solicitation WHERE native_ref=?
    """, (url,))
    conn.execute(f"UPDATE agency_solicitation SET {modified} WHERE native_ref='P25SY23276'")
    conn.commit()
    prior = _get(conn, "agency_solicitation")
    with pytest.raises(RuntimeError, match="P25SY23276"):
        _replay(conn)
    assert _get(conn, "agency_solicitation") == prior
    assert {r[0] for r in conn.execute("SELECT native_ref FROM agency_award")} == {url}
