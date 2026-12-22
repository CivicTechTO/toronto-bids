"""Historical Library tenders with named prices, non-responses and negotiations."""

import hashlib
import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.sources import tpl_archives as archives
from toronto_bids.sources import tpl_review
from toronto_bids.store import db


@pytest.fixture
def archive(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    directory = tmp_path / "agencies/tpl"
    directory.mkdir(parents=True)
    stage_reports(directory, monkeypatch, archives._TENDERS)
    monkeypatch.setattr(archives, "_pdftotext", lambda path: "Report or motion")
    return tmp_path


def stage_reports(directory, monkeypatch, records):
    for report in records.values():
        for path, field in (("path", "sha256"), ("minutes", "minutes_sha256")):
            if path in report:
                body = b"%PDF-1.4 " + report[path].encode()
                digest = hashlib.sha256(body).hexdigest()
                (directory / (digest + ".pdf")).write_bytes(body)
                monkeypatch.setitem(report, field, digest)


@pytest.fixture
def both(archive, monkeypatch):
    monkeypatch.setattr(archives, "_MINUTES", {})  # Support-only minutes have their own import tests.
    stage_reports(archive / "agencies/tpl", monkeypatch, archives._REPORTS)
    return archive


def rows(conn, sql):
    return [tuple(row) for row in conn.execute(sql)]


def test_price_tables_follow_staff_subjects_and_do_not_relabel_gst_as_hst(conn, archive):
    docs = list(archives.tender_documents())
    assert len(docs) == len({url for url, _, _ in docs})
    assert {url for url, _, _ in docs}.isdisjoint(url for url, _, _ in archives.documents())
    archives.import_tenders(conn, archive)
    assert not any(archives.import_tenders(conn, archive).values())
    assert not rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT substr(report_url,-8),count(*),count(bid_price),sum(status='no_bid'),
                   count(hst_basis),count(bid_price_numeric)
            FROM agency_bid WHERE report_url LIKE '%/04-9.pdf' OR report_url LIKE '%/05-1.pdf'
            GROUP BY report_url ORDER BY report_url
        """) == [("04-9.pdf", 7, 5, 2, 0, 5), ("05-1.pdf", 11, 11, 0, 0, 11)]
        assert rows(conn, """
            SELECT bidder_name_raw,bid_price,price_header FROM agency_bid
            WHERE report_url LIKE '%/04-9.pdf' ORDER BY bid_price_numeric DESC LIMIT 1
        """) == [("Stannair Conditioning", "$974,869.00", "Price (Excluding GST)")]
        assert rows(conn, """
            SELECT supplier_name_raw,award_amount,award_date FROM agency_award
            WHERE report_url LIKE '%/minutes-38.pdf' ORDER BY staff_report_url
        """) == [("Dunlis Mechanical Services Ltd.", None, "2001-05-14"),
                 ("M/2 Group Inc.", "$313,377", "2001-05-14")]


def test_shchuka_retender_and_negotiated_redesign_keep_their_own_prices(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT bid_price, status, result_stage FROM agency_bid
            WHERE report_url LIKE '%/12-24.pdf' AND bidder_name_raw='Van Horne Construction'
            ORDER BY bid_price_numeric DESC
        """) == [("$5,583,277", "not_stated", "Re-tender submissions"),
                 ("$5,042,777", "compliant", "Negotiated redesign")]
        assert rows(conn, """
            SELECT award_amount, award_date FROM agency_award WHERE staff_report_url LIKE '%/12-24.pdf'
        """) == [("$5,395,771", "2001-11-19")]
        assert not rows(conn, """
            SELECT * FROM agency_bid WHERE report_url LIKE '%/12-24.pdf' AND bidder_name_raw LIKE 'Tasis%'
        """)


def test_qualification_and_negotiation_do_not_establish_awards(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT status, count(*),count(bid_price) FROM agency_bid
            WHERE report_url LIKE '%/18-17.pdf' GROUP BY status ORDER BY status
        """) == [("compliant", 1, 1), ("no_bid", 1, 0), ("non_compliant", 2, 2)]
        assert rows(conn, """
            SELECT bidder_name_raw,count(*),count(bid_price_numeric),min(bid_price_numeric)
            FROM agency_bid WHERE native_ref='TPL RFP 002/2002'
            GROUP BY bidder_name_raw ORDER BY bidder_name_raw
        """) == [
            ("Colossal", 10, 10, 201548.0), ("National", 10, 10, 131622.0),
            ("Pentagon", 2, 2, 670449.0), ("Pro-Clean", 10, 10, 235067.0),
            ("Queensway", 2, 2, 182071.0),
        ]
        assert not rows(conn, """
            SELECT * FROM agency_award WHERE native_ref LIKE '%/18-17.pdf'
        """)


def test_priced_and_unpriced_submissions_stay_on_their_actual_scopes(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT bidder_name_raw,bid_price,status FROM agency_bid
            WHERE report_url LIKE '%/15-20.pdf' ORDER BY bidder_name_raw
        """) == [("Bell Canada", "$342,264", "compliant"), ("PSINet", "$359,973", "not_stated"),
                 ("WORLDCOM", None, "non_compliant")]
        assert rows(conn, """
            SELECT count(*),count(bid_price),sum(status='compliant') FROM agency_bid
            WHERE report_url LIKE '%/14-110.pdf' OR report_url LIKE '%/15-94.pdf'
               OR report_url LIKE '%/23-1.pdf'
        """) == [(20, 0, 3)]
        assert rows(conn, """
            SELECT bid_price,award_amount,award_date FROM agency_bid b JOIN agency_award a USING(native_ref)
            WHERE b.report_url LIKE '%/11-103.pdf' AND bidder_name_raw='The Atlas Corporation'
        """) == [("$2,840,919", "$2,840,919", None)]
        assert rows(conn, "SELECT count(*) FROM agency_bid WHERE report_url LIKE '%/11-103.pdf'") == [(10,)]


