"""Reconcile the office project’s 2017 contracts with subsequent project updates."""

from toronto_bids.extract import EXTRACTOR_VERSION, cached_contracts
from toronto_bids.models import AgencyAward
from toronto_bids.sources.reviewed import remove_orphan

_BASE = "https://pub-trca.escribemeetings.com/"
_BOOK = "https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0"
_DIGESTS = {
    4394: "cf88e3becf5c83cd367efbc0338760ffa93064827f23b0e9a8bc71d32bd3e2c4",
    4940: "9882d2388bdadb647181a450200edef059528b6e337d7599bf4bf5bad65015b7",
    5469: "3319b4c7d07133237f4cef2f613d36af52513f020bd8ceace4c4751e515c46cc",
    5559: "2437f49ef83dcb7edf5971815b6f4044b28a5093014b87b5fd626866b1f45349",
    5572: "948eb78138ba3f507ef39be79cbc665d791083bfd345e8982ad9c8cffb6b7e71",
    5609: "022b9ddf2c94391acf135401e9c0ddd2058b8aacbbd3b6483fd3da22c63179c9",
    5714: "b26b84c2c831e5246521c3e7a8953d69cecc8fe754413da0d7f2d53fe9dc226f",
    5859: "d16757b23ca761888890cb432437657a03461f613c71c3d66dfa6e283594dca8",
    6636: "c6bb1c4f24462f388fd33082075288322c32b4f0f105207cf9a72d24ffcefb86",
    7130: "e6fd21c517b7d02f18216b79400e296c8de23d2c5433b3f7f7c332cdf3635fbe",
    12377: "16690c2ff1fdce9286472c00963941175044919a5da718cc6161b0784f1efad3",
    14223: "9c0d4a4462aef901a0e7bf3dbf8c359a70068542afeaa0ea06b0059b1a2133c8",
    15575: "0741dc73c4b2f1497c7def2b0c6e3f753f3b00ab04a6d861dc810827de79dd1d",
    15586: "40fae5404318e8d17dbc4f341f941a994c8f96e3febf782ba02cd89a554a3509",
}
_URLS = {d: _BASE + ("filestream" if d in (4394, 5469, 5572, 5609, 7130, 12377, 14223, 15586) else "FileStream")
         + f".ashx?DocumentId={d}" for d in _DIGESTS}
_DOCUMENTS = {(_URLS[d], sha): d for d, sha in _DIGESTS.items()}

_MANAGER = "Jones Lang LaSalle Canada (JLL)"
_DESIGN = "ZAS Architects and Bucholz McEvoy Architects"
_BUILDER = "Eastern Construction Company Limited"
_TEAM = "a team led by " + _DESIGN
_EXTENSION = "$5,500,000"
# The Contract Revisions schedules repeat the contract cost beside individual
# changes. Neither column identifies a new award. Preserve printed spellings.
_REVISION_TEAM = "ZAS Architects Inc. and Bulcholz McEvoy Architects Ltd."
_REVISIONS = {
    5572: [(58, _REVISION_TEAM, "$3,533,860.00")],
    7130: [(17, "Eastern Construction Ltd.", "$48,067,141.00"),
           (31, "Jones Lang Lasalle", "$848,630.00"),
           (69, _REVISION_TEAM, "$3,533,860.00")],
    12377: [(62, "Eastern Construction Ltd.", "$       48,067,141"),
            (67, _REVISION_TEAM, "$         3,533,860")],
    14223: [(11, _REVISION_TEAM, "$ 3,533,860.00"),
            (44, "Jones Lang Lasalle", "$    848,630.00")],
}
_STALE = {
    "10004404": "Project management services for the TRCA Administrative Office Building Project",
    "10004424": "New Administration Building integrated design team services",
    "10006270": "Construction management services for the TRCA Administrative Office Building Project",
}


