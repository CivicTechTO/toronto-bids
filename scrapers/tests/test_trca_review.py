"""Check the bounded manual TRCA review without network access or an LLM."""

from collections import Counter
import hashlib
import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.export.document import build_export_document
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.agency_portal import reviewed_links
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import BackgroundPdf
from toronto_bids.sources import trca_review as review
from toronto_bids.store import db


def test_repeated_unnamed_brewery_submissions_never_become_supplier_identities(conn):
    seed_buyers(conn)
    url = review._ESCRIBE + "5714"
    digest = "b26b84c2c831e5246521c3e7a8953d69cecc8fe754413da0d7f2d53fe9dc226f"
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    from toronto_bids.sources import trca_office

    # Keep the brewery at its actual positions after the procurement summary
    # and the office recap. The two are independently checked in this packet.
    contracts = [{} for _ in range(20)]
    for slot, ref, supplier, date, amount in trca_office._claims(5714):
        contracts[slot-1] = dict(reference=ref, decision_date=date, awards=[
            dict(supplier_name=supplier, amount_raw=amount),
        ])
    contracts.extend([
        {"title": "Exclusive license to operate Black Creek Historic Brewery",
         "closed_date": date, "declared_submissions": 1,
         "bids": [{"supplier_name": name, "status": "non_compliant"}]}
        for date, name in (("2019-09-27", "not stated"),
                           ("2020-02-19", "same vendor that submitted the first time"))
    ])
    contracts.append({"bids": [{"supplier_name": "A named company"}]})
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    backfill_from_extraction(conn, "trca")
    build_supplier_dimension(conn)
    facts = conn.execute("SELECT native_ref, bidder_name_raw, status, supplier_id FROM agency_bid ORDER BY 1").fetchall()
    assert [tuple(r) for r in facts[:2]] == [
        (url + "#21", "[Unnamed bidder]", "non_compliant", None),
        (url + "#22", "[Unnamed bidder]", "non_compliant", None),
    ]
    assert facts[2]["supplier_id"] is not None


def test_history_lots_use_the_approving_minutes_and_leave_submission_evidence_intact():
    data = {
        "documents": {"opening": {}, "first": {}, "later": {"date": "2004-02-20"}},
        "items": {"A": {
            "document": "opening", "award_document": "first", "title": "Design", "date": "2003-05-09",
            "bids": [{"name": "Architect"}], "header": "Fee",
            "lot_awards": [
                {"name": "Architect", "lot": "Study", "amount": "$25,000"},
                {"name": "Architect", "lot": "Design", "amount": "$146,425", "document": "later"},
                {"name": "Architect", "lot": "Drafting", "date": "2004-04-09", "document": "later"},
                {"name": "Architect", "lot": "Planning", "award_date_unreported": True},
            ],
        }},
    }
    rows = review._history_rows(1, data)
    assert rows["agency_bid"][0].report_url == review._url("opening")
    assert [(a.lot, a.award_date, a.report_url) for a in rows["agency_award"]] == [
        ("Study", "2003-05-09", review._url("first")),
        ("Design", "2004-02-20", review._url("later")),
        ("Drafting", "2004-04-09", review._url("later")),
        ("Planning", None, review._url("first")),
    ]
    data["items"]["A"]["lot_awards"][1]["document"] = "missing"
    with pytest.raises(ValueError, match="Undeclared TRCA minute book missing"):
        review._history_rows(1, data)


def _stage_books(conn, monkeypatch, tmp_path, filename):
    buyers = seed_buyers(conn)
    root = tmp_path / "agencies" / "trca_history"
    root.mkdir(parents=True)
    # Keep all transcribed decisions and bids. Substitute miniature test files.
    data = review._minute_books(filename)
    for doc, entry in data["documents"].items():
        content = f"%PDF-1.5\n{doc}".encode()
        entry["sha256"] = hashlib.sha256(content).hexdigest()
        (root / (entry["sha256"] + ".pdf")).write_bytes(content)

    def staged(name="trca_history.toml"):
        assert name == filename
        return data

    monkeypatch.setattr(review, "_minute_books", staged)
    return buyers["trca"], tmp_path


@pytest.fixture
def archive(conn, monkeypatch, tmp_path):
    return _stage_books(conn, monkeypatch, tmp_path, "trca_history.toml")


@pytest.fixture
def annual_books(conn, monkeypatch, tmp_path):
    return _stage_books(conn, monkeypatch, tmp_path, "trca_history_2017.toml")


def _qualification_bids(conn, doc, page):
    url = review._url(doc)
    key = f"{url}#page={page}"
    rows = list(conn.execute("SELECT * FROM agency_bid WHERE native_ref=?", (key,)))
    assert rows
    for row in rows:
        assert row["report_url"] == url
        assert row["bid_price"] is row["bid_price_numeric"] is row["hst_basis"] is None
    assert not conn.execute("SELECT 1 FROM agency_award WHERE native_ref=?", (key,)).fetchone()
    return rows


