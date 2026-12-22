"""Exercise the public Police Board decisions independently of MERX detail access."""

import hashlib
import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.export.document import build_export_document
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.sources import tpsb_review as review
from toronto_bids.store import db


def _cache(conn, url, digest, claims):
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": claims}))


def _claim(name, amount, title="Confidential/Covert"):
    return {"title": title, "awards": [{"supplier_name": name, "amount_raw": amount}]}


def test_police_same_number_two_solicitation_types_and_two_hr_extensions(conn):
    buyer = seed_buyers(conn)["toronto-police-service"]
    hr = "Korn Ferry Hay Group"
    advisor = "Sandra Buckler, c.o.b. as Mountain Pass Communications"
    hr_report = review._ARCHIVE + "61minutes_public_august24.pdf#page=247"
    original_title = "Professional services for the development of an Organizational Competency Framework"
    extension_title = "Human Resources Professional Services (contract extension for promotional process review)"
    for ref, title in (("2016-21", original_title), (hr_report + "#2", "Additional services"),
                       ("RFP #2016-21", extension_title)):
        db.upsert_row(conn, AgencySolicitation(buyer, ref, title=title, source="tpsb_board"), overwrite=False)
    _cache(conn, hr_report, "756f20f63c2d7b2fdf5fc0f6efae91a72258fa084104a38bce63edf612ce45f8", [
        dict(_claim(hr, "$200,500", original_title), reference="2016-21", posted_date="2016-11-08",
             bids=[dict(supplier_name=hr, status="compliant", amount_raw="$200,500", amount_basis="plus_HST")]),
        dict(_claim(hr, "$330,864", "Additional services"), decision_date="2017-08-24"),
    ])
    _cache(conn, review._ARCHIVE + "aeminutes_public_january24.pdf#page=135",
           "87723c737f442a157b32334e6936d397d1946e3cab82e2578c237c8146bf3872", [
        dict(_claim(hr, "$126,000", extension_title), reference="RFP #2016-21", decision_date="2019-01-24"),
    ])
    _cache(conn, review._ARCHIVE + "51minutes_nov17_public_web.pdf#page=114",
           "77c1c519933faed34a17d03c2014bff25049de31600e08b34cf4565e2463c9a3", [
        dict(_claim(advisor, "$278,000", "Strategic communications"), reference="RFS #2016-21",
             decision_date="2016-11-17", posted_date="2016-09-06", declared_submissions=13),
    ])
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert dict(conn.execute("SELECT native_ref,title FROM agency_solicitation")) == {
            "RFP #2016-21": original_title, "RFS #2016-21": "Strategic communications",
        }
        assert list(map(tuple, conn.execute(
            "SELECT native_ref,bidder_name_raw,bid_price,hst_basis FROM agency_bid ORDER BY native_ref"
        ))) == [("RFP #2016-21", hr, None, None), ("RFS #2016-21", advisor, None, None)]
        assert list(map(tuple, conn.execute(
            "SELECT native_ref, award_date,award_amount FROM agency_award ORDER BY native_ref, award_date"
        ))) == [
            ("RFP #2016-21", None, "$200,500"),
            ("RFP #2016-21", "2017-08-24", "$330,864"),
            ("RFP #2016-21", "2019-01-24", "$126,000"),
            ("RFS #2016-21", "2016-11-17", "approximately $278,000 (including taxes)"),
        ]


def test_revised_hr_claim_cannot_be_assigned_by_the_reused_police_number(conn):
    seed_buyers(conn)
    url = review._ARCHIVE + "61minutes_public_august24.pdf#page=247"
    _cache(conn, url, "756f20f63c2d7b2fdf5fc0f6efae91a72258fa084104a38bce63edf612ce45f8", [
        dict(_claim("Another firm", "$200,500"), reference="2016-21"),
    ])
    with pytest.raises(RuntimeError, match="2016-21"):
        backfill_from_extraction(conn, "tpsb")