def test_regional_prices_and_annual_offers_do_not_multiply_total_awards(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT count(*),count(bid_price),count(hst_basis) FROM agency_bid
            WHERE report_url LIKE '%/16-33.pdf' OR report_url LIKE '%/15-90.pdf'
        """) == [(8, 8, 0)]
        assert rows(conn, """
            SELECT award_date,award_amount FROM agency_award
            WHERE supplier_name_raw LIKE 'Jimrick%' AND award_date < '2006' ORDER BY award_date
        """) == [("2002-10-28", "$405,717.00"), ("2005-10-24", "$345,524.40")]
        assert rows(conn, """
            SELECT bidder_name_raw,bid_price,award_amount FROM agency_bid b JOIN agency_award a
            USING (buyer_id,native_ref) WHERE bidder_name_raw=supplier_name_raw AND b.report_url=a.staff_report_url AND
            (b.report_url LIKE '%/16-84.pdf' OR b.report_url LIKE '%/14-103.pdf') ORDER BY bidder_name_raw
        """) == [("National Cleaning Contractors", "$1,297,652.91", "$1,297,652.91"),
                 ("Primary Response Inc.", "$1,336,013.01", "$2,672,026.02")]


def test_technical_evaluations_do_not_assign_price_ranges_or_manufacturer_bids(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT count(*),count(bid_price) FROM agency_bid
            WHERE report_url LIKE '%/11-48.pdf' OR report_url LIKE '%/15-37.pdf'
                  OR report_url LIKE '%/16-30.pdf' OR report_url LIKE '%/14-44.pdf'
        """) == [(19, 0)]
        assert rows(conn, """
            SELECT bidder_name_raw FROM agency_bid WHERE report_url LIKE '%/13-39.pdf'
        """) == [("The RAM Group",)]
        assert rows(conn, """
            SELECT bid_price FROM agency_bid WHERE bidder_name_raw='DMR' ORDER BY bid_price_numeric DESC
        """) == [("$209,200",), ("$173,900",)]
        assert rows(conn, """
            SELECT supplier_name_raw,award_amount,award_date FROM agency_award
            WHERE supplier_name_raw IN ('DMR', 'Burntsand') ORDER BY award_date
        """) == [("DMR", None, "2001-11-19"), ("Burntsand", None, "2002-07-15")]


def test_negotiating_authority_requires_later_evidence_of_the_award(conn, archive):
    archives.import_tenders(conn, archive)
    conn.execute("DELETE FROM background_pdf WHERE url LIKE '%/14-44.pdf' OR url LIKE '%/16-84.pdf'")
    backfill_from_extraction(conn, "tpl")
    assert not rows(conn, """
        SELECT * FROM agency_award WHERE native_ref='TPL RFP 002/2002'
         OR supplier_name_raw IN ('DMR', 'Burntsand')
    """)
    assert rows(conn, """
        SELECT count(*) FROM agency_bid WHERE bidder_name_raw IN ('DMR', 'Burntsand')
    """) == [(3,)]
    archives.import_tenders(conn, archive)
    assert rows(conn, """
        SELECT award_amount FROM agency_award WHERE native_ref='TPL RFP 002/2002'
    """) == [("$1,257,303.25",)]


def test_only_the_management_contract_is_a_direct_library_award(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT bidder_name_raw,bid_price,award_date,award_amount FROM agency_bid b
            JOIN agency_award a USING (buyer_id,native_ref)
            WHERE a.report_url LIKE '%/minutes-133.pdf'
        """) == [("Eastern Construction", None, "2009-04-20", "approximately $2,120,627")]
        assert not rows(conn, """
            SELECT * FROM agency_award WHERE supplier_name_raw IN
            ('Priestly Demolition', 'Benson Steel Limited', 'Graff Company')
        """)


def test_branch_decisions_keep_separate_renovations_tax_and_negotiated_prices(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT b.bid_price,b.hst_basis,a.award_amount,a.award_date FROM agency_bid b
            JOIN agency_award a USING (buyer_id,native_ref)
            WHERE b.report_url LIKE '%/13-60.pdf' OR b.report_url LIKE '%/11-57.pdf'
            ORDER BY a.award_date,b.bid_price_numeric DESC
        """) == [
            ("$603,165.00", None, "not to exceed $639,354.90", "2007-10-15"),
            ("$1,942,300", None, "$1,903,352", "2011-04-04"),
            ("$1,794,760", "excluding", "$1,903,352", "2011-04-04"),
        ]
        assert rows(conn, """
            SELECT award_amount,award_date FROM agency_award
            WHERE staff_report_url LIKE '%/20-36.pdf' OR staff_report_url LIKE '%/13-22.pdf'
            ORDER BY award_date
        """) == [("$3,689,024.30", "2003-05-12"), ("$3,623,080", "2006-09-18")]
        assert rows(conn, """
            SELECT count(*) FROM agency_bid WHERE report_url LIKE '%/11-44.pdf' OR report_url LIKE '%/18-25.pdf'
        """) == [(2,)]
        assert not rows(conn, """
            SELECT * FROM agency_bid WHERE bid_price IS NOT NULL
              AND (report_url LIKE '%/11-44.pdf' OR report_url LIKE '%/18-25.pdf')
        """)


