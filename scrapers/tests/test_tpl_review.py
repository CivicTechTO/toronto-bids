"""Verify TPL approvals, extensions and submitted bids in the exported buyer record."""

from importlib import resources
import json
import tomllib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.export.document import build_export_document
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import PortalListing
from toronto_bids.store import db

_BASE = "https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/"
_REPORTS = tomllib.loads(
    resources.files("toronto_bids.data").joinpath("tpl_review.toml").read_text(encoding="utf-8")
)


def cache(conn, key, *contracts, sha=None):
    url = _BASE + _REPORTS[key]["path"]
    sha = sha or _REPORTS[key]["sha256"]
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'agency_board', ?)", (url, sha))
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    conn.commit()
    return url


def award(supplier, amount, **fields):
    return dict(awards=[dict(supplier_name=supplier, amount_raw=amount)], **fields)


def export(conn):
    backfill_from_extraction(conn, "tpl")
    return next(b for b in build_export_document(conn)["buyers"] if b["slug"] == "toronto-public-library")


def test_joint_fire_call_keeps_the_library_award_and_increase_distinct(conn):
    buyer_id = seed_buyers(conn)["toronto-public-library"]
    vendor = "Eurotech Safety Inc."
    later = cache(conn, "fire_increase", award(vendor, "$1,467,242", bids=[{"supplier_name": vendor}]))
    earlier = cache(conn, "fire", award(vendor, "$273,885"))
    conn.executemany("INSERT INTO agency_solicitation(buyer_id,native_ref,source) VALUES (?,?,'tpl_board')",
                     [(buyer_id, later), (buyer_id, earlier)])
    before = list(conn.execute("SELECT result_json FROM extraction_cache"))
    for _ in range(2):
        tpl = export(conn)
        assert [r["native_ref"] for r in tpl["solicitations"]] == ["DOC2991939737"]
        assert {(a["native_ref"], a["award_date"], a["award_amount"], a["report_url"]) for a in tpl["awards"]} == {
            ("DOC2991939737", "2022-02-28", "$273,885", _BASE + "2025/05/04-minutes-february-28-mtg-draft.pdf"),
            ("DOC2991939737", "2025-01-27", "$1,467,242", _BASE + "2025/05/04-january-27-minutes.pdf"),
        }
        [bid] = tpl["bids"]
        assert (bid["native_ref"], bid["bidder_name_raw"], bid["bid_price"]) == ("DOC2991939737", vendor, None)
        assert bid["report_url"] == earlier
        assert bid["result_stage"] == "Joint RFP, Toronto Public Library portfolio"
    assert list(conn.execute("SELECT result_json FROM extraction_cache")) == before


def test_architecture_and_construction_increases_retain_separate_originals(conn):
    seed_buyers(conn)
    tender = cache(conn, "york_tender", award("BDA Inc.", "$8,544,000"))
    firm = "Diamond Schmitt Architects"
    cache(conn, "york_architect", award(firm, "$623,700", reference="RFP TPL 125-2017"))
    cache(conn, "york_increase", award("BDA Inc.", "$11.044 million"),
          award(firm, "$1.044 million", decision_date="2018-05-28"))
    tpl = export(conn)
    assert {(a["native_ref"], a["award_date"], a["award_amount"]) for a in tpl["awards"]} == {
        (tender, None, "$8,544,000"), (tender, "2021-04-26", "$11.044 million"),
        ("TPL 125-2017", "2018-05-28", "$623,700"), ("TPL 125-2017", None, "$1.044 million"),
    }
    assert not tpl["bids"]


def test_phase_one_approval_is_present_once_before_and_after_the_original_is_cached(conn):
    seed_buyers(conn)
    firm = "Diamond Schmitt Architects"
    old = cache(conn, "nycl", award(firm, "$0.700 million"), award(firm, None, bids=[{"supplier_name": firm}]))
    tpl = export(conn)
    assert {(a["native_ref"], a["award_date"], a["award_amount"]) for a in tpl["awards"]} == {
        (old + "#1", "2017-05-15", "$0.700 million"),
        ("TPL 061-2014", "2015-03-23", "approximately $828,500"),
    }
    original = cache(conn, "nycl_phase_one", award("Diamond and Schmitt Architects Inc.", "$828,500"))
    tpl = export(conn)
    assert len(tpl["awards"]) == 2
    [bid] = tpl["bids"]
    assert (bid["report_url"], bid["native_ref"], bid["bid_price"]) == (original, "TPL 061-2014", None)


def test_north_york_authorization_does_not_price_the_architects_proposal(conn):
    seed_buyers(conn)
    vendor = "Diamond and Schmitt Architects Inc."
    components = ("approximately $753,500 plus $75,000 for specialized consulting services for a "
                  "total cost of approximately $828,500 [excluding Harmonized Sales Tax (HST)]")
    original = cache(conn, "nycl_phase_one", award(vendor, components, reference="TPL 061-2014",
                     bids=[dict(supplier_name=vendor, status="not_stated")]))
    tpl = export(conn)
    [bid], [decision] = tpl["bids"], tpl["awards"]
    assert (bid["result_stage"], bid["bid_price"]) == ("RFP evaluation, Phase 2 interview", None)
    assert (decision["award_amount"], decision["staff_report_url"], decision["award_date"]) == (
        "approximately $828,500", original, "2015-03-23")


@pytest.mark.parametrize("changes", [dict(awards=[dict(supplier_name="Diamond Schmitt Architects", amount_raw="$1")]),
                                    dict(reference="TPL 000-2014"), dict(bids=[dict(supplier_name="Other")])])
def test_changed_north_york_claim_stops_the_review(conn, changes):
    seed_buyers(conn)
    cache(conn, "nycl_phase_one", award("Diamond Schmitt Architects", "$828,500") | changes)
    with pytest.raises(RuntimeError, match="TPL 061-2014"):
        export(conn)


def test_furniture_limits_stay_with_the_decisions_when_the_original_arrives(conn):
    buyer = seed_buyers(conn)["toronto-public-library"]
    poi = "POI Business Interiors"
    combined = "Patrick Cassidy and Contemporary Office Interiors"
    firms = {"Patrick Cassidy", "Contemporary Office Interiors"}
    first = cache(conn, "poi_furniture", award(poi, "approximately $3 million"))
    earlier = _BASE + _REPORTS["cassidy_furniture"]["path"]
    later = cache(conn, "furniture", award(poi, "$4.4 million"), award(combined, "$2 million"))
    # A previous replay attached the 2025 title to the earlier decision.
    conn.execute("""INSERT INTO agency_solicitation(buyer_id,native_ref,title,source)
                    VALUES (?,?, 'Furniture for 2025', 'tpl_board')""", (buyer, earlier))
    conn.commit()
    for have_original in (False, True):
        if have_original:
            cache(conn, "cassidy_furniture", award(combined, "$1,500,000"))
        before = list(conn.execute("SELECT result_json FROM extraction_cache"))
        for _ in range(2):
            tpl = export(conn)
            assert not tpl["bids"]
            assert {(a["native_ref"], a["award_amount"]) for a in tpl["awards"]
                    if a["supplier_name_raw"] == poi} == {(first, "approximately $3 million"), (first, "$4.4 million")}
            shared = [a for a in tpl["awards"] if a["supplier_name_raw"] != poi]
            assert len(shared) == 4
            assert all(a["award_amount"] is None and a["award_amount_numeric"] is None
                       and not a["value_confidential"] for a in shared)
            assert {(a["native_ref"], a["supplier_name_raw"], a["award_date"], a["report_url"], a["staff_report_url"])
                    for a in shared} == {
                (ref, name, date, _BASE + "2025/05/" + minutes, staff)
                for name in firms for ref, date, minutes, staff in (
                    (earlier, "2023-09-18", "04-september-18-minutes.pdf", earlier if have_original else later),
                    (later + "#2", "2025-01-27", "04-january-27-minutes.pdf", later),
                )
            }
            titles = {s["native_ref"]: s["title"] for s in tpl["solicitations"]}
            assert len(titles) == 3
            assert "$1,500,000" in titles[earlier] and "$2 million" in titles[later + "#2"]
        assert list(conn.execute("SELECT result_json FROM extraction_cache")) == before


