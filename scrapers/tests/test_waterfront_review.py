"""Reviewed proposals survive a replay of the distinct Waterfront Toronto award ledger."""

import hashlib
import json
from pathlib import Path

import pytest

from toronto_bids.export.document import build_export_document
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyBid, PortalListing
from toronto_bids.sources import waterfront, waterfront_review as review
from toronto_bids.store import db


@pytest.fixture
def archive(conn, tmp_path, monkeypatch):
    root = tmp_path / "waterfront"
    design = root / "design"
    design.mkdir(parents=True)
    for filename in review._REPORTS:
        content = f"%PDF-1.5 {filename}".encode()
        (design / filename).write_bytes(content)
        monkeypatch.setitem(review._REPORTS, filename, hashlib.sha256(content).hexdigest())
    (design / "bridge.html").write_text(
        f'<html><head><link rel="canonical" href="{review._BRIDGE}"></head><body><main>'
        + "".join(f"<h3>{title}</h3><p>Lead Firm: {lead}<br>Engineer: Another member</p>"
                  for title, lead in review._LEADS)
        + "</main></body></html>"
    )
    for park, (_, names) in review._PARKS.items():
        (design / f"{park.lower()}.html").write_text(
            f'<html><head><meta charset="utf-8"><title>{park} Street Waterfront Park / Archive</title>'
            '</head><body><div>List of Competitors</div><div><ul>'
            + "".join(f'<li><a><span itemprop="name">{name}</span></a></li>' for name in names)
            + "</ul></div></body></html>"
        )

    # Reproduce the three exact ordinal keys from held monthly ledger blocks.
    page = (Path(__file__).parent / "fixtures/waterfront/awards.html").read_bytes()
    waterfront._save_snapshot(root, page)
    blocks = waterfront.parse_publication(page)
    for ref, (title, supplier, cost) in review._LEDGER.items():
        month = ref[:7]
        rows = [b for b in blocks if b["publication_month"] == month]
        assert all(field in rows[1]["raw_text"] for field in (title, supplier, cost))
        award = {"supplier_name": supplier, "amount_raw": cost}
        cached = json.dumps({"contracts": [{}, {"title": title, "awards": [award]}]})
        digest = hashlib.sha256(waterfront.extraction_text(month, rows).encode()).hexdigest()
        db.mark_extracted(conn, digest, waterfront.EXTRACTOR_VERSION, cached)
    assert waterfront.replay_cached_awards(conn, data_dir=tmp_path)["awards"] == 3
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='waterfront-toronto'").fetchone()[0]
    db.upsert_row(conn, PortalListing(buyer, review._BONFIRE, native_ref="RFQ #2023-12",
                                     title="RFQ #2023-12: Keating Channel Pedestrian Bridge",
                                     source="bonfire"), overwrite=False)
    return buyer, tmp_path


def test_design_proposals_link_only_to_the_matching_existing_awards(conn, archive):
    _, root = archive
    original = {t: list(conn.execute(f"SELECT * FROM {t}")) for t in (
        "agency_solicitation", "agency_award", "portal_listing",
    )}
    assert review.import_history(conn, root) == {"agency_bid": 15}
    for table, before in original.items():
        assert list(conn.execute(f"SELECT * FROM {table}")) == before
    build_supplier_dimension(conn)
    before = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert waterfront.replay_cached_awards(conn, data_dir=root)["awards"] == 3
    assert review.import_history(conn, root) == {"agency_bid": 0}
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == before
    doc = build_export_document(conn, generated_at="fixed")
    buyer = next(b for b in doc["buyers"] if b["slug"] == "waterfront-toronto")
    assert len(buyer["awards"]) == len(buyer["solicitations"]) == 3
    assert all(b["supplier_id"] and b["bid_price"] is None and b["source"] == "waterfront_design"
               for b in buyer["bids"])
    teams = {
        ref: {b["bidder_name_raw"] for b in buyer["bids"] if b["native_ref"] == ref}
        for ref in review._LEDGER
    }
    assert all(len(names) == 5 for names in teams.values())
    assert teams["2024-01#2"] == {"Entuitive", "EXP", "Henning Larsen", "RJC Engineers", "Zeidler Architecture Inc."}
    assert "Claude Cormier et Associés" in teams["2019-03#2"]
    assert "SCAPE Landscape Architecture, BSN Architects" in teams["2020-05#2"]
    assert {b["result_stage"] for b in buyer["bids"] if b["native_ref"] == "2024-01#2"} == {
        "Design competition proposals (lead firms)"
    }


