"""Inline TTC minutes must approve exactly the procurement reported by staff."""

import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.models import AgencyBid, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import ttc_minutes, ttc_review
from toronto_bids.store import db


RECOMMENDATION = (
    "It is recommended that the Commission authorize the acceptance of the tender "
    "submitted by Lake Works (1983) Ltd. (LW) in the amount of $2,570.00 for Contract AB-7."
)


def test_only_the_approved_item_is_read():
    page = f"""
        <p>{RECOMMENDATION.replace('Lake Works', 'Other Bidder')}</p><p>Received</p>
        <p><strong>7. Procurement Authorization</strong></p><p>{RECOMMENDATION}</p>
        <p>Approved</p><p>{RECOMMENDATION}</p><p>Approved as amended</p>
    """
    assert list(ttc_minutes.approved_items(page)) == [
        (RECOMMENDATION, [("Lake Works (1983) Ltd.", "$2,570.00")])
    ]


def test_parts_contracts_keep_each_price_and_exclude_the_total():
    page = """
        <p>It is recommended that the Commission authorize the award to the following companies:</p>
        <p>• Acme Parts for $550,000 including applicable taxes.</p>
        <p>• A &amp; B Inc. for $88,000 including applicable taxes.</p>
        <p>The total award would be $638,000 including applicable taxes.</p>
        <p>Approved</p>
    """
    item, = ttc_minutes.approved_items(page)
    assert item[1] == [("Acme Parts", "$550,000"), ("A & B Inc.", "$88,000")]
    assert not list(ttc_minutes.approved_items(page.replace("for $88,000", "at an unknown price")))
    assert not list(ttc_minutes.approved_items(page.replace("$638,000", "$639,000")))


def test_approval_after_a_line_break_with_price_before_supplier():
    body = (
        "It is recommended that the Commission authorize the award of a contract "
        "in the amount of $600,127.50 to MAG 2000 Plus for transfer paper."
    )
    item, = ttc_minutes.approved_items(f"<p>{body}<br />Approved</p>")
    assert item == (body, [("MAG 2000 Plus", "$600,127.50")])


@pytest.mark.parametrize("rows", [
    """
        <table>
            <tr><th>Firm</th><th>Upset Limit Amount</th></tr>
            <tr><td>First Ltd.</td><td>$350,000</td></tr>
            <tr><td>1 DRP (Design Relief Partners)</td><td>$400,000</td></tr>
            <tr><td>Total Upset Limit Amount</td><td>$750,000</td></tr>
        </table>
    """,
    """
        <p>1. First Ltd. / $350,000</p>
        <p>2. 1 DRP (Design Relief Partners) /$400,000</p>
        <p>For a total upset limit of / $750,000</p>
    """,
])
def test_supplier_tables_preserve_numbered_names_and_check_the_total(rows):
    page = f"""
        <p>It is recommended that the Board authorize the award to the following companies:</p>
        {rows}
        <p>Approved</p>
    """
    item, = ttc_minutes.approved_items(page)
    assert item[1] == [("First Ltd.", "$350,000"), ("1 DRP (Design Relief Partners)", "$400,000")]
    assert not list(ttc_minutes.approved_items(page.replace("$750,000", "$100,000")))
    assert not list(ttc_minutes.approved_items(page.replace("$400,000", "TBD")))


def test_numbered_adoption_preserves_the_list_number_in_staff_text():
    page = """
        <p>It is recommended that the Board authorize:</p>
        <ol><li>the award to Hill Ltd. in the amount of $3,100.</li></ol>
        <p>Approved <strong>16. Next item</strong></p>
    """
    item, = ttc_minutes.approved_items(page)
    assert "authorize: 1. the award" in item[0]
    assert item[1] == [("Hill Ltd.", "$3,100")]