def test_original_furniture_report_alone_keeps_both_suppliers_without_allocating_the_limit(conn):
    seed_buyers(conn)
    original = cache(conn, "cassidy_furniture", dict(awards=[
        dict(supplier_name="Patrick Cassidy", amount_raw="$1,500,000"),
        dict(supplier_name="Contemporary Office Interiors", amount_raw="$1,500,000"),
    ]))
    tpl = export(conn)
    assert [(a["native_ref"], a["supplier_name_raw"], a["award_amount"], a["award_date"]) for a in tpl["awards"]] == [
        (original, "Contemporary Office Interiors", None, "2023-09-18"),
        (original, "Patrick Cassidy", None, "2023-09-18"),
    ]
    assert not tpl["bids"]


@pytest.mark.parametrize("changes", [
    [], [award("Other supplier", "$2 million")],
    [award("Patrick Cassidy and Contemporary Office Interiors", "$3 million")],
    [award("Patrick Cassidy and Contemporary Office Interiors", "$2 million", bids=[{"supplier_name": "Bidder"}])],
    [award("Patrick Cassidy and Contemporary Office Interiors", "$2 million", reference="Other call")],
    [dict(awards=[dict(supplier_name=name, amount_raw="$1 million")
                  for name in ("Patrick Cassidy", "Contemporary Office Interiors")])],
])
def test_unverified_furniture_claim_cannot_supply_the_earlier_authorization(conn, changes):
    seed_buyers(conn)
    cache(conn, "furniture", award("POI Business Interiors", "$4.4 million"), *changes)
    with pytest.raises(RuntimeError, match="furniture"):
        export(conn)
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()


def test_furniture_recap_does_not_override_a_different_earlier_pdf(conn):
    seed_buyers(conn)
    combined = "Patrick Cassidy and Contemporary Office Interiors"
    cache(conn, "cassidy_furniture", award("Separate vendor", "$1,500"), sha="other-version")
    assert export(conn)["awards"][0]["supplier_name_raw"] == "Separate vendor"
    cache(conn, "furniture", award("POI Business Interiors", "$4.4 million"), award(combined, "$2 million"))
    with pytest.raises(RuntimeError, match="Reviewed TPL report changed"):
        export(conn)
    assert [a[0] for a in conn.execute("SELECT supplier_name_raw FROM agency_award")] == ["Separate vendor"]


def test_carried_amount_controls_only_the_reviewed_noncompetitive_contract(conn):
    seed_buyers(conn)
    url = cache(conn, "crisis", award("Gerstein Crisis Centre", "$5,242,987"),
                award("TAIBU Community Health Centre", "$1,413,410"))
    tpl = export(conn)
    assert [(a["native_ref"], a["award_amount"]) for a in tpl["awards"]] == [
        (url + "#1", "$5,242,987"), (url + "#2", "$1,413,140")
    ]
    assert not tpl["bids"]


def test_a_named_deer_park_bid_does_not_generate_the_other_six_or_include_contingency(conn):
    seed_buyers(conn)
    vendor = "Struct-Con Construction Limited"
    cache(conn, "deer_park", award(vendor, "$788,207", reference="142-24-TPL-RFT",
          declared_submissions=7, bids=[{"supplier_name": vendor, "amount_raw": "$788,207"}]))
    tpl = export(conn)
    [bid] = tpl["bids"]
    assert (bid["bid_price"], bid["hst_basis"]) == ("$788,207", "excluding")
    assert tpl["awards"][0]["award_date"] == "2025-02-24"


def _branch_tender(*rows, reference=None, count=13):
    return dict(
        reference=reference, solicitation_type="RFT", declared_submissions=count, declared_compliant=count,
        bids=[dict(supplier_name=name, amount_raw=amount, status="compliant") for name, amount in rows],
        awards=[dict(supplier_name=name, amount_raw=amount) for name, amount in rows],
    )


def _six_roofs():
    return _branch_tender(
        ("Proteck Roofing and Sheet Metal Inc.",
         "$675,155.00 (Eatonville); $335,588.00 (Evelyn Gregory); $489,134.00 (McGregor Park)"),
        ("Sinclair Industrial Roofing Inc.", "$182,934.33 (Humber Bay)"),
        ("Semple Gooder Roofing Corporation", "$48,274.00 (Richview)"),
        ("Tectra Group Inc.", "$258,507.25 (Runnymede)"),
    )


def test_two_roofing_competitions_keep_only_the_six_and_nine_published_low_bids(conn):
    seed_buyers(conn)
    first = cache(conn, "roofing_2023", _six_roofs())
    second = cache(conn, "roofing_2025", _branch_tender(
        ("Proteck Roofing & Sheet Metal Inc.", "$27,104"),
        ("Viana Roofing & Sheet Metal Ltd.", "$398,100"),
        ("Semple Gooder Roofing Corporation", "$81,633"),
        ("Always Roofing Ltd.", "$290,500"),
        reference="127-24-OECM-RFT",
    ))
    before = list(conn.execute("SELECT result_json FROM extraction_cache"))
    for _ in range(2):
        tpl = export(conn)
        assert len(tpl["solicitations"]) == 2
        assert len(tpl["bids"]) == len(tpl["awards"]) == 15
        earlier = [b for b in tpl["bids"] if b["report_url"] == first]
        later = [b for b in tpl["bids"] if b["report_url"] == second]
        assert {b["lot"]: b["bid_price_numeric"] for b in earlier} == {
            "Eatonville": 675155, "Evelyn Gregory": 335588, "McGregor Park": 489134,
            "Humber Bay": 182934.33, "Richview": 48274, "Runnymede": 258507.25,
        }
        assert {b["lot"]: b["bid_price_numeric"] for b in later} == {
            "Annette": 27104, "Downsview": 182400, "Spadina": 215700, "Daniel G. Hill": 29295,
            "Main Street": 36456, "S. Walter Stewart": 7072, "Davenport": 8810,
            "Elmbrook Park": 43250, "Taylor Memorial": 247250,
        }
        assert all(b["hst_basis"] == "excluding" and b["status"] == "compliant" for b in tpl["bids"])
        assert {(a["native_ref"], a["supplier_name_raw"], a["lot"], a["award_amount"]) for a in tpl["awards"]} == {
            (b["native_ref"], b["bidder_name_raw"], b["lot"], b["bid_price"]) for b in tpl["bids"]
        }
        assert {a["report_url"] for a in tpl["awards"] if a["staff_report_url"] == first} == {
            _BASE + "2025/05/04-april-24-minutes.pdf",
        }
        assert len({b["bidder_name_raw"] for b in earlier}) == len({b["bidder_name_raw"] for b in later}) == 4
        assert sum(b["bid_price_numeric"] for b in earlier) == pytest.approx(1989592.58)
        assert sum(b["bid_price_numeric"] for b in later) == 797337
        assert list(conn.execute("SELECT result_json FROM extraction_cache")) == before


@pytest.mark.parametrize("field", ["supplier_name", "amount_raw", "status"])
def test_changed_roof_bid_cannot_inherit_the_reviewed_branch_schedule(conn, field):
    seed_buyers(conn)
    report = _six_roofs()
    report["bids"][0][field] = "changed"
    cache(conn, "roofing_2023", report)
    with pytest.raises(RuntimeError, match="branch"):
        backfill_from_extraction(conn, "tpl")
    assert not list(conn.execute("SELECT * FROM agency_bid"))


def test_tax_exclusion_and_unpriced_commitments_match_only_the_reviewed_bids(conn):
    seed_buyers(conn)
    firm = "Proteck Roofing & Sheet Metal Inc."
    cache(conn, "roofing_2025", dict(reference="127-24-OECM-RFT", bids=[
        dict(supplier_name=firm, amount_raw="$27,104"),
        dict(supplier_name="Another bidder", amount_raw="$27,104"),
        dict(supplier_name="Always Roofing Ltd.", amount_raw="$1"),
    ]))
    waste = "Waste Management of Canada Corporation"
    cache(conn, "waste_2019", award(waste, "$544,586", bids=[
        dict(supplier_name=waste, amount_raw="$544,586", status="compliant"),
    ]))
    for _ in range(2):
        tpl = export(conn)
        assert {(b["bidder_name_raw"], b["bid_price"], b["hst_basis"]) for b in tpl["bids"]} == {
            (firm, "$27,104", "excluding"), ("Another bidder", "$27,104", None),
            ("Always Roofing Ltd.", "$1", None), (waste, None, None),
        }
        [decision] = tpl["awards"]
        assert (decision["supplier_name_raw"], decision["award_amount"]) == (waste, "$544,586")