def test_office_qualifications_are_per_discipline_separate_from_the_five_design_teams(conn, annual_books):
    _, root = annual_books
    review.import_year(conn, root, year=2017)
    rows = _qualification_bids(conn, 1452956, 423)
    assert Counter(r["lot"] for r in rows) == {
        "Architectural Design": 12, "Landscape Design": 9, "Civil Engineering": 7,
        "Electrical Engineering": 6, "Mechanical Engineering": 6, "Structural Engineering": 9,
    }
    assert sum(r["bidder_name_raw"] == "Stantec Consulting Ltd." for r in rows) == 6
    assert Counter(r["result_stage"] for r in rows) == {"Prequalification": 19, "Prequalification passed": 30}
    assert [(r["bidder_name_raw"], r["lot"]) for r in rows if r["status"] == "disqualified"] == [
        ("NAK Design Strategies", "Landscape Design")]
    assert conn.execute("SELECT count(bid_price_numeric) FROM agency_bid WHERE native_ref='10004424'").fetchone()[0] == 5
    assert conn.execute("SELECT count(*) FROM agency_award WHERE native_ref='10004424'").fetchone()[0] == 1


def test_2017_lists_keep_only_named_applicants_and_do_not_double_east_don(conn, annual_books):
    _, root = annual_books
    review.import_year(conn, root, year=2017)
    equipment = _qualification_bids(conn, 1452956, 23)
    assert len(equipment) == 11
    assert sum(r["result_stage"] == "Prequalification passed" for r in equipment) == 7
    for page, count in [(139, 11), (383, 4), (503, 4)]:
        named = _qualification_bids(conn, 1452956, page)
        assert len(named) == count and all(r["result_stage"] == "Prequalification passed" for r in named)
    eoi = _qualification_bids(conn, 1452958, 17)
    assert len(eoi) == 5 and "EarthFx Incorporated" in {r["bidder_name_raw"] for r in eoi}
    assert conn.execute("SELECT count(*) FROM agency_bid WHERE native_ref='10002482'").fetchone()[0] == 3
    don = _qualification_bids(conn, 1452958, 584)
    assert len(don) == 15 and sum(r["result_stage"] == "Prequalification passed" for r in don) == 9
    trades = _qualification_bids(conn, 1452958, 653)
    assert Counter(r["lot"] for r in trades) == {"Mechanical": 11, "Electrical": 4}
    assert {r["result_stage"] for r in trades} == {"Prequalification"}


def test_2018_qualification_lists_keep_the_source_spellings_and_conflicting_deadline(conn, archive):
    _, root = archive
    review.import_history(conn, root)
    gibraltar = _qualification_bids(conn, 1623516, 15)
    assert len(gibraltar) == 12
    assert {"Deen Construction Company Ltd.", "Doornekamp Costruction Ltd."} <= {
        r["bidder_name_raw"] for r in gibraltar}
    assert len(_qualification_bids(conn, 1625703, 36)) == 8
    gaffney = _qualification_bids(conn, 1625711, 32)
    assert len(gaffney) == 4
    assert {r["status"] for r in gaffney} == {"not_stated"}
    dates = conn.execute("SELECT posted_date,closing_date FROM agency_solicitation WHERE native_ref=?",
                         (gaffney[0]["native_ref"],)).fetchone()
    assert tuple(dates) == ("2018-02-27", None)
    assert conn.execute("SELECT status FROM agency_bid WHERE native_ref='10007289' "
                        "AND bidder_name_raw='Bronte Construction Ltd.'").fetchone()[0] == "disqualified"


def test_import_history_is_additive_and_replayable(conn, archive):
    buyer, root = archive
    conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,source) "
                 "VALUES (?, '10005031', 'trca_history')", (buyer,))
    conn.commit()
    counts = review.import_history(conn, root)
    assert counts == {"agency_solicitation": 27, "agency_bid": 115, "agency_award": 22}
    build_supplier_dimension(conn)
    before = [tuple(r) for r in conn.execute("SELECT * FROM agency_bid ORDER BY id")]
    assert review.import_history(conn, root) == {"agency_solicitation": 0, "agency_bid": 0, "agency_award": 0}
    assert before == [tuple(r) for r in conn.execute("SELECT * FROM agency_bid ORDER BY id")]
    assert conn.execute("SELECT COUNT(*) FROM background_pdf WHERE kind='trca_history'").fetchone()[0] == 12
    doc = build_export_document(conn, generated_at="fixed")
    trca = next(b for b in doc["buyers"] if b["slug"] == "trca")
    assert len(trca["solicitations"]) == 28
    assert all(b["source"] == "trca_history" and b["supplier_id"] for b in trca["bids"])
    assert all(a["supplier_id"] and a["award_amount_numeric"] for a in trca["awards"])
    assert not {a["native_ref"] for a in trca["awards"]} & {"10008142", "10007978"}
    assert not {b["native_ref"] for b in trca["bids"]} & {"10007585", "10008455", "10009307", "10008977"}