def test_delegated_branch_awards_and_earlier_design_fees_keep_their_own_authority(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT supplier_name_raw,award_date,award_amount FROM agency_award
            WHERE report_url LIKE '%/20-5.pdf' AND award_amount IS NOT NULL ORDER BY native_ref
        """) == [("Morosons Construction Limited", None, "$517,432"),
                 ("Torcom Construction Inc.", None, "$5,645,000")]
        assert rows(conn, """
            SELECT award_date,award_amount FROM agency_award
            WHERE native_ref LIKE '%/12-75.pdf#2' ORDER BY award_date
        """) == [(None, "$241,800"), ("2012-09-24", "$95,823")]
        assert rows(conn, """
            SELECT count(*),count(award_date) FROM agency_award WHERE native_ref LIKE '%/15-3.pdf#%'
        """) == [(2, 1)]
        assert rows(conn, """
            SELECT bidder_name_raw,bid_price FROM agency_bid WHERE report_url LIKE '%/20-33.pdf'
        """) == [("Ainsworth Inc.", None)]


def test_renewals_follow_verified_originals_and_later_calls_stay_separate(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT substr(native_ref,-9),award_date,award_amount FROM agency_award
            WHERE supplier_name_raw='Spyders Inc.' ORDER BY award_date,award_amount
        """) == [
            ("15-50.pdf", "2007-09-17", "not to exceed $230,000"),
            ("15-50.pdf", "2007-09-17", "not to exceed $475,000"),
            ("15-50.pdf", "2010-09-20", "$1,241,000"),
            ("/11-5.pdf", "2013-06-24", "$706,704"),
        ]
        assert rows(conn, """
            SELECT posted_date,closing_date FROM agency_solicitation WHERE native_ref LIKE '%/11-5.pdf'
        """) == [("2013-05-08", "2013-05-30")]
        assert rows(conn, """
            SELECT bid_price,status FROM agency_bid WHERE bidder_name_raw='Spyders Inc.' ORDER BY native_ref
        """) == [(None, "compliant"), (None, "not_stated")]


def test_only_submitted_cleaning_rates_are_priced_and_optional_years_need_approval(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT award_date, award_amount FROM agency_award WHERE native_ref LIKE '%/16-84.pdf'
            ORDER BY award_date
        """) == [
            ("2005-03-07", "$1,297,652.91"), ("2007-01-29", "$1,295,308.73"),
            ("2008-04-21", "$101,832.45"), ("2008-09-15", "$101,832.45"),
        ]
        assert rows(conn, """
            SELECT substr(native_ref,-9),count(*),count(hst_basis) FROM agency_bid
            WHERE native_ref LIKE '%/12-90.pdf' OR native_ref LIKE '%/14-51.pdf'
            GROUP BY native_ref ORDER BY native_ref
        """) == [("12-90.pdf", 3, 0), ("14-51.pdf", 3, 3)]
        assert rows(conn, """
            SELECT substr(native_ref,-9),count(*) FROM agency_award
            WHERE native_ref LIKE '%/12-90.pdf' OR native_ref LIKE '%/14-51.pdf'
            GROUP BY native_ref ORDER BY native_ref
        """) == [("12-90.pdf", 3), ("14-51.pdf", 1)]


def test_materials_hardware_and_maintenance_keep_their_prices_without_duplicating_totals(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT bid_price FROM agency_bid WHERE native_ref LIKE '%/18-42.pdf' ORDER BY bid_price_numeric
        """) == [("0",), ("$61,448",), ("$62,984",), ("$1,806,750",)]
        assert rows(conn, """
            SELECT award_amount FROM agency_award WHERE native_ref LIKE '%/18-42.pdf' ORDER BY award_amount
        """) == [("$1,806,750",), ("$124,432",)]
        assert rows(conn, """
            SELECT bid_price FROM agency_bid WHERE native_ref='TPL 24/2009'
        """) == [(None,)]
        assert rows(conn, """
            SELECT award_amount,award_date FROM agency_award WHERE native_ref='TPL 24/2009'
            ORDER BY award_date
        """) == [(None, None), (None, "2010-01-18")]


def test_orphan_agreement_has_no_original_dates_until_verified(conn, archive):
    archives.import_tenders(conn, archive)
    conn.execute("DELETE FROM background_pdf WHERE url LIKE '%/15-50.pdf'")
    backfill_from_extraction(conn, "tpl")
    query = """
        SELECT s.native_ref, s.posted_date, a.id FROM agency_solicitation s
        JOIN agency_award a USING (buyer_id, native_ref) WHERE a.staff_report_url LIKE '%/15-8.pdf'
    """
    [(ref, posted, row_id)] = rows(conn, query)
    assert ref.endswith("/15-8.pdf") and posted is None
    assert not rows(conn, "SELECT * FROM agency_bid WHERE report_url LIKE '%/15-50.pdf'")
    archives.import_tenders(conn, archive)
    assert rows(conn, query) == [(archives._BASE + "2025/05/15-50.pdf", "2007-08-16", row_id)]
    assert not rows(conn, "SELECT * FROM agency_solicitation WHERE native_ref LIKE '%/15-8.pdf'")
    assert not any(archives.import_tenders(conn, archive).values())


def test_prior_alias_upgrade_rolls_back_on_later_conflicting_source(conn, archive):
    archives.import_tenders(conn, archive)
    conn.execute("DELETE FROM background_pdf WHERE url LIKE '%/15-50.pdf'")
    backfill_from_extraction(conn, "tpl")
    conn.execute("UPDATE agency_award SET award_amount='Different' WHERE staff_report_url LIKE '%/14-4.pdf'")
    before = rows(conn, "SELECT id,native_ref,award_amount FROM agency_award ORDER BY id")
    with pytest.raises(ValueError, match="Conflicting"):
        archives.import_tenders(conn, archive)
    assert rows(conn, "SELECT id,native_ref,award_amount FROM agency_award ORDER BY id") == before
    assert not rows(conn, "SELECT * FROM background_pdf WHERE url LIKE '%/15-50.pdf'")