def test_conflicting_original_blocks_linking_without_overwriting_published_rows(conn):
    seed_buyers(conn)
    cache(conn, "fire", award("Other vendor", "$55"), sha="different-pdf")
    assert export(conn)["awards"][0]["award_amount"] == "$55"
    cache(conn, "fire_increase", award("Eurotech Safety Inc.", "$1,467,242"))
    with pytest.raises(RuntimeError, match="Reviewed TPL report changed"):
        export(conn)
    assert [r[0] for r in conn.execute("SELECT award_amount FROM agency_award")] == ["$55"]


def test_wireless_transfer_keeps_only_the_original_bidder_when_both_reports_are_present(conn):
    seed_buyers(conn)
    later = cache(conn, "wireless_extension", award("Lanworks Inc.", "$1.292 million",
                  title="Wireless Service Solution – Extension of Contract"))
    tpl = export(conn)
    assert not tpl["bids"]
    assert tpl["awards"][0]["native_ref"] == later
    vendor = "IntelliGO Networks Inc."
    first = cache(conn, "wireless", award(vendor, "$2,000,902", title="Wireless Service Solution",
                  reference="RFP TPL 063-2017", solicitation_type="RFP", declared_submissions=3,
                  posted_date="2018-08-21"))
    for _ in range(2):
        tpl = export(conn)
        [call], [bid] = tpl["solicitations"], tpl["bids"]
        assert (call["native_ref"], call["title"], call["posted_date"]) == (
            "TPL 063-2017", "Wireless Service Solution", "2018-08-21")
        assert (bid["bidder_name_raw"], bid["report_url"]) == (vendor, first)
        assert {(a["native_ref"], a["supplier_name_raw"], a["award_amount"], a["award_date"],
                 a["report_url"], a["staff_report_url"]) for a in tpl["awards"]} == {
            ("TPL 063-2017", vendor, "approximately $2,000,902", "2018-11-19",
             _BASE + "2025/05/04-minutes-november-19.pdf", first),
            ("TPL 063-2017", "Lanworks Inc.", "$1.292 million", "2025-02-24",
             _BASE + "2025/05/04-february-24-minutes.pdf", later),
        }


def test_guard_increases_keep_both_contract_years_on_the_exact_2018_report(conn):
    seed_buyers(conn)
    amounts = [
        "$0.860 million increase for a revised value of $4.619 million (third year, September 1, 2020 to August 31, 2021)",
        "$0.700 million increase for a revised cost of $3.512 million (first optional year, September 1, 2021 to August 21, 2022)",
    ]
    later = cache(conn, "security_two_terms", dict(
        awards=[dict(supplier_name="Garda World", amount_raw=amount) for amount in amounts]))
    first = cache(conn, "security_2018", award("GardaWorld", "$11.609 million",
                  solicitation_type="RFP", declared_submissions=2, bids=[dict(supplier_name="GardaWorld")]))
    for _ in range(2):
        tpl = export(conn)
        assert [call["native_ref"] for call in tpl["solicitations"]] == [first]
        assert [b["bidder_name_raw"] for b in tpl["bids"]] == ["GardaWorld"]
        adoption = _BASE + "2025/05/06-minutes-august-16-special-mtg.pdf"
        terms = _BASE + "2025/05/04-minutes-June-22-mtg-DRAFT.pdf"
        assert {(a["award_amount"], a["staff_report_url"], a["award_date"], a["report_url"])
                for a in tpl["awards"]} == {
            ("$11.609 million", first, "2018-08-16", adoption),
            (amounts[0], later, "2021-06-22", terms), (amounts[1], later, "2021-06-22", terms),
        }


@pytest.mark.parametrize("changes", [
    {"reference": "TPL 001-2020"}, {"bids": [{"supplier_name": "Other firm"}]},
    {"awards": [{"supplier_name": "Lanworks Inc.", "amount_raw": "$1"}]},
])
def test_changed_extension_cannot_be_reassigned_to_an_original_competition(conn, changes):
    seed_buyers(conn)
    cache(conn, "wireless", award("IntelliGO Networks Inc.", "$2,000,902",
          reference="RFP TPL 063-2017", solicitation_type="RFP", declared_submissions=3))
    assert len(export(conn)["awards"]) == 1
    cache(conn, "wireless_extension", award("Lanworks Inc.", "$1.292 million") | changes)
    with pytest.raises(RuntimeError, match="TPL"):
        export(conn)
    assert [r[0] for r in conn.execute("SELECT award_amount FROM agency_award")] == ["approximately $2,000,902"]


def test_amendment_cannot_attach_to_a_changed_original_supplier(conn):
    seed_buyers(conn)
    cache(conn, "bridlewood_increase", award("BDA Inc.", "$255,829"))
    cache(conn, "bridlewood", award("Another contractor", "$8,771,532", reference="252-22-TPL-RFT"))
    with pytest.raises(RuntimeError, match="Reviewed TPL award changed"):
        export(conn)
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()


def test_changed_compliant_count_does_not_authorize_a_supplemental_bid(conn):
    seed_buyers(conn)
    cache(conn, "janitorial_2021", award("TBM Service Group", "$18,929,691.06",
          reference="236-21", solicitation_type="RFP", declared_compliant=3))
    with pytest.raises(RuntimeError, match="Conflicting TPL submission evidence"):
        export(conn)
    assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()


def test_month_only_issuance_does_not_supply_the_first_day_or_erase_a_known_day(conn):
    seed_buyers(conn)
    cache(conn, "shelving_2016", award("Ven-Rez Products Ltd.", "up to $1,200,000",
          solicitation_type="RFP", posted_date="2016-10-01"))
    assert export(conn)["solicitations"][0]["posted_date"] is None
    conn.execute("UPDATE agency_solicitation SET posted_date='2016-10-12'")
    conn.commit()
    assert export(conn)["solicitations"][0]["posted_date"] == "2016-10-12"


def test_report_url_stays_the_key_when_the_archived_notice_supplies_the_number(conn):
    buyer_id = seed_buyers(conn)["toronto-public-library"]
    portal = "https://torontopubliclibrary.bonfirehub.ca/opportunities/72702"
    notice = PortalListing(buyer_id, portal, "103-23-TPL-RFP", "SECURITY GUARD SERVICES",
                           closing_date="2024-01-12T16:00:00+00:00", source="bonfire")
    db.upsert_row(conn, notice, overwrite=False)
    later = cache(conn, "cancom_increase", award("Cancom Security", "$1,837,143", decision_date="2025-03-24"))
    assert export(conn)["solicitations"][0]["portal_url"] is None
    first = cache(conn, "security_2024", award("Cancom Security", "$34.139 million",
                  title="Security Guard Services", solicitation_type="RFP", declared_submissions=24,
                  closed_date="2024-01-12", posted_date="2023-12-03"))
    for _ in range(2):
        tpl = export(conn)
        [call], [bid] = tpl["solicitations"], tpl["bids"]
        assert (call["native_ref"], call["portal_url"]) == (first, portal)
        assert (bid["native_ref"], bid["report_url"]) == (first, first)
        assert {(a["native_ref"], a["award_date"], a["staff_report_url"] or a["report_url"])
                for a in tpl["awards"]} == {(first, "2024-03-25", first), (first, "2025-03-24", later)}


@pytest.mark.parametrize("change", [
    "UPDATE portal_listing SET title='Security guard services'",
    "UPDATE portal_listing SET closing_date='2024-01-12T18:00:00+00:00'",
    "INSERT INTO portal_listing(buyer_id,native_ref,portal_url) "
    "SELECT buyer_id,'RFP 103-23-TPL-RFP','https://example.org/repost' FROM portal_listing",
])
def test_repost_or_changed_notice_does_not_link_an_unnumbered_report(conn, change):
    buyer_id = seed_buyers(conn)["toronto-public-library"]
    notice = PortalListing(buyer_id, "https://torontopubliclibrary.bonfirehub.ca/opportunities/72702",
                           "103-23-TPL-RFP", "SECURITY GUARD SERVICES",
                           closing_date="2024-01-12T16:00:00+00:00", source="bonfire")
    db.upsert_row(conn, notice, overwrite=False)
    conn.execute(change)
    cache(conn, "security_2024", award("Cancom Security", "$34.139 million",
          title="Security Guard Services", solicitation_type="RFP", declared_submissions=24,
          closed_date="2024-01-12", posted_date="2023-12-03"))
    assert export(conn)["solicitations"][0]["portal_url"] is None


