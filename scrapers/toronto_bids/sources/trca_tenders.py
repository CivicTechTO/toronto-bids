"""Lower Don Trail qualification and the Humber Bay East revetment tenders."""

from toronto_bids.extract import EXTRACTOR_VERSION, cached_contracts
from toronto_bids.sources.reviewed import retire_empty_alias

_DIGESTS = {
    10689: "e96dbdaf2cbfb442d0468ab43d6c8cffdc7ac9a56d197dbb369e2d98ad80493d",
    10725: "4f4465508fcd92cfef3efd8c0acb36a6c80859cafb3b54cc01f9ca30b7109c18",
    10947: "0da6f0c44529b7a092806a8280d70e847158384666d38e618734489b7c0a6d72",
    10958: "2e40f9547abd997917373537885efd9f720cff131dd34a02688d23329bac927d",
    14222: "8d0aa1f8ea2a3929600380a320d073fdfa3c1f873b7823fea6b75a21a46b8be3",
    14223: "9c0d4a4462aef901a0e7bf3dbf8c359a70068542afeaa0ea06b0059b1a2133c8",
    14383: "c5edac3d635636fc7302dda27c7afdbf884ada63d6bd5db31202808a130f2191",
    16296: "2bf0845b21707ac1f77e8782618169a61fba36a8570001d90261a3de4b20f21c",
    16358: "c81f2bc1ad5f07c0e1dd9966e80e9528cdb8b1173453080cb6a765ce6d569225",
    16359: "28d6f7c5567b237a72eddfbcb1db54e4aaf7d942de17af0e5d89fe19033a6415",
    16443: "7fe294482c50bfd748a2401963e3ff383bc14861757eb2daaaf651f9efc28bf5",
    16646: "d41dd71c5b95ecd54ec109d278ce205117f653d6c4cffe03324f6372079214d1",
    16697: "d41dd71c5b95ecd54ec109d278ce205117f653d6c4cffe03324f6372079214d1",
}
_URLS = {
    n: "https://pub-trca.escribemeetings.com/" +
    ("filestream" if n in (10689, 14222, 14223, 16296, 16646, 16697) else "FileStream") +
    f".ashx?DocumentId={n}" for n in _DIGESTS
}
_SOURCES = {(_URLS[n], digest): n for n, digest in _DIGESTS.items()}
_DON = "10040463"
_LOTS = ("10037330", "10037422", "10037331", "10037333")  # Printed order in A60/22
_WINDREM = "Glenn Windrem Trucking"
_CDR = "CDR Young's Aggregates Inc."
_FEES = {
    "10037330": [(_WINDREM, "$ 548,415"), ("Dufferin Aggregates", "$ 570,591"),
                 ("Gott Natural Stone '99 Inc.", "$ 633,465")],
    "10037422": [(_WINDREM, "$ 426,190")],
    "10037331": [(_WINDREM, "$ 233,708")],
    "10037333": [("Dufferin Aggregates", "$ 199,327"), (_WINDREM, "$ 245,105"),
                 ("Doornekamp Construction", "$ 305,500"), ("Gott Natural Stone '99 Inc.", "$ 368,950")],
}
_APPLICANTS = ("KAPP Infrastructure Inc.", "Metric Contracting Services Corporation", "Rutherford Contracting Ltd.")
_AWARDS = {
    _DON: (_APPLICANTS[1], "$996,393"),
    "10037330": (_WINDREM, "$548,415"),
    "10037422": (_WINDREM, "$426,190"),
    "10037331": (_WINDREM, "$233,708"),
    "10037333": ("Dufferin Aggregates", "$199,327"),
}
# Slots are one-based. The bundle repeats both the committee recommendation and staff report.
_REPORTS = {16296: (1, (_DON,)), 16359: (3, (_DON,)), 10689: (1, _LOTS), 10725: (8, _LOTS)}
_COMMITTEES = {16358: (1, (_DON,)), 16359: (1, (_DON,)), 10725: (1, _LOTS)}
_BOARDS = {16443: (2, (_DON,)), 10947: (2, _LOTS)}
_MIXED = "Humber Bay Park East - Armour Stone, Boardwalk and Bridges and Electrical Services"
_RIP_RAP = "Humber Bay Park East- Construction Materials Supply and Delivery of 300-600 mm Rip-rap"
# The revision tables give the original contract cost alongside a different change amount.
_REPEATS = {
    14383: (6, "Armour stone, boardwalk and bridges, and electrical services",
            {"10037330": "$548,415.00", "10037422": "$426,190.00"}),
    14223: (85, "Humber Bay Park East", {"10037422": "$    426,190.00"}),
    16646: (98, _RIP_RAP, {"10037333": "$199,327.00"}),
    16697: (98, _RIP_RAP, {"10037333": "$199,327.00"}),
}


