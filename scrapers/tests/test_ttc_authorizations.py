"""An approved contract does not on its own establish a submitted price."""

from datetime import date
import hashlib
from html import escape

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyAward, AgencyBid, BackgroundPdf, PortalListing
from toronto_bids.sources import ttc_authorizations as votes, ttc_confirmations
from toronto_bids.store import db


def _vote(call):
    ref, _, supplier, amount, stage = call
    if stage.startswith("unpriced"):
        kind = stage.split()[-1]
        what = f"acceptance of the {kind} submitted by {supplier} and award a contract in the amount of {amount}"
    elif stage in ("tender", "proposal"):
        what = f"acceptance of the {stage} submitted by {supplier} in the amount of {amount}"
    elif stage.endswith("limit"):
        what = f"the award of a contract to {supplier} in the upset limit amount of {amount}"
        if stage == "sole-source limit":
            what += " on the basis of sole source"
    else:
        what = f"the award of a contract to {supplier} in the amount of {amount}"
    return f"It is recommended that the Commission authorize {what} for Contract {ref}."


def _agenda_line(row):
    clauses = [f"{name} for {amount}" for name, amount in row["awards"]]
    if row["kind"] == "each":
        names = " and ".join(x[0] for x in row["awards"])
        text = f"{names} for {row['awards'][0][1]} each"
    else:
        text = " and ".join(clauses)
    if row.get("total"):
        text += f" for a total upset limit of {row['total']}"
    if row["kind"] == "revenue":
        text += " to the Commission"
    return "It is recommended that the Commission authorize " + text


def _itemized_line(row):
    clauses = [f"{name} for {amount}" for name, amount in row["awards"]]
    if "stages" in row:
        clauses = [f"{clause} (upset limit) {stage}"
                   for clause, stage in zip(clauses, row["stages"], strict=True)]
    order = ("accept the Proposals from and authorize the issuance of purchase orders to"
             if row["kind"] == "proposal limits" else "authorize the award of contracts to")
    body = f"It is recommended that the Commission {order} the following firms in the upset limit amounts listed below"
    if row["kind"] == "each":
        body += f" of {row['awards'][0][1]} each"
        clauses = [name for name, _ in row["awards"]]
    body += " " + " and ".join(clauses)
    if row.get("total"):
        body += f" for a total upset limit of {row['total']}"
    return body


def _stage(folder, item, *, outcome="Approved", modify=None, itemized=None):
    day = date.fromisoformat(item["date"])
    passages = [_vote(call) for call in item["calls"]]
    if modify:
        passages[0] = modify(passages[0])
    html = f"<title>Board Meeting - {day:%B} {day.day}, {day.year}</title>"
    html += "".join(f"<p>{escape(p)}</p><p>{outcome}</p>" for p in passages)
    for row in item.get("agenda", []):
        if "paragraphs" in row:
            body = _itemized_line(row)
            if itemized:
                body = itemized(row, body)
            # The reviewer binds the uninterrupted motion to an exact number of paragraphs.
            parts = [row["heading"], *body.split(" ", row["paragraphs"] - 3), outcome]
            html += "".join(f"<p>{escape(line)}</p>" for line in parts)
        else:
            body = _agenda_line(row)
            html += f"<p>{escape(row['heading'])}</p><p>{escape(body)}</p><p>{outcome}</p>"
        passages.append(body)
    item["sha256"] = hashlib.sha256(html.encode()).hexdigest()
    item["review"] = ttc_confirmations.fingerprint(item, passages)
    path = folder / "agencies/ttc_history/pages" / (item["sha256"] + ".html")
    path.write_text(html, encoding="utf-8")
    return path


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    (tmp_path / "agencies/ttc_history/pages").mkdir(parents=True)
    review = votes.reports()
    assert len(set(votes.documents(review))) == 60
    assert len(review) == 59
    docs = tmp_path / "agencies/ttc_history/documents"
    docs.mkdir()
    body = b"%PDF-geotechnical scan"
    digest = hashlib.sha256(body).hexdigest()
    (docs / (digest + ".pdf")).write_bytes(body)
    for item in review:
        if "tabulation" in item:
            doc = item["tabulation"]["document"]
            doc[1] = digest
            db.upsert_row(conn, BackgroundPdf(doc[0], kind=doc[2], sha256=digest), overwrite=False)
        _stage(tmp_path, item)
    monkeypatch.setattr(votes, "reports", lambda: review)
    return tmp_path


