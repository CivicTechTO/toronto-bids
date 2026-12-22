"""Keep the original TRCA competitions distinct from later eSCRIBE recitals and extensions."""

from dataclasses import astuple, dataclass, fields

from toronto_bids.extract import EXTRACTOR_VERSION, cached_contracts
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources.reviewed import retire_empty_alias

_BASE = "https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId="
_STAFF = _BASE.replace("FileStream", "filestream")
DOCUMENTS = {
    3158: (_BASE + "3158", "f58053e100479983aa56c020ec7cda3de57e5ba7fea65999b21ee605ccd51664"),
    3217: (_BASE + "3217", "b8de1be0a924f40ed60c9a54ce2a28b40cfa5cfa37883f9660551acba2d4dd74"),
    5160: (_STAFF + "5160", "9f7f73617c642391ae9f953c5801fa8b3d1a70099c489165037654ccf356468d"),
    5253: (_STAFF + "5253", "3e7ddaa342f5140464f96fa7f8e0fbbab8c26557222af630b1eaf3a912921f71"),
    5301: (_BASE + "5301", "c56366b95219ccbfbbfd6fbaee61f05a3d6036533d76fb49912d7cc63a1cbb21"),
    13792: (_STAFF + "13792", "ae5369a241b456bfe5bc7a1338f4b5586cd75c59d41214f3bdf39416df70d3ed"),
    13962: (_BASE + "13962", "aef9657a85e4aa72ad05233096566295dc18ed6fc78150299fd2f3cff255db26"),
    13984: (_BASE + "13984", "9baa096d2de9b99b94263d479fff751165495015a98ffd3f1771d0e8c4e0b1a4"),
}
_BY_URL = {url: doc for doc, (url, _) in DOCUMENTS.items()}

# One-based cache position, exact extracted reference and heading. These are
# adjacent to other competitions in the same minutes. Never remove a slot.
REPORTS = {
    3158: (3, "Contract #10008912",
           "Professional planning and engineering consulting in support of the Class EA and detailed design"),
    3217: (4, "#10008912",
           "Professional planning and engineering consulting in support of The Meadoway Class EA and detailed design"),
    5160: (2, "10000443", "Supply of Campground Reservation Software and Call Centre Services"),
    5253: (1, "10005933", "Engineering and construction services for Phase 1 of the East Don Trail Project, "
           "including fabrication and installation of the Taylor Massey Creek bridge"),
    5301: (1, "10005933", "Engineering and construction services for Phase 1 of the East Don Trail Project, "
           "including the Taylor Massey Creek Bridge"),
    13792: (1, "10007362", "Human Resources and Payroll Information System (HRIS) and ongoing HRIS support"),
    13962: (10, "Contract #10007362", "Human Resources and Payroll Information System and ongoing HRIS support"),
    13984: (9, "RFP#:10007632", "Human Resources and Payroll Information Services"),
}
_OLD_EAST_DON = "EAST DON TRAIL CONSTRUCTION PROJECT – PHASE 1 CONTRACT EXTENSION"
_CONTINGENCY = {5160: "$7,000", 5253: "$67,166", 5301: "$67,166", 13792: "15% contingency", 13962: "15%",
                13984: "a maximum of 15% of the contract cost"}


@dataclass(frozen=True)
class _Case:
    ref: str
    supplier: str
    amount: str | None
    day: str
    reports: tuple[int, ...]  # For extensions, staff followed by the carried minutes in preference order.
    extension: str | None = None


_CAMPGROUND = _Case("10000443", "Camis Inc.", "$58,000.00", "2016-01-08", (5160,))
_MEADOWAY = _Case("10008912", "Dillon Consulting Limited", None, "2018-09-28", (3158, 3217))
_EAST_DON = _Case("10005933", "Metric Contracting Services Corporation", "$671,664", "2019-11-29",
                  (5253, 5301), "Extension for Taylor Massey Creek Bridge")
_PAYROLL = _Case("10007362", "Ceridian HCM Inc.", "$1,450,000", "2023-02-03",
                 (13792, 13962, 13984), "Extension to May 31, 2028")
_REVIEWS = (_CAMPGROUND, _MEADOWAY, _EAST_DON, _PAYROLL)
_CASES = {doc: case for case in _REVIEWS for doc in case.reports}