def test_import_distinguishes_stage_lot_basis_and_decision_authority(conn, archive):
    _, root = archive
    review.import_history(conn, root)

    def bids(ref):
        return {r["bidder_name_raw"]: r for r in conn.execute(
            "SELECT * FROM agency_bid WHERE native_ref=?", (ref,))}

    def award(ref):
        return conn.execute("SELECT * FROM agency_award WHERE native_ref=?", (ref,)).fetchone()

    assert bids("10006296")["Dufferin Apparel"]["bid_price_numeric"] == 151112.5
    assert "annual" in bids("10006296")["Dufferin Apparel"]["price_header"].lower()
    assert award("10006296")["award_amount_numeric"] == 304000
    assert len(bids("10001699")) == 7
    assert not set(bids("10001699")) & {
        "Clearwater Structures Incorporated", "Ferdom Construction", "Grascan Construction Limited",
    }
    assert bids("10001699")["Dagmar Construction Inc."]["bid_price_numeric"] == 500980
    assert award("10001699")["award_date"] == "2018-04-20"
    assert bids("10007963")["CDR Young’s Aggregates Inc."]["bid_price_numeric"] == 124360
    assert bids("10007964")["CDR Young’s Aggregates Inc."]["bid_price_numeric"] == 223848
    assert bids("10007965")["CDR Young’s Aggregates Inc."]["bid_price_numeric"] == 30806.4
    assert "J.C. Rock Ltd." not in bids("10007964")
    assert bids("10007965")["J.C. Rock Ltd."]["bid_price_numeric"] == 27840
    assert bids("10007965")["B-Town Group"]["status"] == "disqualified"
    assert bids("10007965")["B-Town Group"]["bid_price_numeric"] is None
    assert "R.J. Burnside" not in bids("10008608")
    assert "Loring Consulting Engineers Inc." not in bids("10008739")
    assert set(bids("10007876")) == {"Galcon Marine Ltd.", "McNally Construction"}
    assert "docid=1623516&" in bids("10007876")["Galcon Marine Ltd."]["report_url"]
    assert "docid=1625703&" in award("10007876")["report_url"]
    assert award("10007876")["award_date"] == "2018-07-20"
    assert award("10007602")["award_date"] == "2018-10-26"


def test_import_refuses_changed_bytes_and_conflicting_rows_without_partial_writes(conn, archive):
    buyer, root = archive
    doc = next((root / "agencies" / "trca_history").glob("*.pdf"))
    original = doc.read_bytes()
    doc.write_bytes(b"%PDF-changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        review.import_history(conn, root)
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 0
    doc.write_bytes(original)
    conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,source) "
                 "VALUES (?, 'RFT #10007602', 'trca_board')", (buyer,))
    conn.commit()
    with pytest.raises(ValueError, match="10007602"):
        review.import_history(conn, root)
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM agency_solicitation").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 0


def test_import_detects_fact_drift_on_rerun(conn, archive):
    _, root = archive
    review.import_history(conn, root)
    conn.execute("UPDATE agency_award SET award_amount='$1' WHERE native_ref='10007876'")
    conn.commit()
    with pytest.raises(ValueError, match="10007876"):
        review.import_history(conn, root)


def test_annual_books_replay_independently_and_keep_final_decision_dates(conn, annual_books):
    _, root = annual_books
    assert review.import_year(conn, root, year=2017) == {
        "agency_solicitation": 75, "agency_bid": 392, "agency_award": 55,
    }
    build_supplier_dimension(conn)
    assert not any(review.import_year(conn, root, year=2017).values())
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 2
    roster = conn.execute("SELECT * FROM agency_award WHERE native_ref='10003497'").fetchall()
    assert {r["supplier_name_raw"] for r in roster} == {"TMI Contracting Limited", "Sartor Environmental Group"}
    assert all(r["supplier_id"] and r["award_amount"] is None for r in roster)
    assert conn.execute("SELECT status FROM agency_solicitation WHERE native_ref='10003497'").fetchone()[0] == "awarded"
    awards = {r["native_ref"]: r for r in conn.execute("SELECT * FROM agency_award WHERE native_ref!='10003497'")}
    assert len(awards) == 53
    assert all(r["supplier_id"] and r["award_amount_numeric"] for r in awards.values())
    assert awards["10003342"]["award_date"] == "2017-02-24"
    assert awards["10003794"]["award_date"] == "2017-04-21"
    assert awards["10003794"]["report_url"] == review._url("1452956")
    assert awards["10003420"]["award_date"] == "2017-06-23"
    assert awards["10005225"]["award_date"] == "2017-07-28"
    assert awards["10006654"]["award_date"] == "2018-01-12"
    assert awards["10006491"]["award_date"] == "2018-01-05"
    assert awards["10006931"]["award_date"] == "2018-01-26"
    assert awards["10005456"]["supplier_name_raw"] == "Tony K. Roofing Inc."
    assert awards["10005983"]["award_amount_numeric"] == 133140
    assert awards["10004835"]["award_amount_numeric"] == 1893000
    assert awards["10002859"]["award_amount_numeric"] == 97126
    assert awards["10004322"]["award_amount_numeric"] == 223829
    assert awards["10001976"]["award_amount_numeric"] == 88404.42