def test_accepted_submissions_and_distinct_approved_contracts(conn, staged):
    assert votes.import_history(conn, staged) == {
        "agency_solicitation": 112, "agency_bid": 54, "agency_award": 144,
    }
    assert tuple(conn.execute("""
        SELECT count(bid_price_numeric), count(price_header), count(status) FROM agency_bid
    """).fetchone()) == (37, 37, 4)
    assert list(map(tuple, conn.execute("""
        SELECT native_ref, bid_price, result_stage FROM agency_bid WHERE bid_price IS NULL
          AND native_ref IN ('D6-12', 'D8-12', 'SH-00-X05') ORDER BY native_ref
    """))) == [
        ("D6-12", None, "Accepted tender in TTC minutes"),
        ("D8-12", None, "Accepted tender in TTC minutes"),
        ("SH-00-X05", None, "Accepted proposal in TTC minutes"),
    ]
    assert tuple(conn.execute("""
        SELECT a.supplier_name_raw, a.award_amount_numeric, a.award_date, b.bid_price_numeric
        FROM agency_award a LEFT JOIN agency_bid b USING (buyer_id, native_ref)
        WHERE a.native_ref='M1-53'
    """).fetchone()) == ("Bomben Plumbing & Heating Ltd.", 445357, "2005-05-11", None)
    assert not conn.execute("""
        SELECT 1 FROM agency_bid WHERE native_ref IN ('M1-53','G85-231','Y85-8')
    """).fetchone()
    assert tuple(conn.execute("""
        SELECT a.supplier_name_raw, a.lot FROM agency_award a WHERE native_ref='G85-231'
    """).fetchone()) == ("Parker & Associates Inc.", "Upset limit")
    assert tuple(conn.execute("""
        SELECT bidder_name_raw, bid_price_numeric, result_stage FROM agency_bid WHERE native_ref='U3-8'
    """).fetchone()) == ("Jeviso Construction Corporation", 3078937, "Accepted tender in TTC minutes")
    assert not conn.execute("""
        SELECT 1 FROM agency_award a LEFT JOIN agency_solicitation s USING (buyer_id, native_ref)
        WHERE s.id IS NULL OR s.source<>a.source OR a.source<>'ttc_authorizations'
           OR s.status<>'awarded' OR a.award_date IS NULL OR a.staff_report_url IS NOT NULL
           OR s.portal_url IS NOT NULL OR a.report_url NOT LIKE 'https://www.ttc.ca/All-public-meetings/board/%'
    """).fetchone()
    build_supplier_dimension(conn)
    before = conn.total_changes
    assert votes.import_history(conn, staged) == {
        "agency_solicitation": 0, "agency_bid": 0, "agency_award": 0,
    }
    assert conn.total_changes == before
    conn.execute("DELETE FROM agency_bid WHERE native_ref='U3-8'")
    assert votes.import_history(conn, staged)["agency_bid"] == 1