def _claim(doc, contracts):
    case = _CASES[doc]
    slot, raw, title = REPORTS[doc]
    # The other contract in 5160 is also with Camis, for different work and years.
    matches = [i for i, c in enumerate(contracts, 1) if c.get("reference") == raw or c.get("title") == title
               or any(a["supplier_name"] == case.supplier and (doc != 5160 or a.get("amount_raw") == case.amount)
                      for a in c.get("awards", []))]
    if not matches:
        return None  # Partial minutes may have only a different item.
    contract = contracts[slot - 1] if slot <= len(contracts) else {}
    awards = [(a["supplier_name"], a.get("amount_raw"), a.get("amount_basis"), a.get("contingency_raw"),
               bool(a.get("value_confidential")))
              for a in contract.get("awards", [])]
    bids = [(b["supplier_name"], b.get("amount_raw"), b.get("status"), b.get("rank"))
            for b in contract.get("bids", [])]
    basis = "unknown" if doc == 5160 else "plus_HST" if case.amount else None
    if (matches != [slot] or contract.get("reference") != raw or contract.get("title") != title
            or contract.get("decision_date") != case.day or contract.get("award_date")
            or contract.get("posted_date") or contract.get("closed_date") or contract.get("declared_submissions")
            or awards != [(case.supplier, case.amount, basis, _CONTINGENCY.get(doc), False)]
            or (doc == 5160 and (contract.get("decision_body") != "Toronto and Region Conservation Authority"
                                 or contract.get("prequalified") or contract.get("invited_to_tender")))
            or bids != ([(case.supplier, None, "not_stated", 1)] if doc == 13792 else [])):
        raise ValueError(f"Reviewed TRCA historical claim changed in {doc} at slot {slot}")
    return contract


def _sources(conn, case):
    """A carried motion can confirm a staff report even before that motion is extracted."""
    held, active = set(), set()
    for doc in case.reports:
        url, digest = DOCUMENTS[doc]
        row = conn.execute("""
            SELECT bp.url, bp.sha256, bp.http_status, ec.result_json FROM background_pdf bp
            LEFT JOIN extraction_cache ec ON ec.sha256=bp.sha256 AND ec.extractor_version=?
            WHERE bp.url=? AND bp.kind='agency_board'
        """, (EXTRACTOR_VERSION, url)).fetchone()
        if not row:
            continue
        if row["sha256"] == digest and row["http_status"] is None:
            held.add(doc)
        if row["result_json"] and _claim(doc, cached_contracts(row)):
            if doc not in held:
                raise ValueError(f"Reviewed TRCA historical document changed in {doc}")
            active.add(doc)
    return held, active


def _extension(case, held, active):
    """Choose one source for an extension, preferring the paired staff report and signed decision."""
    staff, *motions = case.reports
    if staff in active:
        return staff, next((m for m in motions if m in held), None)
    motion = next((m for m in motions if m in active), None)
    return motion, motion


def _has_original(conn, case, books):
    """Keep a recital available until its exact fact is held in the reviewed minute book."""
    if case == _CAMPGROUND:
        doc, data = "1328270", books("trca_history_2015.toml")
    else:
        doc, data = ("1625711" if case == _MEADOWAY else "1625663"), books()
    url = f"https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid={doc}&dbid=0"
    buyer = conn.execute("""
        SELECT b.id FROM buyer b CROSS JOIN background_pdf p
        WHERE b.slug='trca' AND p.url=? AND p.sha256=? AND p.kind='trca_history' AND p.http_status IS NULL
    """, (url, data["documents"][doc]["sha256"])).fetchone()
    if not buyer:
        return False
    if not case.extension:
        amount = "$899,392" if case == _MEADOWAY else case.amount
        return _existing(conn, "agency_award", AgencyAward(
            buyer[0], case.ref, case.supplier, amount, award_date=case.day, report_url=url, source="trca_history",
        ))
    return _existing(conn, "agency_bid", AgencyBid(
        buyer[0], case.ref, "Ceridian", "$1,599,569", hst_basis="excluding", price_header="Fees (plus HST)",
        report_url=url, source="trca_history", status="not_stated", result_stage="Proposal submissions",
    ))