def _held(conn, doc):
    return conn.execute(
        """SELECT p.url, e.result_json FROM background_pdf p
           LEFT JOIN extraction_cache e ON e.sha256=p.sha256 AND e.extractor_version=?
           WHERE p.url=? AND p.sha256=? AND p.kind=? AND p.http_status IS NULL""",
        (EXTRACTOR_VERSION, _URLS[doc], _DIGESTS[doc], "trca_minutes" if doc == 10958 else "agency_board"),
    ).fetchone()


def _date(ref):
    return "2024-04-19" if ref == _DON else "2022-05-20"


def _match(doc, contracts, role, ref):
    first, refs = role[doc]
    index = first - 1 + refs.index(ref)
    if index >= len(contracts):
        return None
    c = contracts[index]
    prefix = "RFP No. " if role is _REPORTS and ref == _DON else ""
    if doc == 10725 and role is _COMMITTEES:
        prefix = "RFT No. "
    date = _date(ref) if role is _BOARDS else ("2024-04-05" if ref == _DON else "2022-05-06")
    awards = [(a["supplier_name"], a.get("amount_raw")) for a in c.get("awards", [])]
    if c.get("reference") != prefix + ref or c.get("decision_date") != date or awards != [_AWARDS[ref]]:
        return None
    if role is not _REPORTS:
        return c if not c.get("bids") else None
    bids = [(b["supplier_name"], b.get("amount_raw"), b.get("status")) for b in c.get("bids", [])]
    if ref == _DON:
        if (c.get("title") != "Access Upgrades - Lower Don Trail Phase 4"
                or c.get("posted_date") != "2023-12-11" or c.get("closed_date") != "2024-01-22"
                or c.get("prequalified") != list(_APPLICANTS) or c.get("declared_submissions") != 1
                or bids != [("Metric", "$996,393", "compliant"), ("KAPP", None, "no_bid")]):
            return None
    else:
        expected = [(name, fee, "compliant") for name, fee in _FEES[ref]]
        if doc == 10689:
            expected.append((_CDR, None, "disqualified"))
        if c.get("posted_date") != "2022-02-23" or c.get("closed_date") != "2022-03-30" or bids != expected:
            return None
    return c


def _active(conn, doc, role, ref):
    row = _held(conn, doc)
    return row and row["result_json"] and _match(doc, cached_contracts(row), role, ref)


def _decision(conn, ref):
    doc = 16443 if ref == _DON else 10947
    row = _held(conn, doc)
    if row:
        if row["result_json"] is None or _match(doc, cached_contracts(row), _BOARDS, ref):
            return doc
    elif ref in _LOTS and _held(conn, 10958):
        return 10958
    return None


def _pending(conn, doc):
    return conn.execute(
        """SELECT 1 FROM background_pdf p WHERE p.url=? AND p.kind='agency_board' AND p.http_status IS NULL
           AND NOT EXISTS (SELECT 1 FROM extraction_cache e
                           WHERE e.sha256=p.sha256 AND e.extractor_version=?)""",
        (_URLS[doc], EXTRACTOR_VERSION),
    ).fetchone()


def _previous(conn, doc):
    if not _pending(conn, doc):
        return None
    row = conn.execute(
        """SELECT ? AS url, result_json FROM extraction_cache WHERE sha256=? AND extractor_version=?""",
        (_URLS[doc], _DIGESTS[doc], EXTRACTOR_VERSION),
    ).fetchone()
    return row and cached_contracts(row)


def _known_staff(conn, doc, ref):
    if _active(conn, doc, _REPORTS, ref):
        return True
    prior = _previous(conn, doc)
    return prior and _match(doc, prior, _REPORTS, ref)


def _stored(conn, ref, decision, staff):
    return conn.execute(
        """SELECT 1 FROM agency_award WHERE buyer_id=(SELECT id FROM buyer WHERE slug='trca')
           AND source='trca_board' AND native_ref=? AND supplier_name_raw=? AND award_amount=?
           AND award_date=? AND report_url=? AND staff_report_url IS ?""",
        (ref, *_AWARDS[ref], _date(ref), _URLS[decision], _URLS.get(staff)),
    ).fetchone()


def _owner(conn, ref, decision):
    if not decision:
        return None
    votes = (decision,) if ref == _DON else (10947, 10958)
    for doc in ((16296, 16359) if ref == _DON else (10689, 10725)):
        if _known_staff(conn, doc, ref) and (
                not _pending(conn, doc) or any(_stored(conn, ref, vote, doc) for vote in votes)):
            return doc
    if decision in _BOARDS and _active(conn, decision, _BOARDS, ref):
        return decision
    return None


def _summary(conn):
    return _held(conn, 14222) or _held(conn, 14383)