@pytest.mark.parametrize("clause", [
    "receive the notice of award authorizing a contract to A Ltd. in the amount of $4,000",
    "authorize the award to A and B with a combined upset limit of $2,000",
    "authorize a conditional award to A Ltd. in the amount of $3,000",
    "authorize an amendment to A Ltd. in the amount of $1,000",
    "authorize the award to A Ltd. in the amount of $3,000 USD",
])
def test_unsupported_approvals_are_ignored(clause):
    page = f"<p>It is recommended that the Commission {clause}.</p><p>Approved</p>"
    assert not list(ttc_minutes.approved_items(page))


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    ttc = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()[0]
    report = ttc_review.BOARD + "2005/July-12/Lake.pdf?rev=1"
    root = tmp_path / "agencies/ttc_history"
    (root / "documents").mkdir(parents=True)
    (root / "pages").mkdir()
    body = b"%PDF-Test"
    sha = hashlib.sha256(body).hexdigest()
    (root / "documents" / (sha + ".pdf")).write_bytes(body)
    page = root / "pages/2005-07-12.html"
    page.write_text(
        "<title>Board Meeting - July 12, 2005</title>"
        f"<header>Site header</header><p>{RECOMMENDATION}</p><p>Approved</p>"
    )
    for row in [
        AgencySolicitation(ttc, "AB-7", source="ttc_board"),
        AgencyBid(ttc, "AB-7", "Lake Works Inc.", report_url=report, source="ttc_board"),
        BackgroundPdf(report, kind="ttc_board", sha256=sha, text="Staff report\n" + RECOMMENDATION),
    ]:
        db.upsert_row(conn, row, overwrite=False)
    url = "2005/board-meetings-jul-12"
    expected = [("AB-7", report, RECOMMENDATION, [("Lake Works (1983) Ltd.", "$2,570.00")])]
    digest = ttc_minutes.fingerprint("2005-07-12", ttc_minutes.ARCHIVE + url, expected)
    monkeypatch.setattr(ttc_minutes, "meetings", lambda: {
        "2005-07-12": {"page": url, "archive": "a" * 64, "review": digest, "reports": [sha]},
    })
    conn.commit()
    return tmp_path, page


def test_inline_approval_links_existing_report_and_survives_header_changes(conn, staged):
    root, page = staged
    assert ttc_review.import_minutes(conn, root) == {"agency_award": 1}
    page.write_text(page.read_text().replace("Site header", "Updated navigation"))
    before = conn.total_changes
    assert ttc_review.import_minutes(conn, root) == {"agency_award": 0}
    assert conn.total_changes == before
    row, = conn.execute("SELECT native_ref, award_date, report_url FROM agency_award").fetchall()
    assert tuple(row) == ("AB-7", "2005-07-12", ttc_minutes.ARCHIVE + "2005/board-meetings-jul-12")
    assert conn.execute("SELECT staff_report_url FROM agency_award").fetchone()[0] == (
        ttc_review.BOARD + "2005/July-12/Lake.pdf?rev=1"
    )


