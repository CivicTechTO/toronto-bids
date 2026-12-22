from collections import Counter
import hashlib
import json
import re
import sqlite3

import pytest

from toronto_bids import cli, config
from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.sources import tchc_awards as review, tchc_votes
from toronto_bids.store import db


BUYER = "toronto-community-housing"
PORTAL = "https://torontohousing.bonfirehub.ca/opportunities/"
HUMBER = PORTAL + "23187"
_WEST_REPORT = (
    "https://torontohousing.ca/sites/default/files/2024-07/"
    "item_8b_-_bifac-2024-61_change_order_integrated_pest_management_services.pdf"
)
_WEST_SHA = "a8acf9592866c7a953cf2bd68f93fbd0bdaed8c000fe26e12c5f38ddd3cc1e4b"


def _rows(conn, sql):
    return list(map(tuple, conn.execute(sql)))


def _assert_only_west_receipt(conn):
    assert _rows(conn, "SELECT url,kind,sha256,http_status FROM background_pdf") == [
        (_WEST_REPORT, "agency_board", _WEST_SHA, None),
    ]


def _stage(tmp_path, monkeypatch, reports):
    folder = tmp_path / "agencies/tchc_awards"
    folder.mkdir(parents=True, exist_ok=True)
    for year, doc in reports.items():
        data = b"%PDF-" + year.encode()
        digest = hashlib.sha256(data).hexdigest()
        monkeypatch.setitem(doc, "sha256", digest)
        (folder / (digest + ".pdf")).write_bytes(data)
    if reports is review.LEGACY_REPORTS:
        for key in ("board_2020_04_27", "board_2020_12_15"):
            url = tchc_votes.MINUTES[key][0]
            html = b"<html>" + url.encode()
            digest = hashlib.sha256(html).hexdigest()
            monkeypatch.setitem(tchc_votes.MINUTES, key, (url, digest))
            folder = tmp_path / "agencies/tchc_votes"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / (digest + ".html")).write_bytes(html)


@pytest.fixture
def archive(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)[BUYER]
    _stage(tmp_path, monkeypatch, review.REPORTS)
    db.upsert_row(conn, BackgroundPdf(_WEST_REPORT, kind="agency_board", sha256=_WEST_SHA), overwrite=False)
    for item in review.AWARDS:
        listing = PortalListing(
            buyer, PORTAL + item["notice"], item["portal_ref"], title=item["portal_title"],
            closing_date=item["closing_date"], source="bonfire", buyer_label="Toronto Community Housing",
            status="Closed" if item["notice"] == "23187" else "Awarded",
        )
        db.upsert_row(conn, listing, overwrite=False)
    return buyer


def test_one_distinct_reviewed_call_per_public_notice():
    assert Counter(a["year"] for a in review.AWARDS) == {"2019": 28, "2020": 61, "2021": 26, "2022": 33}
    assert len({a["notice"] for a in review.AWARDS}) == 148
    numbers = set()
    for item in review.AWARDS:
        assert item["scope"]
        if "shared" in item:
            group = item["shared"]
            assert group["page"] > 0 and len(set(group["suppliers"])) >= 2
            assert group["total"].startswith("$") and "amount" not in item
        for line in item.get("allocations", [] if "shared" in item else [item]):
            assert line["page"] > 0 and line["supplier"]
            if item["reference"] == "RFP-21243":
                assert line["amount"] == "Up To $1,163,600"
            else:
                assert re.fullmatch(r"\$\d{1,3}(?:,\d{3})+", line["amount"])
        assert normalize_agency_reference(BUYER, item["reference"]) == normalize_agency_reference(
            BUYER, item["portal_ref"]
        )
        number, = re.findall(r"\d{5}", item["reference"])
        numbers.add(number)
    assert len(numbers) == 148
    assert not numbers.intersection({"20137", "21081", "21143", "21156"})


def test_annual_import_attaches_awards_directly_to_the_unchanged_notices(conn, archive, tmp_path):
    before = _rows(conn, "SELECT * FROM portal_listing")
    assert review.import_awards(conn, tmp_path) == {"agency_award": 213, "agency_bid": 11}
    held = _rows(conn, "SELECT * FROM agency_award")
    assert review.import_awards(conn, tmp_path) == {"agency_award": 0, "agency_bid": 0}
    assert _rows(conn, "SELECT * FROM agency_award") == held
    assert _rows(conn, "SELECT * FROM portal_listing") == before
    assert _rows(conn, "SELECT url,sha256 FROM background_pdf WHERE kind='tchc_awards' ORDER BY url") == sorted(
        (review.url(year), doc["sha256"]) for year, doc in review.REPORTS.items()
    )
    assert _rows(conn, """
        SELECT count(*), count(DISTINCT p.portal_url), count(a.award_date), count(a.publication_date)
        FROM agency_award a JOIN portal_listing p ON a.buyer_id=p.buyer_id AND a.native_ref=p.portal_url
        WHERE a.source='tchc_awards'
    """) == [(213, 148, 1, 0)]
    assert _rows(conn, """
        SELECT native_ref, supplier_name_raw, award_amount, award_amount_numeric, report_url
        FROM agency_award WHERE supplier_name_raw IN ('Humber College', 'LGA Architectural Partners')
        ORDER BY supplier_name_raw
    """) == [
        (HUMBER, "Humber College", "$320,262", 320262, review.url("2019") + "#page=4"),
        (PORTAL + "27730", "LGA Architectural Partners", "$1,520,000", 1520000, review.url("2020") + "#page=3"),
    ]
    assert _rows(conn, "SELECT count(*) FROM agency_bid") == [(11,)]
    for table in ("agency_solicitation", "extraction_cache"):
        assert not _rows(conn, f"SELECT * FROM {table}")


@pytest.mark.parametrize("change", [
    "buyer_label=NULL", "buyer_label='TCHC/TSHC'", "buyer_label='Toronto Seniors Housing'",
    "status='Cancelled'", "source='other'", "title='Unrelated'", "native_ref='RFP 19176-PP'",
    "closing_date='2020-01-01'", "portal_url='different'",
])
def test_changed_public_listing_refuses_entire_collection(conn, archive, tmp_path, change):
    conn.execute(f"UPDATE portal_listing SET {change} WHERE portal_url=?", (HUMBER,))
    with pytest.raises(ValueError, match="RFP-19176"):
        review.import_awards(conn, tmp_path)
    assert not _rows(conn, "SELECT * FROM agency_award")
    _assert_only_west_receipt(conn)


@pytest.mark.parametrize("duplicate", [False, True])
def test_listing_must_be_present_and_unique_even_with_different_formatting(conn, archive, tmp_path, duplicate):
    if duplicate:
        db.upsert_row(conn, PortalListing(archive, PORTAL + "00000", "RFP-19176-2"), overwrite=False)
    else:
        conn.execute("DELETE FROM portal_listing WHERE portal_url=?", (HUMBER,))
    with pytest.raises(ValueError, match="RFP-19176"):
        review.import_awards(conn, tmp_path)
    assert not _rows(conn, "SELECT * FROM agency_award")
    _assert_only_west_receipt(conn)


@pytest.mark.parametrize("problem", ["missing", "corrupt", "wrong_kind", "wrong_hash", "failed"])
def test_all_reports_must_verify_before_the_first_write(conn, archive, tmp_path, problem):
    digest = review.REPORTS["2022"]["sha256"]
    path = tmp_path / "agencies/tchc_awards" / (digest + ".pdf")
    if problem == "missing":
        path.unlink()
    elif problem == "corrupt":
        path.write_bytes(b"%PDF-changed")
    else:
        conn.execute("INSERT INTO background_pdf(url, kind, sha256, http_status) VALUES (?,?,?,?)",
                     (review.url("2022"), "agency_board" if problem == "wrong_kind" else "tchc_awards",
                      "different" if problem == "wrong_hash" else digest, 404 if problem == "failed" else None))
    before = _rows(conn, "SELECT * FROM background_pdf")
    with pytest.raises(FileNotFoundError if problem == "missing" else ValueError):
        review.import_awards(conn, tmp_path)
    assert _rows(conn, "SELECT * FROM background_pdf") == before
    assert not _rows(conn, "SELECT * FROM agency_award")