def test_reimagine_records_both_scored_design_categories_and_one_undivided_contract(conn):
    seed_buyers(conn)
    report = cache(conn, "trl_architect", award("IBI Group", "$1,376,405", solicitation_type="RFP",
                                                declared_submissions=5))
    tpl = export(conn)
    assert {(b["bidder_name_raw"], b["lot"], b["bid_price"], b["report_url"]) for b in tpl["bids"]} == {
        ("IBI Group", "Category 1 - Urban Design, Streetscaping & Open Space", None, report),
        ("IBI Group", "Category 2 - Interior Design & Space Planning", None, report),
    }
    assert [(a["award_amount"], a["lot"]) for a in tpl["awards"]] == [("$1,376,405", None)]


def test_funding_increase_keeps_both_original_proponents_and_the_approved_amounts(conn):
    seed_buyers(conn)
    first = "North York Community House"
    second = "WoodGreen Community Services"
    original = cache(conn, "financial_empowerment", dict(
        solicitation_type="RFP", declared_submissions=3, awards=[
            dict(supplier_name=first, amount_raw="$1,537,546.80"),
            dict(supplier_name=second, amount_raw="$523,006.50"),
        ],
    ))
    later = cache(conn, "financial_empowerment_increase", award(first, "$828,086"))
    tpl = export(conn)
    assert [r["native_ref"] for r in tpl["solicitations"]] == [original]
    assert {(b["bidder_name_raw"], b["lot"], b["report_url"], b["bid_price"]) for b in tpl["bids"]} == {
        (first, "Cedarbrae", original, None), (first, "Downsview", original, None),
        (first, "Flemingdon Park", original, None), (first, "Thorncliffe", original, None),
        (second, "Riverdale", original, None),
    }
    minutes = _BASE + "2025/11/2025-09-29-04-june-23-minutes.pdf"
    vote = _BASE + "2026/06/05-may-25-minutes.pdf"
    assert {(a["supplier_name_raw"], a["award_amount"], a["report_url"]) for a in tpl["awards"]} == {
        (first, "$1,537,546.80", minutes), (second, "$523,006.50", minutes), (first, "$828,086", vote),
    }
    [increase] = [a for a in tpl["awards"] if a["report_url"] == vote]
    assert (increase["staff_report_url"], increase["award_date"]) == (later, "2026-05-25")


def test_grounds_prices_keep_the_recommended_branch_scope_and_exclude_contingencies(conn):
    seed_buyers(conn)
    rodas = "Rodas McKnight Constructors Incorporated"
    hn = "H.N. Construction Limited"
    contract = _branch_tender((rodas, "$867,000"), (hn, "$339,000"), reference="123-26-TPL-RFT", count=6)
    cache(conn, "grounds_2026", contract)
    tpl = export(conn)
    assert {(b["bidder_name_raw"], b["lot"], b["bid_price"], b["hst_basis"]) for b in tpl["bids"]} == {
        (rodas, "Cedarbrae", "$867,000", "excluding"), (hn, "Humber Bay", "$339,000", "excluding"),
    }
    assert {(a["supplier_name_raw"], a["lot"], a["award_amount"]) for a in tpl["awards"]} == {
        (rodas, "Cedarbrae", "$867,000"), (hn, "Humber Bay", "$339,000"),
    }


def test_back_office_keeps_two_named_submitters_without_pricing_branch_groups(conn):
    seed_buyers(conn)
    vendors = ["Creative Concepts Construction", "MJK Construction Inc."]
    url = cache(conn, "back_office", dict(
        reference="148-26-TPL-RFT", solicitation_type="RFT", declared_submissions=4,
        bids=[], prequalified=["Unrelated contractor"],
        awards=[dict(supplier_name=name, amount_raw=price)
                for name, price in zip(vendors, ("$607,600", "$574,604"))],
    ))
    before = list(conn.execute("SELECT result_json FROM extraction_cache"))
    for _ in range(2):
        tpl = export(conn)
        assert [b["bidder_name_raw"] for b in tpl["bids"]] == vendors
        assert all(b["bid_price"] is None and b["report_url"] == url
                   and b["result_stage"] == "Tender submissions" for b in tpl["bids"])
        assert [a["award_amount"] for a in tpl["awards"]] == ["$607,600", "$574,604"]
        assert {(a["award_date"], a["staff_report_url"], a["report_url"]) for a in tpl["awards"]} == {
            ("2026-06-22", url, _BASE + "2026/09/04-june-22-minutes.pdf")
        }
    assert list(conn.execute("SELECT result_json FROM extraction_cache")) == before


def test_original_tender_is_priced_separately_from_its_increase_and_architect_fees(conn):
    seed_buyers(conn)
    team = "Ken Fukushima Architecture jointly with McCallum Sather Architects Inc."
    cache(conn, "centennial_architect", award(team, "$620,512", reference="TPL 092-2018",
          solicitation_type="RFP", declared_submissions=18))
    northern = cache(conn, "northern_exterior", award("Brown Daniels & Associates", "$615,145",
          reference="Purchase Order #0024540", solicitation_type="RFT", declared_submissions=4,
          closed_date="2014-11-15"))
    for _ in range(2):
        tpl = export(conn)
        assert {(b["bidder_name_raw"], b["result_stage"], b["bid_price"], b["hst_basis"]) for b in tpl["bids"]} == {
            (team, "RFP evaluation", None, None),
            ("Brown Daniels & Associates", "Original 2014 tender", "$441,145", "excluding"),
        }
        assert {(a["supplier_name_raw"], a["award_amount"], a["award_date"]) for a in tpl["awards"]} == {
            (team, "$620,512", "2019-02-25"), ("Ken Fukushima Architecture", None, None),
            ("Brown Daniels & Associates", "$441,145", "2014-11-24"),
            ("Brown Daniels & Associates", "$174,000", "2015-05-25"),
        }
        [consultant] = [s for s in tpl["solicitations"] if s["native_ref"] == northern + "#2"]
        assert "public realm" in consultant["title"]
        assert all(s["closing_date"] is None for s in tpl["solicitations"])


def test_only_identified_submissions_are_added_without_a_declared_total(conn):
    seed_buyers(conn)
    steeles = cache(conn, "steeles", award("BDA Inc.", "$733,700", solicitation_type="RFT"))
    hvac = cache(conn, "hvac_equipment_2026", award("BDA Inc.", "$1,020,057", solicitation_type="RFT",
                 declared_compliant=3, reference="199-26-TPL-RFT"))
    pest = cache(conn, "pest_2016", award("Orkin Canada", "$820,337", solicitation_type="RFP"))
    before = list(conn.execute("SELECT result_json FROM extraction_cache"))
    for _ in range(2):
        tpl = export(conn)
        assert len(tpl["bids"]) == 4
        assert {(b["report_url"], b["bidder_name_raw"], b["bid_price"], b["hst_basis"], b["lot"])
                for b in tpl["bids"]} == {
            (steeles, "BDA Inc.", "$667,000", "excluding", None),
            (hvac, "BDA Inc.", "$492,513", "excluding", "Highland Creek"),
            (hvac, "BDA Inc.", "$527,544", "excluding", "Runnymede"),
            (pest, "Orkin Canada", None, None, None),
        }
        assert {b["result_stage"] for b in tpl["bids"]} == {
            "Tender submissions", "Lowest compliant bid by branch", "Original 2016 RFP",
        }
        assert len(tpl["awards"]) == 7
        assert {(a["award_amount"], a["award_date"]) for a in tpl["awards"] if a["native_ref"] == pest} == {
            ("$162,396", None), ("$160,354", None), ("$160,353", "2018-03-26"),
            ("$166,125", "2019-04-29"), ("$171,109", "2019-04-29"),
        }
        [option] = [a for a in tpl["awards"] if a["award_amount"] == "$171,109"]
        assert "conditional" in option["lot"] and option["staff_report_url"] == pest
        [combined] = [a for a in tpl["awards"] if a["native_ref"] == "199-26-TPL-RFT"]
        assert (combined["award_amount"], combined["award_date"], combined["staff_report_url"],
                combined["report_url"]) == (
            "$1,122,063", "2026-11-02", hvac, _BASE + "2026/11/04-november-02-minutes.pdf",
        )
        assert [a["award_amount"] for a in tpl["awards"] if a["report_url"] == steeles] == ["$733,700"]
    assert list(conn.execute("SELECT result_json FROM extraction_cache")) == before


