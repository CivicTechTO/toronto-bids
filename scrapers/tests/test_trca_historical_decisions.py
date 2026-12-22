"""Cross-check the 2017–18 competitions and later changes through both import paths."""

from functools import partial
import hashlib
import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import trca_review as review
from toronto_bids.store import db


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    buyer = seed_buyers(conn)["trca"]
    root = tmp_path / "agencies" / "trca_history"
    root.mkdir(parents=True)
    refs = {"10005933", "10006438", "10006369", "10007362", "10008321", "10008912"}
    editions = {}
    for filename in ("trca_history.toml", "trca_history_2017.toml"):
        data = editions[filename] = review._minute_books(filename)
        data["items"] = {ref: item for ref, item in data["items"].items() if ref in refs}
        for doc, entry in data["documents"].items():
            content = f"%PDF-1.5\n{doc}".encode()
            entry["sha256"] = hashlib.sha256(content).hexdigest()
            (root / (entry["sha256"] + ".pdf")).write_bytes(content)
    monkeypatch.setattr(review, "_minute_books", lambda filename="trca_history.toml": editions[filename])
    return buyer, tmp_path


def _bids(conn, ref):
    return {r["bidder_name_raw"]: r for r in conn.execute("SELECT * FROM agency_bid WHERE native_ref=?", (ref,))}


def test_final_design_build_proposals_keep_their_phases_and_authority_date(conn, books):
    _, root = books
    review.import_year(conn, root, year=2017)
    first = _bids(conn, "10005933")
    second = _bids(conn, "10006438")
    assert len(first) == 4 and len(second) == 5
    assert second.keys() - first.keys() == {"Dagmar Construction"}
    assert first["Soncin Construction"]["bid_price_numeric"] == 10873236
    assert second["Soncin Construction"]["bid_price_numeric"] == 11370087.75
    for bid in [*first.values(), *second.values()]:
        assert bid["report_url"] == review._url("1452958")
        assert bid["hst_basis"] == "excluding"
        assert bid["result_stage"] == "Design-build proposals"
        assert bid["status"] == ("compliant" if bid["bidder_name_raw"].startswith("Metric") else "not_stated")
    assert list(map(tuple, conn.execute("""
        SELECT native_ref, posted_date, closing_date, award_date, award_amount_numeric, report_url
        FROM agency_solicitation JOIN agency_award USING (native_ref)
        WHERE supplier_name_raw='Metric Contracting Services Corporation' ORDER BY native_ref
    """))) == [
        ("10005933", None, "2017-11-24", "2018-01-05", 9949934.01, review._url("1452956")),
        ("10006438", None, "2017-11-24", "2018-01-05", 9797493.62, review._url("1452956")),
    ]


def test_delegated_mechanical_award_keeps_malformed_tender_and_rejections(conn, books):
    _, root = books
    review.import_year(conn, root, year=2017)
    bids = _bids(conn, "10006369")
    winner = bids.pop("Sprint Mechanical Inc.")
    assert winner["bid_price"] == "$2.490,000.00" and winner["bid_price_numeric"] is None
    assert winner["status"] == "compliant"
    assert len(bids) == 4 and all(b["status"] == "non_compliant" and b["bid_price_numeric"] for b in bids.values())
    assert tuple(conn.execute("""
        SELECT posted_date, closing_date, award_date, award_amount_numeric, supplier_name_raw, report_url
        FROM agency_solicitation JOIN agency_award USING (native_ref) WHERE native_ref='10006369'
    """).fetchone()) == (None, "2017-11-22", "2017-12-21", 2490000, "Sprint Mechanical Inc.", review._url("1452958"))


def test_fee_options_and_tax_bases_belong_to_the_submission_tables(conn, books):
    _, root = books
    review.import_history(conn, root)
    fees = _bids(conn, "10007362")
    assert len(fees) == 6 and all(b["hst_basis"] == "excluding" for b in fees.values())
    assert "fee option 3" in fees["Unit4"]["price_header"]
    assert "fee option 1" in fees["DLGL"]["price_header"]
    assert fees["StarGarden"]["bid_price_numeric"] == 471488
    assert fees["Ceridian"]["bid_price_numeric"] == 1599569
    planning = _bids(conn, "10008912")
    assert len(planning) == 4 and all(b["hst_basis"] is None for b in planning.values())
    assert planning["WSP Canada Group Limited"]["bid_price_numeric"] == 539310
    assert planning["Dillon Consulting Limited"]["status"] == "compliant"
    assert list(map(tuple, conn.execute("""
        SELECT native_ref, posted_date, closing_date, award_date, award_amount_numeric, supplier_name_raw
        FROM agency_solicitation JOIN agency_award USING (native_ref) ORDER BY native_ref
    """))) == [
        ("10007362", "2018-02-20", None, "2018-04-20", 1599569, "Ceridian HCM Inc."),
        ("10008321", "2018-06-25", None, "2018-07-20", 1318555, "CSL Group Ltd."),
        ("10008912", "2018-08-20", "2018-09-07", "2018-09-28", 899392, "Dillon Consulting Limited"),
    ]