def test_annual_books_preserve_lot_participation_and_printed_bid_basis(conn, annual_books):
    _, root = annual_books
    review.import_year(conn, root, year=2017)

    def bids(ref):
        return {r["bidder_name_raw"]: r for r in conn.execute(
            "SELECT * FROM agency_bid WHERE native_ref=?", (ref,))}

    assert set(bids("10006654")) == {"IBI Group", "Ebbwater Consulting"}
    assert set(bids("10004141")) == {"Dynex Construction Inc.", "Varcon Construction Corp."}
    assert set(bids("10002482")) == {"4DM Incorporated", "Digital Echidna", "Simalam Incorporated"}
    assert bids("10002482")["4DM Incorporated"]["status"] == "disqualified"
    assert not bids("10004096") and not bids("10005326") and not bids("10004310")
    assert not bids("10005413")  # Four firms bid to Ontario, only NOVEXCO has a TRCA award.
    assert set(bids("10005339")) == {"CSL Group Ltd."}
    assert "Euro Construction" not in bids("10005103")
    assert len(bids("10006931")) == 11 and "Bridgecon" not in bids("10006931")
    assert len(bids("10006683")) == 6 and "Sam Rabito Construction" not in bids("10006683")
    assert bids("10006683")["Earth Boring"]["bid_price_numeric"] == 799087.8
    assert bids("10006491")["Anacond Contracting Inc."]["hst_basis"] is None
    assert bids("10005202")["Galcon Marine Ltd."]["bid_price_numeric"] == 188284
    assert bids("10005203")["Galcon Marine Ltd."]["bid_price_numeric"] == 201960
    assert bids("10003792")["Redstone Quarries"]["bid_price_numeric"] == 135625
    assert bids("10003793")["Redstone Quarries"]["bid_price_numeric"] == 86975
    for ref in ("10003794", "10003795", "10003797"):
        assert "Redstone Quarries" not in bids(ref)
    atlantis = bids("10003794")["Atlantis Marine Construction"]
    assert atlantis["bid_price_numeric"] == 347565
    assert atlantis["report_url"] == review._url("1452958")
    assert atlantis["hst_basis"] == "excluding"
    assert bids("10002859")["Cole Engineering"]["bid_price_numeric"] == 97156
    assert bids("10004322")["McPherson-Andrews Contracting"]["bid_price_numeric"] == 223819
    assert bids("10004835")["Dynex Construction"]["bid_price_numeric"] == 1593000
    assert bids("10004835")["Bronte Construction"]["status"] == "disqualified"
    assert bids("10001976")["AECOM"]["bid_price_numeric"] == 86671
    assert bids("10001976")["AECOM"]["hst_basis"] is None
    assert bids("10005983")["AAA Landscape Co Ltd."]["status"] == "disqualified"
    assert "quoted sites" in bids("10005983")["Value Property Services"]["price_header"]
    gmp = bids("10003248")["GMP Contracting Ltd."]
    assert gmp["bid_price"] == "$1,377.000.00" and gmp["bid_price_numeric"] is None
    for ref in ("10005456", "10004673"):
        assert len(bids(ref)) == 3
        assert all(r["bid_price"] is None for r in bids(ref).values())