def test_only_the_reviewed_empty_bid_list_is_supplemented(conn):
    seed_buyers(conn)
    cache(conn, "dawes_architect", award("Perkins + Will Canada Inc.", "$1,444,892",
          reference="TPL-008-2020", solicitation_type="RFP", declared_submissions=13), sha="revised-report")
    cache(conn, "pest_2021", award("Orkin Canada", "$1,115,763", reference="108-21-TPL-RFP",
          solicitation_type="RFP", declared_submissions=4, bids=[dict(supplier_name="Orkin Canada", amount_raw="$88")]))
    tpl = export(conn)
    [bid] = tpl["bids"]
    assert (bid["bidder_name_raw"], bid["bid_price"]) == ("Orkin Canada", "$88")


def test_pleasant_view_keeps_the_original_submission_and_only_the_reissued_award(conn):
    buyer_id = seed_buyers(conn)["toronto-public-library"]
    first, second = "156-25-TPL-RFT", "251-25-TPL-RFT"
    original = cache(conn, "pleasant_original", award("M.J. Dixon Construction Ltd.", "$7,833,000",
                     reference=first, solicitation_type="RFT", declared_submissions=5, decision_date="2025-06-23"))
    # A prior release treated the deferred recommendation as an approval.
    conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,status,source) VALUES (?,?,'awarded','tpl_board')",
                 (buyer_id, first))
    conn.execute("""INSERT INTO agency_award(buyer_id,native_ref,supplier_name_raw,award_amount,report_url,source)
                    VALUES (?,?, 'M.J. Dixon Construction Ltd.', '$7,833,000',?,'tpl_board')""",
                 (buyer_id, first, original))
    conn.commit()
    tpl = export(conn)
    assert not tpl["awards"]
    assert tpl["solicitations"][0]["status"] is None
    later = cache(conn, "pleasant_reissue", award("Chandos Construction LP", "$7,162,744", reference=second,
                  solicitation_type="RFT", declared_submissions=5))
    for _ in range(2):
        tpl = export(conn)
        assert [(s["native_ref"], s["status"]) for s in tpl["solicitations"]] == [
            (first, "cancelled"), (second, "awarded"),
        ]
        assert [(b["native_ref"], b["report_url"], b["bid_price"], b["hst_basis"]) for b in tpl["bids"]] == [
            (first, original, "$7,833,000", "excluding"), (second, later, "$7,162,744", "excluding"),
        ]
        [decision] = tpl["awards"]
        assert (decision["native_ref"], decision["award_date"], decision["report_url"]) == (
            second, "2025-10-27", _BASE + "2025/11/4-october-27-minutes.pdf")
    conn.execute("UPDATE background_pdf SET sha256='different' WHERE url=?", (later,))
    conn.commit()
    assert export(conn)["solicitations"][0]["status"] is None


def test_pleasant_view_architect_deferral_retains_one_earlier_bid_and_only_the_approved_revision(conn):
    buyer_id = seed_buyers(conn)["toronto-public-library"]
    ref, firm = "246-21-TPL-RFP", "Lebel & Bouliane Inc."
    june = cache(conn, "pleasant_architect_june", award(firm, "$801,858", reference=ref,
                 solicitation_type="RFP", decision_date="2025-06-23"))
    conn.execute("""INSERT INTO agency_solicitation(buyer_id,native_ref,status,source,posted_date)
                    VALUES (?,?,'awarded','tpl_board','2022-01-01')""",
                 (buyer_id, ref))
    conn.execute("""INSERT INTO agency_award(buyer_id,native_ref,supplier_name_raw,award_amount,report_url,source)
                    VALUES (?,?,?, '$801,858',?,'tpl_board')""", (buyer_id, ref, firm, june))
    conn.commit()
    tpl = export(conn)
    assert not tpl["awards"]
    assert tpl["solicitations"][0]["status"] is None
    assert tpl["solicitations"][0]["posted_date"] is None
    assert tpl["bids"][0]["report_url"] == june
    october = cache(conn, "pleasant_architect_october", award(firm, "$759,097", reference=ref,
                    solicitation_type="RFP", decision_date="2025-10-27"))
    for _ in range(2):
        tpl = export(conn)
        [call], [bid], [revision] = tpl["solicitations"], tpl["bids"], tpl["awards"]
        assert (call["native_ref"], call["status"]) == (ref, "awarded")
        assert (bid["bidder_name_raw"], bid["result_stage"], bid["bid_price"], bid["report_url"]) == (
            firm, "Original 2022 RFP", None, october)
        assert (revision["award_amount"], revision["award_date"], revision["report_url"],
                revision["staff_report_url"]) == ("$759,097", "2025-10-27",
                                                  _BASE + "2025/11/4-october-27-minutes.pdf", october)


def test_pleasant_view_correction_never_withdraws_an_independent_award(conn):
    buyer_id = seed_buyers(conn)["toronto-public-library"]
    ref = "156-25-TPL-RFT"
    cache(conn, "pleasant_original", award("M.J. Dixon Construction Ltd.", "$7,833,000",
          reference=ref, solicitation_type="RFT", declared_submissions=5, decision_date="2025-06-23"))
    conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,status,source) VALUES (?,?,'awarded','tpl_board')",
                 (buyer_id, ref))
    conn.execute("""INSERT INTO agency_award(buyer_id,native_ref,supplier_name_raw,report_url,source)
                    VALUES (?,?, 'Other supplier', 'https://example.com/decision','independent')""", (buyer_id, ref))
    conn.commit()
    tpl = export(conn)
    assert tpl["solicitations"][0]["status"] == "awarded"
    assert [r["supplier_name_raw"] for r in tpl["awards"]] == ["Other supplier"]


def test_conflicting_pleasant_view_decision_cannot_be_silently_removed(conn):
    seed_buyers(conn)
    cache(conn, "pleasant_original", award("M.J. Dixon Construction Ltd.", "$7,833,000",
          reference="156-25-TPL-RFT", solicitation_type="RFT", declared_submissions=5, decision_date="2025-09-29"))
    with pytest.raises(RuntimeError, match="Conflicting Pleasant View award"):
        export(conn)
    assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()


@pytest.mark.parametrize("payload", [None, "{broken", '{"contracts": null}'])
def test_malformed_original_report_identifies_its_own_url(conn, payload):
    seed_buyers(conn)
    vendor = "Eurotech Safety Inc."
    cache(conn, "fire_increase", award(vendor, "$1,467,242", bids=[{"supplier_name": vendor}]))
    original = cache(conn, "fire", award(vendor, "$273,885"))
    export(conn)
    before = list(conn.execute("SELECT * FROM agency_award"))
    conn.execute("UPDATE extraction_cache SET result_json=? WHERE sha256=?", (payload, _REPORTS["fire"]["sha256"]))
    with pytest.raises(ValueError) as exc:
        export(conn)
    assert original in str(exc.value)
    assert list(conn.execute("SELECT * FROM agency_award")) == before


def agreement(conn, key, *, changes=None, sha=None):
    doc = _REPORTS[key]
    contracts = [
        award(*claim["award"], title=claim.get("prior_title", "Staff report"),
              reference=doc.get("reference"))
        for claim in doc["agreements"]
    ]
    if changes:
        contracts[0].update(changes)
    return cache(conn, key, *contracts, sha=sha)


def test_deferred_apple_proposal_and_existing_heading_are_withdrawn_before_approval(conn):
    buyer = seed_buyers(conn)["toronto-public-library"]
    proposal = agreement(conn, "apple_deferred")
    conn.execute("""INSERT INTO agency_solicitation(buyer_id, native_ref, title, status, source)
                    VALUES (?, ?, 'Supply of Apple hardware, software and peripherals', 'awarded', 'tpl_board')""",
                 (buyer, proposal))
    conn.execute("""INSERT INTO agency_award(buyer_id, native_ref, supplier_name_raw, report_url, source)
                    VALUES (?, ?, 'Apple Canada Inc.', ?, 'tpl_board')""", (buyer, proposal, proposal))
    tpl = export(conn)
    assert not tpl["awards"] and not tpl["solicitations"]
    adopted = agreement(conn, "apple_commitment")
    for _ in range(2):
        tpl = export(conn)
        assert not tpl["bids"]
        [row] = tpl["awards"]
        assert (row["native_ref"], row["award_date"], row["award_amount"], row["staff_report_url"]) == (
            adopted, "2023-05-23", "up to $4,034,436", adopted)
        assert row["report_url"] == _BASE + "2025/05/4-may-23-minutes.pdf"