@pytest.mark.parametrize("upgrade", [False, True])
def test_a_later_rescission_replaces_only_the_exact_prior_authorization(conn, staged, monkeypatch, upgrade):
    root, page = staged
    earlier = "2005-07-12"
    later = "2005-08-01"
    review = ttc_minutes.meetings()
    if upgrade:
        ttc_review.import_minutes(conn, root)
    staff = ttc_review.BOARD + "2005/August-1/Correction.pdf"
    raw = b"%PDF-correction"
    digest = hashlib.sha256(raw).hexdigest()
    (root / "agencies/ttc_history/documents" / (digest + ".pdf")).write_bytes(raw)
    motion = (
        "It is recommended that the Commission rescind the authorization for award to Lake Works (1983) Ltd. "
        "in the amount of $2,570.00 and authorize the award to New Works for $2,300 including applicable taxes."
    )
    db.upsert_row(conn, BackgroundPdf(
        staff, kind="ttc_archive_document", sha256=digest, text=motion,
    ), overwrite=False)
    url = "2005/board-meetings-aug-1"
    amendment = {
        "prior": earlier, "original": review[earlier]["reports"][0], "sha256": digest,
        "heading": "7. Correction of AB-7", "rescinded": ["Lake Works (1983) Ltd.", "$2,570.00"],
        "approved": ["New Works", "$2,300"],
    }
    review[later] = dict(page=url, archive="b" * 64, reports=[], corrections=[amendment],
                         review=ttc_minutes.fingerprint(later, ttc_minutes.ARCHIVE + url, []))
    monkeypatch.setattr(ttc_minutes, "meetings", lambda: review)
    vote = page.with_name(later + ".html")
    original = (
        f'<title>August 1, 2005</title><a href="{staff}">Report</a>'
        f'<p>7. Correction of AB-7</p><p>{motion}</p><p>Approved</p>'
    )
    for change in (original.replace("Approved", "Deferred"), original.replace(staff, "other"),
                   original.replace("$2,300", "$23,000"), original.replace("$2,570.00", "$2,580.00")):
        vote.write_text(change)
        before = conn.total_changes
        with pytest.raises(ValueError):
            ttc_review.import_minutes(conn, root)
        assert conn.total_changes == before
    vote.write_text(original)
    if upgrade:
        conn.execute("UPDATE agency_award SET award_date='2005-07-13'")
        before = conn.total_changes
        with pytest.raises(ValueError):
            ttc_review.import_minutes(conn, root)
        assert conn.total_changes == before
        conn.execute("UPDATE agency_award SET award_date=?, staff_report_url=NULL", (earlier,))
    assert ttc_review.import_minutes(conn, root)["agency_award"] == 1
    row, = conn.execute("""SELECT native_ref,supplier_name_raw,award_amount_numeric,award_date,report_url,
                          staff_report_url FROM agency_award""")
    assert tuple(row) == ("AB-7", "New Works", 2300, later, ttc_minutes.ARCHIVE + url, staff)
    before = conn.total_changes
    assert ttc_review.import_minutes(conn, root) == {"agency_award": 0}
    assert conn.total_changes == before


def test_approval_and_recommendation_drift_fail_before_writes(conn, staged):
    root, page = staged
    page.write_text(page.read_text().replace("$2,570.00", "$2,580.00"))
    with pytest.raises(ValueError, match="approval"):
        ttc_review.import_minutes(conn, root)
    conn.execute("UPDATE background_pdf SET text=replace(text, '$2,570.00', '$2,580.00')")
    before = conn.total_changes
    with pytest.raises(ValueError, match="Changed TTC minutes"):
        ttc_review.import_minutes(conn, root)
    assert conn.total_changes == before


def test_different_meeting_date_blocks_an_otherwise_identical_approval(conn, staged):
    root, page = staged
    page.write_text(page.read_text().replace("July 12, 2005", "July 13, 2005"))
    before = conn.total_changes
    with pytest.raises(ValueError, match="meeting date"):
        ttc_review.import_minutes(conn, root)
    assert conn.total_changes == before


def test_reviewed_variation_requires_report_link_and_exact_adopted_text(conn, staged, monkeypatch):
    root, page = staged
    date = "2005-07-12"
    meeting = ttc_minutes.meetings()[date]
    report = conn.execute("SELECT report_url FROM agency_bid").fetchone()[0]
    heading = "7. Contract AB-7"
    body = RECOMMENDATION.replace("authorize the acceptance", "authorize acceptance")
    page.write_text(
        f'<title>Board Meeting - July 12, 2005</title><a href="{report}">Staff</a>'
        f'<p>{heading}</p><p>{body}</p><p>Approved</p>'
    )
    expected = [("AB-7", report, f"{heading} {body} Approved", [("Lake Works (1983) Ltd.", "$2,570.00")])]
    meeting["review"] = ttc_minutes.fingerprint(date, ttc_minutes.ARCHIVE + meeting["page"], expected)
    meeting["items"] = [{"sha256": meeting["reports"][0], "heading": heading, "paragraphs": 3}]
    monkeypatch.setattr(ttc_minutes, "meetings", lambda: {date: meeting})
    assert ttc_review.import_minutes(conn, root) == {"agency_award": 1}
    original = page.read_text()
    for changed in [original.replace(report, "other"), original.replace("Approved", "Deferred"),
                    original.replace("Approved", "Approved as amended"), original.replace("AB-7.", "AB-8.")]:
        page.write_text(changed)
        before = conn.total_changes
        with pytest.raises(ValueError):
            ttc_review.import_minutes(conn, root)
        assert conn.total_changes == before