def test_annual_books_keep_vendor_submissions_separate_from_unnamed_roster_decisions(conn, annual_books):
    _, root = annual_books
    review.import_year(conn, root, year=2017)
    qualifications = {f"{review._url(doc)}#page={p}" for doc, pages in (
        (1452956, (23, 139, 383, 423, 503)), (1452958, (17, 584, 653)),
    ) for p in pages}
    no_award = {r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation WHERE status IS NULL")}
    assert qualifications <= no_award
    unnamed = no_award - qualifications
    assert unnamed == {
        "10004229", "10004318", "10004654", "10004837", "10004838", "10004839", "10004841",
        "10004842", "10004843", "10004844", "10004845", "10004926", "10004927",
    }
    assert not unnamed.intersection(r[0] for r in conn.execute("SELECT native_ref FROM agency_award"))
    bidders = {ref: {r["bidder_name_raw"]: r for r in conn.execute(
        "SELECT * FROM agency_bid WHERE native_ref=?", (ref,))} for ref in unnamed | {"10003497"}}
    assert len(bidders["10004229"]) == 16
    assert bidders["10004229"]["Plan Group"]["result_stage"] == "Quotation submissions"
    assert set(bidders["10003497"]) == {
        "TMI Contracting Ltd.", "Sartor Environmental Group Inc.", "Dynex Construction", "Trisan Construction",
    }
    assert bidders["10004318"]["Baker Forest Services"]["status"] == "disqualified"
    assert bidders["10004654"]["Hanes GeoComponents"]["bid_price_numeric"] == 345138.5
    assert "excluding delivery" in bidders["10004654"]["Hanes GeoComponents"]["price_header"]
    assert "Miller Paving Limited" in bidders["10004837"]
    assert "Miller Paving Limited" not in bidders["10004838"]
    assert "Dufferin Aggregates" in bidders["10004839"]  # Three prices and two explicit no-bids.
    assert "ARNTS The Landscape Supplier" in bidders["10004926"]
    assert "ARNTS The Landscape Supplier" not in bidders["10004927"]
    assert all(row["bid_price"] is None for ref, bids in bidders.items() if ref != "10004654" for row in bids.values())


def _report(conn, document, sha, ref, *, title=None, amount="$1"):
    url = f"https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId={document}"
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=sha), overwrite=False)
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps({"contracts": [{
        "reference": ref, "title": title,
        "awards": [{"supplier_name": "Morrison Hershfield Limited", "amount_raw": amount}],
        "bids": [{"supplier_name": "A bidder"}],
    }]}))
    return url


def _minutes(conn, document, sha, kind="trca_minutes"):
    url = f"https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId={document}"
    db.upsert_row(conn, BackgroundPdf(url, kind=kind, sha256=sha), overwrite=True)
    return url


def _stage_review(conn, url, sha, contract):
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=sha), overwrite=False)
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps({"contracts": [contract]}))


@pytest.mark.parametrize("ref", ["10038972", "10039863", "10043380"])
def test_title_correction_needs_the_same_report_and_unchanged_contract(conn, ref):
    buyer = seed_buyers(conn)["trca"]
    link = review._reviewed_titles()[ref]
    previous = link.get("lot_title") or link["stale_title"]
    contract = {"reference": ref + ("-A" if "lot_title" in link else ""),
                "closed_date": link["closing_date"], "title": link.get("lot_title", link["title"]),
                "bids": [{"supplier_name": "Bidder"}]}
    if ref == "10038972":
        # Report 14347 is also checked against the award recommendation in A50/23.
        contract.update(decision_date="2023-03-24", awards=[
            {"supplier_name": "Airborne Imaging Inc.", "amount_raw": "$800,130.40"}
        ])
    conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,source,title) VALUES (?,?,'trca_board',?)",
                 (buyer, ref, previous))
    _stage_review(conn, link["report_url"], link["sha256"], dict(contract, title="Another project"))

    def replay_title():
        backfill_from_extraction(conn, "trca")
        return conn.execute("SELECT title FROM agency_solicitation WHERE buyer_id=? AND native_ref=?",
                            (buyer, ref)).fetchone()[0]

    assert replay_title() == previous
    _stage_review(conn, link["report_url"], link["sha256"], contract)
    conn.execute("UPDATE background_pdf SET url=url || '&other=1'")
    assert replay_title() == previous
    conn.execute("UPDATE background_pdf SET url=?", (link["report_url"],))
    assert replay_title() == link["title"]
    assert replay_title() == link["title"]
    conn.execute("UPDATE agency_solicitation SET title='Curated title' WHERE native_ref=?", (ref,))
    assert replay_title() == "Curated title"