def _claims(doc):
    """One-based cache slot, printed reference, supplier, date and value as extracted."""
    if doc in _REVISIONS:
        return [(slot, None, supplier, None, cost) for slot, supplier, cost in _REVISIONS[doc]]
    if doc in (4940, 5609, 5714, 5859, 6636):
        first = {4940: 1, 5609: 1, 5714: 18, 5859: 3, 6636: 3}[doc]
        refs = ("Authority Res. #83/17", "Authority Res. #A156/17", "Authority Res. #A216/17")
        if doc not in (5714, 6636):
            refs = ("unknown",) * 3
        # These dates come from the later recaps and differ from all three votes.
        return [(first, refs[0], _MANAGER, "2017-05-17", None),
                (first + 1, refs[1], _DESIGN if doc in (5714, 5859) else _TEAM, "2017-08-30", None),
                (first + 2, refs[2], _BUILDER, "2017-11-03", None)]
    if doc == 4394:
        return [(1, None, _BUILDER, "2017-11-17", "$180,000")]
    if doc in (5469, 5559):
        return [(1, "Res.#A216/17" if doc == 5469 else "RES.#A216/17", _BUILDER, "2017-11-17", None)]
    if doc == 15575:
        return [(1, None, _DESIGN + " (the Design Team)", "2023-11-17", _EXTENSION)]
    return [(1, "#10004424", _DESIGN, "2023-11-17", _EXTENSION)]


def _reviewed(doc, contracts):
    expected = _claims(doc)
    if doc == 5714 and len(contracts) < 18:
        # A separate brewery review also operates on this long minutes file.
        if not any(a["supplier_name"] in {_MANAGER, _DESIGN, _BUILDER}
                   for c in contracts for a in c.get("awards", [])):
            return
    if (len(contracts) == 1) != (doc in (4394, 15586)):
        raise ValueError(f"Reviewed TRCA office document changed in {doc}")
    for slot, ref, supplier, date, amount in expected:
        contract = contracts[slot - 1] if slot <= len(contracts) else {}
        awards = [(a["supplier_name"], a.get("amount_raw")) for a in contract.get("awards", [])]
        if (contract.get("reference") != ref or contract.get("decision_date") != date
                or awards != [(supplier, amount)] or contract.get("bids")):
            raise ValueError(f"Reviewed TRCA office claim changed in {doc} at slot {slot}")
        if doc == 15586:
            native_ref = "10004424"
        elif ref in (None, "unknown"):
            native_ref = _URLS[doc] + ("" if len(contracts) == 1 else f"#{slot}")
        else:
            native_ref = ref.upper()
        yield native_ref, contract


def _held(conn, doc):
    return conn.execute(
        """SELECT bp.url, bp.sha256, ec.result_json FROM background_pdf bp
           LEFT JOIN extraction_cache ec ON bp.sha256=ec.sha256 AND ec.extractor_version=?
           WHERE bp.url=? AND bp.sha256=? AND bp.http_status IS NULL
             AND bp.kind='agency_board'""",
        (EXTRACTOR_VERSION, _URLS[doc], _DIGESTS[doc]),
    ).fetchone()


def _pending_extension(conn):
    """A retained A178/23 under its staff number already covers the motion."""
    return conn.execute(
        """SELECT 1 FROM agency_award a JOIN buyer b ON b.id=a.buyer_id
           JOIN background_pdf bp ON bp.url=a.staff_report_url AND bp.kind='agency_board'
           WHERE b.slug='trca' AND a.source='trca_board' AND a.native_ref='10004424'
             AND a.supplier_name_raw=? AND a.award_amount=? AND a.award_date='2023-11-17'
             AND a.value_confidential=0 AND a.report_url=? AND a.staff_report_url=?
             AND NOT EXISTS (SELECT 1 FROM extraction_cache
                             WHERE sha256=bp.sha256 AND extractor_version=?)""",
        (_DESIGN, _EXTENSION, _URLS[15575], _URLS[15586], EXTRACTOR_VERSION),
    ).fetchone()


def _superseded(conn, doc):
    if doc == 4394:
        # The strategy report confirms the original $180,000 pre-construction
        # agreement. Keep this evidence until the original motion is imported.
        return conn.execute(
            """SELECT 1 FROM agency_award a JOIN buyer b ON b.id=a.buyer_id
               JOIN background_pdf bp ON bp.url=a.report_url AND bp.kind='trca_history'
                 AND bp.http_status IS NULL
               WHERE b.slug='trca' AND a.source='trca_history' AND a.native_ref='10006270'
                 AND a.supplier_name_raw=? AND a.award_amount='$180,000'
                 AND a.award_date='2017-11-17' AND a.report_url=?""", (_BUILDER, _BOOK),
        ).fetchone()
    if doc == 15575:
        report = _held(conn, 15586)
        return (report and report["result_json"] is not None) or _pending_extension(conn)
    return True


def review_contracts(row, contracts, conn):
    """Keep the original list positions, including unnumbered neighbours in the same minutes."""
    doc = _DOCUMENTS.get((row["url"], row["sha256"]))
    if not doc:
        return
    for _, contract in _reviewed(doc, contracts):
        if doc == 15586 and _held(conn, 15575):
            contract["award_report_url"] = _URLS[15575]  # A178/23, cumulative ceiling
        elif _superseded(conn, doc):
            contract["awards"] = []