def test_staff_technology_dealers_share_one_ceiling_without_an_individual_price(conn):
    buyer = seed_buyers(conn)["toronto-public-library"]
    report = agreement(conn, "staff_technology")
    title = "Staff Technology Renewal – supply of staff computing devices, accessories and professional services"
    conn.execute("""INSERT INTO agency_solicitation(buyer_id, native_ref, title, status, source)
                    VALUES (?, ?, ?, 'awarded', 'tpl_board')""", (buyer, report, title))
    for _ in range(2):
        tpl = export(conn)
        assert not tpl["bids"]
        [call] = tpl["solicitations"]
        assert "shared limit of $9,825,000 excluding HST" in call["title"]
        assert {a["supplier_name_raw"] for a in tpl["awards"]} == {"CDW Canada", "Compugen Inc.", "Dell Technologies"}
        assert len(tpl["awards"]) == 3
        for a in tpl["awards"]:
            assert a["award_amount"] is None and a["award_amount_numeric"] is None
            assert (a["award_date"], a["staff_report_url"], a["report_url"]) == (
                "2023-10-30", report, _BASE + "2025/10/04-october-30-minutes.pdf")


def test_streetscape_increases_use_matched_prior_contracts_and_separate_the_conditional_amendment(conn):
    seed_buyers(conn)
    second = agreement(conn, "scarborough_second")
    tpl = export(conn)
    assert {s["native_ref"] for s in tpl["solicitations"]} == {second + "#1", second + "#2"}
    first = agreement(conn, "scarborough_initial")
    for _ in range(2):
        tpl = export(conn)
        assert not tpl["bids"]
        assert {s["native_ref"] for s in tpl["solicitations"]} == {first + "#1", first + "#2"}
        assert len(tpl["awards"]) == 5
        assert {(a["native_ref"], a["award_amount"], a["award_date"], a["staff_report_url"])
                for a in tpl["awards"]} == {
            (first + "#1", "$41,040.23", "2014-03-24", first),
            (first + "#2", "$594,785.91", "2014-03-24", first),
            (first + "#1", "$24,197.31", "2014-04-28", second),
            (first + "#2", "$446,523.38", "2014-04-28", second),
            (first + "#1", "up to $200,000", "2014-04-28", second),
        }
        conditional = [a for a in tpl["awards"] if a["staff_report_url"] == second]
        assert all("subject to Council funding" in a["lot"] for a in conditional)
        [civic_green] = [a for a in conditional if "Civic Green" in a["lot"]]
        assert civic_green["supplier_name_raw"] == "LGA Partners & Phillip H Carter Architects in Joint Venture"
        assert all(a["report_url"].endswith("/04-12.pdf") for a in conditional)


def test_hotspot_terms_use_the_provincial_reference_only_when_printed(conn):
    buyer = seed_buyers(conn)["toronto-public-library"]
    early = agreement(conn, "hotspot_pilot")
    later = agreement(conn, "hotspot_four")
    for key in ("hotspot_2024", "hotspot_2020", "hotspot_2022"):
        agreement(conn, key)
    conn.execute("""INSERT INTO agency_solicitation(buyer_id, native_ref, title, status, source)
                    VALUES (?, 'OSS-00415819', ?, 'awarded', 'tpl_board')""",
                 (buyer, "Wi-Fi Hotspot Lending – Award of Contract for Data Communications (2020)"))
    for _ in range(2):
        tpl = export(conn)
        assert not tpl["bids"]
        by_ref = {s["native_ref"]: s["title"] for s in tpl["solicitations"]}
        assert set(by_ref) == {early, later, "OSS-00415819"}
        assert "Provincial agreement" in by_ref["OSS-00415819"]
        assert len(tpl["awards"]) == 6
        assert {(a["award_date"], a["award_amount"]) for a in tpl["awards"]} == {
            ("2017-06-19", "approximately $685,000"), ("2018-02-26", "approximately $660,000"),
            ("2020-04-27", "approximately $1,200,000.00"), ("2022-04-25", "approximately $1,200,000"),
            ("2024-03-25", "approximately $1,200,000"), ("2024-03-25", "not to exceed $550,000"),
        }
        provincial = [a for a in tpl["awards"] if a["native_ref"] == "OSS-00415819"]
        assert len({a["lot"] for a in provincial}) == 4
        assert all(a["staff_report_url"] and a["report_url"] != a["staff_report_url"] for a in provincial)
        [kits] = [a for a in provincial if a["award_amount"] == "not to exceed $550,000"]
        assert "external funding only" in kits["lot"]


def test_adopting_city_services_does_not_create_a_tpl_tender_or_add_options(conn):
    seed_buyers(conn)
    onx = agreement(conn, "unified_communications")
    wan = agreement(conn, "wan_services")
    tpl = export(conn)
    assert not tpl["bids"]
    assert {(a["native_ref"], a["award_date"], a["award_amount"]) for a in tpl["awards"]} == {
        (onx, "2021-12-06", "approximately $859,248"), (wan, "2022-01-24", "approximately $4,170,000"),
    }


@pytest.mark.parametrize("changes", [
    dict(reference="unrelated"), dict(bids=[{"supplier_name": "Another firm"}]), dict(decision_date="2020-01-01"),
    dict(awards=[dict(supplier_name="Apple Canada Inc.", amount_raw="$10")]),
    dict(awards=[dict(supplier_name="Other", amount_raw="up to $4,034,436")]),
])
def test_changed_agreement_never_suppresses_an_unreviewed_claim(conn, changes):
    seed_buyers(conn)
    agreement(conn, "apple_deferred", changes=changes)
    with pytest.raises(RuntimeError, match="TPL"):
        export(conn)


def test_different_staff_pdf_cannot_support_a_deferral(conn):
    seed_buyers(conn)
    report = agreement(conn, "apple_deferred", sha="different-edition")
    [claim] = export(conn)["awards"]
    assert (claim["report_url"], claim["staff_report_url"], claim["award_date"]) == (report, None, None)


@pytest.mark.parametrize("protected", ["linked", "pending", "retitled"])
def test_apple_proposal_does_not_remove_a_protected_heading(conn, protected):
    buyer = seed_buyers(conn)["toronto-public-library"]
    report = agreement(conn, "apple_deferred")
    title = "Reviewed independently" if protected == "retitled" else "Supply of Apple hardware, software and peripherals"
    portal = "https://example.org/call" if protected == "linked" else None
    conn.execute("""INSERT INTO agency_solicitation(buyer_id, native_ref, title, portal_url, source)
                    VALUES (?, ?, ?, ?, 'tpl_board')""", (buyer, report, title, portal))
    if protected == "pending":
        conn.execute("DELETE FROM extraction_cache")
        agreement(conn, "wan_services")
    export(conn)
    [call] = list(conn.execute("SELECT title, portal_url FROM agency_solicitation WHERE native_ref=?", (report,)))
    assert tuple(call) == (title, portal)


def test_conflicting_streetscape_report_cannot_supply_prior_keys(conn):
    seed_buyers(conn)
    agreement(conn, "scarborough_initial", sha="changed")
    agreement(conn, "scarborough_second")
    with pytest.raises(RuntimeError, match="Reviewed TPL report changed"):
        export(conn)


def test_incomplete_kit_schedule_cannot_collapse_into_the_hotspot_decision(conn):
    seed_buyers(conn)
    cache(conn, "hotspot_2024", award("Rogers Communications Inc.", "approximately $1,200,000",
                                     reference="OSS-00415819"))
    with pytest.raises(RuntimeError, match="Ambiguous TPL commitments"):
        export(conn)


def test_dayforce_increase_requires_the_original_for_a_shared_key(conn):
    seed_buyers(conn)
    supplier = "Ceridian Canada Services Ltd."
    amendment = cache(conn, "ceridian_increase", award(supplier, "$0.531 million"))
    assert [(r["native_ref"], r["award_date"]) for r in export(conn)["awards"]] == [(amendment, "2024-10-28")]
    initial = cache(conn, "ceridian_hcm", award("Ceridian Canada Ltd.", "$1,026,996", solicitation_type="RFP"))
    for _ in range(2):
        data = export(conn)
        assert [r["native_ref"] for r in data["solicitations"]] == [initial]
        assert {(r["native_ref"], r["award_date"], r["award_amount"]) for r in data["awards"]} == {
            (initial, "2017-01-30", "$1,026,996"), (initial, "2024-10-28", "$0.531 million")
        }
        assert [r["bidder_name_raw"] for r in data["bids"]] == ["Ceridian Canada Ltd."]