def test_branch_design_and_competing_vendor_products_do_not_duplicate_quotes(conn, archive):
    archives.import_tenders(conn, archive)
    backfill_from_extraction(conn, "tpl")
    assert rows(conn, """
        SELECT bidder_name_raw,lot,bid_price FROM agency_bid WHERE report_url LIKE '%/08-40.pdf'
        ORDER BY bidder_name_raw
    """) == [("RFID Canada", "Audio-visual tags", None), ("Smartag", "Book tags", None)]
    assert rows(conn, """
        SELECT supplier_name_raw,award_amount FROM agency_award WHERE staff_report_url LIKE '%/14-4.pdf'
    """) == [("Perkins + Will Canada Inc.", "estimated at $0.868 million")]
    assert rows(conn, """
        SELECT award_amount FROM agency_award WHERE native_ref='TPL 14/2011' ORDER BY award_amount
    """) == [("$367,879.00",), ("$372,011.00",)]
    assert rows(conn, """
        SELECT award_amount,lot FROM agency_award WHERE supplier_name_raw='FEDSEC Corporation'
    """) == [("$1,555,640", "Conditional first year, August 2012 to July 2013")]


def test_fort_york_direct_appointment_does_not_import_a_housing_competition(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT award_date, award_amount FROM agency_award WHERE native_ref LIKE '%/09-17.pdf'
            ORDER BY award_date
        """) == [("2010-05-10", None), ("2011-09-13", "$232,070")]
        assert not rows(conn, "SELECT * FROM agency_bid WHERE bidder_name_raw LIKE 'Kuwabara%'")
        assert rows(conn, """
            SELECT supplier_name_raw, lot, award_amount, award_date FROM agency_award
            WHERE native_ref LIKE '%/16-36.pdf' ORDER BY supplier_name_raw
        """) == [
            ("Diamond Schmitt Architects", "Brentwood", None, None),
            ("Makrimichalos Cugini Architects", "Cedarbrae", None, None),
        ]
        assert not rows(conn, "SELECT * FROM agency_award WHERE award_amount='$126,982'")


@pytest.mark.parametrize("history_first", [True, False])
def test_software_renewal_joins_only_the_proposal_call_when_both_reports_are_verified(conn, both, history_first):
    renewal = """
        SELECT a.native_ref, s.posted_date, s.closing_date, a.id FROM agency_award a
        JOIN agency_solicitation s USING(buyer_id,native_ref)
        WHERE a.award_amount='up to $2,540,000'
    """
    base = archives._BASE + "2025/05/"
    previous = base + "15-software-license-renewal-integrated-library-system-02.pdf"
    proposal = base + "13-19.pdf#2"
    if history_first:
        archives.import_history(conn, both)
        [(_, _, _, row_id)] = rows(conn, renewal)
        assert rows(conn, renewal) == [(previous, None, None, row_id)]
        archives.import_tenders(conn, both)
        assert rows(conn, renewal) == [(proposal, "2005-10-21", None, row_id)]
    else:
        archives.import_tenders(conn, both)
        assert not rows(conn, renewal)
        archives.import_history(conn, both)
    assert not any(archives.import_history(conn, both).values())
    assert not any(archives.import_tenders(conn, both).values())
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT result_stage,count(*),count(bid_price) FROM agency_bid
            WHERE native_ref LIKE '%/13-19.pdf#%' GROUP BY result_stage ORDER BY result_stage
        """) == [("Expression of interest", 3, 0), ("RFP evaluation", 3, 0)]
        assert rows(conn, """
            SELECT award_amount, award_date FROM agency_award WHERE native_ref LIKE '%/13-19.pdf#2'
            ORDER BY award_date, award_amount
        """) == [
            ("$362,753", "2006-02-20"), ("$705,390", "2006-02-20"),
            ("up to $2,540,000", "2023-09-18"),
        ]
        assert not rows(conn, "SELECT * FROM agency_award WHERE native_ref LIKE '%/13-19.pdf#1'")
        assert not rows(conn, "SELECT * FROM agency_solicitation WHERE native_ref LIKE '%/15-software-license%'")
    conn.execute("DELETE FROM background_pdf WHERE url LIKE '%/13-19.pdf'")
    backfill_from_extraction(conn, "tpl")
    [(_, _, _, restored)] = rows(conn, renewal)
    assert rows(conn, renewal) == [(previous, None, None, restored)]
    archives.import_tenders(conn, both)
    assert rows(conn, renewal) == [(proposal, "2005-10-21", None, restored)]


def test_historical_minutes_do_not_approve_a_later_software_renewal_or_the_reverse(conn, both):
    archives.import_history(conn, both)
    conn.execute("DELETE FROM background_pdf WHERE url LIKE '%/04-september-18-minutes.pdf'")
    backfill_from_extraction(conn, "tpl")
    archives.import_tenders(conn, both)
    assert not rows(conn, "SELECT * FROM agency_award WHERE award_amount='up to $2,540,000'")
    conn.execute("DELETE FROM background_pdf WHERE url LIKE '%/minutes-32.pdf'")
    backfill_from_extraction(conn, "tpl")
    archives.import_history(conn, both)
    assert rows(conn, """
        SELECT award_amount FROM agency_award WHERE native_ref LIKE '%/13-19.pdf#2'
    """) == [("up to $2,540,000",)]
    assert rows(conn, "SELECT status FROM agency_solicitation WHERE native_ref LIKE '%/13-19.pdf#2'") == [
        ("awarded",)
    ]
    backfill_from_extraction(conn, "tpl")
    assert rows(conn, "SELECT count(*) FROM agency_bid WHERE native_ref LIKE '%/13-19.pdf#2'") == [(3,)]