@pytest.mark.parametrize("change", [
    "archive", "title date", "deferred", "notice", "duplicate", "different contract", "changed supplier",
    "wrong price", "awarded amount only", "previous award", "previous bid", "missing meeting",
])
def test_conflicting_or_unapproved_votes_stop_before_writes(conn, staged, change):
    review = votes.reports()
    item = review[-1]
    if change.startswith("previous") or change == "missing meeting":
        votes.import_history(conn, staged)
        conn.execute("DELETE FROM agency_solicitation WHERE native_ref='M1-53'")
    if change == "archive":
        _stage(staged, item).write_text("Truncated", encoding="utf-8")
    elif change == "title date":
        item["date"] = "2026-01-01"
    elif change == "deferred":
        _stage(staged, item, outcome="Deferred")
    elif change == "notice":
        _stage(staged, item, modify=lambda p: p.replace("authorize", "receive the notice of award to authorize"))
    elif change == "duplicate":
        item["calls"].append(item["calls"][0])
        _stage(staged, item)
    elif change == "different contract":
        _stage(staged, item, modify=lambda p: p.replace(item["calls"][0][0], "X1-9"))
    elif change == "changed supplier":
        item["calls"][0][2] = "Other firm"
    elif change == "wrong price":
        _stage(staged, item, modify=lambda p: p.replace(item["calls"][0][3], "$100.00"))
    elif change == "awarded amount only":
        item = next(r for r in review if r["calls"] and r["calls"][0][4] == "tender")
        _stage(staged, item, modify=lambda p: p.replace(" in the amount", " and award a contract in the amount"))
    elif change == "previous award":
        conn.execute("UPDATE agency_award SET award_date=NULL WHERE native_ref='Y85-8'")
    elif change == "previous bid":
        conn.execute("UPDATE agency_bid SET bid_price=NULL WHERE native_ref='U3-8'")
    else:
        review.pop()
    before = conn.total_changes
    with pytest.raises(ValueError):
        votes.import_history(conn, staged)
    assert conn.total_changes == before


@pytest.mark.parametrize("existing", ["raw key", "listing title", "same value", "same date", "bid"])
def test_other_sources_block_overlapping_awards(conn, staged, existing):
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()[0]
    if existing == "raw key":
        row = AgencyAward(buyer, "Contract M1 – 53", "Unknown", source="ttc_board")
    elif existing == "listing title":
        row = PortalListing(buyer, "https://example.org", "abc", "Subway AW-18-E5")
    elif existing == "bid":
        row = AgencyBid(buyer, "Other", "Jeviso Construction Corp.", "$3,078,937.00", source="merx")
    else:
        value = "$445,357" if existing == "same value" else "$1"
        row = AgencyAward(
            buyer, "Other", "Bomben Plumbing & Heating Limited", value,
            award_date="2005-05-11" if existing == "same date" else None, source="merx",
        )
    db.upsert_row(conn, row, overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError, match="Possible duplicate"):
        votes.import_history(conn, staged)
    assert conn.total_changes == before


def test_independent_same_day_contracts_allow_only_the_reviewed_amount(conn, staged):
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()[0]
    db.upsert_row(conn, AgencyAward(
        buyer, "AY-29-D3", "Earth Tech Canada Inc.", "$2,300,000",
        award_date="2006-08-30", source="ttc_board",
    ), overwrite=False)
    assert votes.import_history(conn, staged)["agency_award"] == 144
    assert tuple(conn.execute("""
        SELECT count(*), sum(award_amount_numeric) FROM agency_award
        WHERE supplier_name_raw='Earth Tech Canada Inc.' AND award_date='2006-08-30'
    """).fetchone()) == (2, 9300000)
    conn.execute("UPDATE agency_award SET award_amount_numeric=1 WHERE native_ref='AY-29-D3'")
    before = conn.total_changes
    with pytest.raises(ValueError, match="Possible duplicate"):
        votes.import_history(conn, staged)
    assert conn.total_changes == before


def test_award_only_meeting_does_not_require_or_discard_a_prior_submission(conn, staged):
    review = votes.reports()
    review[:] = [r for r in review if r["calls"] and not r.get("agenda") and all(c[4] == "award" for c in r["calls"])][:1]
    assert votes.import_history(conn, staged)["agency_bid"] == 0
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()[0]
    db.upsert_row(conn, AgencyBid(buyer, "Prior", "Other", source=votes.SOURCE), overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError):
        votes.import_history(conn, staged)
    assert conn.total_changes == before