def test_adopted_report_requires_original_agenda_follow_up_and_later_vote(conn, staged, monkeypatch):
    root, earlier = staged
    prior, later = "2005-07-12", "2005-08-01"
    first = ttc_minutes.meetings()[prior]
    staff = conn.execute("SELECT report_url FROM agency_bid").fetchone()[0]
    follow = ttc_review.BOARD + "2005/August-1/Follow-up.pdf"
    raw = b"%PDF-follow-up"
    digest = hashlib.sha256(raw).hexdigest()
    (root / "agencies/ttc_history/documents" / (digest + ".pdf")).write_bytes(raw)
    conn.execute("UPDATE background_pdf SET text=?", ("RECOMMENDATION " + RECOMMENDATION + " FUNDING",))
    db.upsert_row(conn, BackgroundPdf(
        follow, kind="ttc_archive_document", sha256=digest, text="Attachment " + RECOMMENDATION,
    ), overwrite=False)
    conn.commit()
    earlier.write_text(
        f'<title>July 12, 2005</title><a href="{staff}">Report</a>'
        '<p>7. Contract AB-7</p><p>Defer this report.</p><p>Carried</p>'
    )
    vote = earlier.with_name(later + ".html")
    vote.write_text(
        f'<title>August 1, 2005</title><a href="{follow}">Attachment</a>'
        '<p>Follow-up</p><p>Approve the July 12 report AB-7.</p><p>Approved</p>'
    )
    first_url = ttc_minutes.ARCHIVE + first["page"]
    second = "2005/board-meetings-aug-1"
    body = f"{first_url} 7. Contract AB-7 Defer this report. Carried Follow-up Approve the July 12 report AB-7. Approved"
    awards = [["Lake Works (1983) Ltd.", "$2,570.00"]]
    expected = [("AB-7", staff, f"{body} {follow} {digest}", awards)]
    item = {"sha256": first["reports"][0], "heading": "Follow-up", "paragraphs": 3, "awards": awards,
            "deferred": prior, "earlier_heading": "7. Contract AB-7", "attachment": digest}
    review = {
        prior: dict(first, reports=[], review=ttc_minutes.fingerprint(prior, first_url, [])),
        later: dict(first, page=second, items=[item],
                    review=ttc_minutes.fingerprint(later, ttc_minutes.ARCHIVE + second, expected)),
    }
    monkeypatch.setattr(ttc_minutes, "meetings", lambda: review)
    for source, old, change in [(earlier, "Carried", "Rejected"), (vote, "Approved", "Received"),
                                (earlier, staff, "unrelated"), (vote, follow, "unrelated")]:
        original = source.read_text()
        source.write_text(original.replace(old, change))
        before = conn.total_changes
        with pytest.raises(ValueError):
            ttc_review.import_minutes(conn, root)
        assert conn.total_changes == before
        source.write_text(original)
    assert ttc_review.import_minutes(conn, root) == {"agency_award": 1}
    row, = conn.execute("SELECT award_date, report_url, staff_report_url FROM agency_award")
    assert tuple(row) == (later, ttc_minutes.ARCHIVE + second, staff)
    conn.execute("UPDATE background_pdf SET text='different contract' WHERE url=?", (follow,))
    with pytest.raises(ValueError, match="attachment"):
        ttc_review.import_minutes(conn, root)