def test_cedarbrae_design_receipt_survives_the_loss_of_joint_competition_evidence(conn, archive):
    archives.import_tenders(conn, archive)
    conn.execute("UPDATE background_pdf SET sha256='other' WHERE url LIKE '%/16-36.pdf'")
    backfill_from_extraction(conn, "tpl")
    assert rows(conn, """
        SELECT native_ref, supplier_name_raw FROM agency_award
        WHERE report_url LIKE '%/14-76.pdf'
    """) == [(archives._BASE + "2025/05/14-76.pdf#2", "Makrimichalos Cugini Architects")]
    assert rows(conn, """
        SELECT supplier_name_raw FROM agency_award WHERE native_ref LIKE '%/14-76.pdf'
    """) == [("M. J. Dixon Construction Limited",)]
    assert not rows(conn, "SELECT * FROM agency_award WHERE native_ref LIKE '%/16-36.pdf'")


def streetscape(conn):
    first, second = (tpl_review._REPORTS[key] for key in ("scarborough_initial", "scarborough_second"))
    for doc in (first, second):
        url = archives._BASE + doc["path"]
        conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'agency_board', ?)",
                     (url, doc["sha256"]))
        records = []
        for item, source in zip(doc["agreements"], second["agreements"], strict=True):
            title = source["prior_title"] + (" streetscape improvements" if doc is first else "")
            supplier, value = item["award"]
            records.append(dict(title=title, awards=[dict(supplier_name=supplier, amount_raw=value)]))
        db.mark_extracted(conn, doc["sha256"], EXTRACTOR_VERSION, json.dumps({"contracts": records}))
    backfill_from_extraction(conn, "tpl")
    return archives._BASE + first["path"]


@pytest.mark.parametrize("history_first", [True, False])
def test_two_scarborough_agreements_retain_the_original_bids_and_incremental_changes(conn, both, history_first):
    ref = streetscape(conn)
    if history_first:
        archives.import_history(conn, both)
        archives.import_tenders(conn, both)
    else:
        archives.import_tenders(conn, both)
        archives.import_history(conn, both)
    for _ in range(2):
        assert rows(conn, """
            SELECT title,posted_date,closing_date FROM agency_solicitation
            WHERE native_ref LIKE '%/13-38.pdf#%' ORDER BY native_ref
        """) == [
            ("Architectural services for the Scarborough Civic Centre Branch", None, None),
            ("Construction work for the Scarborough Civic Centre Branch", "2012-10-25", None),
        ]
        assert rows(conn, """
            SELECT native_ref,bid_price,hst_basis FROM agency_bid
            WHERE native_ref LIKE '%/13-38.pdf#%' ORDER BY native_ref
        """) == [(ref + "#1", None, None), (ref + "#2", "$6,776,000", "excluding")]
        assert rows(conn, """
            SELECT substr(native_ref,-2), award_amount, award_date FROM agency_award
            WHERE native_ref LIKE '%/13-38.pdf#%' ORDER BY native_ref, award_date, award_amount
        """) == [
            ("#1", "$376,000", None), ("#1", "$124,500", "2011-06-07"),
            ("#1", "$41,040.23", "2014-03-24"), ("#1", "$24,197.31", "2014-04-28"),
            ("#1", "up to $200,000", "2014-04-28"), ("#2", "$7,386,000", "2013-02-25"),
            ("#2", "$594,785.91", "2014-03-24"), ("#2", "$446,523.38", "2014-04-28"),
            ("#2", "$1,006,817", "2015-11-23"),
        ]
        assert not rows(conn, """
            SELECT * FROM agency_solicitation WHERE native_ref LIKE '%/15-40.pdf' OR native_ref LIKE '%/10-8.pdf'
        """)
        backfill_from_extraction(conn, "tpl")
    assert not any(archives.import_tenders(conn, both).values())
    assert not any(archives.import_history(conn, both).values())


def test_scarborough_uses_only_held_reports_even_as_the_middle_report_arrives_and_leaves(conn, both):
    base = archives._BASE + "2025/05/"
    query = """
        SELECT native_ref,award_amount FROM agency_award WHERE award_amount IN ('$7,386,000','$1,006,817')
        ORDER BY award_date
    """
    archives.import_history(conn, both)
    green = archives._BASE + "2025/11/13-scarborough-civic-centre-green.pdf"
    assert rows(conn, query) == [(green, "$1,006,817")]
    archives.import_tenders(conn, both)
    assert rows(conn, query) == [(base + "10-8.pdf", amount) for amount in ("$7,386,000", "$1,006,817")]
    assert not rows(conn, "SELECT * FROM agency_solicitation WHERE native_ref LIKE '%/13-38.pdf#%'")
    ref = streetscape(conn)
    assert rows(conn, query) == [(ref + "#2", amount) for amount in ("$7,386,000", "$1,006,817")]
    assert rows(conn, """
        SELECT title,posted_date FROM agency_solicitation WHERE native_ref LIKE '%/13-38.pdf#2'
    """) == [("Construction work for the Scarborough Civic Centre Branch", "2012-10-25")]
    conn.execute("DELETE FROM background_pdf WHERE url=?", (ref,))
    backfill_from_extraction(conn, "tpl")
    assert rows(conn, query) == [(base + "10-8.pdf", amount) for amount in ("$7,386,000", "$1,006,817")]
    assert not rows(conn, "SELECT * FROM agency_solicitation WHERE native_ref LIKE '%/13-38.pdf#%'")
    assert not any(archives.import_tenders(conn, both).values())


def test_scarborough_withdraws_only_unsupported_dates_when_original_tenders_are_missing(conn, both):
    ref = streetscape(conn)
    archives.import_history(conn, both)
    archives.import_tenders(conn, both)
    conn.execute("DELETE FROM background_pdf WHERE url LIKE '%/10-8.pdf'")
    backfill_from_extraction(conn, "tpl")
    assert rows(conn, """
        SELECT native_ref,title,posted_date FROM agency_solicitation WHERE native_ref LIKE '%/13-38.pdf#2'
    """) == [(ref + "#2", "Construction work for the Scarborough Civic Centre Branch streetscape improvements", None)]
    assert rows(conn, """
        SELECT count(*) FROM agency_award WHERE native_ref LIKE '%/13-38.pdf#2'
    """) == [(3,)]
    assert not rows(conn, "SELECT * FROM agency_bid WHERE report_url LIKE '%/10-8.pdf'")
    assert not any(archives.import_history(conn, both).values())