def test_reject_changed_results_and_ledger_before_writing(conn, archive):
    buyer, root = archive
    design = root / "waterfront/design"
    for filename, before, after in [
        ("parks.pdf", b"%PDF", b"broken"),
        ("rees.html", b"Stoss", b"Different"),
        ("bridge.html", b"Lead Firm: EXP", b"Engineer: EXP"),
    ]:
        path = design / filename
        data = path.read_bytes()
        path.write_bytes(data.replace(before, after))
        with pytest.raises(ValueError, match="hash mismatch|differ"):
            review.import_history(conn, root)
        path.write_bytes(data)
    conn.execute("UPDATE agency_award SET award_amount='$1' WHERE native_ref='2020-05#2'")
    with pytest.raises(ValueError, match="ledger"):
        review.import_history(conn, root)
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    conn.execute("UPDATE agency_award SET award_amount='$900,000' WHERE native_ref='2020-05#2'")
    db.upsert_row(conn, AgencyBid(buyer, "2020-05#2", "Different firm", source="other"), overwrite=False)
    with pytest.raises(ValueError, match="Conflicting"):
        review.import_history(conn, root)
    assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 1


@pytest.mark.parametrize("change", ["moved", "missing", "title", "recipient", "amount", "confidential", "additional award"])
def test_replay_preserves_design_competition_when_ledger_entry_changes(conn, archive, change):
    _, root = archive
    assert review.import_history(conn, root) == {"agency_bid": 15}
    ref = "2020-05#2"
    title, supplier, cost = review._LEDGER[ref]
    digest, cached = conn.execute(
        "SELECT sha256, result_json FROM extraction_cache WHERE result_json LIKE ?", (f"%{supplier}%",)
    ).fetchone()
    result = json.loads(cached)
    contract = result["contracts"][1]
    if change == "moved":
        result["contracts"] = [contract, {"title": "Other work", "awards": [{"supplier_name": "Other firm"}]}]
    elif change == "missing":
        result["contracts"] = []
    elif change == "title":
        contract["title"] = "Other work"
    elif change == "recipient":
        contract["awards"][0]["supplier_name"] = "Other firm"
    elif change == "amount":
        contract["awards"][0]["amount_raw"] = "$40,000"
    elif change == "confidential":
        contract["awards"][0]["value_confidential"] = True
    else:
        contract["awards"].append({"supplier_name": "Other firm"})

    db.mark_extracted(conn, digest, waterfront.EXTRACTOR_VERSION, json.dumps(result))
    before = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    stats = waterfront.replay_cached_awards(conn, data_dir=root)
    assert stats["failed"] == [digest] and len(stats["processed"]) == 2
    assert ref in stats["failures"][0][1]
    rows = conn.execute("""
        SELECT s.native_ref, s.title, a.supplier_name_raw, a.award_amount
        FROM agency_solicitation s JOIN agency_award a USING (buyer_id, native_ref)
        WHERE a.publication_date='2020-05'
    """)
    assert list(map(tuple, rows)) == [(ref, title, supplier, cost)]
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == before


def test_live_replacement_cannot_reuse_design_reference_in_another_month(conn, archive):
    _, root = archive
    assert review.import_history(conn, root) == {"agency_bid": 15}
    digest, cached = conn.execute(
        "SELECT sha256, result_json FROM extraction_cache WHERE result_json LIKE '%Zeidler Architecture%'"
    ).fetchone()
    conn.execute("DELETE FROM extraction_cache WHERE sha256=?", (digest,))
    conn.commit()
    held = list(conn.execute("SELECT * FROM agency_award ORDER BY id"))

    class Page:
        def get_bytes(self, url):
            return (Path(__file__).parent / "fixtures/waterfront/awards.html").read_bytes()

    class Client:
        def extract(self, text):
            result = json.loads(cached)
            title, supplier, amount = review._LEDGER["2020-05#2"]
            result["contracts"].append({
                "reference": "2020-05#2", "title": title,
                "awards": [{"supplier_name": supplier, "amount_raw": amount}],
            })
            return result

    stats = waterfront.capture_awards(conn, Page(), client=Client(), data_dir=root, only_extractions={digest})
    assert stats["failed"] == [digest] and stats["requests"] == 1
    assert "2020-05#2" in stats["failures"][0][1]
    assert not db.is_extracted(conn, digest, waterfront.EXTRACTOR_VERSION)
    assert list(conn.execute("SELECT * FROM agency_award ORDER BY id")) == held