def test_heading_allocations_and_revenue_paid_to_ttc(conn, staged):
    votes.import_history(conn, staged)
    assert list(map(tuple, conn.execute("""
        SELECT native_ref, supplier_name_raw, award_amount_numeric FROM agency_award
        WHERE native_ref IN ('G85-166','P31PW01904','P31PY07758') ORDER BY native_ref, supplier_name_raw
    """))) == [
        ("G85-166", "Giffels Associates Limited", 165000),
        ("G85-166", "Morrison Hershfield Limited", 260000),
        ("P31PW01904", "McCormick Rankin Corporation", 175000),
        ("P31PW01904", "SNC Lavalin Engineers & Constructors Inc.", 175000),
        ("P31PY07758", "Black & McDonald Limited", 250000),
        ("P31PY07758", "Land Construction Company Ltd.", 250000),
    ]
    assert tuple(conn.execute("""
        SELECT award_amount_numeric, lot FROM agency_award WHERE native_ref='P31BN07097'
    """).fetchone()) == (None, "Revenue to TTC, $269,200 including GST, rent and leasehold improvements")
    assert tuple(conn.execute("""
        SELECT bid_price_numeric, award_amount_numeric, a.lot FROM agency_bid b
        JOIN agency_award a USING(buyer_id,native_ref) WHERE native_ref='A85-63'
    """).fetchone()) == (None, 2000000, "Upset limit")


def test_separate_geotechnical_calls_preserve_the_earlier_approval(conn, staged):
    review = votes.reports()
    original = next(r for r in review if any(c[0] == "A85-83" for c in r["calls"]))
    evidence = original.pop("tabulation")
    _stage(staged, original)
    assert votes.import_history(conn, staged)["agency_bid"] == 51
    row = tuple(conn.execute("SELECT * FROM agency_award WHERE native_ref='A85-83'").fetchone())
    original["tabulation"] = evidence
    _stage(staged, original)
    assert votes.import_history(conn, staged) == {
        "agency_solicitation": 0, "agency_bid": 3, "agency_award": 0,
    }
    assert tuple(conn.execute("SELECT * FROM agency_award WHERE native_ref='A85-83'").fetchone()) == row
    assert list(map(tuple, conn.execute("""
        SELECT native_ref, bidder_name_raw, bid_price, status FROM agency_bid
        WHERE native_ref IN ('A85-78','A85-83') ORDER BY native_ref, bidder_name_raw
    """))) == [
        ("A85-78", "Inspec-Sol Inc.", None, "compliant"),
        ("A85-83", "Coffey Geotechnics Inc.", None, "not_stated"),
        ("A85-83", "Peto MacCallum Ltd.", None, "not_stated"),
        ("A85-83", "Trow Associates Inc.", None, "not_stated"),
    ]


@pytest.mark.parametrize("change", ["heading", "total", "revenue", "wrong key", "scan", "archive role"])
def test_ambiguous_agenda_and_scan_changes_stop_import(conn, staged, change):
    review = votes.reports()
    scan = next(r for r in review if "tabulation" in r)["tabulation"]
    item = next(r for r in review if any(a["reference"] == "G85-166" for a in r.get("agenda", [])))
    vote = next(a for a in item["agenda"] if a["reference"] == "G85-166")
    if change == "heading":
        vote["heading"] = "Other contract"
        _stage(staged, item)
    elif change == "total":
        vote["total"] = "$426,000"
        _stage(staged, item)
    elif change == "revenue":
        next(a for r in review for a in r.get("agenda", []) if a["kind"] == "revenue")["kind"] = "award"
    elif change == "wrong key":
        scan["reference"] = "A85-77"
    elif change == "scan":
        next((staged / "agencies/ttc_history/documents").glob("*.pdf")).write_bytes(b"changed")
    else:
        conn.execute("UPDATE background_pdf SET kind='ttc_board'")
    before = conn.total_changes
    with pytest.raises(ValueError):
        votes.import_history(conn, staged)
    assert conn.total_changes == before