def test_unrecognized_2014_edition_cannot_supply_report_keys(conn, both):
    conn.execute("""
        INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'agency_board', 'different')
    """, (archives._BASE + "2025/05/13-38.pdf",))
    archives.import_history(conn, both)
    archives.import_tenders(conn, both)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert not rows(conn, "SELECT * FROM agency_solicitation WHERE native_ref LIKE '%/13-38.pdf#%'")
        assert rows(conn, """
            SELECT count(*),count(award_date) FROM agency_award WHERE native_ref LIKE '%/15-40.pdf'
        """) == [(2, 1)]
        assert rows(conn, """
            SELECT count(*) FROM agency_award WHERE native_ref LIKE '%/10-8.pdf'
        """) == [(2,)]


def test_unrelated_scarborough_date_is_preserved_and_prevents_header_upgrade(conn, both):
    ref = streetscape(conn)
    conn.execute("UPDATE agency_solicitation SET posted_date='2012-10-20' WHERE native_ref=?", (ref + "#2",))
    with pytest.raises(ValueError, match="Conflicting"):
        archives.import_tenders(conn, both)
    assert rows(conn, """
        SELECT title,posted_date FROM agency_solicitation WHERE native_ref LIKE '%/13-38.pdf#%' ORDER BY native_ref
    """) == [
        ("Architectural services for the Scarborough Civic Centre Branch streetscape improvements", None),
        ("Construction work for the Scarborough Civic Centre Branch streetscape improvements", "2012-10-20"),
    ]
    assert not rows(conn, "SELECT * FROM background_pdf WHERE url LIKE '%/15-40.pdf' OR url LIKE '%/10-8.pdf'")


def test_roofing_awards_use_printed_low_bids_and_no_receipt_day(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT b.lot, b.bidder_name_raw, b.bid_price, a.award_date
            FROM agency_bid b JOIN agency_award a
              ON b.buyer_id=a.buyer_id AND b.native_ref=a.native_ref AND b.lot=a.lot
              AND b.bidder_name_raw=a.supplier_name_raw AND b.bid_price=a.award_amount
            WHERE b.report_url LIKE '%/11-30.pdf' AND b.report_url=a.report_url
              AND a.staff_report_url IS NULL AND b.status='not_stated' AND b.hst_basis IS NULL
            ORDER BY b.lot
        """) == [
            ("Albion", "Sempler-Gooder Roofing Ltd", "$158,933.52", None),
            ("Evelyn Gregory", "Atlas Apex Roofing Ltd", "$90,682.50", None),
            ("Jane Dundas", "York Roffing Ltd", "$59,577.60", None),
            ("Jones", "Bothwell- Accurate Company Ltd", "$28,388.17", None),
            ("Mount Dennis", "Triple R Roofing Ltd", "$45,956.50", None),
        ]
        assert rows(conn, """
            SELECT count(DISTINCT native_ref),count(*),round(sum(award_amount_numeric),2)
            FROM agency_award WHERE report_url LIKE '%/11-30.pdf'
        """) == [(1, 5, 383538.29)]


@pytest.mark.parametrize("cache_first", [True, False])
def test_first_archive_import_consolidates_an_existing_sanderson_increase_in_place(conn, both, cache_first):
    buyer = seed_buyers(conn)["toronto-public-library"]
    doc = tpl_review._REPORTS["sanderson_increase"]
    url = archives._BASE + doc["path"]
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'agency_board', ?)", (url, doc["sha256"]))
    db.mark_extracted(conn, doc["sha256"], EXTRACTOR_VERSION, json.dumps({"contracts": [{
        "title": "Sanderson roofing amendment", "bids": [],
        "awards": [{"supplier_name": "MJK Construction Inc.", "amount_raw": "$1,405,899"}],
    }]}))
    conn.execute("""
        INSERT INTO agency_solicitation(buyer_id,native_ref,source,status,title)
        VALUES (?,?,'tpl_board','awarded','Sanderson roofing amendment')
    """, (buyer, url))
    conn.execute("""
        INSERT INTO agency_award(buyer_id,native_ref,source,supplier_name_raw,award_amount,
                                 award_amount_numeric,report_url)
        VALUES (?,?,'tpl_board','MJK Construction Inc.','$1,405,899',1405899,?)
    """, (buyer, url, url))
    conn.commit()
    identity = rows(conn, "SELECT id,supplier_id,first_seen FROM agency_award")
    if cache_first:
        backfill_from_extraction(conn, "tpl")
    for _ in range(2):
        archives.import_history(conn, both)
        archives.import_tenders(conn, both)
        for step in ("first import", "ordinary replay"):
            if step == "ordinary replay":
                backfill_from_extraction(conn, "tpl")
            assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref=?", (url,)).fetchone()
            assert rows(conn, """
                SELECT id,supplier_id,first_seen FROM agency_award WHERE native_ref='168-26-TPL-RFT'
                  AND supplier_name_raw='MJK Construction Inc.' AND award_amount='$1,405,899'
                  AND award_date='2026-11-02' AND report_url LIKE '%/04-november-02-minutes.pdf'
                  AND staff_report_url LIKE '%/16-sanderson-branch-roofing-project-%'
            """) == identity


def test_bell_memberships_extend_each_participating_agreement_without_city_bidders(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT native_ref
            FROM agency_bid WHERE report_url LIKE '%/12-56.pdf' OR report_url LIKE '%/11a-1.pdf'
        """) == []
        assert rows(conn, """
            SELECT replace(native_ref,'https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/',''),
                   award_date, award_amount, lot
            FROM agency_award WHERE supplier_name_raw='Bell Canada'
              AND (staff_report_url LIKE '%/17-26.pdf' OR staff_report_url LIKE '%/11a-1.pdf'
                OR staff_report_url LIKE '%/16-74.pdf' OR staff_report_url LIKE '%/12-13.pdf'
                OR staff_report_url LIKE '%/12-56.pdf')
            ORDER BY award_date, native_ref
        """) == [
            ("17-26.pdf", "2002-04-08", None, "Centrex extension to January 13, 2004"),
            ("11a-1.pdf", "2004-01-19", "$2,499,950.80", "Five-year Centrex agreement"),
            ("16-74.pdf", "2004-05-10", None, "Five-year data agreement"),
            ("11a-1.pdf", "2010-12-13", None, "Voice extension to March 31, 2011"),
            ("16-74.pdf", "2010-12-13", None, "Data extension to March 31, 2011"),
            ("#1-61-671731", "2011-03-01", "approximately $1,261,783", "Annual cost, five years from April 2011"),
        ]