def _bids(conn, doc, ref, c, contracts):
    primary = 16296 if ref == _DON else 10689
    if doc != primary and _active(conn, primary, _REPORTS, ref):
        c["bids"] = []
        return
    tables = [c]
    if ref == _DON:
        # The RFSQ was unnumbered. Use its standalone source URL for both copies.
        # The only amount printed is a ceiling approved under the subsequent RFP.
        tables.append({
            "reference": _URLS[16296], "title": "RFSQ – " + c["title"],
            "posted_date": "2023-10-20", "closed_date": "2023-11-07",
            "bids": [{"supplier_name": name, "result_stage": "prequalification"} for name in _APPLICANTS],
        })
        c["bids"] = [{"supplier_name": name, "status": status, "result_stage": "RFP"}
                     for name, status in zip(_APPLICANTS, ("no_bid", "compliant", "no_bid"))]
    elif doc == 10725 and _summary(conn):
        # 10725 p. 103 identifies the only disqualification. The annual
        # schedule independently reports one more response per lot (4/2/2/5).
        c["bids"].append({"supplier_name": _CDR, "status": "disqualified"})
    if doc != primary and _pending(conn, primary):
        for item in tables:
            key = ref if item is c else item["reference"]
            retained = set(map(tuple, conn.execute(
                """SELECT bidder_name_raw, bid_price, status FROM agency_bid
                   WHERE buyer_id=(SELECT id FROM buyer WHERE slug='trca')
                     AND source='trca_board' AND native_ref=? AND report_url=?""", (key, _URLS[primary]),
            )))
            item["bids"] = [b for b in item["bids"]
                            if (b["supplier_name"], b.get("amount_raw"), b.get("status")) not in retained]
    contracts.extend(tables[1:])


def _repeated(doc, contracts):
    slot, title, _ = _REPEATS[doc]
    if len(contracts) < slot:
        return None
    c = contracts[slot - 1]
    if (c.get("reference") != (_MIXED if doc == 14383 else None) or c.get("title") != title
            or c.get("bids") or c.get("decision_date") or c.get("award_date")):
        return None
    return c


def _revision_cost(conn, ref):
    # Independent annual schedules and a matching tender table establish
    # that the original cost in a revision is never an additional award.
    return _summary(conn) and any(_known_staff(conn, doc, ref) for doc in (10689, 10725))


def review_contracts(row, contracts, conn):
    """Preserve contract positions while separating applications and final tenders."""
    doc = _SOURCES.get((row["url"], row["sha256"]))
    if not doc or not _held(conn, doc):
        return
    if doc in _REPEATS and (c := _repeated(doc, contracts)):
        for ref, price in _REPEATS[doc][2].items():
            if _owner(conn, ref, _decision(conn, ref)) or (doc != 14383 and _revision_cost(conn, ref)):
                c["awards"] = [a for a in c.get("awards", [])
                               if (a["supplier_name"], a.get("amount_raw")) != (_AWARDS[ref][0], price)]
    for role in (_COMMITTEES, _REPORTS, _BOARDS):
        if doc not in role:
            continue
        for ref in role[doc][1]:
            if not (c := _match(doc, contracts, role, ref)):
                continue
            if role is _REPORTS:
                _bids(conn, doc, ref, c, contracts)
            decision = _decision(conn, ref)
            if role is _COMMITTEES or doc != _owner(conn, ref, decision):
                c["awards"] = []
            elif role is _REPORTS:
                c.update(award_report_url=_URLS[decision], decision_date=_date(ref))


def _withdraw(conn, buyer_id, ref):
    """A missing vote revokes only its own previously published approval."""
    primary, bundle, vote = (16296, 16359, 16443) if ref == _DON else (10689, 10725, 10947)
    if _owner(conn, ref, _decision(conn, ref)) or not any(_known_staff(conn, doc, ref) for doc in (primary, bundle)):
        return
    sources = (_URLS[primary], _URLS[bundle])
    conn.execute(
        """DELETE FROM agency_award WHERE buyer_id=? AND source='trca_board' AND native_ref=?
           AND supplier_name_raw=? AND award_amount=? AND award_date=? AND report_url IN (?,?)
           AND (staff_report_url IS NULL OR staff_report_url IN (?,?))""",
        (buyer_id, ref, *_AWARDS[ref], _date(ref), _URLS[vote], _URLS[10958] if ref in _LOTS else None, *sources),
    )
    conn.execute(
        """UPDATE agency_solicitation AS s SET status=NULL
           WHERE buyer_id=? AND source='trca_board' AND native_ref=? AND status='awarded' AND portal_url IS NULL
             AND EXISTS (SELECT 1 FROM agency_bid b WHERE b.buyer_id=s.buyer_id AND b.native_ref=s.native_ref
                         AND b.source=s.source AND b.report_url IN (?,?))
             AND NOT EXISTS (SELECT 1 FROM agency_award a WHERE a.buyer_id=s.buyer_id AND a.native_ref=s.native_ref)""",
        (buyer_id, ref, *sources),
    )