@pytest.mark.parametrize("key, supplier, value, day, minutes", [
    ("central_handling", "Lyngsoe Systems", "$10,025,421", "2026-06-22", "2026/09/04-june-22-minutes.pdf"),
    ("tote_bags", "OasisMade", "$1,070,000", "2026-06-22", "2026/09/04-june-22-minutes.pdf"),
    ("materials_recovery", "Unique Management Services Incorporated", "$1,459,150",
     "2026-09-28", "2026/10/04-september-28-minutes-1.pdf"),
])
def test_2026_base_term_and_options_remain_one_approved_limit(conn, key, supplier, value, day, minutes):
    seed_buyers(conn)
    counts = {"central_handling": 1, "tote_bags": 15, "materials_recovery": 3}
    case = award(supplier, value, solicitation_type="RFP", declared_submissions=counts[key])
    if key != "tote_bags":
        case.update(bids=[dict(supplier_name=supplier, status="compliant")])
    report = cache(conn, key, case)
    for _ in range(2):
        tpl = export(conn)
        [a] = tpl["awards"]
        assert (a["supplier_name_raw"], a["award_amount"], a["award_date"]) == (supplier, value, day)
        assert (a["staff_report_url"], a["report_url"]) == (report, _BASE + minutes)
        [response] = tpl["bids"]
        assert response["bid_price"] is None


def test_security_roster_and_combined_increase_do_not_assign_shares_or_second_stage_bids(conn):
    seed_buyers(conn)
    names = ["ABC Security Access Systems", "NetraClouds", "Network Factory Inc.", "Vern Solutions Inc."]
    report = cache(conn, "physical_security", dict(
        solicitation_type="RFSQ", bids=[], awards=[dict(supplier_name=n, amount_raw=None) for n in names],
    ))
    before = list(conn.execute("SELECT result_json FROM extraction_cache"))
    for _ in range(2):
        tpl = export(conn)
        [roster] = tpl["solicitations"]
        assert roster["native_ref"] == report and roster["portal_url"] is None
        assert len(tpl["bids"]) == 4
        assert {(b["bidder_name_raw"], b["bid_price"], b["result_stage"]) for b in tpl["bids"]} == {
            (n, None, "Prequalification application") for n in names
        }
        assert len(tpl["awards"]) == 8
        assert all(a["award_amount"] is None for a in tpl["awards"])
        prior = [a for a in tpl["awards"] if not a["award_date"]]
        later = [a for a in tpl["awards"] if a["award_date"] == "2026-09-28"]
        assert {a["supplier_name_raw"] for a in prior} == set(names) == {a["supplier_name_raw"] for a in later}
        assert all("$750,000" in a["lot"] and a["report_url"] == report for a in prior)
        assert all("$4,223,800" in a["lot"] and a["staff_report_url"] == report for a in later)
        assert {a["report_url"] for a in later} == {_BASE + "2026/10/04-september-28-minutes-1.pdf"}
    assert list(conn.execute("SELECT result_json FROM extraction_cache")) == before


@pytest.mark.parametrize("changes", [
    dict(bids=[dict(supplier_name="Other")]), dict(award_date="2025-03-01"), dict(posted_date="2024-01-01"),
])
def test_security_authority_rejects_unreviewed_participation_or_dates(conn, changes):
    seed_buyers(conn)
    names = _REPORTS["physical_security"]["submitters"]
    cache(conn, "physical_security", dict(solicitation_type="RFSQ",
          awards=[dict(supplier_name=n, amount_raw=None) for n in names]) | changes)
    with pytest.raises(RuntimeError, match="TPL"):
        export(conn)


def test_shared_security_authority_rejects_a_per_firm_price(conn):
    seed_buyers(conn)
    names = _REPORTS["physical_security"]["submitters"]
    awards = [dict(supplier_name=n, amount_raw=None) for n in names]
    awards[0]["amount_raw"] = "$750,000"
    cache(conn, "physical_security", dict(solicitation_type="RFSQ", awards=awards))
    with pytest.raises(RuntimeError, match="TPL physical security"):
        export(conn)


@pytest.mark.parametrize("key, supplier, value, kind, count, day, minutes", [
    ("nycl_construction", "Struct-Con Construction Ltd.", "$12,342,000", "RFT", 4,
     "2016-05-30", "2025/05/04-minutes-may-30.pdf"),
    ("amesbury_park", "Berkim Construction Inc.", "$541,090.00", "RFT", 7,
     "2017-04-18", "2025/05/06-minutes-april-18-tplb-mtg.pdf"),
    ("shelving_2016", "Ven-Rez Products Ltd.", "up to $1,200,000", "RFP", None,
     "2017-09-25", "2025/05/04-minutes-september-25.pdf"),
    ("security_second_option", "Garda World", "$4.866 million", "unknown", None,
     "2022-06-20", "2025/05/04-minutes-June2020-mtg-draft.pdf"),
    ("trl_windows", "Harbridge and Cross Limited", "$11,400,000", "RFT", 4,
     "2024-10-28", "2026/04/04-october-28-minutes.pdf"),
    ("professional_2026", "S.i. Systems", "$2.1 million", "sole_source", None,
     "2025-12-01", "2026/01/07-december-minutes.pdf"),
])
def test_board_decision_uses_the_physical_meeting_date_even_for_a_later_upload(
    conn, key, supplier, value, kind, count, day, minutes,
):
    seed_buyers(conn)
    report = cache(conn, key, award(supplier, value, solicitation_type=kind, declared_submissions=count))
    before = list(conn.execute("SELECT result_json FROM extraction_cache"))
    for _ in range(2):
        result = export(conn)
        [a] = result["awards"]
        assert (a["native_ref"], a["award_date"], a["award_amount"]) == (report, day, value)
        assert (a["staff_report_url"], a["report_url"]) == (report, _BASE + minutes)
    assert list(conn.execute("SELECT result_json FROM extraction_cache")) == before


def test_similar_shelving_amount_cannot_acquire_the_approved_minutes(conn):
    seed_buyers(conn)
    cache(conn, "shelving_2016", award("Ven-Rez Products Ltd.", "$1,500,000", solicitation_type="RFP"))
    with pytest.raises(RuntimeError, match="Reviewed TPL award changed"):
        export(conn)


def test_2025_roofing_approval_is_shared_by_the_nine_verified_branch_allocations(conn):
    seed_buyers(conn)
    schedule = _REPORTS["roofing_2025"]["excluding_hst"]
    report = cache(conn, "roofing_2025", dict(
        reference="127-24-OECM-RFT", solicitation_type="RFT", declared_submissions=13, declared_compliant=13,
        bids=[dict(supplier_name=n, amount_raw=p, status="compliant") for n, p in schedule],
        awards=[dict(supplier_name=n, amount_raw=p) for n, p in schedule],
    ))
    for _ in range(2):
        result = export(conn)
        assert len(result["awards"]) == len(result["bids"]) == 9
        assert sum(a["award_amount_numeric"] for a in result["awards"]) == 797337
        assert {(a["award_date"], a["staff_report_url"], a["report_url"]) for a in result["awards"]} == {
            ("2025-03-24", report, _BASE + "2025/05/04-march-24-minutes.pdf")
        }


def test_anonymous_grounds_bid_filter_preserves_the_verified_board_decision(conn):
    seed_buyers(conn)
    vendor = "Jimricks Property Services"
    report = cache(conn, "grounds", award(vendor, "$4,648,011.59", decision_date="2019-11-25", bids=[
        dict(supplier_name=vendor, status="compliant"),
        dict(supplier_name="Unnamed proponent (incomplete proposal)", status="disqualified"),
    ]))
    for _ in range(2):
        result = export(conn)
        [bid] = result["bids"]
        assert (bid["bidder_name_raw"], bid["report_url"]) == (vendor, report)
        [approved] = result["awards"]
        assert (approved["award_date"], approved["staff_report_url"], approved["report_url"]) == (
            "2019-11-25", report, _BASE + "2025/05/04-minutes-nov-25.pdf"
        )


def test_printing_delegated_and_board_increases_require_the_exact_original_to_share_a_key(conn):
    seed_buyers(conn)
    vendor = "HP Canada Ltd."
    amendment = cache(conn, "hp_increase", award(vendor, "$1,561,630", title="Extension"))
    tpl = export(conn)
    assert {a["native_ref"] for a in tpl["awards"]} == {amendment}
    assert {a["award_amount"] for a in tpl["awards"]} == {"$600,000", "$1,561,630"}
    original = cache(conn, "printers", award(vendor, "$2,011,024", reference="RFP No. 3409-19-079",
                                           title="Multi and Single Function Printers and Managed Print Services"))
    for _ in range(2):
        tpl = export(conn)
        assert [s["native_ref"] for s in tpl["solicitations"]] == ["RFP NO. 3409-19-079"]
        assert not tpl["bids"]
        assert {(a["award_amount"], a["award_date"], a["staff_report_url"] or a["report_url"])
                for a in tpl["awards"]} == {
            ("$2,011,024", "2020-09-21", original), ("$600,000", None, amendment),
            ("$1,561,630", "2025-03-24", amendment),
        }