@pytest.mark.parametrize("cache_first", [False, True])
def test_iti_extension_and_original_share_only_the_printed_agreement(conn, archive, cache_first):
    buyer = seed_buyers(conn)["toronto-public-library"]
    ref = "#1-61-671731"
    doc = tpl_review._REPORTS["telecommunications"]
    path = archives._BASE + doc["path"]
    title = doc["agreements"][0]["prior_title"]
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'agency_board', ?)", (path, doc["sha256"]))
    db.mark_extracted(conn, doc["sha256"], EXTRACTOR_VERSION, json.dumps({"contracts": [{
        "reference": ref, "title": title, "bids": [], "decision_date": "2020-11-16",
        "awards": [{"supplier_name": "Bell Canada", "amount_raw": "$5,101,268"}],
    }]}))
    conn.execute("""
        INSERT INTO agency_solicitation(buyer_id,native_ref,source,status,title)
        VALUES (?,?,'tpl_board','awarded',?)
    """, (buyer, ref, title))
    conn.execute("""
        INSERT INTO agency_award(buyer_id,native_ref,source,supplier_name_raw,award_amount,
                                 award_amount_numeric,award_date,report_url)
        VALUES (?,?,'tpl_board','Bell Canada','$5,101,268',5101268,'2020-11-16',?)
    """, (buyer, ref, path))
    conn.commit()
    identity = rows(conn, "SELECT id,supplier_id,first_seen FROM agency_award")
    if cache_first:
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, "SELECT award_date FROM agency_award") == [("2020-11-16",)]
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert not any(archives.import_tenders(conn, archive).values())
        assert rows(conn, """
            SELECT title FROM agency_solicitation WHERE native_ref='#1-61-671731'
        """) == [("Integrated Telecommunications Infrastructure Agreement (ITI)",)]
        assert rows(conn, """
            SELECT award_date, award_amount FROM agency_award
            WHERE native_ref='#1-61-671731' AND staff_report_url IS NOT NULL ORDER BY award_date
        """) == [("2011-03-01", "approximately $1,261,783"), ("2020-11-16", "estimated at $5,101,268")]
        assert rows(conn, """
            SELECT id,supplier_id,first_seen FROM agency_award
            WHERE native_ref='#1-61-671731' AND award_date='2020-11-16'
        """) == identity


def test_bridge_extends_only_the_agreement_whose_earlier_staff_report_is_present(conn, archive):
    url = archives._BASE + "2025/05/"
    extension = archives._TENDERS[url + "12-13.pdf"]
    for kind, field, digest in [("agency_board", "path", "sha256"), ("tpl_minutes", "minutes", "minutes_sha256")]:
        conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?,?,?)",
                     (archives._BASE + extension[field], kind, extension[digest]))
    conn.commit()
    backfill_from_extraction(conn, "tpl")
    query = """
        SELECT native_ref,award_amount FROM agency_award WHERE award_date='2010-12-13' ORDER BY lot
    """
    assert rows(conn, query) == [(url + "12-13.pdf#2", None), (url + "12-13.pdf#1", None)]
    voice = archives._TENDERS[url + "11a-1.pdf"]
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'agency_board', ?)",
                 (url + "11a-1.pdf", voice["sha256"]))
    conn.commit()
    backfill_from_extraction(conn, "tpl")
    assert rows(conn, query) == [(url + "12-13.pdf#2", None), (url + "11a-1.pdf", None)]
    assert not rows(conn, "SELECT * FROM agency_award WHERE award_date='2004-01-19'")
    archives.import_tenders(conn, archive)
    assert rows(conn, query) == [(url + "16-74.pdf", None), (url + "11a-1.pdf", None)]


def test_iti_prior_title_is_only_upgraded_with_the_exact_extension_report(conn, archive):
    buyer = seed_buyers(conn)["toronto-public-library"]
    doc = tpl_review._REPORTS["telecommunications"]
    url = archives._BASE + doc["path"]
    title = doc["agreements"][0]["prior_title"]
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'agency_board', 'changed')", (url,))
    conn.execute("""
        INSERT INTO agency_solicitation (buyer_id, native_ref, source, status, title)
        VALUES (?, '#1-61-671731', 'tpl_board', 'awarded', ?)
    """, (buyer, title))
    conn.execute("""
        INSERT INTO agency_award(buyer_id,native_ref,source,supplier_name_raw,award_amount,
                                 award_amount_numeric,award_date,report_url)
        VALUES (?, '#1-61-671731','tpl_board','Bell Canada','$5,101,268',5101268,'2020-11-16',?)
    """, (buyer, url))
    with pytest.raises(ValueError, match="Conflicting earlier TPL report"):
        archives.import_tenders(conn, archive)
    assert rows(conn, "SELECT title FROM agency_solicitation") == [(title,)]
    assert rows(conn, "SELECT award_amount,report_url FROM agency_award") == [("$5,101,268", url)]