@pytest.mark.parametrize("ref,committee,bundle,minutes,supplier,price,recommended,decision", [
    ("10038949", 14950, 14951, 15010, "Lyncon Construction Inc.", "$288,195", "$288,195", "2023-09-22"),
    ("10041810", 17968, 17969, 18035, "Hohol Enterprises One Limited", "$301,617.00", "$301,617.21", "2024-10-25"),
])
def test_committee_and_staff_recommendations_do_not_repeat_a_carried_motion(
        conn, ref, committee, bundle, minutes, supplier, price, recommended, decision):
    seed_buyers(conn)
    link = next(x for x in reviewed_links("trca_board") if x["native_ref"] == ref)
    hashes = {
        14950: "7a05ac35ea83039920cfbe9ab2fccf7b4094fdeb30124a46d438cb3d9e52a5f2",
        14951: "6edd5ddb60607470644cc6fef665b7b3df48ea8542b2dcd1b4f9154954649f71",
        15010: "5b97b91c7664161f0ca353b4a944ead5f7688bb96bcd198f1aaa686be2022ef6",
        17968: "9b48e92210e8644993153c42c6de2a8b8c688fb0d3fb811564c528af2a38f87f",
        17969: "22c66e7ec3dc55507c50f2a013ef456c8c5120ca7f1ebca9d35420b01f0d48b3",
        18035: "8527db5faa16dfe8bccfe1675dddae740bfbcddadaf2917bbdc8c79ff1a7379e",
    }
    bid = {"supplier_name": supplier, "amount_raw": price}
    board = review._ESCRIBE + str(minutes)
    _stage_review(conn, board, hashes[minutes], {"reference": ref, "decision_date": decision,
                  "awards": [bid], "bids": [bid] if minutes == 18035 else []})
    _stage_review(conn, review._ESCRIBE + str(committee), hashes[committee],
                  {"reference": ref, "awards": [bid]})
    for doc, url, sha in [(None, link["report_url"], link["sha256"]),
                          (bundle, review._ESCRIBE + str(bundle), hashes[bundle])]:
        name = supplier.rstrip(".") if doc == 14951 else supplier
        _stage_review(conn, url, sha, {"reference": ref, "title": link["title"],
                      "closed_date": link["closing_date"], "decision_date": "2020-01-01",
                      "bids": [dict(bid, supplier_name=name)],
                      "awards": [{"supplier_name": name, "amount_raw": recommended}]})
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert [tuple(r) for r in conn.execute(
            "SELECT bidder_name_raw,bid_price,report_url FROM agency_bid"
        )] == [(supplier, price, link["report_url"])]
        assert [tuple(r) for r in conn.execute(
            "SELECT supplier_name_raw,award_amount,award_date,report_url,staff_report_url FROM agency_award"
        )] == [(supplier, price, decision, board, link["report_url"])]


def test_duplicated_bid_needs_an_identical_standalone_table(conn):
    seed_buyers(conn)
    bundle = review._ESCRIBE + "15682"
    bidder = {"supplier_name": "Dilisado Enterprises.", "status": "disqualified"}
    call = {"reference": "10039863", "bids": [bidder]}
    _stage_review(conn, bundle, "e3a0d91af5ec2080c1c9b8e03d2f2c023bb5ffaf8a3f0767e048474ebf62be59", call)
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT report_url FROM agency_bid").fetchone()[0] == bundle
    link = review._reviewed_titles()["10039863"]
    _stage_review(conn, link["report_url"], link["sha256"], dict(call, bids=[{"supplier_name": "Other"}]))
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 2
    _stage_review(conn, link["report_url"], link["sha256"],
                  dict(call, bids=[dict(bidder, supplier_name="Dilisado Enterprises")]))
    backfill_from_extraction(conn, "trca")
    assert [tuple(r) for r in conn.execute("SELECT bidder_name_raw,status FROM agency_bid")] == [
        ("Dilisado Enterprises", "disqualified")]


def test_pebble_award_spelling_does_not_combine_the_two_lots(conn):
    seed_buyers(conn)
    link = next(x for x in reviewed_links("trca_board") if x["native_ref"] == "10044455")
    staff = link["report_url"]
    db.upsert_row(conn, BackgroundPdf(staff, kind="agency_board", sha256=link["sha256"]), overwrite=False)
    minutes = _minutes(conn, 20458, review._DOCUMENTS["20458"])
    calls = [{"reference": "10044455-" + lot, "closed_date": link["closing_date"],
              "title": link["lot_title"] if lot == "A" else "Pebbles",
              "awards": [{"supplier_name": name, "amount_raw": price}]}
             for lot, name, price in (("A", "MRC Building Stone Co. Ltd.", "$1,479,828"),
                                      ("B", "J.C.Rock Ltd.", "$1,973,977"))]
    db.mark_extracted(conn, link["sha256"], EXTRACTOR_VERSION, json.dumps({"contracts": calls}))
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT title FROM agency_solicitation").fetchone()[0] == link["title"]
    assert {tuple(r) for r in conn.execute(
        "SELECT supplier_name_raw,award_amount,report_url,staff_report_url FROM agency_award"
    )} == {("MRC Building Stone Co. Ltd.", "$1,479,828", minutes, staff),
           ("J.C. Rock Ltd.", "$1,973,977", minutes, staff)}
    db.mark_extracted(conn, link["sha256"], EXTRACTOR_VERSION, json.dumps({"contracts": calls[:1]}))
    with pytest.raises(RuntimeError, match="10044455"):
        backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT COUNT(*) FROM agency_award").fetchone()[0] == 2