def _retire(conn, buyer, reports):
    """Remove only reviewed recaps, including on a first import before any backfill."""
    candidates = []
    for doc, row in reports.items():
        for ref, contract in _reviewed(doc, cached_contracts(row)):
            award = contract["awards"][0]
            conn.execute(
                """DELETE FROM agency_award WHERE buyer_id=? AND source='trca_board'
                   AND native_ref=? AND report_url=? AND staff_report_url IS NULL
                   AND supplier_name_raw=? AND award_date IS ? AND award_amount IS ? AND value_confidential=0""",
                (buyer, ref, row["url"], award["supplier_name"], contract.get("decision_date"), award.get("amount_raw")),
            )
            candidates.append((ref, contract.get("title"), row))
    # 5714 and 6636 reused three resolution numbers with different titles.
    # Wait until both copies have been checked before looking for unused keys.
    for ref, title, row in candidates:
        if conn.execute(
            """SELECT 1 FROM agency_solicitation WHERE buyer_id=? AND source='trca_board'
               AND native_ref=? AND title=? AND status='awarded'
               AND posted_date IS NULL AND closing_date IS NULL AND portal_url IS NULL""",
            (buyer, ref, title),
        ).fetchone():
            remove_orphan(conn, buyer, "trca_board", ref, row["url"], row["sha256"])


def cleanup_solicitations(conn, buyer_id, rows):
    reports = {}
    for row in rows:
        doc = _DOCUMENTS.get((row["url"], row["sha256"]))
        if doc and doc != 15586 and _superseded(conn, doc):
            reports[doc] = row
    _retire(conn, buyer_id, reports)
    if _held(conn, 15586) and not _held(conn, 15575):
        conn.execute(
            """UPDATE agency_solicitation AS s SET status=NULL WHERE buyer_id=? AND native_ref='10004424'
               AND source='trca_board' AND status='awarded' AND title=?
               AND NOT EXISTS (SELECT 1 FROM agency_award WHERE buyer_id=s.buyer_id AND native_ref=s.native_ref)""",
            (buyer_id, _STALE["10004424"]),
        )


def reconcile_import(conn, buyer_id, groups):
    """Migrate only known Board placeholders inside the annual import savepoint."""
    reports = {doc: row for doc in _DIGESTS if doc not in (15575, 15586)
               and (row := _held(conn, doc)) and row["result_json"]}
    _retire(conn, buyer_id, reports)
    for item in groups["agency_solicitation"]:
        if item.native_ref in _STALE:
            conn.execute(
                """UPDATE agency_solicitation SET title=?, posted_date=?, status='awarded', source='trca_history'
                   WHERE buyer_id=? AND source='trca_board' AND native_ref=? AND title=?
                     AND (status='awarded' OR (native_ref='10004424' AND status IS NULL))
                     AND posted_date IS NULL AND closing_date IS NULL AND portal_url IS NULL""",
                (item.title, item.posted_date, buyer_id, item.native_ref, _STALE[item.native_ref]),
            )
    minutes = _held(conn, 15575)
    if not minutes:
        return
    # Only an existing A178/23 amendment may coexist with the original design
    # award. Require both PDFs to migrate a legacy staff-only citation. A
    # verified pair retained during a pending extraction needs no update.
    confirmed = _pending_extension(conn)
    if not confirmed and _held(conn, 15586):
        confirmed = conn.execute(
            """UPDATE agency_award SET report_url=?, staff_report_url=?
               WHERE buyer_id=? AND native_ref='10004424' AND source='trca_board'
                 AND supplier_name_raw=? AND award_date='2023-11-17' AND award_amount=?
                 AND ((report_url=? AND staff_report_url IS NULL) OR (report_url=? AND staff_report_url=?))""",
            (_URLS[15575], _URLS[15586], buyer_id, _DESIGN, _EXTENSION, _URLS[15586], _URLS[15575], _URLS[15586]),
        ).rowcount
    if confirmed:
        if minutes["result_json"]:
            _retire(conn, buyer_id, {15575: minutes})
        groups["agency_award"].append(AgencyAward(
            buyer_id, "10004424", _DESIGN, _EXTENSION, award_date="2023-11-17",
            report_url=_URLS[15575], staff_report_url=_URLS[15586], source="trca_board",
        ))