def test_tabled_branch_reports_preserve_retender_and_architect_roles(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT bidder_name_raw,bid_price,price_header,hst_basis,result_stage,posted_date,closing_date
            FROM agency_bid JOIN agency_solicitation USING (buyer_id,native_ref)
            WHERE report_url LIKE '%/13-46.pdf' OR report_url LIKE '%/13-20.pdf' OR report_url LIKE '%/11-76.pdf'
            ORDER BY bidder_name_raw
        """) == [
            ("Brown Daniels Associates Inc.", "$958,949.67", "Including applicable taxes", None,
             "Tender submissions", None, None),
            ("Finspan Construction Limited", None, None, None, "RFQ submissions", None, None),
            ("Ross Clair Contractors Inc.", "$2,423,800", "Excluding GST", None,
             "Re-tender submissions", "2007-11-20", None),
        ]
        assert rows(conn, """
            SELECT supplier_name_raw, award_amount, award_date FROM agency_award
            WHERE staff_report_url LIKE '%/13-46.pdf' OR staff_report_url LIKE '%/13-20.pdf'
               OR staff_report_url LIKE '%/11-76.pdf' ORDER BY award_date
        """) == [
            ("Finspan Construction Limited", "$468,236", "2002-06-10"),
            ("Brown Daniels Associates Inc.", "$958,949.67", "2006-10-16"),
            ("Ross Clair Contractors Inc.", "not to exceed $2,423,800", "2007-12-10"),
        ]
        assert rows(conn, """
            SELECT supplier_name_raw,award_amount,award_date,posted_date,closing_date
            FROM agency_award JOIN agency_solicitation USING (buyer_id,native_ref)
            WHERE report_url LIKE '%/13-20.pdf' OR report_url LIKE '%/11-76.pdf'
            ORDER BY supplier_name_raw
        """) == [
            ("Cannon Design", None, None, None, None),
            ("G. Bruce Stratton Architects", None, None, None, None),
        ]


def test_leaside_keeps_the_six_qualifiers_separate_from_five_quotes(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT result_stage,count(*),count(bid_price),count(hst_basis),posted_date,closing_date
            FROM agency_bid JOIN agency_solicitation USING (buyer_id,native_ref)
            WHERE report_url LIKE '%/04-10.pdf'
            GROUP BY result_stage,posted_date,closing_date ORDER BY result_stage
        """) == [
            ("Prequalification application", 6, 0, 0, "2000-02-24", None),
            ("Tender submissions", 5, 5, 0, None, None),
        ]
        assert rows(conn, """
            SELECT bidder_name_raw,bid_price FROM agency_bid
            WHERE report_url LIKE '%/04-10.pdf' AND price_header='Price (Excluding GST)'
            ORDER BY bid_price_numeric
        """) == [
            ("Struct-Con Construction Ltd.", "$2,500,000"),
            ("The Atlas Corporation", "$2,650,000"),
            ("Richard & B.A. Ryan Limited", "$2,715,000"),
            ("Jasper Construction Corp.", "$3,100,000"),
            ("Cairn Construction Ltd.", "$3,580,000"),
        ]
        assert rows(conn, """
            SELECT result_stage FROM agency_bid
            WHERE report_url LIKE '%/04-10.pdf' AND bidder_name_raw='Tasis Contractors Ltd.'
        """) == [("Prequalification application",)]
        assert rows(conn, """
            SELECT supplier_name_raw,award_amount,award_date FROM agency_award
            WHERE coalesce(staff_report_url,report_url) LIKE '%/04-10.pdf' ORDER BY award_date
        """) == [
            ("Moffat Kinoshita Architects Inc.", None, None),
            ("Struct-Con Construction Ltd.", "$2,500,000", "2001-03-05"),
        ]


def test_receipt_paper_and_advertising_consultant_use_different_agreements(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT supplier_name_raw,substr(native_ref,-2),award_amount,award_date,lot FROM agency_award
            WHERE supplier_name_raw IN ('Receipt Media','Quinton Media') ORDER BY supplier_name_raw,award_date
        """) == [
            ("Quinton Media", "#2", None, None, None),
            ("Receipt Media", "#1", None, None, "Original pilot"),
            ("Receipt Media", "#1", None, "2013-10-21", "2014 renewal"),
        ]
        assert rows(conn, """
            SELECT bidder_name_raw,substr(native_ref,-2),bid_price,result_stage FROM agency_bid
            WHERE bidder_name_raw IN ('Receipt Media','Quinton Media') ORDER BY bidder_name_raw
        """) == [
            ("Quinton Media", "#2", None, "Competitive solicitation"),
            ("Receipt Media", "#1", None, "2012 RFP submission"),
        ]
        assert rows(conn, """
            SELECT supplier_name_raw,award_amount,award_date FROM agency_award
            WHERE report_url LIKE '%/09-26.pdf'
        """) == [("Moriyama and Teshima Architects", None, None)]


def test_power_participation_uses_the_confirmed_supplier_without_pricing_a_budget(conn, archive):
    archives.import_tenders(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT supplier_name_raw,award_amount,award_date,staff_report_url,posted_date,closing_date,lot
            FROM agency_award JOIN agency_solicitation USING (buyer_id,native_ref)
            WHERE report_url LIKE '%/19-12.pdf'
        """) == [
            ("Toronto Hydro Energy Services Inc.", None, None, None, None, None, "May 2002 to December 2006")
        ]
        assert not rows(conn, "SELECT * FROM agency_bid WHERE report_url LIKE '%/19-12.pdf'")
        assert not rows(conn, "SELECT * FROM agency_award WHERE report_url LIKE '%/18a-1.pdf'")