def test_shared_equipment_cap_is_not_a_payment_to_each_vendor(conn):
    buyer = seed_buyers(conn)["trca"]
    roster = next(r for r in review._ROSTERS if r["reference"] == "10040929")
    staff, board = (review._ESCRIBE + str(doc) for doc in (16588, 16635))
    claims = [{"supplier_name": name, "amount_raw": "$1,125,000"} for name in roster["names"]]
    call = {"reference": "10040929", "awards": claims, "bids": [{"supplier_name": "Bidder"}]}
    _stage_review(conn, staff, review._DOCUMENTS["16588"], call)
    title = "Rental of construction equipment"
    item = {"title": title, "awards": claims}
    # The second motion covers workwear. Retain a third unrelated item at its original ordinal.
    workwear = {"reference": "RFP 100041036", "title": "Supply & delivery of staff work wear",
                "awards": [{"supplier_name": "FM Embroidery", "amount_raw": "$268,523.91"}]}
    other = {"title": "Other", "awards": [{"supplier_name": "Other firm", "amount_raw": "$111"}]}
    _minutes(conn, 16635, review._DOCUMENTS["16635"], "agency_board")
    raw = json.dumps({"contracts": [item, workwear, other]})
    db.mark_extracted(conn, review._DOCUMENTS["16635"], EXTRACTOR_VERSION, raw)
    conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,source,title) VALUES (?,?,'trca_board',?)",
                 (buyer, board + "#1", title))
    extension = {"reference": "10040929", "awards": [dict(a, amount_raw="$1,600,000.00") for a in claims]}
    _stage_review(conn, review._ESCRIBE + "20458", review._DOCUMENTS["20458"], extension)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert {r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")} == {
            "10040929", "RFP 100041036", board + "#3",
        }
        assert [tuple(r) for r in conn.execute(
            "SELECT award_amount,award_date,report_url,staff_report_url FROM agency_award WHERE native_ref='10040929'"
        )] == [(None, "2024-05-24", board, staff)] * 5
        assert conn.execute("SELECT result_json FROM extraction_cache WHERE sha256=?",
                            (review._DOCUMENTS["16635"],)).fetchone()[0] == raw
    db.mark_extracted(conn, review._DOCUMENTS["16635"], EXTRACTOR_VERSION, json.dumps({"contracts": [other, item]}))
    with pytest.raises(RuntimeError, match="10040929"):
        backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT COUNT(*) FROM agency_award").fetchone()[0] == 7


def test_no_supplier_awards_for_unnamed_staffing_roster_or_unverified_minutes(conn):
    seed_buyers(conn)
    for ref in ("10043400", "10042692"):
        roster = next(r for r in review._ROSTERS if r["reference"] == ref)
        _stage_review(conn, review._ESCRIBE + str(roster["report"]), review._DOCUMENTS[str(roster["report"])],
                      {"reference": ref, "bids": [{"supplier_name": "Bidder"}],
                       "awards": [{"supplier_name": n, "amount_raw": roster["ceilings"][0]} for n in roster["names"]]})
    _minutes(conn, 19726, review._DOCUMENTS["19726"])
    _minutes(conn, 18856, "changed")
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM agency_award").fetchone()[0] == 0