def review_contracts(row, contracts, conn, books):
    doc = _BY_URL.get(row["url"])
    if not doc or not (claim := _claim(doc, contracts)):
        return
    if row["sha256"] != DOCUMENTS[doc][1]:
        raise ValueError(f"Reviewed TRCA historical document changed in {doc}")
    case = _CASES[doc]
    held, active = _sources(conn, case)
    if doc not in active:
        return
    if not case.extension:
        if _has_original(conn, case, books):
            claim["awards"] = []
        return
    if doc == 13984 and not held.intersection((13792, 13962)):
        return  # The standalone motion only prints the transposed RFP number.
    owner, motion = _extension(case, held, active)
    if doc == 13792:
        if _has_original(conn, case, books):
            claim["bids"] = []
        else:
            claim["bids"][0]["result_stage"] = "2018 proposal"
    if doc != owner or not motion or _pending_legacy(conn, case, active):
        claim["awards"] = []
        return
    claim["reference"] = case.ref
    claim["awards"][0]["lot"] = case.extension
    if motion != doc:
        claim["award_report_url"] = DOCUMENTS[motion][0]


def _old_heading(conn, buyer, ref, title):
    return _existing(conn, "agency_solicitation", AgencySolicitation(
        buyer, ref, title, "awarded", source="trca_board",
    ))


def _retire_headings(conn, buyer, active):
    candidates = set()
    for doc in active:
        case = _CASES[doc]
        if not case.extension:
            continue
        if doc == 13984:
            candidates.add(("10007632", REPORTS[doc][2]))
        candidates.add((case.ref, REPORTS[doc][2]))
        if case == _EAST_DON:
            candidates.add((case.ref, _OLD_EAST_DON))
    for ref, title in candidates:
        if _old_heading(conn, buyer, ref, title):
            retire_empty_alias(conn, buyer, "trca_board", ref, title)


def cleanup_solicitations(conn, buyer, rows):
    active = {doc for row in rows if (doc := _BY_URL.get(row["url"]))
              and row["sha256"] == DOCUMENTS[doc][1] and _claim(doc, cached_contracts(row))}
    _retire_headings(conn, buyer, active)
    if 13792 in active:
        # The unpriced mention of a 2018 proponent can survive on its own.
        conn.execute("""
            UPDATE agency_solicitation AS s SET status=NULL
            WHERE buyer_id=? AND native_ref='10007362' AND title=? AND status='awarded' AND source='trca_board'
              AND portal_url IS NULL AND posted_date IS NULL AND closing_date IS NULL
              AND NOT EXISTS (SELECT 1 FROM agency_award WHERE buyer_id=s.buyer_id AND native_ref=s.native_ref)
        """, (buyer, REPORTS[13792][2]))


def _existing(conn, table, fact):
    """Only migrate a fact when every stored field except its generated IDs and timestamps matches."""
    where = " AND ".join(f"{field.name} IS ?" for field in fields(fact))
    row = conn.execute(f"SELECT id FROM {table} WHERE {where}", astuple(fact)).fetchone()
    return row[0] if row else None


def _amendment(buyer, case, motion, staff):
    return AgencyAward(
        buyer, case.ref, case.supplier, case.amount, award_date=case.day, report_url=DOCUMENTS[motion][0],
        staff_report_url=DOCUMENTS[staff][0] if staff else None, lot=case.extension, source="trca_board",
    )


def _pending(conn, doc):
    return conn.execute("""
        SELECT 1 FROM background_pdf p WHERE p.url=? AND p.kind='agency_board' AND p.http_status IS NULL
          AND NOT EXISTS (SELECT 1 FROM extraction_cache WHERE sha256=p.sha256 AND extractor_version=?)
    """, (DOCUMENTS[doc][0], EXTRACTOR_VERSION)).fetchone()


def _legacy(conn, buyer, case, doc):
    ref = "10007632" if doc == 13984 else case.ref
    if doc == 13984 and not _old_heading(conn, buyer, ref, REPORTS[doc][2]):
        return None
    return _existing(conn, "agency_award", AgencyAward(
        buyer, ref, case.supplier, case.amount, award_date=case.day, report_url=DOCUMENTS[doc][0], source="trca_board",
    ))