def test_review_keeps_disclosures_and_neighboring_refs_in_place(conn):
    buyer = seed_buyers(conn)["toronto-police-service"]
    url = review._ARCHIVE + "37public_mibutes_-_june_12_2025.pdf#page=412"
    digest = review._TOTALS[url][0]
    claims = [{} for _ in range(71)]
    claims[48] = _claim("Actual vendor", "$3,313,808")
    claims[49] = _claim("Various", "$3,313,808")
    claims[50] = _claim("Another vendor", "$500")
    claims[70] = _claim("Confidential/Covert", "$68,961")
    _cache(conn, url, digest, claims)
    for index in (50, 71, 72):
        db.upsert_row(conn, AgencySolicitation(buyer, f"{url}#{index}", source="tpsb_board"), overwrite=False)
    _cache(conn, review._KPMG, review._KPMG_SHA, [_claim("KPMG LLP", None, "Ratification")])
    backfill_from_extraction(conn, "tpsb")
    assert conn.execute("SELECT COUNT(*) FROM agency_award WHERE supplier_name_raw='KPMG LLP'").fetchone()[0] == 1
    _cache(conn, review._APPENDIX, review._APPENDIX_SHA, [_claim("KPMG LLP", "$265,000.00", "Retainer")])
    cache = list(conn.execute("SELECT * FROM extraction_cache"))
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert list(conn.execute("SELECT * FROM extraction_cache")) == cache
        assert set(dict(conn.execute("SELECT native_ref,title FROM agency_solicitation"))) == {
            f"{url}#49", f"{url}#51", f"{url}#72", review._APPENDIX,
        }
        assert dict(conn.execute("SELECT native_ref,award_amount FROM agency_award")) == {
            f"{url}#49": "$3,313,808", f"{url}#51": "$500", review._APPENDIX: "$265,000.00",
        }


def test_review_requires_matching_source_and_claim(conn):
    url = review._ARCHIVE + "aapublic_minutes_june19.pdf#page=189"
    digest = review._TOTALS[url][0]
    for sha, name, amount in [
        ("x" * 64, "Various", "$439,239"), (digest, "Supplier", "$439,239"), (digest, "Various", "$438"),
    ]:
        claims = [{} for _ in range(55)] + [_claim(name, amount)]
        reviewed = review.review_contracts({"url": url, "sha256": sha}, claims, conn)
        assert reviewed[55]["awards"] == [{"supplier_name": name, "amount_raw": amount}]


def test_aims_initial_terms_are_distinct_and_options_are_not_firm_awards(conn):
    seed_buyers(conn)
    for url, (digest, date, amounts) in review._AIMS.items():
        claim = {"decision_date": date, "awards": [
            {"supplier_name": "Paradigm Business Systems North America", "amount_raw": amount}
            for amount in amounts
        ]}
        _cache(conn, url, digest, [claim])
    cache = list(conn.execute("SELECT * FROM extraction_cache"))
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert list(conn.execute("SELECT * FROM extraction_cache")) == cache
        assert [tuple(r) for r in conn.execute(
            "SELECT award_date,award_amount FROM agency_award ORDER BY award_date"
        )] == [("2021-07-29", "$84,000"), ("2024-11-12", "$84,000")]


def test_option_review_does_not_collapse_other_two_part_approvals(conn):
    url = review._ARCHIVE + "ccpublic_minutes_july29.pdf#page=106"
    digest = review._AIMS[url][0]
    for sha, date, name, amount in [
        ("x" * 64, "2021-07-29", review._PARADIGM, "$168,000"),
        (digest, "2021-07-28", review._PARADIGM, "$168,000"),
        (digest, "2021-07-29", "Other supplier", "$168,000"),
        (digest, "2021-07-29", review._PARADIGM, "$168,001"),
    ]:
        awards = [{"supplier_name": name, "amount_raw": value} for value in ("$84,000", amount)]
        contracts = [{"decision_date": date, "awards": awards.copy()}]
        reviewed = review.review_contracts({"url": url, "sha256": sha}, contracts, conn)
        assert reviewed[0]["awards"] == awards