def test_richview_and_malvern_show_earlier_tenders_and_keep_estimated_increases_separate(conn):
    seed_buyers(conn)
    richview = cache(conn, "richview_waterproofing", award(
        "Restorex Contracting Limited", "$1,120,000", reference="258-23-TPL-RFP", solicitation_type="RFP",
    ))
    malvern = cache(conn, "malvern_increase", award(
        "Direct Construction Company Limited", "$895,000", solicitation_type="unknown",
    ))
    for _ in range(2):
        tpl = export(conn)
        assert len(tpl["solicitations"]) == len(tpl["bids"]) == 2
        assert {(b["report_url"], b["bid_price"], b["status"]) for b in tpl["bids"]} == {
            (richview, None, "not_stated"), (malvern, None, "not_stated"),
        }
        assert {(a["native_ref"], a["award_amount"], a["award_date"]) for a in tpl["awards"]} == {
            ("258-23-TPL-RFP", "$439,000", None), ("258-23-TPL-RFP", "estimated at $400,000", "2024-12-02"),
            (malvern, "$675,931", None), (malvern, "estimated at $219,069", "2025-03-24"),
        }
        assert all(a["staff_report_url"] is None for a in tpl["awards"] if a["award_date"] is None)


@pytest.mark.parametrize("changes", [dict(reference="Other"), dict(decision_date="2024-02-05"),
                                     dict(bids=[dict(supplier_name="New bidder")])])
def test_an_unreviewed_malvern_contract_cannot_generate_a_second_award(conn, changes):
    seed_buyers(conn)
    cache(conn, "malvern_increase", award("Direct Construction Company Limited", "$895,000",
                                         solicitation_type="unknown") | changes)
    with pytest.raises(RuntimeError, match="TPL"):
        export(conn)


@pytest.mark.parametrize("stored, expected", [("2014-11-15", None), ("2014-11-14", "2014-11-14")])
def test_northern_tender_receipt_day_does_not_overwrite_a_separate_closing_day(conn, stored, expected):
    buyer = seed_buyers(conn)["toronto-public-library"]
    cache(conn, "northern_exterior", award("Brown Daniels & Associates", "$615,145",
          reference="Purchase Order #0024540", solicitation_type="RFT", declared_submissions=4,
          closed_date="2014-11-15"))
    conn.execute("""
        INSERT INTO agency_solicitation(buyer_id, native_ref, closing_date, source)
        VALUES (?, 'PURCHASE ORDER #0024540', ?, 'tpl_board')
    """, (buyer, stored))
    for _ in range(2):
        tpl = export(conn)
        [tender] = [x for x in tpl["solicitations"] if x["native_ref"] == "PURCHASE ORDER #0024540"]
        assert tender["closing_date"] == expected


def test_2022_tenders_keep_the_named_winners_and_only_the_uncontested_bid(conn):
    seed_buyers(conn)
    first = cache(conn, "bridlewood", award("BDA Inc.", "$8,771,532", reference="252-22-TPL-RFT",
                  bids=[dict(supplier_name="BDA Inc.", amount_raw="$7,974,120", status="compliant")]))
    second = cache(conn, "bike_enclosure", award("Royalty General Construction Ltd.", "$546,300",
                   reference=("260-22-TPL-RFT-TORONTO REFERENCE LIBRARY BIKE CAGE, ADMINISTRATION WINDOWS "
                              "& FIRE DOORS CONSTRUCTION")))
    for _ in range(2):
        tpl = export(conn)
        [bid] = tpl["bids"]
        assert (bid["bidder_name_raw"], bid["bid_price"], bid["hst_basis"]) == ("BDA Inc.", "$7,974,120", "excluding")
        assert {(a["native_ref"], a["award_amount"], a["staff_report_url"]) for a in tpl["awards"]} == {
            ("252-22-TPL-RFT", "$8,771,532", first), ("260-22-TPL-RFT", "$546,300", second),
        }
        assert {(a["award_date"], a["report_url"]) for a in tpl["awards"]} == {
            ("2022-10-25", _BASE + "2025/05/04-minutes-october-25-draft.pdf")
        }


@pytest.mark.parametrize("key, name, value, count, date, minutes", [
    ("adobe", "CDW Canada Corporation", "$1,188,000", 2, "2026-01-26", "2026/02/04-january-26-minutes.pdf"),
    ("apple_products", "Staples Canada ULC", "$5,110,020", 3, "2026-02-23", "2026/03/4-february-23-minutes.pdf"),
])
def test_second_stage_reseller_decisions_cover_the_terms_in_the_staff_report(
    conn, key, name, value, count, date, minutes,
):
    seed_buyers(conn)
    report = cache(conn, key, award(name, value, solicitation_type="RFQ", declared_submissions=count))
    for _ in range(2):
        result = export(conn)
        [bid], [approved] = result["bids"], result["awards"]
        assert (bid["bidder_name_raw"], bid["bid_price"]) == (name, None)
        assert (approved["award_date"], approved["staff_report_url"], approved["report_url"]) == (
            date, report, _BASE + minutes,
        )
        assert approved["award_amount"] == value


def test_november_recorded_vote_separates_oakwood_tender_from_contingency(conn):
    seed_buyers(conn)
    bidder = "Morosons Construction Ltd."
    report = cache(conn, "oakwood", award(bidder, "$4,728,000", reference="152-26-TPL-RFT",
                   bids=[dict(supplier_name=bidder, amount_raw="$4,728,000")]))
    for _ in range(2):
        tpl = export(conn)
        [bid] = tpl["bids"]
        assert (bid["bid_price"], bid["hst_basis"], bid["report_url"]) == ("$4,728,000", "excluding", report)
        [a] = tpl["awards"]
        assert (a["award_amount"], a["award_date"], a["staff_report_url"], a["report_url"]) == (
            "$5,200,800", "2026-11-02", report, _BASE + "2026/11/04-november-02-minutes.pdf",
        )


def test_sanderson_increase_needs_the_matching_summer_contract_before_using_its_reference(conn):
    from toronto_bids.sources import tpl_archives

    seed_buyers(conn)
    name = "MJK Construction Inc."
    report = cache(conn, "sanderson_increase", award(name, "$1,405,899", title="Sanderson increase"))
    original = _BASE + "2026/09/21-extended-authority-awards.pdf"
    digest = tpl_archives._REPORTS[original]["sha256"]
    identity = None
    for held, expected in [(None, report), ("revised", report), (digest, "168-26-TPL-RFT"),
                           (digest, "168-26-TPL-RFT"), (None, report)]:
        conn.execute("DELETE FROM background_pdf WHERE url=?", (original,))
        if held:
            conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'agency_board', ?)",
                         (original, held))
        conn.commit()
        tpl = export(conn)
        [increase] = [a for a in tpl["awards"] if a["supplier_name_raw"] == name]
        assert (increase["native_ref"], increase["award_amount"], increase["award_date"],
                increase["staff_report_url"], increase["report_url"]) == (
            expected, "$1,405,899", "2026-11-02", report, _BASE + "2026/11/04-november-02-minutes.pdf",
        )
        [row] = conn.execute(
            "SELECT id,supplier_id,first_seen FROM agency_award WHERE staff_report_url=?", (report,)
        )
        if identity is None:
            identity = tuple(row)
        assert tuple(row) == identity
        roofs = [s["native_ref"] for s in tpl["solicitations"] if s["native_ref"] != "123-26-TPL-RFT"]
        assert roofs == [expected]
        assert sum(b["native_ref"] == "168-26-TPL-RFT" for b in tpl["bids"]) == (3 if held == digest else 0)


def test_sanderson_increase_cannot_supply_another_participant(conn):
    seed_buyers(conn)
    cache(conn, "sanderson_increase", award("MJK Construction Inc.", "$1,405,899",
          bids=[dict(supplier_name="MJK Construction Inc.")]))
    with pytest.raises(RuntimeError, match="amendment"):
        export(conn)