def test_itemized_limit_votes_preserve_existing_awards_and_distinct_proposals(conn, staged):
    review = votes.reports()
    additions = [(item, row) for item in review for row in item.get("agenda", []) if "paragraphs" in row]
    assert len(additions) == 15
    all_meetings = review[:]
    for item, row in additions:
        item["agenda"].remove(row)
    review[:] = [item for item in review if item["calls"] or item.get("agenda")]
    for item in review:
        _stage(staged, item)
    assert votes.import_history(conn, staged) == {
        "agency_solicitation": 97, "agency_bid": 50, "agency_award": 100,
    }
    build_supplier_dimension(conn)
    before = {k: list(conn.execute(f"SELECT * FROM agency_{k} ORDER BY id"))
              for k in ("solicitation", "bid", "award")}
    for item, row in additions:
        item["agenda"].append(row)
    review[:] = all_meetings[::-1]
    for item in review:
        _stage(staged, item)
    assert votes.import_history(conn, staged) == {
        "agency_solicitation": 15, "agency_bid": 4, "agency_award": 44,
    }
    build_supplier_dimension(conn)
    for key, rows in before.items():
        assert list(conn.execute(f"SELECT * FROM agency_{key} ORDER BY id LIMIT ?", (len(rows),))) == rows
    assert list(map(tuple, conn.execute("""
        SELECT bidder_name_raw, bid_price, status, a.award_amount, a.lot FROM agency_bid b
        JOIN agency_award a USING (native_ref, supplier_id) WHERE b.native_ref='P11PV04890'
        ORDER BY bidder_name_raw
    """))) == [(name, None, None, "$312,500", "Upset limit") for name in (
        "Delcan Corporation", "LEA Consulting Ltd.", "Morrison Hershfield Limited",
        "SNC-Lavalin Engineers & Constructors Inc",
    )]
    assert not conn.execute("""
        SELECT 1 FROM agency_bid WHERE native_ref IN ('G85-198', 'G85-224', 'P11PF02803', 'G85-154', 'D85-9')
    """).fetchone()
    assert list(map(tuple, conn.execute("""
        SELECT native_ref, award_date, award_amount_numeric, lot FROM agency_award
        WHERE supplier_name_raw='Hatch Mott MacDonald Ltd.' AND award_amount_numeric=2500000 ORDER BY award_date
    """))) == [
        ("G85-197", "2005-01-12", 2500000, "Upset limit"),
        ("D85-9", "2005-02-09", 2500000, "Upset limit, Stage 6"),
    ]
    assert list(map(tuple, conn.execute("""
        SELECT supplier_name_raw, award_amount_numeric FROM agency_award
        WHERE native_ref='P11PF02803' ORDER BY award_amount_numeric
    """))) == [
        ("ATS Reliance Technical Group", 200000), ("The Employment Solution", 250000),
        ("Hatch Mott MacDonald Ltd.", 500000), ("1428380 Ontario Inc.", 650000),
    ]
    assert list(map(tuple, conn.execute("""
        SELECT award_amount, award_amount_numeric, count(*) FROM agency_award
        WHERE native_ref IN ('G85-198', 'G85-224') GROUP BY award_amount ORDER BY award_amount
    """))) == [("$2.1M", None, 3), ("$5,000,000.00", 5000000, 4)]
    count = conn.total_changes
    assert not any(votes.import_history(conn, staged).values())
    assert conn.total_changes == count