def test_franklin_upgrade_preserves_original_offers_and_rejects_conflicts(conn, books):
    _, root = books
    review.import_history(conn, root)
    bids = list(conn.execute("SELECT * FROM agency_bid WHERE native_ref='10008321' ORDER BY id"))
    conn.execute("DELETE FROM agency_award WHERE native_ref='10008321'")
    conn.execute("UPDATE agency_solicitation SET status=NULL WHERE native_ref='10008321'")
    conn.execute("UPDATE agency_bid SET bid_price='$1' WHERE native_ref='10008321' AND bidder_name_raw='CSL Group'")
    with pytest.raises(ValueError, match="10008321"):
        review.import_history(conn, root)
    assert conn.execute("SELECT status FROM agency_solicitation WHERE native_ref='10008321'").fetchone()[0] is None
    conn.execute("UPDATE agency_bid SET bid_price='$1,318,555' WHERE native_ref='10008321' AND bidder_name_raw='CSL Group'")
    assert review.import_history(conn, root) == {"agency_solicitation": 0, "agency_bid": 0, "agency_award": 1}
    assert list(conn.execute("SELECT * FROM agency_bid WHERE native_ref='10008321' ORDER BY id")) == bids
    assert conn.execute("SELECT status FROM agency_solicitation WHERE native_ref='10008321'").fetchone()[0] == "awarded"


def _stage(conn, doc, *, old=None, adjust=None):
    from toronto_bids.sources import trca_historical_decisions as history

    slot, raw, title = history.REPORTS[doc]
    url, sha = history.DOCUMENTS[doc]
    if doc in (5253, 5301):
        day, name, amount = "2019-11-29", "Metric Contracting Services Corporation", "$671,664"
    elif doc in (3158, 3217):
        day, name, amount = "2018-09-28", "Dillon Consulting Limited", None
    else:
        day, name, amount = "2023-02-03", "Ceridian HCM Inc.", "$1,450,000"
    contract = dict(reference=raw, title=title, decision_date=day,
                    awards=[dict(supplier_name=name, amount_raw=amount)])
    if amount:
        contingency = {5253: "$67,166", 5301: "$67,166", 13792: "15% contingency", 13962: "15%",
                       13984: "a maximum of 15% of the contract cost"}
        contract["awards"][0].update(amount_basis="plus_HST", contingency_raw=contingency[doc])
    if doc == 13792:
        contract["bids"] = [dict(supplier_name=name, status="not_stated", rank=1)]
    contracts = [{} for _ in range(slot - 1)] + [contract]
    if doc == 3217:
        contracts.append(dict(title="A later item", awards=[dict(supplier_name="Another supplier")]))
    if adjust:
        adjust(contracts)
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=sha), overwrite=True)
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    if old:
        ref = raw[-8:]
        if doc == 5301:
            title = "EAST DON TRAIL CONSTRUCTION PROJECT – PHASE 1 CONTRACT EXTENSION"
        db.upsert_row(conn, AgencySolicitation(old, ref, title, "awarded", source="trca_board"), overwrite=False)
        db.upsert_row(conn, AgencyAward(old, ref, name, amount, award_date=day, report_url=url,
                                       source="trca_board"), overwrite=False)
        if doc == 13792:
            db.upsert_row(conn, AgencyBid(old, ref, name, status="not_stated", report_url=url,
                                         source="trca_board"), overwrite=False)
    return url