def _pending_legacy(conn, case, active):
    """A protected unscoped award would have a different key from the scoped extension."""
    for doc in case.reports:
        if doc not in active and _pending(conn, doc):
            buyer = conn.execute("SELECT id FROM buyer WHERE slug='trca'").fetchone()
            if buyer and _legacy(conn, buyer[0], case, doc):
                return True
    return False


def _reconcile_awards(conn, buyer, groups, case, held, active):
    # Before a first replay, the board projection can contain both the
    # unscoped extension and its transposed alias, or an unpriced recap.
    legacy = [key for doc in case.reports if doc in active and (key := _legacy(conn, buyer, case, doc))]
    if case == _CAMPGROUND and legacy:
        # This recital has every original award field. Keep the ID and cite
        # the actual resolution instead of the later limited tender report.
        original = next(a for a in groups["agency_award"] if a.native_ref == case.ref)
        if not _existing(conn, "agency_award", original):
            conn.execute("UPDATE agency_award SET report_url=?, source=? WHERE id=?",
                         (original.report_url, original.source, legacy.pop()))
    if case.extension:
        owner, motion = _extension(case, held, active)
        if motion:
            approved = _amendment(buyer, case, motion, owner if owner != motion else None)
            # A newly available report may improve a previously cited motion.
            # Reuse the scoped row, retaining an existing pair during extraction.
            staff, *motions = case.reports
            for previous in held.intersection(motions):
                for source in (None, staff):
                    prior = _amendment(buyer, case, previous, source)
                    if key := _existing(conn, "agency_award", prior):
                        legacy.insert(0, key)
                        if source and _pending(conn, source):
                            approved = prior
            if legacy:
                # Never create a new eSCRIBE award on a books-only import.
                if not _existing(conn, "agency_award", approved):
                    conn.execute("""
                        UPDATE agency_award SET native_ref=?, report_url=?, staff_report_url=?, lot=? WHERE id=?
                    """, (case.ref, approved.report_url, approved.staff_report_url, approved.lot, legacy[0]))
                legacy.pop(0)
                groups["agency_award"].append(approved)
    conn.executemany("DELETE FROM agency_award WHERE id=?", [(key,) for key in legacy])


def reconcile_import(conn, buyer, groups):
    """Upgrade exact historical headings and direct recaps inside the books' savepoint."""
    items = {item.native_ref: item for item in groups["agency_solicitation"]}
    if franklin := items.get("10008321"):
        conn.execute("""
            UPDATE agency_solicitation SET status='awarded'
            WHERE buyer_id=? AND source='trca_history' AND native_ref='10008321' AND title=?
              AND posted_date=? AND closing_date IS NULL AND portal_url IS NULL AND status IS NULL
        """, (buyer, franklin.title, franklin.posted_date))
    for case in _REVIEWS:
        if case.ref not in items:
            continue
        held, active = _sources(conn, case)
        if not active or (active == {13984} and not held.intersection((13792, 13962))):
            continue
        recap = False
        if 13792 in active:
            for stage in (None, "2018 proposal"):
                bid = AgencyBid(buyer, case.ref, case.supplier, status="not_stated", result_stage=stage,
                                source="trca_board", report_url=DOCUMENTS[13792][0])
                if key := _existing(conn, "agency_bid", bid):
                    conn.execute("DELETE FROM agency_bid WHERE id=?", (key,))
                    recap = True
        _reconcile_awards(conn, buyer, groups, case, held, active)
        item = items[case.ref]
        titles = {REPORTS[doc][2] for doc in active}
        if case == _EAST_DON:
            titles.add(_OLD_EAST_DON)
        for previous in titles:
            conn.execute("""
                UPDATE agency_solicitation SET title=?, posted_date=?, closing_date=?, source='trca_history',
                                               status='awarded'
                WHERE buyer_id=? AND source='trca_board' AND native_ref=? AND title=?
                  AND (status='awarded' OR (? AND status IS NULL))
                  AND posted_date IS NULL AND closing_date IS NULL AND portal_url IS NULL
            """, (item.title, item.posted_date, item.closing_date, buyer, case.ref, previous, recap))
        _retire_headings(conn, buyer, active)