@pytest.mark.parametrize("ref,old,new", [
    ("P11PV04890", "accept the Proposals from and ", ""),
    ("P11PV04890", "accept the Proposals from", "invite proposals from"),
    ("P11PV04890", " and LEA", " Received. Another vote and LEA"),
    ("G85-154", "Stantec + UMA Joint Venture", "Stantec"),
    ("G85-164", "$560,000", "$561,000"),
    ("G85-164", "authorize", "decline to authorize"),
    ("G85-198", "$2.1M", "$2.1"),
    ("G85-224", " each", " in total"),
    ("G85-224", "authorize", "receive the notice to authorize"),
    ("G85-201", " and Totten", " Approve a $5 amendment and Totten"),
    ("D85-9", "Stage 6", "Stage 8"),
    ("D85-9", "following firms", "following firms under Contract G85-197"),
    ("P11PF02803", "Ltd. for $500,000.00 and", "Ltd. and $500,000.00 for"),
])
def test_itemized_votes_bind_each_amount_to_the_approved_role(conn, staged, ref, old, new):
    item = next(r for r in votes.reports() if any(a["reference"] == ref for a in r.get("agenda", [])))

    def altered(row, body):
        if row["reference"] == ref:
            assert old in body
            return body.replace(old, new)
        return body

    _stage(staged, item, itemized=altered)
    before = conn.total_changes
    with pytest.raises(ValueError):
        votes.import_history(conn, staged)
    assert conn.total_changes == before


@pytest.mark.parametrize("ref,day", [
    ("G85-323", "2014-08-19"), ("G85-344", "2016-07-11"),
])
def test_equal_norr_limits_require_the_independent_contract_and_date(conn, staged, ref, day):
    buyer, = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()
    db.upsert_row(conn, AgencyAward(
        buyer, ref, "NORR Limited", "$5,000,000.00", award_date=day, source="ttc_board",
    ), overwrite=False)
    votes.import_history(conn, staged)
    assert conn.execute("SELECT count(*) FROM agency_award WHERE supplier_name_raw='NORR Limited' "
                        "AND award_amount_numeric=5000000").fetchone()[0] == 2
    conn.execute("UPDATE agency_award SET award_date='2011-01-01' WHERE native_ref=?", (ref,))
    before = conn.total_changes
    with pytest.raises(ValueError, match="duplicate"):
        votes.import_history(conn, staged)
    assert conn.total_changes == before


@pytest.mark.parametrize("reference,amount,day", [
    ("https://example.org/staff.pdf", "$2,100,000", None),
    ("https://example.org/staff.pdf", "$700,000.00", "2005-04-06"),
    ("G85-216", "$1,100,000", "2007-05-17"),
])
def test_other_totten_orders_must_match_the_reviewed_contract_and_date(conn, staged, reference, amount, day):
    buyer, = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()
    db.upsert_row(conn, AgencyAward(
        buyer, reference, "Totten Sims Hubicki Associates (1997) Ltd.", amount,
        award_date=day, source="ttc_board",
    ), overwrite=False)
    count = conn.total_changes
    with pytest.raises(ValueError, match="duplicate"):
        votes.import_history(conn, staged)
    assert count == conn.total_changes


def test_tabulation_dates_only_the_first_public_competition_and_upgrades_in_place(conn, staged):
    votes.import_history(conn, staged)
    first = conn.execute("SELECT * FROM agency_solicitation WHERE native_ref='A85-78'").fetchone()
    assert first["posted_date"] == "2008-08-18" and first["closing_date"] is None
    assert conn.execute("SELECT posted_date FROM agency_solicitation WHERE native_ref='A85-83'").fetchone()[0] is None
    conn.execute("UPDATE agency_solicitation SET posted_date=NULL WHERE native_ref='A85-78'")
    assert votes.import_history(conn, staged) == {
        "agency_solicitation": 1, "agency_bid": 0, "agency_award": 0,
    }
    assert tuple(conn.execute("SELECT * FROM agency_solicitation WHERE id=?", (first["id"],)).fetchone()) == tuple(first)
    assert not any(votes.import_history(conn, staged).values())


def test_a_different_public_advertisement_blocks_the_entire_update(conn, staged):
    votes.import_history(conn, staged)
    conn.execute("UPDATE agency_solicitation SET posted_date='2008-11-28' WHERE native_ref='A85-78'")
    before = conn.total_changes
    with pytest.raises(ValueError, match="Conflicting"):
        votes.import_history(conn, staged)
    assert conn.total_changes == before