@pytest.mark.parametrize("legacy,books_first", [(False, True), (False, False), (True, True), (True, False)])
def test_import_and_replay_converge_with_recap_alias_and_separate_extensions(conn, books, legacy, books_first):
    buyer, root = books
    urls = {d: _stage(conn, d, old=buyer if legacy and d in (5301, 13792, 13984, 3158) else None)
            for d in (5301, 5253, 13984, 13962, 13792, 3158, 3217)}
    cache = list(conn.execute("SELECT * FROM extraction_cache ORDER BY sha256"))
    if not books_first:
        backfill_from_extraction(conn, "trca")
        assert conn.execute("SELECT COUNT(*) FROM agency_award WHERE native_ref='10008912'").fetchone()[0] == 1
    review.import_history(conn, root)
    review.import_year(conn, root, year=2017)
    if legacy or not books_first:
        assert conn.execute("SELECT COUNT(*) FROM agency_award WHERE native_ref='10008912'").fetchone()[0] == 1
        assert not conn.execute("SELECT * FROM agency_solicitation WHERE native_ref='10007632'").fetchone()
        assert len(_bids(conn, "10007362")) == 6
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert not any(review.import_year(conn, root, year=2017).values())
        assert not any(review.import_history(conn, root).values())
        assert conn.execute("SELECT COUNT(*) FROM agency_solicitation WHERE source='trca_history'").fetchone()[0] == 6
        assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 27
        assert conn.execute("SELECT COUNT(*) FROM agency_award WHERE source='trca_history'").fetchone()[0] == 6
        assert list(map(tuple, conn.execute("""
            SELECT native_ref, award_date, award_amount_numeric, report_url, staff_report_url, lot
            FROM agency_award WHERE source='trca_board' ORDER BY native_ref
        """))) == [
            ("10005933", "2019-11-29", 671664, urls[5301], urls[5253], "Extension for Taylor Massey Creek Bridge"),
            ("10007362", "2023-02-03", 1450000, urls[13962], urls[13792], "Extension to May 31, 2028"),
            (urls[3217] + "#5", None, None, urls[3217], None, None),
        ]
        assert list(conn.execute("SELECT * FROM extraction_cache ORDER BY sha256")) == cache


@pytest.mark.parametrize("staff,motion,ref", [(5253, 5301, "10005933"), (13792, 13962, "10007362")])
def test_only_a_carried_extension_survives_and_a_pending_staff_report_keeps_its_pair(conn, books, staff, motion, ref):
    _, root = books
    read = review.import_history if staff == 13792 else partial(review.import_year, year=2017)
    staff_url = _stage(conn, staff)
    read(conn, root)
    backfill_from_extraction(conn, "trca")

    def changes():
        return list(map(tuple, conn.execute(
            "SELECT native_ref, report_url, staff_report_url FROM agency_award WHERE source='trca_board'"
        )))

    assert not changes()
    minutes_url = _stage(conn, motion)
    backfill_from_extraction(conn, "trca")
    assert changes() == [(ref, minutes_url, staff_url)]
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (staff_url,))
    backfill_from_extraction(conn, "trca")
    assert changes() == [(ref, minutes_url, staff_url)]
    assert not any(read(conn, root).values())
    _stage(conn, staff)
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (minutes_url,))
    backfill_from_extraction(conn, "trca")
    assert not changes() and not any(read(conn, root).values())
    original = conn.execute("SELECT award_date FROM agency_award WHERE native_ref=?", (ref,)).fetchone()[0]
    assert original == ("2018-01-05" if staff == 5253 else "2018-04-20")


def test_standalone_payroll_number_needs_the_report_before_rekeying(conn, books):
    _, root = books
    minutes = _stage(conn, 13984)
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT native_ref FROM agency_award").fetchone()[0] == "10007632"
    staff = _stage(conn, 13792)
    backfill_from_extraction(conn, "trca")
    assert list(map(tuple, conn.execute("SELECT native_ref,report_url,staff_report_url FROM agency_award"))) == [
        ("10007362", minutes, staff),
    ]
    assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref='10007632'").fetchone()
    assert _bids(conn, "10007362")["Ceridian HCM Inc."]["result_stage"] == "2018 proposal"
    review.import_history(conn, root)
    assert len(_bids(conn, "10007362")) == 6
    # The bundled copy includes the staff report with the original number.
    preferred = _stage(conn, 13962)
    assert not any(review.import_history(conn, root).values())
    assert conn.execute("SELECT report_url FROM agency_award WHERE source='trca_board'").fetchone()[0] == preferred