def test_carried_resolutions_keep_report_bids_and_only_supplier_awards(conn):
    buyer = seed_buyers(conn)["trca"]
    feb = _minutes(conn, 18503, "dc9ef48d2bd6c27d21baa2e5f7f6809f7f3b79ac75c287cb1149e3e62d255f2f",
                   kind="agency_board")
    nov = _minutes(conn, 21107, "d26dd915527def2105b6f8ea8f10986bd8271723a0d3b02f6161aca76338f03d")
    # The staff cache assigns the same incorrect shared maximum to all
    # four suppliers. The approved 2025 roster has no individual amounts.
    _stage_review(conn, "https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18417",
                  "2e9e6b08b9feb3dc9617b04b1894f49d9503d232830fadad62f0080e95660c6e", {
                      "reference": "RFP No. 10042420", "decision_date": "2025-02-21",
                      "awards": [dict(supplier_name=name, amount_raw="$28,850,500.00") for name in (
                          "Dynex Construction Inc.", "Sartor Environmental Group Inc.",
                          "TMI Contracting & Equipment Rental Ltd.", "Valefield Contracting Inc.",
                      )],
                  })
    _report(conn, 21030, "2b414f743a078d9b20b1b57018d603604669aac6b7ccb8b94523eac63b7dda3c",
            "10042420", amount="$35,700,000")
    title = "Highland Creek Markham Branch (Corporate Drive) Flood Remediation Class Environmental Assessment"
    conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,title,source) "
                 "VALUES (?, '10009966', ?, 'trca_board')",
                 (buyer, "TRCA INVESTMENT MANAGEMENT STRATEGY Proposed updates to align with partner municipalities"))
    _report(conn, 4747, "a" * 64, "10009966", title=title, amount="$299,007.50")
    _report(conn, 21037, "91ed8f0c021b268fa78b5710364d52757a04a9d533ff091ff5d76214160160c2",
            "RFP No.10009966", title=title, amount="$412,667.50")
    audit_report = _report(conn, 21044, "370007633a3cee37c6551a3a6db15c3e35a09e4efb5c382b269b20a637ac3081",
                           "RFP No. 10045642")
    _report(conn, 21060, "8e123370af86f6a97b90b30ad0ae03d6fc8c432f7bc0d7fc1f6a1d0b3ffe7632",
            "RFT No. 10044924")
    _report(conn, 21063, "5dd0510d4611b1f2fe9957eada35cc8c6a14a5c71cdd139cbdf22d006fd6ed0f",
            "RFT#10045110")
    cache = list(conn.execute("SELECT * FROM extraction_cache"))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        rows = conn.execute("SELECT * FROM agency_award").fetchall()
        assert len(rows) == 9
        roster = [r for r in rows if r["native_ref"] == "10042420"]
        assert len(roster) == 4
        assert all(r["report_url"] == feb and r["award_date"] == "2025-02-21"
                   and r["award_amount"] is None and not r["value_confidential"] for r in roster)
        assert {r["native_ref"]: r["award_amount_numeric"] for r in rows
                if r["report_url"] == nov and r["award_date"] == "2026-11-06"} == {
            "10009966": 368215.98, "10045642": 171595, "10044924": 1118988, "10045110": 761536,
        }
        assert [r["award_amount"] for r in rows if r["supplier_name_raw"] == "Morrison Hershfield Limited"] == [
            "$299,007.50"]
        assert conn.execute("SELECT title FROM agency_solicitation WHERE native_ref='10009966'").fetchone()[0] == title
        assert conn.execute("SELECT report_url FROM agency_bid WHERE native_ref='10045642'").fetchone()[0] == audit_report
        assert list(conn.execute("SELECT * FROM extraction_cache")) == cache


@pytest.mark.parametrize("minutes_sha", [None, "0" * 64])
def test_missing_or_changed_minutes_cannot_turn_recommendations_into_decisions(conn, minutes_sha):
    seed_buyers(conn)
    if minutes_sha:
        _minutes(conn, 21107, minutes_sha)
    _report(conn, 21044, "370007633a3cee37c6551a3a6db15c3e35a09e4efb5c382b269b20a637ac3081", "10045642")
    _report(conn, 21060, "8e123370af86f6a97b90b30ad0ae03d6fc8c432f7bc0d7fc1f6a1d0b3ffe7632", "10012345")
    _report(conn, 21063, "a" * 64, "10045110")
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 3
    assert {r[0] for r in conn.execute("SELECT native_ref FROM agency_award")} == {"10012345", "10045110"}


def test_missing_minutes_retire_only_the_reviewed_recommendation_on_a_partial_archive(conn):
    buyer = seed_buyers(conn)["trca"]
    report = _report(conn, 21044, "370007633a3cee37c6551a3a6db15c3e35a09e4efb5c382b269b20a637ac3081", "10045642")
    for ref, url in (("10045642", report), ("10012123", "https://example.org/other.pdf")):
        conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,status,source) "
                     "VALUES (?,?,'awarded','trca_board')", (buyer, ref))
        conn.execute("INSERT INTO agency_award(buyer_id,native_ref,supplier_name_raw,source,report_url) "
                     "VALUES (?,?,'Prior observation','trca_board',?)", (buyer, ref, url))
    backfill_from_extraction(conn, "trca")
    assert [r[0] for r in conn.execute("SELECT native_ref FROM agency_award")] == ["10012123"]
    assert dict(conn.execute("SELECT native_ref,status FROM agency_solicitation")) == {
        "10012123": "awarded", "10045642": None,
    }
    minutes = _minutes(conn, 21107, review._MINUTES[21107][1])
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT status FROM agency_solicitation WHERE native_ref='10045642'").fetchone()[0] == "awarded"
    conn.execute("UPDATE background_pdf SET sha256='changed' WHERE url=?", (minutes,))
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT 1 FROM agency_award WHERE native_ref='10045642'").fetchone() is None
    assert conn.execute("SELECT status FROM agency_solicitation WHERE native_ref='10045642'").fetchone()[0] is None


def test_only_packaged_years_can_be_imported(conn, tmp_path):
    assert set(range(2005, 2018)) <= set(review.HISTORY_YEARS)
    assert 2018 not in review.HISTORY_YEARS  # Separate collection of individual meetings.
    before = conn.total_changes
    with pytest.raises(ValueError, match="No reviewed TRCA"):
        review.import_year(conn, tmp_path, year=2019)
    assert conn.total_changes == before