@pytest.fixture
def archive(conn, monkeypatch, tmp_path):
    buyer = seed_buyers(conn)["toronto-police-service"]
    root = tmp_path / "agencies/tpsb"
    root.mkdir(parents=True)
    data = review._meetings()
    for document in data["documents"].values():
        content = f"%PDF-1.5 {document[0]}".encode()
        document[1] = hashlib.sha256(content).hexdigest()
        (root / (document[1] + ".pdf")).write_bytes(content)
    monkeypatch.setattr(review, "_meetings", lambda: data)
    return buyer, tmp_path


def test_public_minutes_add_verified_awards_and_bids_without_changing_merx(conn, archive):
    buyer, root = archive
    portal = review._MERX + "879454571"
    db.upsert_row(conn, PortalListing(buyer, portal, native_ref="RFP #1151563-15", source="merx",
                                     closing_date="2015-05-14"), overwrite=False)
    assert review.import_history(conn, root) == {"agency_solicitation": 13, "agency_bid": 45, "agency_award": 27}
    build_supplier_dimension(conn)
    assert not any(review.import_history(conn, root).values())
    assert conn.execute("SELECT closing_date FROM portal_listing").fetchone()[0] == "2015-05-14"
    assert conn.execute("SELECT closing_date FROM agency_solicitation WHERE portal_url=?", (portal,)).fetchone()[0] == "2015-05-19"
    assert conn.execute("SELECT COUNT(*) FROM background_pdf WHERE kind='tpsb_history' AND url LIKE '%#page=%'").fetchone()[0] == 13
    doc = build_export_document(conn, generated_at="fixed")
    police = next(b for b in doc["buyers"] if b["slug"] == "toronto-police-service")

    def bids(ref):
        return {b["bidder_name_raw"]: b for b in police["bids"] if b["native_ref"] == ref}

    def awards(ref):
        return [a for a in police["awards"] if a["native_ref"] == ref]

    assert all(r["supplier_id"] and r["source"] == "tpsb_history" for r in police["awards"] + police["bids"])
    assert len(bids("1151563-15")) == 13
    assert awards("1151563-15")[0]["report_url"].endswith("682015-07-16.pdf#page=82")
    assert set(bids("1147646-15")) == {"Softchoice LP", "Microcad Computer Corporation"}
    assert len(bids("1148127-15")) == 2
    assert [a["supplier_name_raw"] for a in awards("1148127-15")] == ["ASCA Office Solutions Inc."]
    assert set(bids("1159144-15")) == {"IBM Canada Ltd."}
    assert len(bids("1161012-16")) == len(awards("1161012-16")) == 12
    assert all(a["award_amount"] is None for a in awards("1161012-16"))
    assert len(bids("1163976-16")) == 5
    assert {a["award_amount"] for a in awards("1163976-16")} == {"$1,659,581", "$12.9M"}
    assert bids("1184592-16")["Pegasus Lunchbreak"]["bid_price_numeric"] == 4.75
    assert awards("1184592-16")[0]["award_amount"] is None


def test_history_rejects_pdf_drift_and_portal_or_board_ambiguity(conn, archive):
    buyer, root = archive
    path = next((root / "agencies/tpsb").glob("*.pdf"))
    contents = path.read_bytes()
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        review.import_history(conn, root)
    path.write_bytes(contents)
    db.upsert_row(conn, PortalListing(buyer, review._MERX + "879617169", native_ref="1182802-19",
                                     source="merx"), overwrite=False)
    conn.commit()
    with pytest.raises(ValueError, match="MERX"):
        review.import_history(conn, root)
    conn.execute("UPDATE portal_listing SET native_ref='1182802-16'")
    db.upsert_row(conn, AgencySolicitation(buyer, "RFQ # 1161012–16", source="tpsb_board"), overwrite=False)
    with pytest.raises(ValueError, match="1161012-16"):
        review.import_history(conn, root)
    for table in ("agency_award", "agency_bid", "background_pdf"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