@pytest.mark.parametrize("doc,adjust", [
    (13984, lambda cs: cs.insert(0, {})),
    (13962, lambda cs: cs[-1]["awards"][0].update(supplier_name="Different supplier")),
    (13792, lambda cs: cs[0]["bids"][0].update(amount_raw="$1")),
    (3158, lambda cs: cs[-1].update(reference="Contract #10008913")),
    (3217, lambda cs: cs[3].update(posted_date="2018-09-28")),
    (5253, lambda cs: cs[0]["awards"][0].update(contingency_raw="$100")),
    (5301, lambda cs: cs[0]["awards"][0].update(amount_raw="$1")),
])
def test_changed_typed_identity_stops_both_routes_before_retiring_facts(conn, books, doc, adjust):
    buyer, root = books
    _stage(conn, doc, old=buyer, adjust=adjust)
    before = list(conn.execute("SELECT * FROM agency_award"))
    read = partial(review.import_year, year=2017) if doc in (5253, 5301) else review.import_history
    with pytest.raises(ValueError, match=f"{doc} at slot"):
        read(conn, root)
    with pytest.raises(ValueError, match=f"{doc} at slot"):
        backfill_from_extraction(conn, "trca")
    assert list(conn.execute("SELECT * FROM agency_award")) == before
    assert not conn.execute("SELECT 1 FROM background_pdf WHERE kind='trca_history'").fetchone()


def test_unreviewed_cache_hash_and_foreign_title_do_not_authorize_a_migration(conn, books):
    buyer, root = books
    url = _stage(conn, 13792, old=buyer)
    _stage(conn, 13962)
    conn.execute("UPDATE agency_solicitation SET title='A different scope' WHERE native_ref='10007362'")
    with pytest.raises(ValueError, match="10007362"):
        review.import_history(conn, root)
    assert conn.execute("SELECT native_ref FROM agency_bid").fetchone()[0] == "10007362"
    assert conn.execute("SELECT lot FROM agency_award").fetchone()[0] is None
    conn.execute("UPDATE background_pdf SET sha256='changed' WHERE url=?", (url,))
    conn.execute("UPDATE extraction_cache SET sha256='changed' WHERE result_json LIKE '%(HRIS)%'")
    with pytest.raises(ValueError, match="document changed in 13792"):
        backfill_from_extraction(conn, "trca")


def test_pending_legacy_award_is_not_counted_again_through_the_signed_copy(conn, books):
    buyer, root = books
    staff = _stage(conn, 13792, old=buyer)
    _stage(conn, 13962)
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (staff,))
    original = list(conn.execute("SELECT * FROM agency_award"))
    backfill_from_extraction(conn, "trca")
    assert list(conn.execute("SELECT * FROM agency_award")) == original
    with pytest.raises(ValueError, match="10007362"):
        review.import_history(conn, root)
    assert list(conn.execute("SELECT * FROM agency_award")) == original
    _stage(conn, 13792)
    review.import_history(conn, root)
    assert list(map(tuple, conn.execute(
        "SELECT native_ref,lot FROM agency_award WHERE source='trca_board'"
    ))) == [("10007362", "Extension to May 31, 2028")]


def test_same_number_on_an_unrelated_call_does_not_migrate(conn, books):
    buyer, root = books
    _stage(conn, 13984, old=buyer)
    _stage(conn, 13792)
    conn.execute("UPDATE agency_solicitation SET title='Unrelated procurement' WHERE native_ref='10007632'")
    before = list(conn.execute("SELECT * FROM agency_award"))
    review.import_history(conn, root)
    assert list(conn.execute("SELECT * FROM agency_award WHERE native_ref='10007632'")) == before
    assert conn.execute("SELECT title FROM agency_solicitation WHERE native_ref='10007632'").fetchone()[0] == (
        "Unrelated procurement"
    )


@pytest.mark.parametrize("legacy", [False, True])
def test_payroll_report_alone_confirms_prior_participation_but_cannot_authorize_extension(conn, books, legacy):
    buyer, root = books
    _stage(conn, 13792, old=buyer if legacy else None)
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT * FROM agency_award").fetchone()
    assert conn.execute("SELECT status FROM agency_solicitation").fetchone()[0] is None
    assert _bids(conn, "10007362")["Ceridian HCM Inc."]["result_stage"] == "2018 proposal"
    review.import_history(conn, root)
    assert len(_bids(conn, "10007362")) == 6
    assert conn.execute("SELECT status FROM agency_solicitation WHERE native_ref='10007362'").fetchone()[0] == "awarded"
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT * FROM agency_award WHERE source='trca_board'").fetchone()