@pytest.fixture
def art_archive(conn, archive, monkeypatch):
    buyer, root = archive
    art = root / "waterfront/design/art"
    art.mkdir()
    for filename in review._ART_REPORTS:
        content = f"%PDF-1.5 {filename}".encode()
        (art / filename).write_bytes(content)
        monkeypatch.setitem(review._ART_REPORTS, filename, hashlib.sha256(content).hexdigest())
    for filename, (url, _) in review._ART_PAGES.items():
        text = f"Reviewed public art evidence in {filename}"
        (art / filename).write_text(
            f'<html><head><link rel="canonical" href="{url}"></head><body><main><article>'
            f'<div class="formatted-text">{text}</div></article></main></body></html>'
        )
        monkeypatch.setitem(review._ART_PAGES, filename, (url, hashlib.sha256(text.encode()).hexdigest()))

    page = (Path(__file__).parent / "fixtures/waterfront/awards.html").read_bytes()
    blocks = waterfront.parse_publication(page)
    for month in ("2022-06", "2023-07"):
        rows = [b for b in blocks if b["publication_month"] == month]
        contracts = [{} for _ in rows]
        for ref, (title, supplier, cost) in review._ART_LEDGER.items():
            if ref[:7] != month:
                continue
            position = int(ref.split("#")[1]) - 1
            assert all(field in rows[position]["raw_text"] for field in (title, supplier, cost))
            contracts[position] = {"title": title, "awards": [{"supplier_name": supplier, "amount_raw": cost}]}
        digest = hashlib.sha256(waterfront.extraction_text(month, rows).encode()).hexdigest()
        db.mark_extracted(conn, digest, waterfront.EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    assert waterfront.replay_cached_awards(conn, data_dir=root)["awards"] == 6
    return buyer, root, art


def test_public_art_stages_and_shared_source_survive_replay(conn, art_archive):
    _, root, _ = art_archive
    assert review.import_history(conn, root) == {"agency_bid": 27}
    build_supplier_dimension(conn)
    before = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert waterfront.replay_cached_awards(conn, data_dir=root)["awards"] == 6
    assert review.import_history(conn, root) == {"agency_bid": 0}
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == before

    doc = build_export_document(conn, generated_at="fixed")
    buyer = next(b for b in doc["buyers"] if b["slug"] == "waterfront-toronto")
    assert len(buyer["awards"]) == len(buyer["solicitations"]) == 6
    rows = [r for r in buyer["bids"] if r["native_ref"] in review._ART_LEDGER]
    assert len(rows) == 12 and all(r["supplier_id"] and r["bid_price"] is None for r in rows)
    names = {
        ref: {r["bidder_name_raw"] for r in rows if r["native_ref"] == ref}
        for ref in review._ART_LEDGER
    }
    assert names == {
        "2022-06#3": {"Jay Havens", "Amy Malbeuf and Jordan Bennett", "Ludovic Boney"},
        "2022-06#5": {"Jay Havens", "Lindsey Lickers", "Ludovic Boney", "Rolande Souliere"},
        "2023-07#1": {
            "Monica Bonvicini", "Olafur Eliasson", "Futurefarmers", "Rafael Lozano-Hemmer", "Adrian Villar Rojas",
        },
    }
    for row in rows:
        if row["native_ref"] == "2023-07#1":
            assert row["result_stage"] == "Initial public art proposals (shortlisted artists)"
            assert row["report_url"].endswith(".pdf#page=27")
        else:
            assert row["result_stage"] == "Public art RFQ submissions (shortlisted lead artists)"
            assert row["report_url"] == review._WEST_DON


def test_original_archive_can_upgrade_but_art_evidence_cannot_disappear(conn, art_archive):
    _, root, art = art_archive
    saved = art.rename(root / "held")
    assert review.import_history(conn, root) == {"agency_bid": 15}
    saved.rename(art)
    assert review.import_history(conn, root) == {"agency_bid": 12}
    art.rename(saved)
    with pytest.raises(ValueError, match="art evidence"):
        review.import_history(conn, root)
    assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 27


def test_missing_or_changed_art_sources_fail_before_any_additions(conn, art_archive):
    _, root, art = art_archive
    for path in art.iterdir():
        content = path.read_bytes()
        path.unlink()
        with pytest.raises(ValueError, match="art evidence"):
            review.import_history(conn, root)
        if path.suffix == ".html":
            path.write_bytes(b"")
            with pytest.raises(ValueError, match="art evidence"):
                review.import_history(conn, root)
            path.write_bytes(content.replace(b"Reviewed", b"Different"))
            with pytest.raises(ValueError, match="changed"):
                review.import_history(conn, root)
            path.write_bytes(content.replace(b'rel="canonical"', b'rel="other"'))
            with pytest.raises(ValueError, match="changed"):
                review.import_history(conn, root)
        else:
            path.write_bytes(content + b"changed")
            with pytest.raises(ValueError, match="hash mismatch"):
                review.import_history(conn, root)
        path.write_bytes(content)
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()


def test_art_rejects_extra_shared_source_ref_and_wrong_ledger_date(conn, art_archive):
    buyer, root, _ = art_archive
    conn.execute("UPDATE agency_award SET award_date='2022-07' WHERE native_ref='2022-06#5'")
    with pytest.raises(ValueError, match="ledger"):
        review.import_history(conn, root)
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    conn.execute("UPDATE agency_award SET award_date='2022-06' WHERE native_ref='2022-06#5'")
    db.upsert_row(conn, AgencyBid(
        buyer, "Unrelated", "Jay Havens", report_url=review._WEST_DON, source="other",
    ), overwrite=False)
    with pytest.raises(ValueError, match="Conflicting"):
        review.import_history(conn, root)
    assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 1


@pytest.mark.parametrize("ref", ["2022-06#3", "2022-06#5", "2023-07#1"])
def test_changed_art_award_cannot_reassign_public_submissions(conn, art_archive, ref):
    _, root, _ = art_archive
    review.import_history(conn, root)
    _, supplier, _ = review._ART_LEDGER[ref]
    digest, cached = conn.execute(
        "SELECT sha256, result_json FROM extraction_cache WHERE result_json LIKE ?", (f"%{supplier}%",)
    ).fetchone()
    db.mark_extracted(conn, digest, waterfront.EXTRACTOR_VERSION, cached.replace(supplier, "Other"))
    before = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    stats = waterfront.replay_cached_awards(conn, data_dir=root)
    assert stats["failed"] == [digest] and len(stats["processed"]) == 4
    assert ref in stats["failures"][0][1]
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == before
    assert conn.execute("SELECT supplier_name_raw FROM agency_award WHERE native_ref=?", (ref,)).fetchone()[0] == supplier


@pytest.fixture
def pilot_archive(conn, archive, monkeypatch):
    buyer, root = archive
    path = root / "waterfront/design/port-lands-pilots.pdf"
    content = b"%PDF-1.5 Treatment Technology Evaluation Program"
    path.write_bytes(content)
    monkeypatch.setattr(review, "_PILOT_DIGEST", hashlib.sha256(content).hexdigest())
    page = (Path(__file__).parent / "fixtures/waterfront/awards.html").read_bytes()
    blocks = [b for b in waterfront.parse_publication(page) if b["publication_month"] == "2017-09"]
    recipients = [
        ("Ethical Solutions", "$278,100"), ("Geosyntec Consultants", "$869,110"),
        ("Groundwater Technology BV", "$313,022"), ("WSP Canada", "$340,335"),
    ]
    for block, (supplier, amount) in zip(blocks[1:5], recipients, strict=True):
        assert supplier in block["raw_text"] and amount in block["raw_text"]
    contract = {
        "title": blocks[0]["raw_text"].removesuffix(":"),
        "awards": [{"supplier_name": name, "amount_raw": amount} for name, amount in recipients],
    }
    digest = hashlib.sha256(waterfront.extraction_text("2017-09", blocks).encode()).hexdigest()
    db.mark_extracted(conn, digest, waterfront.EXTRACTOR_VERSION, json.dumps({"contracts": [contract]}))
    assert waterfront.replay_cached_awards(conn, data_dir=root)["awards"] == 7
    return buyer, root, path, digest


def test_port_lands_pilot_selections_have_individual_scopes_and_grouped_awards(conn, pilot_archive):
    _, root, _, _ = pilot_archive
    assert review.import_history(conn, root) == {"agency_bid": 21}
    build_supplier_dimension(conn)
    before = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert waterfront.replay_cached_awards(conn, data_dir=root)["awards"] == 7
    assert review.import_history(conn, root) == {"agency_bid": 0}
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == before
    doc = build_export_document(conn, generated_at="fixed")
    buyer = next(b for b in doc["buyers"] if b["slug"] == "waterfront-toronto")
    awards = [a for a in buyer["awards"] if a["native_ref"] == "2017-09#1"]
    rows = [b for b in buyer["bids"] if b["native_ref"] == "2017-09#1"]
    assert len(awards) == 4 and all(a["lot"] is None for a in awards)
    assert len(rows) == 6
    assert {b["lot"]: b["bidder_name_raw"] for b in rows} == {
        "Biological Soil Stabilization": "Groundwater Technology BV",
        "Block and Adsorb Technology": "WSP Canada Inc. and Vertex Environmental",
        "Surfactant and Oxidant Treatment": "EthicalChem",
        "STAR": "Geosyntec Limited",
        "STARx": "Geosyntec Limited",
        "Enhanced Aerobic Biodegradation": "WSP Canada Inc.",
    }
    for row in rows:
        assert row["report_url"].endswith("Treatment-Technology-Evaluation-Program-Final-Report.pdf#page=14")
        assert row["result_stage"] == "Part B pilot proposals (selected technologies, consortium leads)"
        assert row["supplier_id"] and row["status"] == "not_stated"
        assert row["bid_price"] is row["bid_price_numeric"] is None


def test_pilot_evidence_can_be_added_but_not_changed_or_removed(conn, pilot_archive):
    _, root, path, _ = pilot_archive
    content = path.read_bytes()
    path.write_bytes(content + b"changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        review.import_history(conn, root)
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    path.unlink()
    assert review.import_history(conn, root) == {"agency_bid": 15}
    path.write_bytes(content)
    assert review.import_history(conn, root) == {"agency_bid": 6}
    path.unlink()
    with pytest.raises(ValueError, match="pilot evidence"):
        review.import_history(conn, root)
    assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 21


@pytest.mark.parametrize("change", [
    "DELETE FROM agency_award WHERE supplier_name_raw='Geosyntec Consultants'",
    "UPDATE agency_award SET award_date='2017-10' WHERE supplier_name_raw='WSP Canada'",
    "UPDATE agency_award SET lot='STAR' WHERE supplier_name_raw='Geosyntec Consultants'",
    "UPDATE agency_award SET report_url='other' WHERE supplier_name_raw='Ethical Solutions'",
    "UPDATE agency_solicitation SET title='Part A: Bench Scale Testing' WHERE native_ref='2017-09#1'",
])
def test_pilot_import_requires_the_exact_grouped_ledger_before_writing(conn, pilot_archive, change):
    _, root, _, _ = pilot_archive
    conn.execute(change)
    with pytest.raises(ValueError, match="2017-09#1"):
        review.import_history(conn, root)
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()


@pytest.mark.parametrize("change", ["order", "duplicate", "missing", "amounts", "title", "confidential"])
def test_pilot_replay_accepts_only_the_same_four_awards_in_any_order(conn, pilot_archive, change):
    _, root, _, digest = pilot_archive
    review.import_history(conn, root)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    query = "SELECT id, supplier_name_raw, award_amount FROM agency_award WHERE native_ref='2017-09#1' ORDER BY id"
    held = list(conn.execute(query))
    result = json.loads(db.get_extraction(conn, digest, waterfront.EXTRACTOR_VERSION))
    contract = result["contracts"][0]
    awards = contract["awards"]
    if change == "order":
        awards.reverse()
    elif change == "duplicate":
        awards.append(awards[0])
    elif change == "missing":
        awards.pop()
    elif change == "amounts":
        awards[0]["amount_raw"], awards[1]["amount_raw"] = awards[1]["amount_raw"], awards[0]["amount_raw"]
    elif change == "title":
        contract["title"] = "Part A: Bench Scale Testing"
    else:
        awards[2]["value_confidential"] = True
    db.mark_extracted(conn, digest, waterfront.EXTRACTOR_VERSION, json.dumps(result))
    stats = waterfront.replay_cached_awards(conn, data_dir=root)
    if change == "order":
        assert not stats["failed"] and stats["awards"] == 7
    else:
        assert stats["failed"] == [digest] and stats["awards"] == 3
        assert "2017-09#1" in stats["failures"][0][1]
    assert list(conn.execute(query)) == held
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids


@pytest.fixture
def photography_archive(conn, archive, monkeypatch):
    buyer, root = archive
    path = root / "waterfront/design/port-lands-photography.html"
    text = "Two teams among four shortlisted proposals: Ingelevics and Walker, Burley and Wright."
    path.write_text(
        f'<html><head><meta property="og:url" content="{review._PHOTO_URL}"></head>'
        f'<body><main><article><p>{text}</p></article></main></body></html>'
    )
    monkeypatch.setattr(review, "_PHOTO_DIGEST", hashlib.sha256(text.encode()).hexdigest())
    page = (Path(__file__).parent / "fixtures/waterfront/awards.html").read_bytes()
    blocks = [b for b in waterfront.parse_publication(page) if b["publication_month"] == "2019-07"]
    title = "Photography Services for Port Lands Flood Protection Project"
    assert blocks[1]["raw_text"] == f"{title} – Vid Ingelevics ($150,000)"
    contract = {"title": title, "awards": [{"supplier_name": "Vid Ingelevics", "amount_raw": "$150,000"}]}
    digest = hashlib.sha256(waterfront.extraction_text("2019-07", blocks).encode()).hexdigest()
    db.mark_extracted(conn, digest, waterfront.EXTRACTOR_VERSION, json.dumps({"contracts": [{}, contract]}))
    assert waterfront.replay_cached_awards(conn, data_dir=root)["awards"] == 4
    return buyer, root, path, digest


def test_photography_import_preserves_the_two_named_teams_and_single_recipient(conn, photography_archive):
    _, root, path, _ = photography_archive
    held = path.rename(root / "held.html")
    assert review.import_history(conn, root) == {"agency_bid": 15}
    held.rename(path)
    assert review.import_history(conn, root) == {"agency_bid": 2}
    build_supplier_dimension(conn)
    before = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert waterfront.replay_cached_awards(conn, data_dir=root)["awards"] == 4
    assert review.import_history(conn, root) == {"agency_bid": 0}
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == before
    doc = build_export_document(conn, generated_at="fixed")
    buyer = next(b for b in doc["buyers"] if b["slug"] == "waterfront-toronto")
    awards = [a for a in buyer["awards"] if a["native_ref"] == "2019-07#2"]
    rows = [b for b in buyer["bids"] if b["native_ref"] == "2019-07#2"]
    assert [(a["supplier_name_raw"], a["award_amount"]) for a in awards] == [("Vid Ingelevics", "$150,000")]
    assert {b["bidder_name_raw"] for b in rows} == {
        "Vid Ingelevics and Ryan Walker", "Robert Burley and Eliot Wright",
    }
    for row in rows:
        assert row["report_url"].startswith("https://www.torontomu.ca/the-creative-school/")
        assert row["result_stage"] == "Photography proposals (two of four shortlisted teams)"
        assert row["supplier_id"] and row["status"] == "not_stated"
        assert row["bid_price"] is row["bid_price_numeric"] is row["lot"] is None
    path.unlink()
    with pytest.raises(ValueError, match="photography evidence"):
        review.import_history(conn, root)


@pytest.mark.parametrize("change", ["empty", "url", "names", "count", "award"])
def test_changed_photography_evidence_or_award_stops_the_import(conn, photography_archive, change):
    _, root, path, _ = photography_archive
    if change == "award":
        conn.execute("UPDATE agency_award SET supplier_name_raw='Ryan Walker' WHERE native_ref='2019-07#2'")
    elif change == "empty":
        path.write_text("")
    else:
        original = {"names": "Wright", "count": "four", "url": "torontomu.ca"}[change]
        path.write_text(path.read_text().replace(original, "changed"))
    with pytest.raises(ValueError, match="photography evidence|2019-07#2"):
        review.import_history(conn, root)
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()


def test_july_replay_rejects_photography_recipient_change(conn, photography_archive):
    _, root, _, digest = photography_archive
    assert review.import_history(conn, root) == {"agency_bid": 17}
    before = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    cached = db.get_extraction(conn, digest, waterfront.EXTRACTOR_VERSION)
    db.mark_extracted(conn, digest, waterfront.EXTRACTOR_VERSION, cached.replace("Vid Ingelevics", "Ryan Walker"))
    stats = waterfront.replay_cached_awards(conn, data_dir=root)
    assert stats["failed"] == [digest] and stats["awards"] == 3
    assert "2019-07#2" in stats["failures"][0][1]
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == before
    award = conn.execute("SELECT supplier_name_raw FROM agency_award WHERE native_ref='2019-07#2'").fetchone()
    assert award[0] == "Vid Ingelevics"


@pytest.fixture
def selected_art(conn, archive, monkeypatch):
    from dataclasses import replace

    buyer, root = archive
    design = root / "waterfront" / "design"
    published = waterfront.parse_publication((Path(__file__).parent / "fixtures/waterfront/awards.html").read_bytes())
    for ref, selection in review._SELECTIONS.items():
        month, index = ref.split("#")
        rows = [b for b in published if b["publication_month"] == month]
        assert all(value in rows[int(index) - 1]["raw_text"] for value in selection.award)
        title, recipient, amount = selection.award
        claim = {"title": title, "awards": [{"supplier_name": recipient, "amount_raw": amount}]}
        key = waterfront._sha(waterfront.extraction_text(month, rows))
        db.mark_extracted(conn, key, waterfront.EXTRACTOR_VERSION, json.dumps({
            "contracts": [{}] * (int(index) - 1) + [claim],
        }))
        pages = []
        for filename, url, _ in selection.pages:
            text = f"Submitted work by {selection.team}"
            if url.startswith("https://www.waterfrontoronto.ca/"):
                body = f'<div class="formatted-text">{text}</div>'
            else:
                body = f'<div class="entry-content"><figure><figcaption>{text}</figcaption></figure></div>'
            (design / filename).write_text(
                f'<html><head><meta charset="utf-8"><link rel="canonical" href="{url}"></head>'
                f'<body><main><article>{body}</article></main><footer>Unrelated</footer></body></html>'
            )
            pages.append((filename, url, waterfront._sha(text)))
        monkeypatch.setitem(review._SELECTIONS, ref, replace(selection, pages=tuple(pages)))
    assert waterfront.replay_cached_awards(conn, data_dir=root)["awards"] == 7
    return buyer, root


def test_only_one_unpriced_public_art_submission_per_documented_selection(conn, selected_art):
    _, root = selected_art
    path = root / "waterfront/design/floating-2025.html"
    saved = path.rename(root / "later.html")
    original = [tuple(r) for r in conn.execute("SELECT * FROM agency_award ORDER BY id")]
    assert review.import_history(conn, root) == {"agency_bid": 18}
    saved.rename(path)
    assert review.import_history(conn, root) == {"agency_bid": 1}
    assert [tuple(r) for r in conn.execute("SELECT * FROM agency_award ORDER BY id")] == original
    build_supplier_dimension(conn)
    projected = build_export_document(conn, generated_at="fixed")
    buyer = next(b for b in projected["buyers"] if b["slug"] == "waterfront-toronto")
    bids = [r for r in buyer["bids"] if r["native_ref"] in review._SELECTIONS]
    assert len(bids) == 4
    assert {b["native_ref"]: b["bidder_name_raw"] for b in bids} == {
        "2017-03#2": "Caitlind Brown & Wayne Garrett with Studio North Inc.",
        "2024-06#1": "Javid Jah",
        "2025-06#1": "Ben Johnston",
        "2026-05#3": "Trevor Wheatley and Cosmo Dean in collaboration with Puncture",
    }
    for b in bids:
        assert b["source"] == "waterfront_design" and b["supplier_id"]
        assert b["status"] == "not_stated" and b["bid_price"] is b["bid_price_numeric"] is None
        assert b["report_url"] == review._SELECTIONS[b["native_ref"]].pages[0][1]
        assert "selected" in b["result_stage"]
    assert {a["native_ref"]: a["supplier_name_raw"] for a in buyer["awards"]
            if a["native_ref"] in review._SELECTIONS} == {
        "2017-03#2": "Studio North Inc.", "2024-06#1": "Javid Jah Art & Design Inc.",
        "2025-06#1": "Everyday Studio Inc.", "2026-05#3": "TF Dean Studio Inc.",
    }
    before = [tuple(r) for r in conn.execute("SELECT * FROM agency_bid ORDER BY id")]
    assert waterfront.replay_cached_awards(conn, data_dir=root)["awards"] == 7
    assert review.import_history(conn, root) == {"agency_bid": 0}
    assert [tuple(r) for r in conn.execute("SELECT * FROM agency_bid ORDER BY id")] == before
    path.rename(saved)
    with pytest.raises(ValueError, match="art evidence"):
        review.import_history(conn, root)


@pytest.mark.parametrize("change", ["canonical", "names", "support", "empty", "recipient", "price", "title"])
def test_selected_art_requires_every_support_and_exact_award_before_writing(conn, selected_art, change):
    _, root = selected_art
    design = root / "waterfront/design"
    if change == "support":
        (design / "aitken-application.html").rename(root / "held.html")
    elif change == "empty":
        (design / "floating-2026-interview.html").write_bytes(b"")
    elif change in {"canonical", "names"}:
        path = design / "floating-2024.html"
        path.write_text(path.read_text().replace("Javid Jah" if change == "names" else "waterfrontoronto.ca", "other"))
    elif change == "title":
        conn.execute("UPDATE agency_solicitation SET title='General contractor' WHERE native_ref='2017-03#2'")
    elif change == "price":
        conn.execute("UPDATE agency_award SET award_amount='$90,000' WHERE native_ref='2024-06#1'")
    else:
        conn.execute("UPDATE agency_award SET supplier_name_raw='Ben Johnston' WHERE native_ref='2025-06#1'")
    with pytest.raises(ValueError, match="art evidence|ledger award"):
        review.import_history(conn, root)
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 0


def test_replacement_floating_art_entry_cannot_borrow_the_existing_artist(conn, selected_art):
    _, root = selected_art
    assert review.import_history(conn, root) == {"agency_bid": 19}
    page = (Path(__file__).parent / "fixtures/waterfront/awards.html").read_bytes()
    rows = [b for b in waterfront.parse_publication(page) if b["publication_month"] == "2025-06"]
    key = waterfront._sha(waterfront.extraction_text("2025-06", rows))
    cached = db.get_extraction(conn, key, waterfront.EXTRACTOR_VERSION)
    db.mark_extracted(conn, key, waterfront.EXTRACTOR_VERSION, cached.replace("Everyday Studio Inc.", "Ben Johnston"))
    stats = waterfront.replay_cached_awards(conn, data_dir=root)
    assert stats["failed"] == [key] and stats["awards"] == 6
    assert conn.execute("SELECT supplier_name_raw FROM agency_award WHERE native_ref='2025-06#1'").fetchone()[0] == (
        "Everyday Studio Inc."
    )


@pytest.fixture
def qualifications(conn, archive, monkeypatch):
    from dataclasses import replace

    buyer, root = archive
    folder = root / "waterfront/design"
    for portal, record in review._QUALIFICATIONS.items():
        filename, url, _ = record.article
        text = "Shortlisted teams " + ", ".join(record.teams)
        (folder / filename).write_text(
            f'<html><head><link rel="canonical" href="{url}"></head>'
            f'<body><main><article><div class="formatted-text">{text}</div></article></main></body></html>'
        )
        papers = []
        for key, _ in record.papers:
            data = f"%PDF-1.5 {key}".encode()
            (folder / key).write_bytes(data)
            papers.append((key, hashlib.sha256(data).hexdigest()))
        project = None
        if record.project:
            name, link, _ = record.project
            banner = "Shortlisted Proponents for the first housing block"
            (folder / name).write_text(
                f'<html><head><link rel="canonical" href="{link}"></head>'
                f'<body><main><article><div class="formatted-text"><a href="{url}">{banner}</a></div>'
                '</article></main></body></html>'
            )
            project = (name, link, waterfront._sha(banner))
        monkeypatch.setitem(review._QUALIFICATIONS, portal,
                            replace(record, article=(filename, url, waterfront._sha(text)), papers=tuple(papers),
                                    project=project))
        db.upsert_row(conn, PortalListing(
            buyer, portal, native_ref=record.ref, title=record.title, closing_date=record.close,
            status="Closed", source="bonfire",
        ), overwrite=True)
    return buyer, root


def test_waterfront_qualification_bids_belong_to_the_notices_not_monthly_awards(conn, qualifications):
    buyer, root = qualifications
    notices = list(conn.execute("SELECT * FROM portal_listing ORDER BY id"))
    awards = list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    assert review.import_history(conn, root) == {"agency_bid": 29}
    build_supplier_dimension(conn)
    before = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert waterfront.replay_cached_awards(conn, data_dir=root)["awards"] == 3
    assert review.import_history(conn, root) == {"agency_bid": 0}
    assert before == list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert notices == list(conn.execute("SELECT * FROM portal_listing ORDER BY id"))
    assert [(a["native_ref"], a["supplier_name_raw"]) for a in awards] == [
        tuple(r) for r in conn.execute("SELECT native_ref, supplier_name_raw FROM agency_award ORDER BY id")
    ]
    assert conn.execute("SELECT COUNT(*) FROM agency_solicitation").fetchone()[0] == 3
    doc = build_export_document(conn, generated_at="fixed")
    rows = next(b["bids"] for b in doc["buyers"] if b["slug"] == "waterfront-toronto")
    final_designs = [r for r in rows if r["native_ref"] == "2024-01#2"]
    bridge = [r for r in rows if r["native_ref"] == review._BONFIRE]
    quay = [r for r in rows if r["native_ref"] == review._QUAYSIDE]
    assert len(bridge) == len(final_designs) == 5
    assert {b["bidder_name_raw"] for b in bridge} == {b["bidder_name_raw"] for b in final_designs}
    assert all(b["status"] == "not_stated" and "Design competition" in b["result_stage"] for b in final_designs)
    assert {b["bidder_name_raw"] for b in quay} == {
        "Hines Canada Management II ULC", "KMT Quayside Developments Inc.",
        "Quayside Impact LP", "The Daniels Corporation and Hullmark Developments Ltd.",
    }
    assert len(quay) == 4 and all(b["status"] == "compliant" for b in quay)
    assert all(b["status"] == "not_stated" for b in bridge)
    for row in bridge + quay:
        assert row["result_stage"].startswith("RFQ submissions")
        assert row["report_url"].startswith("https://www.waterfrontoronto.ca/news/")
        assert row["supplier_id"] and row["bid_price"] is row["bid_price_numeric"] is None


@pytest.mark.parametrize("change", ["ref", "url", "date", "title", "source", "multiple", "repost", "hash", "name", "report"])
def test_uncertain_waterfront_rfqs_cannot_create_partial_results(conn, qualifications, change):
    buyer, root = qualifications
    folder = root / "waterfront/design"
    if change in {"ref", "url", "date", "title", "source"}:
        field = {"ref": "native_ref", "url": "portal_url", "date": "closing_date"}.get(change, change)
        conn.execute(f"UPDATE portal_listing SET {field}='changed' WHERE portal_url=?", (review._QUAYSIDE,))
    elif change == "multiple":
        conn.execute("""INSERT INTO portal_listing(buyer_id, portal_url, native_ref, title, source)
                        VALUES (?, 'other', 'RFQ #2020-14', 'Second call', 'bonfire')""", (buyer,))
    elif change == "repost":
        conn.execute("""INSERT INTO portal_listing(buyer_id, portal_url, native_ref, title, source, closing_date)
                        SELECT buyer_id, 'repost', 'rfq  #2026-10', title, source, closing_date
                        FROM portal_listing WHERE portal_url LIKE '%/107633'""")
    elif change == "hash":
        (folder / "quayside-rfq.pdf").write_bytes(b"%PDF-1.5 Other competition")
    elif change == "name":
        path = folder / "keating-rfq.html"
        path.write_text(path.read_text().replace("Entuitive", "Another"))
    else:
        (folder / "quayside.html").rename(root / "missing.html")
    with pytest.raises(ValueError, match="RFQ|hash mismatch"):
        review.import_history(conn, root)
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()


def test_waterfront_qualification_sources_can_be_added_independently(conn, qualifications):
    _, root = qualifications
    path = root / "waterfront/design/keating-rfq.html"
    saved = path.rename(root / "later.html")
    assert review.import_history(conn, root) == {"agency_bid": 24}
    saved.rename(path)
    assert review.import_history(conn, root) == {"agency_bid": 5}
    path.rename(saved)
    with pytest.raises(ValueError, match="RFQ"):
        review.import_history(conn, root)


def test_ookwemin_minising_shortlist_checks_its_project_link_and_preserves_the_monthly_ledger(
    conn, qualifications,
):
    buyer, root = qualifications
    original = list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    rfq = "https://waterfrontoronto.bonfirehub.ca/opportunities/107633"
    for _ in range(2):
        review.import_history(conn, root)
        result = conn.execute("""SELECT bidder_name_raw, status, bid_price, report_url, result_stage FROM agency_bid
                                 WHERE buyer_id=? AND native_ref=? ORDER BY bidder_name_raw""", (buyer, rfq)).fetchall()
        assert [r[0] for r in result] == [
            "Hazelview Developments Inc.", "The Rose Corporation", "Tricon Lifestyle Rentals Investment LP",
            "Windmill Developments", "WoodGreen & EllisDon Community Builders Block A Consortium",
        ]
        assert all(tuple(r)[1:] == ("not_stated", None, "https://www.waterfrontoronto.ca/node/6574",
                                    "RFQ submissions (five shortlisted proponents)") for r in result)
        assert original == list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    path = root / "waterfront/design/block-a-project.html"
    saved = path.read_text()
    # Link text and the rest of the project page are unchanged.
    path.write_text(saved.replace("/node/6574", "/node/6573"))
    with pytest.raises(ValueError, match="RFQ"):
        review.import_history(conn, root)
    path.write_text(saved)
    path.rename(root / "missing-project.html")
    with pytest.raises(ValueError, match="RFQ"):
        review.import_history(conn, root)
    assert len(conn.execute("SELECT id FROM agency_bid WHERE native_ref=?", (rfq,)).fetchall()) == 5