def _pending_staff(conn, buyer_id, doc, prior):
    """On first upgrade a pending PDF can protect the old shorthand or recommendation."""
    for ref in _REPORTS[doc][1]:
        c = _match(doc, prior, _REPORTS, ref)
        if not c:
            continue
        if ref == _DON:
            fallback = 16359 if doc == 16296 else 16296
            if _active(conn, fallback, _REPORTS, ref):
                for old, name in zip(c["bids"], (_APPLICANTS[1], _APPLICANTS[0])):
                    conn.execute(
                        """DELETE FROM agency_bid AS b WHERE buyer_id=? AND source='trca_board'
                           AND native_ref=? AND report_url=? AND bidder_name_raw=? AND status=?
                           AND bid_price IS ? AND result_stage IS NULL
                           AND EXISTS (SELECT 1 FROM agency_bid x WHERE x.buyer_id=b.buyer_id
                              AND x.native_ref=b.native_ref AND x.source=b.source AND x.report_url=?
                              AND x.bidder_name_raw=? AND x.status=b.status AND x.result_stage='RFP')""",
                        (buyer_id, ref, _URLS[doc], old["supplier_name"], old["status"],
                         old.get("amount_raw"), _URLS[fallback], name),
                    )
        decision = _decision(conn, ref)
        owner = _owner(conn, ref, decision)
        if owner == doc and ref in _LOTS:
            # The protected staff row can outlive one of the two copies of A60/22.
            previous = 10958 if decision == 10947 else 10947
            conn.execute(
                """UPDATE agency_award SET report_url=?
                   WHERE buyer_id=? AND source='trca_board' AND native_ref=? AND report_url=?
                     AND staff_report_url=? AND award_date=? AND supplier_name_raw=? AND award_amount=?""",
                (_URLS[decision], buyer_id, ref, _URLS[previous], _URLS[doc], _date(ref), *_AWARDS[ref]),
            )
        elif owner and owner != doc:
            conn.execute(
                """UPDATE agency_award SET award_date=?, report_url=?, staff_report_url=?
                   WHERE buyer_id=? AND source='trca_board' AND native_ref=? AND report_url=?
                     AND staff_report_url IS NULL AND award_date=? AND supplier_name_raw=? AND award_amount=?""",
                (_date(ref), _URLS[decision], None if owner == decision else _URLS[owner],
                 buyer_id, ref, _URLS[doc], c["decision_date"], *_AWARDS[ref]),
            )
        elif not owner:
            # A protected recommendation cannot itself establish a Board decision.
            conn.execute(
                """DELETE FROM agency_award WHERE buyer_id=? AND source='trca_board'
                   AND native_ref=? AND report_url=? AND staff_report_url IS NULL
                   AND award_date=? AND supplier_name_raw=? AND award_amount=?""",
                (buyer_id, ref, _URLS[doc], c["decision_date"], *_AWARDS[ref]),
            )


def cleanup_solicitations(conn, buyer_id, rows):
    """Retire only the reviewed empty schedule headings with a proven replacement."""
    for doc in _REPORTS:
        if prior := _previous(conn, doc):
            _pending_staff(conn, buyer_id, doc, prior)
    for ref in _AWARDS:
        _withdraw(conn, buyer_id, ref)
    reports = {_SOURCES.get((r["url"], r["sha256"])): r for r in rows}
    for doc, (slot, title, costs) in _REPEATS.items():
        row = reports.get(doc)
        contracts = cached_contracts(row) if row and _held(conn, doc) else _previous(conn, doc)
        if not contracts or not (c := _repeated(doc, contracts)):
            continue
        old_ref = _MIXED.upper() if doc == 14383 else f"{_URLS[doc]}#{slot}"
        for ref, price in costs.items():
            old = (_AWARDS[ref][0], price)
            if old not in [(a["supplier_name"], a.get("amount_raw")) for a in c.get("awards", [])]:
                continue
            decision = _decision(conn, ref)
            owner = _owner(conn, ref, decision)
            replaced = owner and _stored(conn, ref, decision, None if owner == decision else owner)
            if not (replaced or (doc != 14383 and _revision_cost(conn, ref))):
                continue
            if not row:
                conn.execute(
                    """DELETE FROM agency_award WHERE buyer_id=? AND source='trca_board' AND native_ref=?
                       AND report_url=? AND staff_report_url IS NULL AND award_date IS NULL
                       AND supplier_name_raw=? AND award_amount=?""",
                    (buyer_id, old_ref, _URLS[doc], *old),
                )
            if doc != 14383:
                retire_empty_alias(conn, buyer_id, "trca_board", old_ref, title)