@pytest.mark.parametrize("ref", [
    "RFP19176", "19176", "RFP #19176", "RFP No. 19176", "RFP No 19176", HUMBER, "linked", "same amount",
])
def test_existing_board_awards_are_never_overwritten_or_silently_duplicated(conn, archive, tmp_path, ref):
    if ref == "linked":
        db.upsert_row(conn, AgencySolicitation(archive, ref, portal_url=HUMBER, source="tchc_board"),
                      overwrite=False)
    amount = "$320,262.00" if ref == "same amount" else "$20"
    db.upsert_row(conn, AgencyAward(archive, ref, "Humber College", amount, source="tchc_board"),
                  overwrite=False)
    before = _rows(conn, "SELECT * FROM agency_award")
    with pytest.raises(ValueError, match="overlap"):
        review.import_awards(conn, tmp_path)
    assert _rows(conn, "SELECT * FROM agency_award") == before
    _assert_only_west_receipt(conn)


@pytest.mark.parametrize("ref", ["VAC 19176", "RFP #19176-PP", "RFP No. 19176-2"])
def test_number_only_does_not_merge_an_independent_housing_call(conn, archive, tmp_path, ref):
    db.upsert_row(conn, AgencyAward(archive, ref, "Other", "$20", source="tchc_board"), overwrite=False)
    assert review.import_awards(conn, tmp_path)["agency_award"] == 213
    assert conn.execute("SELECT native_ref FROM agency_award WHERE source='tchc_board'").fetchone()[0] == ref


def test_changed_annual_record_is_not_replaced_on_replay(conn, archive, tmp_path):
    review.import_awards(conn, tmp_path)
    conn.execute("UPDATE agency_award SET report_url='changed' WHERE native_ref=?", (HUMBER,))
    with pytest.raises(ValueError, match="Conflicting reviewed records"):
        review.import_awards(conn, tmp_path)
    assert _rows(conn, "SELECT native_ref FROM agency_award WHERE report_url='changed'") == [(HUMBER,)]


def test_later_board_approval_does_not_displace_the_annual_contract(conn, archive, tmp_path):
    review.import_awards(conn, tmp_path)
    url = "https://torontohousing.ca/extension.pdf"
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256="extension"), overwrite=False)
    db.mark_extracted(conn, "extension", EXTRACTOR_VERSION, json.dumps({"contracts": [{
        "reference": "RFP-19176", "title": "Contract extension", "decision_date": "2023-10-03",
        "awards": [{"supplier_name": "Humber College", "amount_raw": "$20,000"}],
    }]}))
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert review.import_awards(conn, tmp_path) == {"agency_award": 0, "agency_bid": 0}
        assert _rows(conn, """
            SELECT source, native_ref, award_amount, award_date, report_url FROM agency_award
            WHERE supplier_name_raw='Humber College' ORDER BY source
        """) == [
            ("tchc_awards", HUMBER, "$320,262", None, review.url("2019") + "#page=4"),
            ("tchc_board", "RFP 19176", "$20,000", "2023-10-03", url),
        ]


def test_legacy_calls_keep_named_recipients_and_public_scope(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    assert Counter(a["year"] for a in review.HISTORY) == {
        "2018": 58, "2019": 50, "2020": 1, "2021": 1, "2022": 2,
    }
    numbers = {re.fullmatch(r"RF(?:P|Q|PQ|VQ|R)[ -](\d{5})", a["reference"])[1] for a in review.HISTORY}
    assert len(numbers) == 112
    assert not numbers.intersection({"18071", "18078", "19077"})
    assert not any(re.search(r"\d{5}", a["reference"])[0] in numbers for a in review.AWARDS)
    assert review.import_legacy(conn, tmp_path) == {"agency_solicitation": 158, "agency_award": 198, "agency_bid": 0}
    assert review.import_legacy(conn, tmp_path) == {"agency_solicitation": 0, "agency_award": 0, "agency_bid": 0}
    assert _rows(conn, """
        SELECT count(*), count(DISTINCT a.native_ref), count(a.award_amount_numeric), count(a.award_date),
               count(a.publication_date), count(s.posted_date), count(s.closing_date), count(s.portal_url)
        FROM agency_award a JOIN agency_solicitation s USING(buyer_id,native_ref,source)
        WHERE s.source='tchc_history' AND s.status='awarded'
    """) == [(198, 158, 172, 3, 0, 0, 0, 0)]
    assert _rows(conn, """
        SELECT s.native_ref, s.title, a.supplier_name_raw, a.award_amount, a.report_url
        FROM agency_award a JOIN agency_solicitation s USING(buyer_id,native_ref,source)
        WHERE s.native_ref IN ('RFP 17092','RFP 18429') ORDER BY 1
    """) == [
        ("RFP 17092", "Design Rfx for walkway at 200 Wellesley", "The Planning Partnership Ltd.",
         "$239,800", review.url("2018") + "#page=1"),
        ("RFP 18429", "114 River Street –Commercial Office Fit Out", "Joe Pace & Sons Contracting Inc",
         "$385,000", review.url("2019") + "#page=2"),
    ]
    assert not _rows(conn, "SELECT * FROM portal_listing")
    assert not _rows(conn, "SELECT * FROM agency_bid")


@pytest.mark.parametrize("existing", [
    lambda buyer: PortalListing(buyer, PORTAL + "123", "RFP17092-PP"),
    lambda buyer: PortalListing(buyer, PORTAL + "456", title="Reissue of RFP 17092"),
    lambda buyer: AgencySolicitation(buyer, "RFP 17092", source="tchc_board"),
    lambda buyer: AgencySolicitation(buyer, "unrelated", title="RFP-17092", source="tchc_board"),
    lambda buyer: AgencyBid(buyer, "17092", "Bidder", source="tchc_board"),
    lambda buyer: AgencyAward(buyer, "RFP-17092", "Supplier", source="tchc_board"),
    lambda buyer: AgencyAward(buyer, "unknown", "The Planning Partnership Ltd.", "$239,800.00",
                              source="tchc_board"),
], ids=["notice", "notice title", "heading", "heading title", "bid", "award", "supplier and price"])
def test_legacy_conflicts_abort_before_adding_any_documents_or_rows(conn, tmp_path, monkeypatch, existing):
    buyer = seed_buyers(conn)[BUYER]
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    db.upsert_row(conn, existing(buyer), overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError, match="overlap"):
        review.import_legacy(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("first", [review.import_awards, review.import_legacy])
def test_opt_in_collections_share_annual_pdfs_and_work_in_either_order(conn, archive, tmp_path, monkeypatch, first):
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    second = review.import_legacy if first is review.import_awards else review.import_awards
    first(conn, tmp_path)
    second(conn, tmp_path)
    assert _rows(conn, "SELECT source,count(*) FROM agency_award GROUP BY source ORDER BY source") == [
        ("tchc_awards", 213), ("tchc_history", 198),
    ]
    assert _rows(conn, "SELECT count(*) FROM background_pdf WHERE kind='tchc_awards'") == [(5,)]
    assert _rows(conn, "SELECT count(*) FROM agency_solicitation") == [(158,)]
    before = conn.total_changes
    assert first(conn, tmp_path)["agency_award"] == second(conn, tmp_path)["agency_award"] == 0
    assert conn.total_changes == before


def test_legacy_rechecks_the_shared_pdf_and_original_scope(conn, archive, tmp_path, monkeypatch):
    review.import_awards(conn, tmp_path)
    with pytest.raises(FileNotFoundError):
        review.import_legacy(conn, tmp_path)
    assert not _rows(conn, "SELECT * FROM agency_solicitation")
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    review.import_legacy(conn, tmp_path)
    conn.execute("UPDATE agency_solicitation SET title='Changed' WHERE native_ref='RFP 17092'")
    with pytest.raises(ValueError, match="agency_solicitation"):
        review.import_legacy(conn, tmp_path)
    conn.execute("UPDATE background_pdf SET sha256='Changed' WHERE url=?", (review.url("2019"),))
    with pytest.raises(ValueError, match="Conflicting TCHC awards report"):
        review.import_legacy(conn, tmp_path)


def test_separate_elevator_sites_and_groups_keep_identical_individual_prices(conn, archive, tmp_path):
    review.import_awards(conn, tmp_path)
    assert _rows(conn, """
        SELECT lot FROM agency_award WHERE native_ref LIKE '%/38336' AND award_amount_numeric=141300
        ORDER BY lot
    """) == [("William Clarkin Mews, 2745 Yonge St.",), ("William Clarkin Mews, 2755 Yonge St.",)]
    assert _rows(conn, """
        SELECT count(*),count(DISTINCT lot) FROM agency_award WHERE native_ref LIKE '%/38336'
    """) == [(8, 8)]
    assert _rows(conn, """
        SELECT lot,award_amount_numeric FROM agency_award WHERE native_ref LIKE '%/27328' ORDER BY lot
    """) == [("Group A", 121200), ("Group B", 121200), ("Group C", 121200)]


def test_repeated_publication_and_later_combined_total_are_never_added_twice(conn, archive, tmp_path):
    review.import_awards(conn, tmp_path)
    assert _rows(conn, """
        SELECT supplier_name_raw,award_amount,lot FROM agency_award
        WHERE native_ref LIKE '%/46487' ORDER BY lot
    """) == [
        ("Mircom Technologies Ltd.", "$260,735", "Group 1"),
        ("Automated Controls and Energy Solutions Group Inc.", "$135,101", "Group 2"),
        ("Watershed Technologies Inc", "$172,200", "Group 3"),
    ]
    assert _rows(conn, """
        SELECT supplier_name_raw,award_amount,lot FROM agency_award
        WHERE native_ref LIKE '%/45904' OR native_ref LIKE '%/26854' ORDER BY supplier_name_raw
    """) == [("Dell Canada Inc.", "$190,164", None), ("Dom-Meridian Construction Limited", "$12,654,941", None)]
    assert _rows(conn, """
        SELECT native_ref,bidder_name_raw,bid_price FROM agency_bid
        WHERE substr(native_ref,-5) IN ('46487','45904','26854')
    """) == [(PORTAL + "26854", "Dell Canada Inc.", "$190,164")]
    assert not _rows(conn, "SELECT * FROM agency_solicitation")


def test_distinct_historical_changes_groups_and_locations_keep_source_pages(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    review.import_legacy(conn, tmp_path)
    assert _rows(conn, """
        SELECT lot,award_amount,report_url FROM agency_award WHERE native_ref='RFP 19089' ORDER BY lot
    """) == [
        ("Group 1, VAC 19207", "$707,637", review.url("2019") + "#page=4"),
        ("Group 2, VAC 19208", "$336,152", review.url("2019") + "#page=3"),
    ]
    assert _rows(conn, """
        SELECT lot,award_amount_numeric,award_date FROM agency_award WHERE native_ref='RFP 18375' ORDER BY lot
    """) == [("Additional change management scope", 495600, None), ("Original services", 1996020, None)]
    assert _rows(conn, """
        SELECT count(*), count(DISTINCT lot) FROM agency_award WHERE native_ref='RFQ 18376'
    """) == [(5, 5)]
    assert _rows(conn, """
        SELECT award_amount FROM agency_award WHERE native_ref='RFP 19096'
    """) == [("$1,304,100",)]
    assert not _rows(conn, "SELECT * FROM agency_award WHERE native_ref IN ('RFP 18071','RFP 18078')")


def test_repeated_site_is_rejected_even_when_amount_changes(conn, archive, tmp_path, monkeypatch):
    item = next(item for item in review.AWARDS if item["notice"] == "38336")
    lines = item["allocations"]
    monkeypatch.setitem(lines[2], "lot", lines[1]["lot"])
    monkeypatch.setitem(lines[2], "amount", "$1,500")
    before = conn.total_changes
    with pytest.raises(ValueError, match="TCHC allocation"):
        review.import_awards(conn, tmp_path)
    assert conn.total_changes == before


_TORBOLTON = (
    "https://torontohousing.ca/sites/default/files/2025-01/item_8b_-_2025-03_-_change_order_-_"
    "extension_of_architectural_design_services_at_50_torbolton_drive.pdf"
)
_TORBOLTON_HASH = "50ac51dedb01cc4f8cf0199e092dccac9c00cbc2d12749460a8d6f87507f3d79"


def _torbolton(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)[BUYER]
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    db.upsert_row(conn, BackgroundPdf(_TORBOLTON, kind="agency_board", sha256=_TORBOLTON_HASH), overwrite=False)
    return buyer


def test_terminated_first_contract_and_second_ranked_proponent_require_both_reports(conn, tmp_path, monkeypatch):
    buyer = _torbolton(conn, tmp_path, monkeypatch)
    db.upsert_row(conn, AgencyAward(buyer, "VAC 19599", "Enform Architects Inc.", "$271,000.00",
                                    source="tchc_board"), overwrite=False)
    conn.execute("UPDATE background_pdf SET http_status=404")
    assert review.import_legacy(conn, tmp_path) == {"agency_solicitation": 158, "agency_award": 198, "agency_bid": 0}
    assert not _rows(conn, "SELECT 1 FROM agency_award WHERE native_ref='RFP 19077'")
    conn.execute("UPDATE background_pdf SET http_status=NULL")
    assert review.import_legacy(conn, tmp_path) == {"agency_solicitation": 1, "agency_award": 1, "agency_bid": 1}
    before = conn.total_changes
    assert review.import_legacy(conn, tmp_path) == {"agency_solicitation": 0, "agency_award": 0, "agency_bid": 0}
    assert conn.total_changes == before
    assert _rows(conn, '''
        SELECT native_ref, supplier_name_raw, award_amount, lot, report_url FROM agency_award
        WHERE native_ref IN ('RFP 19077', 'VAC 19599') ORDER BY native_ref
    ''') == [
        ("RFP 19077", "Paul Didur Architect Inc.", "$229,500", "Original contract, later terminated",
         review.url("2019") + "#page=3"),
        ("VAC 19599", "Enform Architects Inc.", "$271,000.00", None, None),
    ]
    assert _rows(conn, '''
        SELECT native_ref, bidder_name_raw, bid_price, status, result_stage, lot, report_url, source FROM agency_bid
    ''') == [("RFP 19077", "Enform Architects Inc.", None, "not_stated", "Second-ranked proponent",
             None, _TORBOLTON + "#page=2", "tchc_history")]


@pytest.mark.parametrize("change", ["missing", "superseded", "digest", "kind", "lot", "source", "bidder", "amount"])
def test_history_rechecks_torbolton_evidence_and_refuses_stale_or_moved_bid(conn, tmp_path, monkeypatch, change):
    _torbolton(conn, tmp_path, monkeypatch)
    review.import_legacy(conn, tmp_path)
    if change == "missing":
        conn.execute("DELETE FROM background_pdf WHERE kind='agency_board'")
    elif change in ("superseded", "digest", "kind"):
        clause = {"superseded": "http_status=404", "digest": "sha256='other'", "kind": "kind='other'"}[change]
        conn.execute(f"UPDATE background_pdf SET {clause} WHERE kind='agency_board'")
    else:
        clause = {"lot": "lot='Group 2'", "source": "source='tchc_board'",
                  "bidder": "bidder_name_raw='Different'", "amount": "bid_price='$229,500'"}[change]
        conn.execute(f"UPDATE agency_bid SET {clause}")
    before = conn.total_changes
    with pytest.raises(ValueError):
        review.import_legacy(conn, tmp_path)
    assert conn.total_changes == before


def test_wrong_torbolton_digest_stops_before_any_annual_write(conn, tmp_path, monkeypatch):
    _torbolton(conn, tmp_path, monkeypatch)
    conn.execute("UPDATE background_pdf SET sha256='other'")
    before = conn.total_changes
    with pytest.raises(ValueError, match="19077"):
        review.import_legacy(conn, tmp_path)
    assert conn.total_changes == before


def test_named_winners_without_individual_allocations_are_unpriced(conn, archive, tmp_path):
    review.import_awards(conn, tmp_path)
    assert _rows(conn, "SELECT count(*), count(award_amount), count(award_amount_numeric) FROM agency_award") == [
        (213, 177, 176),
    ]
    assert _rows(conn, """
        SELECT supplier_name_raw, award_amount, report_url FROM agency_award
        WHERE native_ref LIKE '%/23616' ORDER BY 1
    """) == [
        ("2004666 Ont. Ltd. O/A Ont. Duct Cleaning", None, review.url("2019") + "#page=2"),
        ("Climate Works", None, review.url("2019") + "#page=2"),
    ]
    assert _rows(conn, """
        SELECT count(*), count(award_amount) FROM agency_award WHERE native_ref LIKE '%/24913'
    """) == [(4, 0)]
    assert _rows(conn, """
        SELECT supplier_name_raw, award_amount FROM agency_award
        WHERE native_ref LIKE '%/24993' OR native_ref LIKE '%/32877' ORDER BY 1
    """) == [
        ("Firenza Plumbing & Heating Ltd", "$896,216"),
        ("V.S.I. Inc. O/A Vista Security & Investigations", "$1,057,913"),
    ]
    assert not _rows(conn, """
        SELECT * FROM agency_bid WHERE substr(native_ref,-5) IN ('23616','24913','24993','32877')
    """)


def test_roof_maintenance_prices_and_separate_emergency_roster_share_the_notice_only(conn, archive, tmp_path):
    review.import_awards(conn, tmp_path)
    item = next(i for i in review.AWARDS if i["reference"] == "RFP-19418")
    assert item["shared"]["total"] == "$22,500,000"
    assert _rows(conn, """
        SELECT lot, count(*), count(award_amount), sum(award_amount_numeric)
        FROM agency_award WHERE native_ref LIKE '%/27327' GROUP BY lot ORDER BY lot
    """) == [(None, 4, 4, 1067295), ("Emergency demand repairs", 4, 0, None)]
    assert _rows(conn, """
        SELECT supplier_name_raw, award_amount FROM agency_award
        WHERE native_ref LIKE '%/27327' AND supplier_name_raw LIKE 'Top-Line%' ORDER BY 1
    """) == [
        ("Top-Line Roofing & Sheet Metal Inc.", "$462,500"),
        ("Top-Line Roofing & Sheet Metal Ltd", None),
    ]


@pytest.mark.parametrize("change", ["repeat", "individual", "ambiguous_scope", "mixed_total"])
def test_shared_row_cannot_repeat_supplier_or_imply_a_priced_allocation(conn, archive, tmp_path, monkeypatch, change):
    item = next(i for i in review.AWARDS if i["reference"] == "RFP-19418")
    if change == "repeat":
        monkeypatch.setitem(item["shared"], "suppliers", ["One", "One "])
    elif change == "individual":
        monkeypatch.setitem(item["shared"], "amount", item["shared"]["total"])
    elif change == "ambiguous_scope":
        monkeypatch.delitem(item["shared"], "lot")
    else:
        monkeypatch.setitem(item, "amount", item["shared"]["total"])
    with pytest.raises(ValueError, match="19418"):
        review.import_awards(conn, tmp_path)
    assert not _rows(conn, "SELECT * FROM agency_award")
    _assert_only_west_receipt(conn)


def test_shared_total_does_not_make_unpriced_other_work_a_duplicate(conn, archive, tmp_path):
    db.upsert_row(conn, AgencyAward(
        archive, "RFP 21095", "Richmond Mechanical Ltd", source="tchc_board",
    ), overwrite=False)
    assert review.import_awards(conn, tmp_path) == {"agency_award": 213, "agency_bid": 11}


def test_earlier_groups_and_separate_suppliers_preserve_exact_prices(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    review.import_legacy(conn, tmp_path)
    assert _rows(conn, """
        SELECT native_ref, count(*), count(award_amount), sum(award_amount_numeric) FROM agency_award
        WHERE native_ref IN ('RFP 18054','RFP 18260','RFQ 18357','RFQ 19200') GROUP BY native_ref ORDER BY 1
    """) == [
        ("RFP 18054", 3, 0, None), ("RFP 18260", 2, 0, None),
        ("RFQ 18357", 5, 5, 1893850), ("RFQ 19200", 1, 1, 320250),
    ]
    assert _rows(conn, "SELECT supplier_name_raw FROM agency_award WHERE native_ref='RFP 18260' ORDER BY 1") == [
        ("Genworx Power Systems Inc.",), ("T & T Power Group",),
    ]
    assert not _rows(conn, "SELECT * FROM agency_bid")


def test_typed_turner_orders_preserve_tender_packages_without_renaming_the_counterparty(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    review.import_legacy(conn, tmp_path)
    assert _rows(conn, """
        SELECT count(*), count(DISTINCT native_ref), count(DISTINCT lot), count(award_amount)
        FROM agency_award WHERE supplier_name_raw='Canadian Turner Construction Company Ltd'
    """) == [(28, 28, 24, 28)]
    assert _rows(conn, """
        SELECT native_ref, supplier_name_raw, award_amount, lot FROM agency_award
        WHERE native_ref IN ('RFQ 18348','VAC 18348','VAC 18692','VAC 19095','VAC 19096','VAC 19135')
        ORDER BY 1
    """) == [
        ("RFQ 18348", "G4S Secure Solutions (Canada) Ltd", "$331,049", None),
        ("VAC 18348", "Canadian Turner Construction Company Ltd", "$600,624", None),
        ("VAC 19095", "Canadian Turner Construction Company Ltd", "$416,100", "Turner tender package 50"),
        ("VAC 19096", "Canadian Turner Construction Company Ltd", "$762,500", "Turner tender package 44"),
        ("VAC 19135", "Canadian Turner Construction Company Ltd", "$335,277", "Turner tender package 41"),
    ]
    assert _rows(conn, """
        SELECT native_ref, award_amount, report_url FROM agency_award
        WHERE native_ref IN ('CO 19591','CO 19661','VAC 20453') ORDER BY 1
    """) == [
        ("CO 19591", "$357,608", review.url("2019") + "#page=1"),
        ("CO 19661", "$75,241", review.url("2019") + "#page=1"),
        ("VAC 20453", "$60,000", tchc_votes.MINUTES["board_2020_12_15"][0]),
    ]
    assert not _rows(conn, "SELECT * FROM agency_bid")


@pytest.mark.parametrize("year", ["2018", "2019", "2020", "2021", "2022"])
def test_name_missing_annual_register_before_writes(conn, tmp_path, monkeypatch, year):
    seed_buyers(conn)
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    digest = review.LEGACY_REPORTS[year]["sha256"]
    (tmp_path / "agencies/tchc_awards" / (digest + ".pdf")).unlink()
    with pytest.raises(FileNotFoundError, match=year):
        review.import_legacy(conn, tmp_path)
    assert not _rows(conn, "SELECT * FROM background_pdf")
    assert not _rows(conn, "SELECT * FROM agency_award")


@pytest.mark.parametrize("ref", ["CO-VAC-20453", "VAC18683", "VAC 19097", "CO 19591", "VAC #18681"])
def test_foreign_work_order_cannot_silently_overlap(conn, tmp_path, monkeypatch, ref):
    buyer = seed_buyers(conn)[BUYER]
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    db.upsert_row(conn, AgencyAward(buyer, ref, "Other", source="tchc_board"), overwrite=False)
    with pytest.raises(ValueError, match="overlap"):
        review.import_legacy(conn, tmp_path)
    assert not _rows(conn, "SELECT * FROM agency_award WHERE source='tchc_history'")


def test_six_explicit_scope_matches_keep_raw_notices_orders_and_upper_limit(conn, archive, tmp_path):
    for ref in ("VAC 20085", "VAC 21053", "VAC 21064"):
        db.upsert_row(conn, AgencyAward(archive, ref, "Separate change", "$20", source="tchc_board"), overwrite=False)
    conn.execute("UPDATE portal_listing SET status='Closed',result_notice='no_public_award' WHERE portal_url=?",
                 (PORTAL + "28804",))
    raw = _rows(conn, "SELECT * FROM portal_listing")
    for _ in range(2):
        review.import_awards(conn, tmp_path)
        assert _rows(conn, "SELECT * FROM portal_listing") == raw
        assert _rows(conn, "SELECT count(*) FROM agency_award WHERE source='tchc_board'") == [(3,)]
        assert _rows(conn, """
            SELECT substr(a.native_ref,-5),a.supplier_name_raw,a.award_amount,a.award_amount_numeric,a.report_url
            FROM agency_award a WHERE substr(a.native_ref,-5) IN ('24781','28804','30938','40731','45722','47550')
            AND a.source='tchc_awards' ORDER BY 1
        """) == [
            ("24781", "Diamond & Schmitt Architects Inc.", "$669,150", 669150, review.url("2019") + "#page=4"),
            ("28804", "Brook Restoration Ltd", "$1,378,810", 1378810, review.url("2020") + "#page=4"),
            ("30938", "Superior Boiler Works & Welding Ltd", "$573,579", 573579, review.url("2020") + "#page=4"),
            ("40731", "Royal Security Solutions Inc.", "$136,727", 136727, review.url("2021") + "#page=4"),
            ("45722", "BA Fire Consulting Inc.", "Up To $1,163,600", None, review.url("2022") + "#page=3"),
            ("47550", "Procept Associates Ltd.", "$272,050", 272050, review.url("2022") + "#page=1"),
        ]
        assert not _rows(conn, """
            SELECT * FROM agency_bid WHERE substr(native_ref,-5) IN ('24781','28804','30938','40731','45722','47550')
        """)


def test_unlisted_jobs_preserve_each_site_both_resource_limits_and_only_the_named_scope(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    for _ in range(2):
        review.import_legacy(conn, tmp_path)
        assert _rows(conn, """
            SELECT native_ref,lot,award_amount_numeric,report_url FROM agency_award
            WHERE native_ref IN ('RFPQ 18075','RFPQ 19003') ORDER BY 1,2
        """) == [
            ("RFPQ 18075", "Holly Park", 1247200, review.url("2018") + "#page=4"),
            ("RFPQ 18075", "Jane/Milo", 777300, review.url("2018") + "#page=4"),
            ("RFPQ 19003", "Finch/Birchmount", 1209896, review.url("2019") + "#page=6"),
            ("RFPQ 19003", "Yorkwoods Village", 1540961, review.url("2019") + "#page=6"),
        ]
        assert _rows(conn, """
            SELECT native_ref,supplier_name_raw,award_amount_numeric FROM agency_award
            WHERE native_ref IN ('RFVQ 18163','RFQ 19009','RFVQ 19041') ORDER BY 1
        """) == [
            ("RFQ 19009", "Eurotech Safety Inc.", 896515),
            ("RFVQ 18163", "Greater Toronto Fire Protection", 242428),
            ("RFVQ 19041", "Ambient Mechanical Ltd.", 108782),
        ]
        assert _rows(conn, """
            SELECT lot,award_amount,award_amount_numeric FROM agency_award WHERE native_ref='RFR 19242' ORDER BY lot
        """) == [
            ("Resource 1", "Upset Limit: $500,000", None),
            ("Resource 2", "Upset Limit: $500,000", None),
        ]
        assert not _rows(conn, "SELECT * FROM agency_bid")


def test_new_annual_scopes_upgrade_the_existing_collection_without_rewriting_older_allocations(
    conn, tmp_path, archive, monkeypatch,
):
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    with monkeypatch.context() as old:
        old.setattr(review, "AWARDS", [i for i in review.AWARDS if i["notice"] not in {
            "24781", "28804", "30938", "40731", "45722", "47550",
        }])
        old.setattr(review, "HISTORY", [i for i in review.HISTORY if i["reference"] not in {
            "RFPQ-18075", "RFPQ-19003", "RFQ-19009", "RFVQ-18163", "RFVQ-19041", "RFR 19242",
        }])
        assert review.import_awards(conn, tmp_path)["agency_award"] == 207
        assert review.import_legacy(conn, tmp_path)["agency_award"] == 189
    rows = _rows(conn, "SELECT * FROM agency_award ORDER BY id")
    assert review.import_awards(conn, tmp_path)["agency_award"] == 6
    assert review.import_legacy(conn, tmp_path) == {"agency_solicitation": 6, "agency_award": 9, "agency_bid": 0}
    assert _rows(conn, "SELECT * FROM agency_award ORDER BY id")[:len(rows)] == rows


def test_annual_bid_and_award_columns_keep_three_differences_and_eight_agreements(conn, archive, tmp_path):
    review.import_awards(conn, tmp_path)
    assert _rows(conn, """
        SELECT count(*),count(DISTINCT native_ref),count(bid_price_numeric),count(hst_basis)
        FROM agency_bid WHERE source='tchc_awards' AND status='not_stated' AND price_header='Total of Winning Bids'
        AND result_stage='Winning bid (2019 public procurement awards)'
    """) == [(11, 6, 11, 0)]
    assert _rows(conn, """
        SELECT b.lot,b.bid_price_numeric,a.award_amount_numeric,b.report_url,a.report_url
        FROM agency_bid b JOIN agency_award a USING(buyer_id,native_ref,source,lot)
        WHERE b.native_ref LIKE '%/26908' ORDER BY b.lot
    """) == [
        (group, price, amount, review.url("2019") + "#page=8", review.url("2020") + f"#page={page}")
        for group, price, amount, page in [
            ("Group 1", 136506, 136506, 7), ("Group 2", 146642, 149642, 6), ("Group 3", 139731, 139731, 7),
            ("Group 4", 162180, 159946, 7), ("Group 5", 146147, 146147, 7),
        ]
    ]
    assert _rows(conn, """
        SELECT b.bidder_name_raw,b.bid_price,a.supplier_name_raw,a.award_amount,b.report_url,a.report_url
        FROM agency_bid b JOIN agency_award a USING(buyer_id,native_ref,source)
        WHERE b.native_ref LIKE '%/25970'
    """) == [("Visions Electronics Ltd. Partnership", "$176,812", "Visions Electronics Ltd Partnership",
               "$180,000", review.url("2019") + "#page=7", review.url("2020") + "#page=5")]
    assert _rows(conn, """
        SELECT bidder_name_raw,bid_price,report_url FROM agency_bid WHERE native_ref LIKE '%/26989' ORDER BY 1
    """) == [
        ("Isr Install Inc.", "$236,702", review.url("2019") + "#page=7"),
        ("Nsafe Engineering Inc.", "$188,763", review.url("2019") + "#page=8"),
    ]
    assert not _rows(conn, """
        SELECT * FROM agency_bid WHERE native_ref IN
        (SELECT native_ref FROM agency_award WHERE award_amount IS NULL)
    """)


@pytest.mark.parametrize("prior", ["before", "bids_only"])
def test_annual_price_upgrade_rebuilds_supplier_links_and_preserves_preexisting_awards(
    conn, archive, tmp_path, monkeypatch, capsys, prior,
):
    with monkeypatch.context() as earlier:
        earlier.setattr(review, "WINNING", [])
        if prior == "before":
            earlier.setattr(review, "AWARDS", [i for i in review.AWARDS if i["notice"] not in {"25970", "26908"}])
        review.import_awards(conn, tmp_path)
    baseline = _rows(conn, "SELECT id,native_ref,award_amount,report_url FROM agency_award ORDER BY id")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "bids.sqlite")
    conn.commit()
    with db.connect(config.DB_PATH) as target:
        conn.backup(target)
    command = ["import-reviewed", "tchc-awards"]
    for i in range(2):
        assert cli.main(command) == 0
        assert json.loads(capsys.readouterr().out) == {
            "agency_bid": 11 if not i else 0, "agency_award": 6 if not i and prior == "before" else 0,
        }
        with db.connect(config.DB_PATH) as target:
            assert _rows(target, "SELECT count(*),count(supplier_id) FROM agency_bid") == [(11, 11)]
            assert _rows(target, "SELECT count(*),count(supplier_id) FROM agency_award") == [(213, 213)]
            assert _rows(target, """
                SELECT id,native_ref,award_amount,report_url FROM agency_award ORDER BY id
            """)[:len(baseline)] == baseline


@pytest.mark.parametrize("issue", ["lot", "supplier", "price", "repeat", "alias", "url", "linked", "moved"])
def test_changed_single_winner_evidence_cannot_create_another_claim(conn, archive, tmp_path, monkeypatch, issue):
    if issue in ("lot", "supplier", "price", "repeat"):
        original = next(row for row in review.WINNING if row[2] == "Group 2")
        changed = original.copy()
        if issue == "repeat":
            monkeypatch.setattr(review, "WINNING", [*review.WINNING, original])
        else:
            changed[{"lot": 2, "supplier": 5, "price": 6}[issue]] = "other"
            monkeypatch.setattr(review, "WINNING", [changed if r is original else r for r in review.WINNING])
    elif issue == "moved":
        review.import_awards(conn, tmp_path)
        conn.execute("UPDATE agency_bid SET lot='Group 7' WHERE lot='Group 2'")
    else:
        ref = {"url": PORTAL + "26908", "alias": "RFVQ #19379", "linked": "Other"}[issue]
        db.upsert_row(conn, AgencyBid(archive, ref, "Other", source="other"), overwrite=False)
        if issue == "linked":
            db.upsert_row(conn, AgencySolicitation(
                archive, ref, portal_url=PORTAL + "26908", source="other",
            ), overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError, match="TCHC|agency_bid"):
        review.import_awards(conn, tmp_path)
    assert conn.total_changes == before


def test_interrupted_bid_insert_cannot_leave_new_awards_or_receipts(conn, archive, tmp_path):
    conn.execute("""
        CREATE TEMP TRIGGER fail_annual BEFORE INSERT ON agency_bid WHEN NEW.lot='Group 5'
        BEGIN SELECT RAISE(ABORT, 'interrupted'); END
    """)
    with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
        review.import_awards(conn, tmp_path)
    _assert_only_west_receipt(conn)
    for table in ("agency_bid", "agency_award"):
        assert not _rows(conn, f"SELECT * FROM {table}")
    assert _rows(conn, "SELECT count(*) FROM portal_listing") == [(148,)]


def test_the_sole_19632_change_and_three_approved_amendments_retain_exact_sources(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    apr = tchc_votes.MINUTES["board_2020_04_27"][0]
    dec = tchc_votes.MINUTES["board_2020_12_15"][0]
    for _ in range(2):
        review.import_legacy(conn, tmp_path)
        assert _rows(conn, """
            SELECT native_ref, supplier_name_raw, award_date, award_amount, award_amount_numeric, report_url
            FROM agency_award WHERE native_ref IN ('VAC 19632','VAC 20076','VAC 20116','VAC 20453') ORDER BY 1
        """) == [
            ("VAC 19632", "GHD Inc.", None, "$183,358", 183358, review.url("2020") + "#page=1"),
            ("VAC 20076", "Eurotech Safety Inc.", "2020-04-27", "$316,565", 316565, apr),
            ("VAC 20116", "Trinity Services Ltd", "2020-04-27", "Up to $754,917.50", None, apr),
            ("VAC 20453", "Trinity Services Ltd", "2020-12-15", "$60,000", 60000, dec),
        ]
        assert _rows(conn, "SELECT count(*) FROM background_pdf WHERE kind='tchc_votes'") == [(2,)]
        assert not _rows(conn, """
            SELECT * FROM agency_award WHERE award_amount_numeric IN (1054918,754917,846500,556500)
            OR staff_report_url IS NOT NULL
        """)
        assert _rows(conn, "SELECT native_ref FROM agency_award WHERE award_amount_numeric=183358") == [("VAC 19632",)]
        assert not _rows(conn, "SELECT * FROM agency_bid")


def _earlier_changes(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)[BUYER]
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    with monkeypatch.context() as old:
        old.setattr(review, "APPROVALS", [])
        orders = review._DATA["orders"]
        old.setitem(orders, "changes", [c for c in orders["changes"] if c[2] != "CO-VAC-19632"])
        review.import_legacy(conn, tmp_path)
    assert _rows(conn, """
        SELECT award_date,award_amount,award_amount_numeric,report_url FROM agency_award WHERE native_ref='VAC 20116'
    """) == [(None, "$1,054,918", 1054918, review.url("2020") + "#page=1")]
    return buyer


def test_annual_change_upgrade_preserves_ids_and_other_annual_amounts(conn, tmp_path, monkeypatch):
    _earlier_changes(conn, tmp_path, monkeypatch)
    before = _rows(conn, "SELECT id,native_ref,supplier_name_raw FROM agency_award ORDER BY id")
    unchanged = "SELECT * FROM agency_award WHERE native_ref NOT IN ('VAC 19632','VAC 20076','VAC 20116','VAC 20453')"
    retained = _rows(conn, unchanged)
    assert review.import_legacy(conn, tmp_path) == {"agency_solicitation": 1, "agency_bid": 0, "agency_award": 4}
    assert _rows(conn, "SELECT id,native_ref,supplier_name_raw FROM agency_award ORDER BY id")[:-1] == before
    assert _rows(conn, unchanged) == retained
    assert not any(review.import_legacy(conn, tmp_path).values())


@pytest.mark.parametrize("problem", ["missing", "changed", "receipt", "date", "amount", "lot", "page",
                                     "other", "bid", "duplicate", "conflicting_source", "repeat", "abort"])
def test_incomplete_or_changed_approvals_leave_the_old_collection_intact(conn, tmp_path, monkeypatch, problem):
    buyer = _earlier_changes(conn, tmp_path, monkeypatch)
    url, path, digest = next(tchc_votes.documents(tmp_path, keys=["board_2020_12_15"]))
    if problem == "missing":
        path.unlink()
    elif problem == "changed":
        path.write_bytes(b"<html>Changed")
    elif problem == "receipt":
        db.upsert_row(conn, BackgroundPdf(url, kind="tchc_votes", sha256=digest), overwrite=False)
        conn.execute("UPDATE background_pdf SET http_status=404 WHERE url=?", (url,))
    elif problem == "other":
        db.upsert_row(conn, AgencyAward(buyer, "VAC-20116", "Other", "$29", source="other"), overwrite=False)
    elif problem == "bid":
        db.upsert_row(conn, AgencyBid(buyer, "VAC 20116", "Other", source="other"), overwrite=False)
    elif problem == "duplicate":
        db.upsert_row(conn, AgencyAward(buyer, "VAC 20116", "Other", "$21", source="tchc_history"), overwrite=False)
    elif problem == "repeat":
        monkeypatch.setattr(review, "APPROVALS", [*review.APPROVALS, review.APPROVALS[0]])
    elif problem == "abort":
        conn.execute("""
            CREATE TEMP TRIGGER fail_change BEFORE UPDATE ON agency_award WHEN NEW.native_ref='VAC 20453'
            BEGIN SELECT RAISE(ABORT, 'interrupted'); END
        """)
    else:
        clause = {"date": "award_date='2018-01-01'", "amount": "award_amount_numeric=99", "lot": "lot='Elsewhere'",
                  "page": "report_url='other'", "conflicting_source": "source='other'"}[problem]
        conn.execute(f"UPDATE agency_award SET {clause} WHERE native_ref='VAC 20116'")
    tables = ("agency_solicitation", "agency_award", "agency_bid", "background_pdf")
    before = [_rows(conn, f"SELECT * FROM {t} ORDER BY id") for t in tables]
    error = {"missing": FileNotFoundError, "abort": sqlite3.IntegrityError}.get(problem, ValueError)
    with pytest.raises(error):
        review.import_legacy(conn, tmp_path)
    assert [_rows(conn, f"SELECT * FROM {t} ORDER BY id") for t in tables] == before


def test_repeat_changes_use_the_parent_calls_without_inventing_origin_prices(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    for _ in range(2):
        review.import_legacy(conn, tmp_path)
        assert _rows(conn, """
            SELECT native_ref,supplier_name_raw,award_amount,report_url FROM agency_award
            WHERE native_ref IN ('RFP 167/14','RFP 17185','RFQ 18196') AND lot LIKE 'Change order%'
            ORDER BY native_ref,award_amount
        """) == [
            ("RFP 167/14", "Universal Cleaning & Painting Ltd.", "$542,013", review.url("2018") + "#page=1"),
            ("RFP 17185", "Mekker Construction O/A Zero Defects", "$408,768", review.url("2019") + "#page=1"),
            ("RFQ 18196", "Tritan Inc. (Formerly Tritan Building Restoration)", "$565,000", review.url("2019") + "#page=1"),
            ("RFQ 18196", "Trinity Services Ltd.", "$745,188", review.url("2019") + "#page=1"),
        ]
        assert _rows(conn, """
            SELECT lot FROM agency_award WHERE native_ref='RFQ 18196' ORDER BY award_amount
        """) == [
            ("Change order for constructor services at 2190 Ellesmere",),
            ("Change order for asbestos abatement at 40 Falstaff Avenue",),
        ]
        assert not _rows(conn, "SELECT * FROM agency_bid")


def test_shared_rosters_additions_and_later_board_increase_are_separate(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)[BUYER]
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    db.upsert_row(conn, AgencySolicitation(
        buyer, "TCHC:2020-60", "Additional spending for demand general repairs, VAC 20315 under RFP 18036",
        "awarded", source="tchc_votes",
    ), overwrite=False)
    db.upsert_row(conn, AgencyAward(
        buyer, "TCHC:2020-60", "G&G Contracting", award_date="2020-09-25", source="tchc_votes",
    ), overwrite=False)
    db.upsert_row(conn, AgencyAward(
        buyer, "RFP 21008", "Original", award_date="2021-07-22", source="tchc_board",
    ), overwrite=False)
    for _ in range(2):
        review.import_legacy(conn, tmp_path)
        assert _rows(conn, """
            SELECT native_ref,count(*),count(award_amount),count(award_date),count(lot)
            FROM agency_award WHERE native_ref IN (
                'RFVQ 17181','RFVQ 18024','RFP 18036','RFP 18038','RFP 18295','RFP 18296',
                'VAC 21512','TCHC:2020-60','RFP 21008') GROUP BY 1 ORDER BY 1
        """) == [
            ("RFP 18036", 2, 0, 0, 0), ("RFP 18038", 6, 0, 0, 0), ("RFP 18295", 1, 0, 0, 0),
            ("RFP 18296", 1, 0, 0, 0), ("RFP 21008", 1, 0, 1, 0), ("RFVQ 17181", 6, 0, 0, 0),
            ("RFVQ 18024", 1, 1, 0, 0), ("TCHC:2020-60", 1, 0, 1, 0), ("VAC 21512", 2, 0, 0, 0),
        ]
        assert _rows(conn, """
            SELECT supplier_name_raw,report_url,award_amount FROM agency_award
            WHERE native_ref IN ('RFVQ 18024','VAC 21512','RFP 18295') ORDER BY supplier_name_raw
        """) == [
            ("Biview Building Service Ltd.", review.url("2019") + "#page=2", None),
            ("Campbell Moving Services.", review.url("2018") + "#page=5", "$2,000,000"),
            ("Malomar Construction and Renovation", review.url("2021") + "#page=1", None),
            ("Multitech 2000 Contracting", review.url("2021") + "#page=1", None),
        ]
        assert not _rows(conn, "SELECT * FROM agency_award WHERE award_amount_numeric IN (12250000,37500000)")
        assert not _rows(conn, "SELECT * FROM agency_bid")


@pytest.mark.parametrize("case", ["amount", "duplicate", "empty", "overlap", "title", "changed_vote", "other_source"])
def test_unpriced_rosters_and_changes_refuse_conflicting_authorities(conn, tmp_path, monkeypatch, case):
    buyer = seed_buyers(conn)[BUYER]
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    item = next(item for item in review.HISTORY if item["reference"] == "RFP-18295")
    if case == "amount":
        monkeypatch.setitem(item, "amount", "$37,500,000")
    elif case == "duplicate":
        monkeypatch.setitem(item, "roster", [*item["roster"], item["roster"][0].upper()])
    elif case == "empty":
        monkeypatch.setitem(item, "roster", [])
    elif case == "overlap":
        db.upsert_row(conn, AgencyBid(buyer, "RFP-167/14", "Other", source="other"), overwrite=False)
    elif case == "title":
        db.upsert_row(conn, PortalListing(buyer, PORTAL + "4973", title="Reissue of RFP 167-14"), overwrite=False)
    else:
        title = "Additional spending for demand general repairs, VAC 20315 under RFP 18036"
        db.upsert_row(conn, AgencySolicitation(
            buyer, "TCHC:2020-60", title + (" (changed)" if case == "changed_vote" else ""),
            "awarded", source="other" if case == "other_source" else "tchc_votes",
        ), overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError, match="roster|overlap"):
        review.import_legacy(conn, tmp_path)
    assert conn.total_changes == before


def test_early_rosters_upgrade_an_annual_copy_without_touching_prior_approvals(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    with monkeypatch.context() as previous:
        previous.setitem(review._DATA["orders"], "additional", [])
        previous.setattr(review, "HISTORY", [row for row in review.HISTORY if row["reference"] not in {
            "RFVQ-17181", "RFVQ-18024", "RFP-18036", "RFP-18038", "RFP-18295", "RFP-18296",
        }])
        assert review.import_legacy(conn, tmp_path) == {
            "agency_solicitation": 148, "agency_award": 175, "agency_bid": 0,
        }
    baseline = _rows(conn, "SELECT * FROM agency_award ORDER BY id")
    assert review.import_legacy(conn, tmp_path) == {"agency_solicitation": 10, "agency_award": 23, "agency_bid": 0}
    assert _rows(conn, "SELECT * FROM agency_award ORDER BY id")[:len(baseline)] == baseline
    assert not any(review.import_legacy(conn, tmp_path).values())


def test_west_pest_award_upgrade_keeps_one_notice_and_the_exact_two_year_limit(conn, archive, tmp_path):
    portal = PORTAL + "41100"
    db.upsert_row(conn, AgencyAward(
        archive, portal, "Safe Guard Inc 24/7 O/A Termi Guard 24/7", "$494,610",
        source="tchc_awards", report_url=review.url("2021") + "#page=2",
    ), overwrite=False)
    row_id = conn.execute("SELECT id FROM agency_award WHERE native_ref=?", (portal,)).fetchone()[0]
    for _ in range(2):
        review.import_awards(conn, tmp_path)
        assert _rows(conn, """
            SELECT id,supplier_name_raw,award_amount,award_amount_numeric,award_date,report_url,staff_report_url
            FROM agency_award WHERE native_ref LIKE '%/41100'
        """) == [(
            row_id, "Safe Guard Inc 24/7 O/A Termi Guard 24/7", "$494,609.92", 494609.92,
            "2021-08-27", review.url("2021") + "#page=2", _WEST_REPORT,
        )]
        assert not _rows(conn, "SELECT * FROM agency_bid WHERE native_ref LIKE '%/41100'")
        assert not _rows(conn, """
            SELECT * FROM agency_award WHERE award_amount_numeric IN (494610,247304.96,217630)
        """)


@pytest.mark.parametrize("problem", ["missing", "hash", "kind", "failed", "altered", "incomplete", "other"])
def test_west_approval_requires_unchanged_report_and_annual_record(conn, tmp_path, archive, problem):
    if problem == "missing":
        conn.execute("DELETE FROM background_pdf WHERE url=?", (_WEST_REPORT,))
    elif problem in {"hash", "kind", "failed"}:
        clause = {"hash": "sha256='new'", "kind": "kind='other'", "failed": "http_status=404"}[problem]
        conn.execute(f"UPDATE background_pdf SET {clause} WHERE url=?", (_WEST_REPORT,))
    elif problem == "other":
        db.upsert_row(conn, AgencyAward(archive, "RFP 21059", "Other", source="other"), overwrite=False)
    else:
        db.upsert_row(conn, AgencyAward(
            archive, PORTAL + "41100", "Safe Guard Inc 24/7 O/A Termi Guard 24/7",
            "$494,611" if problem == "altered" else "$494,609.92", source="tchc_awards",
            report_url=review.url("2021") + "#page=2",
        ), overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError, match="TCHC"):
        review.import_awards(conn, tmp_path)
    assert conn.total_changes == before


def _change_archive(conn, tmp_path, monkeypatch):
    from toronto_bids.sources import tchc_decisions

    buyer = seed_buyers(conn)[BUYER]
    _stage(tmp_path, monkeypatch, review.LEGACY_REPORTS)
    support = {}
    for decision in tchc_decisions.EVIDENCE["decision"]:
        ref = decision["ref"]
        if ref not in ("RFP 17296", "RFP 18315", "VAC 18514"):
            continue
        for report in decision["reports"]:
            path, digest = report[:2]
            url = tchc_decisions.BASE + path
            db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
            support.setdefault(ref, url)
        if ref == "VAC 18514":
            continue
        # The prior release used a change as the title, with the committee report as staff evidence.
        title = {
            "RFP 17296": "Change Order: Employee Benefits Carrier Services (additional spend within original term "
                         "Year 1 to 5 plus one additional year extension)",
            "RFP 18315": "Change Order: Additional Funding for Third-Party Security Services",
        }[ref]
        db.upsert_row(conn, AgencySolicitation(
            buyer, ref, title=title, status="awarded", source="tchc_board",
        ), overwrite=False)
        (supplier, amount), = decision["awards"]
        day = decision["date"].isoformat()
        minutes = tchc_decisions.BASE + tchc_decisions.EVIDENCE["minutes"][day][0]
        db.upsert_row(conn, AgencyAward(
            buyer, ref, supplier, amount, source="tchc_board", award_date=day,
            report_url=f"{minutes}#page={decision['page']}", staff_report_url=url,
        ), overwrite=False)
    return buyer, support


def test_2018_annual_winning_totals_stay_distinct_from_original_awards_and_later_changes(conn, tmp_path, monkeypatch):
    buyer, support = _change_archive(conn, tmp_path, monkeypatch)
    before = _rows(conn, "SELECT * FROM agency_award WHERE source='tchc_board' ORDER BY id")
    stats = review.import_legacy(conn, tmp_path)
    assert stats == {"agency_solicitation": 158, "agency_award": 200, "agency_bid": 2}
    assert not any(review.import_legacy(conn, tmp_path).values())
    assert _rows(conn, "SELECT * FROM agency_award WHERE source='tchc_board' ORDER BY id") == before
    assert _rows(conn, """
        SELECT native_ref,bidder_name_raw,bid_price,result_stage,price_header,status,report_url
        FROM agency_bid WHERE source='tchc_history' ORDER BY native_ref
    """) == [
        ("RFP 17296", "Medavie Blue Cross", "$64,306,384", "Winning bid (five-year spending estimate)",
         "Total of Winning Bids", "not_stated", review.url("2018") + "#page=1"),
        ("RFP 18315", "G4S Secure Solutions (Canada) Ltd", "$43,000,000", "Winning bid (approval ceiling)",
         "Total of Winning Bids", "not_stated", review.url("2018") + "#page=3"),
    ]
    assert _rows(conn, """
        SELECT a.native_ref,a.supplier_name_raw,a.award_amount,a.award_date,a.lot,a.report_url,a.staff_report_url
        FROM agency_award a JOIN agency_solicitation s USING(buyer_id,native_ref)
        WHERE a.source='tchc_history' AND s.source='tchc_board' ORDER BY a.native_ref
    """) == [
        ("RFP 17296", "Medavie Inc. (operating as Medavie Blue Cross)", "$64,306,384.00", "2018-02-23",
         "Original contract, VAC 18022", support["RFP 17296"] + "#page=6", support["RFP 17296"]),
        ("RFP 18315", "G4S Canada", "$42,358,247.00", "2018-09-27",
         "Original contract, VAC 18514", support["VAC 18514"] + "#page=4", support["RFP 18315"]),
    ]
    # Reconstruct an interrupted upgrade, then add a bid without adding another award.
    conn.execute("DELETE FROM agency_bid WHERE buyer_id=? AND native_ref='RFP 18315'", (buyer,))
    assert review.import_legacy(conn, tmp_path) == {"agency_solicitation": 0, "agency_award": 0, "agency_bid": 1}


@pytest.mark.parametrize("change", [
    "missing", "superseded", "hash", "kind", "title", "link", "source", "day", "supplier", "change_amount",
    "motion", "staff", "conflict", "extra_bid", "notice", "heading",
])
@pytest.mark.parametrize("upgrading", [False, True])
def test_2018_original_contracts_require_the_same_evidence_and_change(conn, tmp_path, monkeypatch, change, upgrading):
    buyer, support = _change_archive(conn, tmp_path, monkeypatch)
    if upgrading:
        review.import_legacy(conn, tmp_path)
    if change == "missing":
        conn.execute("DELETE FROM background_pdf WHERE url=?", (support["VAC 18514"],))
    elif change in ("superseded", "hash", "kind"):
        clause = {"superseded": "http_status=404", "hash": "sha256='changed'", "kind": "kind='other'"}[change]
        conn.execute(f"UPDATE background_pdf SET {clause} WHERE url=?", (support["RFP 17296"],))
    elif change in ("title", "link", "source"):
        clause = {"title": "title='Other'", "link": "portal_url='different'", "source": "source='other'"}[change]
        conn.execute(f"UPDATE agency_solicitation SET {clause} WHERE native_ref='RFP 18315'")
    elif change in ("day", "supplier", "change_amount", "motion", "staff"):
        clause = {"day": "award_date='2023-06-28'", "supplier": "supplier_name_raw='G4S Canada'",
                  "change_amount": "award_amount='$70,659,850'", "motion": "report_url='different'",
                  "staff": "staff_report_url='different'"}[change]
        conn.execute(f"UPDATE agency_award SET {clause} WHERE source='tchc_board' AND native_ref='RFP 18315'")
    elif change == "heading":
        conn.execute("DELETE FROM agency_solicitation WHERE native_ref='RFP 17296'")
    elif change == "conflict":
        db.upsert_row(conn, AgencyAward(
            buyer, "VAC 18514", "G4S Canada", "$42,358,247", source="tchc_board",
        ), overwrite=False)
    elif change == "notice":
        db.upsert_row(conn, PortalListing(buyer, PORTAL + "17296", "RFP-17296", source="bonfire"), overwrite=False)
    else:
        db.upsert_row(conn, AgencyBid(
            buyer, "RFP 17296", "Medavie Blue Cross", "$64,306,384", source="tchc_board",
        ), overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError):
        review.import_legacy(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("history_first", [True, False])
def test_2018_history_and_board_upgrade_converge_and_hold_pending_changes(conn, tmp_path, monkeypatch, history_first):
    from toronto_bids.sources import tchc_decisions

    buyer, support = _change_archive(conn, tmp_path, monkeypatch)
    for decision in tchc_decisions.EVIDENCE["decision"]:
        if "original" not in decision:
            continue
        for _, digest, _, reference, day, check in decision["reports"]:
            contract = dict(
                reference=reference, title=check["title"], decision_date=day, solicitation_type=check["kind"],
                stage="single_stage", awards=[dict(supplier_name=n, amount_raw=a) for n, a in decision["awards"]],
            )
            db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": [contract]}))
    if history_first:
        review.import_legacy(conn, tmp_path)
    backfill_from_extraction(conn, "tchc")
    if not history_first:
        review.import_legacy(conn, tmp_path)
    assert not any(review.import_legacy(conn, tmp_path).values())
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, """
        SELECT s.native_ref,s.title,a.award_date,a.award_amount,a.source FROM agency_solicitation s
        JOIN agency_award a USING(buyer_id,native_ref) WHERE s.source='tchc_board' ORDER BY 1,3
    """) == [
        ("RFP 17296", "Employee benefit carrier services (original contract and extension)",
         "2018-02-23", "$64,306,384.00", "tchc_history"),
        ("RFP 17296", "Employee benefit carrier services (original contract and extension)",
         "2022-07-28", "$30,038,993.86", "tchc_board"),
        ("RFP 18315", "Security, fire picket and key holder services (original contract and increase)",
         "2018-09-27", "$42,358,247.00", "tchc_history"),
        ("RFP 18315", "Security, fire picket and key holder services (original contract and increase)",
         "2022-06-28", "$28,301,603", "tchc_board"),
    ]
    rows = "SELECT id,native_ref,supplier_name_raw,award_amount,award_date,staff_report_url FROM agency_award ORDER BY id"
    retained = _rows(conn, rows)
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (support["RFP 18315"],))
    with pytest.raises(RuntimeError, match="Pending TCHC"):
        backfill_from_extraction(conn, "tchc")
    with pytest.raises(ValueError, match="changed TCHC contract evidence"):
        review.import_legacy(conn, tmp_path)
    assert _rows(conn, rows) == retained
    assert _rows(conn, "SELECT count(*) FROM agency_bid WHERE source='tchc_history'") == [(2,)]
