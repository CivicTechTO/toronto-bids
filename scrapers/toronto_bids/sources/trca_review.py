"""Reviewed TRCA decisions from signed eSCRIBE minutes and the historical minute books."""

from dataclasses import replace
from functools import cache, partial
from importlib import resources
from pathlib import Path
import re
import tomllib

from toronto_bids.extract import EXTRACTOR_VERSION, cached_contracts
from toronto_bids.linking.agency_portal import reviewed_links
from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import trca_aliases, trca_historical_decisions, trca_office, trca_tenders
from toronto_bids.sources.reviewed import import_agency_rows, missing_rows, retire_empty_alias, verify_pdf

_SOURCE = "trca_history"
_ESCRIBE = "https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId="

_ROSTER_DATA = tomllib.loads(resources.files("toronto_bids.data").joinpath("trca_rosters.toml").read_text("utf-8"))
_DOCUMENTS = _ROSTER_DATA["documents"]
_ROSTERS = [*_ROSTER_DATA["rosters"], _ROSTER_DATA["workwear"], _ROSTER_DATA["brock"]]
_VEHICLES = _ROSTER_DATA["vehicles"]
_ROSTER_DOCS = {((_ESCRIBE + number).casefold(), sha): int(number) for number, sha in _DOCUMENTS.items()}

_MINUTES = {
    15010: ("2023-09-22", "5b97b91c7664161f0ca353b4a944ead5f7688bb96bcd198f1aaa686be2022ef6"),
    18035: ("2024-10-25", "8527db5faa16dfe8bccfe1675dddae740bfbcddadaf2917bbdc8c79ff1a7379e"),
    21107: ("2026-11-06", "d26dd915527def2105b6f8ea8f10986bd8271723a0d3b02f6161aca76338f03d"),
}
_SHORELINE_SHA = "bc9814257f9f749cfb9c7b5f7e1e3a37151c4bb268f087cb95c7eb7833ee82eb"

# Staff report digest -> document number, reference, signed minutes, supplier decisions.
# A166/26 extends the equipment roster in trca_decisions without new awards.
_REPORTS = {
    "d5b254684020c9b20d5e9f275ace0b6764d245c2b517837bad08287acd1793af": (
        14829, "10038949", 15010, [("Lyncon Construction Inc.", "$288,195")],  # A158/23
    ),
    "94d837d05e06c7d5c83634506944f51b9b32f3d0a97a06ae8c6a03233cbfa75d": (
        17926, "10041810", 18035, [("Hohol Enterprises One Limited", "$301,617.00")],  # A142/24
    ),
    "91ed8f0c021b268fa78b5710364d52757a04a9d533ff091ff5d76214160160c2": (
        21037, "10009966", 21107, [("Stantec", "$368,215.98")],  # A159/26, change only
    ),
    "370007633a3cee37c6551a3a6db15c3e35a09e4efb5c382b269b20a637ac3081": (
        21044, "10045642", 21107, [("Doane Grant Thornton LLP", "$171,595")],  # A165/26 ceiling
    ),
    "2b414f743a078d9b20b1b57018d603604669aac6b7ccb8b94523eac63b7dda3c": (
        21030, "10042420", 21107, [],  # A166/26
    ),
    "8e123370af86f6a97b90b30ad0ae03d6fc8c432f7bc0d7fc1f6a1d0b3ffe7632": (
        21060, "10044924", 21107, [("Dynex Construction Inc.", "$1,118,988.00")],  # A167/26
    ),
    "5dd0510d4611b1f2fe9957eada35cc8c6a14a5c71cdd139cbdf22d006fd6ed0f": (
        21063, "10045110", 21107, [("614128 Ontario Ltd. o/a Trisan Construction", "$761,536.00")],  # A168/26
    ),
}

# Each pair is the Executive Committee minutes alone and bundled with staff reports.
_COMMITTEE = {
    "7a05ac35ea83039920cfbe9ab2fccf7b4094fdeb30124a46d438cb3d9e52a5f2": (14950, "10038949"),
    "6edd5ddb60607470644cc6fef665b7b3df48ea8542b2dcd1b4f9154954649f71": (14951, "10038949"),
    "e95b31a9a0a39ca798a1f016ae9fc9ea9b781d7d5604bb2b349b9986e2e443af": (15681, "10039863"),
    "e3a0d91af5ec2080c1c9b8e03d2f2c023bb5ffaf8a3f0767e048474ebf62be59": (15682, "10039863"),
    "9b48e92210e8644993153c42c6de2a8b8c688fb0d3fb811564c528af2a38f87f": (17968, "10041810"),
    "22c66e7ec3dc55507c50f2a013ef456c8c5120ca7f1ebca9d35420b01f0d48b3": (17969, "10041810"),
}


@cache
def _reviewed_titles():
    data = resources.files("toronto_bids.data").joinpath("trca_unlinked_titles.toml")
    held = tomllib.loads(data.read_text(encoding="utf-8"))["titles"]
    for row in held:
        if row.get("missing_date", False) == ("closing_date" in row):
            raise ValueError(f"Check the closing date for TRCA {row['native_ref']}")
    links = reviewed_links("trca_board") + held
    if len(links) != len({r["native_ref"] for r in links}):
        raise ValueError("Duplicate TRCA title or notice review")
    return {r["native_ref"]: r for r in links if "stale_title" in r or "lot_title" in r}


def _for_reference(contracts, ref):
    for contract in contracts:
        try:
            if normalize_agency_reference("trca", contract.get("reference")) == ref:
                yield contract
        except ValueError:
            continue


def _pending_staff(conn, url):
    """Only facts under this exact URL survive a pending staff extraction."""
    return conn.execute(
        """SELECT b.id, bp.url FROM buyer b CROSS JOIN background_pdf bp
           WHERE b.slug='trca' AND bp.kind='agency_board' AND bp.url=? COLLATE NOCASE
             AND NOT EXISTS (SELECT 1 FROM extraction_cache
                             WHERE sha256=bp.sha256 AND extractor_version=?)""",
        (url, EXTRACTOR_VERSION),
    ).fetchone()


def _retained_awards(conn, ref, staff, minutes, date):
    """Identify individual approvals already paired with these signed minutes."""
    pending = _pending_staff(conn, _ESCRIBE + str(staff))
    if not pending:
        return set()
    buyer, url = pending
    return set(map(tuple, conn.execute(
        """SELECT supplier_name_raw, award_amount FROM agency_award
           WHERE buyer_id=? AND source='trca_board' AND native_ref=? AND staff_report_url=?
             AND report_url=? COLLATE NOCASE AND award_date IS ? AND value_confidential=0""",
        (buyer, ref, url, _ESCRIBE + str(minutes), date),
    )))


def _omit_retained_bids(conn, ref, contract, staff_url):
    pending = _pending_staff(conn, staff_url)
    if not pending:
        return
    buyer, url = pending
    # Bundled and standalone copies differ by a final period on Lyncon or Dilisado.
    retained = {(name.rstrip("."), price) for name, price in conn.execute(
        """SELECT bidder_name_raw, bid_price FROM agency_bid
           WHERE buyer_id=? AND source='trca_board' AND native_ref=? AND report_url=?""",
        (buyer, ref, url),
    )}
    contract["bids"] = [b for b in contract["bids"]
                        if (b["supplier_name"].rstrip("."), b.get("amount_raw")) not in retained]


def _review_repeated_bids(conn, ref, contract):
    """Prefer the standalone submissions still available in this rebuild."""
    link = _reviewed_titles()[ref]
    report = conn.execute(
        """SELECT bp.url, ec.result_json FROM background_pdf bp
           JOIN extraction_cache ec ON ec.sha256=bp.sha256
           WHERE bp.kind='agency_board' AND bp.url=? AND bp.sha256=? AND ec.extractor_version=?""",
        (link["report_url"], link["sha256"], EXTRACTOR_VERSION),
    ).fetchone()
    if not report:
        _omit_retained_bids(conn, ref, contract, link["report_url"])
        return

    def submissions(c):
        # Bundled and standalone copies differ by a final period on Lyncon or Dilisado.
        return [(b["supplier_name"].rstrip("."), b.get("amount_raw")) for b in c.get("bids", [])]

    if any(submissions(c) == submissions(contract) for c in _for_reference(cached_contracts(report), ref)):
        contract["bids"] = []


def _held_decision(conn, minutes, digest):
    return conn.execute(
        "SELECT url FROM background_pdf WHERE url=? COLLATE NOCASE AND sha256=? "
        "AND kind IN ('agency_board', 'trca_minutes') AND http_status IS NULL",
        (_ESCRIBE + str(minutes), digest),
    ).fetchone()


_SHORELINE_LOTS = {"10044455-A": ("MRC Building Stone Co. Ltd.", "$1,479,828"),
                   "10044455-B": ("J.C. Rock Ltd.", "$1,973,977")}


def _shoreline_lots(conn, contracts):
    # A71/26 awards one amount for armourstone and a different amount for
    # pebbles. A space in J.C. Rock's name previously caused a third award.
    if len(contracts) != 2 or {c.get("reference") for c in contracts} != _SHORELINE_LOTS.keys():
        raise RuntimeError("Reviewed TRCA lots changed for 10044455")
    minutes = _held_decision(conn, 20458, _DOCUMENTS["20458"])
    for contract in contracts:
        name, price = _SHORELINE_LOTS[contract["reference"]]
        claims = contract.get("awards", [])
        if (len(claims) != 1 or claims[0].get("amount_raw") != price
                or claims[0]["supplier_name"] not in (name, name.replace("J.C. Rock", "J.C.Rock"))):
            raise RuntimeError("Reviewed TRCA lot award changed for 10044455")
        contract["awards"] = []
        if minutes:
            contract.update(award_report_url=minutes["url"], decision_date="2026-05-22",
                            awards=[{"supplier_name": name, "amount_raw": price, "lot": contract["reference"]}])


def _review_ranking(contract, roster):
    # Brock South's tipping fees are revenue to TRCA. The proposal table
    # gives a rank for each named firm but no submitted prices.
    bids = contract.get("bids", [])
    expected = [(name, i, "compliant") for i, name in enumerate(roster["ranking"], 1)]
    if (contract.get("declared_submissions") != 6 or contract.get("declared_compliant") != 3
            or [(b.get("supplier_name"), b.get("rank"), b.get("status")) for b in bids] != expected
            or bids[0].get("amount_raw") not in (None, *roster["ceilings"])
            or any(b.get("amount_raw") is not None for b in bids[1:])):
        raise RuntimeError(f"Reviewed TRCA rankings changed for {roster['reference']}")
    contract["title"] = roster["title"]
    for bid in bids:
        bid.update(amount_raw=None, amount_basis=None, result_stage="Ranked proposals meeting RFP requirements")


def _review_rosters(conn, doc, contracts):
    """Keep one supplier list per decision. Allocate only an explicit single-supplier price."""
    vehicle = _VEHICLES["reports"].get(str(doc))
    if vehicle:
        # B132/19 permits use of an Ontario arrangement. Ontario selected the
        # listed vendors. The motion makes no purchase from any one of them.
        if (len(contracts) != 1 or contracts[0].get("bids")
                or any(contracts[0].get(k) != v for k, v in vehicle.items())
                or sorted(a["supplier_name"] for a in contracts[0].get("awards", [])) != sorted(_VEHICLES["names"])
                or any(a.get("amount_raw") is not None for a in contracts[0]["awards"])):
            raise RuntimeError(f"Reviewed provincial vehicle arrangement changed in TRCA report {doc}")
        contracts[0]["awards"] = []
        return
    for roster in _ROSTERS:
        ref, report, minutes = roster["reference"], roster["report"], roster["minutes"]
        if doc not in (report, minutes, *roster.get("additional", [])):
            continue
        if doc == minutes and roster.get("unnamed"):
            continue
        if doc == minutes and "index" in roster:
            # Several motions omit the call number. Keep the slot so all subsequent
            # unnumbered contracts retain their URL-based identities.
            index = roster["index"] - 1
            if (index >= len(contracts) or contracts[index].get("reference") != roster.get("minutes_reference")
                    or contracts[index].get("bids")
                    or contracts[index].get("title") != roster["minutes_title"]):
                raise RuntimeError(f"Reviewed TRCA minutes item changed for {ref}")
            matches = [contracts[index]]
        elif doc == report and "raw_reference" in roster:
            # The solicitation and the recommended contract may have different
            # numbers. Resolve only this exact notice, never alias both numbers.
            matches = [c for c in contracts if c.get("reference") == roster["raw_reference"]
                       and c.get("title") == roster["title"] and c.get("posted_date") == roster["posted"]
                       and c.get("closed_date") == roster["closed"]]
        else:
            matches = list(_for_reference(contracts, ref))
        if len(matches) != 1:
            raise RuntimeError(f"Reviewed TRCA roster changed for {ref}")
        contract = matches[0]
        claims = contract.get("awards", [])
        names = sorted(a["supplier_name"].casefold().rstrip(".") for a in claims)
        amount = roster.get("approved_amount")
        if (names != sorted(n.casefold().rstrip(".") for n in roster["names"])
                or any(a.get("amount_raw") not in (None, *roster["ceilings"]) for a in claims)
                or (amount and (len(claims) != 1 or claims[0].get("amount_raw") != amount))):
            raise RuntimeError(f"Reviewed TRCA roster suppliers or pricing changed for {ref}")
        if doc == report and "raw_reference" in roster:
            contract["reference"] = ref
        if "ranking" in roster:
            _review_ranking(contract, roster)
        contract["awards"] = []
        if roster.get("unnamed"):
            continue
        suppliers = roster["names"]
        if doc == minutes:
            # A partial archive may have only the carried motion. Retain its
            # named suppliers under the printed or URL-based reference.
            if conn.execute(
                """SELECT 1 FROM background_pdf bp JOIN extraction_cache ec ON ec.sha256=bp.sha256
                   WHERE bp.url=? COLLATE NOCASE AND bp.sha256=? AND bp.kind='agency_board'
                   AND ec.extractor_version=?""",
                (_ESCRIBE + str(report), _DOCUMENTS[str(report)], EXTRACTOR_VERSION),
            ).fetchone():
                if "ranking" in roster:
                    contract["bids"] = []
                continue
            if "index" in roster:
                retained = _retained_awards(conn, ref, report, minutes, roster.get("date"))
                suppliers = [name for name in suppliers if (name, amount) not in retained]
                if len(suppliers) < len(roster["names"]):
                    # A partial prior extraction may still need named suppliers
                    # from the motion. Keep those additions with the same call.
                    contract["reference"] = ref
        elif doc == report:
            held = _held_decision(conn, minutes, _DOCUMENTS[str(minutes)])
            if not held:
                continue
            contract["award_report_url"] = held["url"]
        else:
            continue  # Repeated reports, committee recommendations and later extensions.
        contract.update(decision_date=roster.get("date"), award_date=None,
                        awards=[{"supplier_name": name, "amount_raw": amount} for name in suppliers])


def review_contracts(row, contracts, conn, *, decisions=None):
    """Replace only reviewed recommendations in memory. Bids still cite the staff report."""
    if decisions:
        decisions.apply(row, contracts)
    trca_office.review_contracts(row, contracts, conn)
    trca_historical_decisions.review_contracts(row, contracts, conn, _minute_books)
    trca_aliases.review_contracts(row, contracts, conn)
    trca_tenders.review_contracts(row, contracts, conn)
    if (row["url"] == _ESCRIBE + "5714"
            and row["sha256"] == "b26b84c2c831e5246521c3e7a8953d69cecc8fe754413da0d7f2d53fe9dc226f"):
        # A40/20 records one unsuccessful submission in each of two EOIs.
        # Neither the unnamed company nor a price was published.
        from toronto_bids.extract import UNNAMED_BIDDER

        descriptions = {"2019-09-27": "not stated", "2020-02-19": "same vendor that submitted the first time"}
        for contract in contracts:
            bids = contract.get("bids", [])
            if (contract.get("title") == "Exclusive license to operate Black Creek Historic Brewery"
                    and contract.get("closed_date") in descriptions and contract.get("declared_submissions") == 1
                    and len(bids) == 1 and bids[0].get("supplier_name") == descriptions[contract["closed_date"]]):
                bids[0]["supplier_name"] = UNNAMED_BIDDER
        return contracts
    if (row["url"].casefold() == (_ESCRIBE + "20472").casefold()
            and row["sha256"] == _SHORELINE_SHA):
        _shoreline_lots(conn, contracts)
        return contracts
    if row["url"] == _ESCRIBE + "20458" and row["sha256"] == _DOCUMENTS["20458"]:
        for contract in _for_reference(contracts, "10044455"):
            lot = (contract.get("reference") or "").removeprefix("Contract #")
            claims = contract.get("awards", [])
            if (lot not in _SHORELINE_LOTS or len(claims) != 1
                    or (claims[0]["supplier_name"], claims[0].get("amount_raw")) != _SHORELINE_LOTS[lot]):
                raise RuntimeError("Reviewed TRCA minutes changed for 10044455")
            claims[0]["lot"] = lot
    roster_doc = _ROSTER_DOCS.get((row["url"].casefold(), row["sha256"]))
    if roster_doc:
        _review_rosters(conn, roster_doc, contracts)
    committee = _COMMITTEE.get(row["sha256"])
    if committee:
        doc, ref = committee
        if row["url"] == _ESCRIBE + str(doc):
            for contract in _for_reference(contracts, ref):
                contract["awards"] = []  # Recommendation only. The Board voted later.
                if contract.get("bids"):
                    _review_repeated_bids(conn, ref, contract)
        return contracts
    if row["url"] == _ESCRIBE + "18035" and row["sha256"] == _MINUTES[18035][1]:
        # A142/24 gives the approved ceiling. The five submissions are in report 17926.
        for contract in _for_reference(contracts, "10041810"):
            bids = contract.get("bids", [])
            if (len(bids) == 1 and bids[0].get("supplier_name") == "Hohol Enterprises One Limited"
                    and bids[0].get("amount_raw") == "$301,617.00"):
                contract["bids"] = []
        return contracts
    report = _REPORTS.get(row["sha256"])
    if not report:
        return contracts
    doc, ref, minutes, decisions = report
    if row["url"].casefold() != (_ESCRIBE + str(doc)).casefold():
        return contracts
    date, digest = _MINUTES[minutes]
    held = _held_decision(conn, minutes, digest)
    for contract in _for_reference(contracts, ref):
        # A missing or changed minutes file cannot support a supplier award.
        contract["awards"] = []
        if held:
            contract["award_report_url"] = held["url"]
            contract["decision_date"] = date
            contract["awards"] = [
                {"supplier_name": name, "amount_raw": amount} for name, amount in decisions
            ]
    return contracts


def _retire_unconfirmed_awards(conn, buyer_id, ref, minutes, digest):
    # In a small archive this can be the only previously approved award.
    # An empty rebuild otherwise leaves the old minutes attribution behind.
    conn.execute(
        """DELETE FROM agency_award WHERE buyer_id=? AND source='trca_board' AND native_ref=?
           AND report_url=? COLLATE NOCASE AND NOT EXISTS (
               SELECT 1 FROM background_pdf WHERE url=agency_award.report_url COLLATE NOCASE
               AND sha256=? AND kind IN ('agency_board', 'trca_minutes') AND http_status IS NULL
           )""",
        (buyer_id, ref, _ESCRIBE + str(minutes), digest),
    )
    conn.execute(
        """UPDATE agency_solicitation AS s SET status=NULL
           WHERE buyer_id=? AND source='trca_board' AND native_ref=? AND status='awarded'
           AND NOT EXISTS (SELECT 1 FROM agency_award a
                           WHERE a.buyer_id=s.buyer_id AND a.native_ref=s.native_ref)""",
        (buyer_id, ref),
    )


def cleanup_solicitations(conn, buyer_id, *, solicitations, rows, decisions=None):
    """Correct stale titles and approval status left by the fill-only upsert."""
    if decisions:
        decisions.cleanup(conn, buyer_id)
    trca_office.cleanup_solicitations(conn, buyer_id, rows)
    trca_historical_decisions.cleanup_solicitations(conn, buyer_id, rows)
    trca_aliases.cleanup_solicitations(conn, buyer_id, rows)
    trca_tenders.cleanup_solicitations(conn, buyer_id, rows)
    reports = {(row["sha256"], row["url"].casefold()): row for row in rows}
    if (_SHORELINE_SHA, (_ESCRIBE + "20472").casefold()) in reports:
        _retire_unconfirmed_awards(conn, buyer_id, "10044455", 20458, _DOCUMENTS["20458"])
    reviewed = {doc: row for (sha, url), row in reports.items() if (doc := _ROSTER_DOCS.get((url, sha)))}
    for alias in _ROSTER_DATA["aliases"]:
        if alias["document"] in reviewed:
            retire_empty_alias(conn, buyer_id, "trca_board", alias["reference"], alias["title"])
    for doc, vehicle in _VEHICLES["reports"].items():
        if int(doc) in reviewed:
            for key in (vehicle["reference"], reviewed[int(doc)]["url"]):
                retire_empty_alias(conn, buyer_id, "trca_board", key, vehicle["title"])
    for roster in _ROSTERS:
        ref, staff, minutes = roster["reference"], roster["report"], roster["minutes"]
        if "stale_title" in roster and (staff in reviewed or minutes in reviewed):
            conn.execute(
                """UPDATE agency_solicitation SET title=? WHERE buyer_id=? AND source='trca_board'
                   AND native_ref=? AND title=? AND posted_date=? AND closing_date IS NULL AND portal_url IS NULL""",
                (roster["title"], buyer_id, ref, roster["stale_title"], roster["posted"]),
            )
        if staff not in reviewed:
            continue
        _retire_unconfirmed_awards(conn, buyer_id, ref, minutes, _DOCUMENTS[str(minutes)])
        if "raw_reference" in roster:
            retire_empty_alias(conn, buyer_id, "trca_board", roster["raw_reference"], roster["title"])
            retire_empty_alias(conn, buyer_id, "trca_board", reviewed[staff]["url"], roster["title"],
                               roster["posted"], roster["closed"])
        motion = reviewed.get(minutes)
        if motion and "index" in roster:
            old = normalize_agency_reference("trca", roster.get("minutes_reference"))
            old = old or motion["url"] + "#" + str(roster["index"])
            retire_empty_alias(conn, buyer_id, "trca_board", old, roster["minutes_title"])
    for link in _reviewed_titles().values():
        previous = link.get("stale_title") or link.get("lot_title")
        alternate = link.get("alternate_title") if "portal_url" not in link else None
        closing = link.get("closing_date")
        row = reports.get((link["sha256"], link["report_url"].casefold()))
        if not row or row["url"] != link["report_url"]:
            continue
        # The agenda heading may be unrelated, or a first lot may have supplied
        # the entire tender's title. Only replace the specific reviewed value.
        contracts = _for_reference(cached_contracts(row), link["native_ref"])
        if any(c.get("title") == link.get("lot_title", link["title"])
               and c.get("closed_date") == closing and (c.get("bids") or c.get("awards"))
               for c in contracts):
            conn.execute(
                """UPDATE agency_solicitation SET title=? WHERE buyer_id=? AND source='trca_board'
                   AND native_ref=? AND closing_date IS ? AND title IN (?, ?)
                   AND (portal_url IS NULL OR portal_url=?)""",
                (link["title"], buyer_id, link["native_ref"], closing, previous, alternate, link.get("portal_url")),
            )
    for sha, (doc, ref, minutes, decisions) in _REPORTS.items():
        if not decisions or (sha, (_ESCRIBE + str(doc)).casefold()) not in reports:
            continue
        _retire_unconfirmed_awards(conn, buyer_id, ref, minutes, _MINUTES[minutes][1])
    title = "Highland Creek Markham Branch (Corporate Drive) Flood Remediation Class Environmental Assessment"
    if any(s.native_ref == "10009966" and s.title == title for s in solicitations):
        conn.execute(
            "UPDATE agency_solicitation SET title=? WHERE buyer_id=? AND source='trca_board' "
            "AND native_ref='10009966' AND title=?",
            (title, buyer_id, "TRCA INVESTMENT MANAGEMENT STRATEGY Proposed updates to align with partner municipalities"),
        )


def _minute_books(filename="trca_history.toml"):
    resource = resources.files("toronto_bids.data").joinpath(filename)
    return tomllib.loads(resource.read_text(encoding="utf-8"))


def _url(doc):
    return f"https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid={doc}&dbid=0"


def _new_documents(conn, directory, documents):
    for doc, entry in documents.items():
        sha = entry["sha256"]
        path = directory / (sha + ".pdf")
        verify_pdf(path, sha)
        prior = conn.execute(
            "SELECT kind, sha256, http_status FROM background_pdf WHERE url=?", (_url(doc),)
        ).fetchone()
        if prior:
            if tuple(prior) != (_SOURCE, sha, None):
                raise ValueError(f"Conflicting archive record for TRCA minute book {doc}")
            continue
        yield BackgroundPdf(_url(doc), kind=_SOURCE, sha256=sha, local_path=str(path))


def _history_rows(buyer_id, data):
    def report_url(doc):
        if doc not in data["documents"]:
            raise ValueError(f"Undeclared TRCA minute book {doc}")
        return _url(doc)

    solicitations, bids, awards = [], [], []
    for ref, item in data["items"].items():
        doc = item["document"]
        if "award" in item:
            name, amount = item["award"]
            decisions = [{"name": name, "amount": amount, "lot": None}]
        elif "lot_awards" in item:
            decisions = item["lot_awards"]
        else:
            decisions = [{"name": name, "lot": None} for name in item.get("roster", [])]
        solicitations.append(AgencySolicitation(
            buyer_id, ref, title=item["title"], status="awarded" if decisions else None,
            posted_date=item.get("posted"), closing_date=item.get("closed"), source=_SOURCE,
        ))
        default_doc = item.get("award_document", doc)
        for decision in decisions:
            award_doc = decision.get("document", default_doc)
            url = report_url(award_doc)
            # A later resolution can replace just one phase. It cannot inherit
            # the date of the first vote from a different minute book.
            timing = item if award_doc == default_doc else {}
            date = decision.get("date", timing.get("date"))
            if decision.get("award_date_unreported"):
                date = None
            elif not date and not timing.get("award_date_unreported"):
                date = data["documents"][award_doc]["date"]
            awards.append(AgencyAward(
                buyer_id, ref, decision["name"], decision.get("amount"), award_date=date, lot=decision.get("lot"),
                report_url=url, source=_SOURCE,
            ))
        if change := item.get("change"):
            awards.append(AgencyAward(
                buyer_id, ref, change.get("name") or item["award"][0], change.get("amount"),
                award_date=None if change.get("award_date_unreported") else change["date"], lot=change["lot"],
                report_url=report_url(doc), source=_SOURCE,
            ))
        # Some opening prices include HST alongside reviewed pre-tax prices.
        basis = None if item.get("hst_unspecified") else "excluding"
        for bid in item.get("bids", []):
            bids.append(AgencyBid(
                buyer_id, ref, bid["name"], bid.get("amount"), source=_SOURCE,
                hst_basis=bid.get("hst_basis", basis) if "amount" in bid else None,
                price_header=bid.get("header", item["header"]),
                result_stage=bid.get("stage", item.get("stage", "Tender submissions")),
                status=bid.get("status", "not_stated"), lot=bid.get("lot"),
                report_url=report_url(bid.get("document", item.get("bid_document", doc))),
            ))
    return {"agency_solicitation": solicitations, "agency_bid": bids, "agency_award": awards}


def import_history(conn, data_dir):
    """Read the separately published 2018 meetings."""
    return _import_history(conn, data_dir, _minute_books())


# A collection is available only when the reviewed year is packaged. The
# original 2018 collection uses its unnumbered filename and CLI command.
def _history_years():
    for path in resources.files("toronto_bids.data").iterdir():
        match = re.fullmatch(r"trca_history_([0-9]{4})\.toml", path.name)
        if match and path.is_file():
            yield int(match[1])


HISTORY_YEARS = tuple(sorted(_history_years(), reverse=True))


def import_year(conn, data_dir, *, year):
    """Load just one year's books and apply any cross-year reconciliation."""
    if year not in HISTORY_YEARS:
        raise ValueError(f"No reviewed TRCA minute books for {year}")
    if year <= 2012:
        return _import_books(conn, data_dir, [year])
    data = _minute_books(f"trca_history_{year}.toml")
    reconcile = None
    if year == 2017:
        reconcile = trca_office.reconcile_import
    elif year == 2013:
        reconcile = partial(_reconcile_2013, data["documents"])
    return _import_history(conn, data_dir, data, reconcile=reconcile)


def import_minute_books(conn, data_dir):
    """Verify the 30 independent collections together before adding any rows."""
    return _import_books(conn, data_dir, range(1983, 2013))


def _import_books(conn, data_dir, years):
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='trca'").fetchone()
    if not buyer:
        raise ValueError("The TRCA buyer is missing")
    directory = Path(data_dir) / "agencies" / _SOURCE
    documents = {}
    groups = {"agency_solicitation": [], "agency_bid": [], "agency_award": []}
    for year in years:
        data = _minute_books(f"trca_history_{year}.toml")
        for doc, entry in data["documents"].items():
            if documents.setdefault(doc, entry) != entry:
                raise ValueError(f"Conflicting TRCA minute book {doc} in {year}")
        # Resolve references inside the year that cites them. Overlapping
        # documents are normal, but a year must declare all of its own sources.
        for table, rows in _history_rows(buyer[0], data).items():
            groups[table].extend(rows)
    return import_agency_rows(
        conn, buyer[0], _new_documents(conn, directory, documents), groups,
        lambda ref: normalize_agency_reference("trca", ref),
    )


def _reconcile_2013(documents, conn, buyer, groups):
    def held(doc):
        return conn.execute("""
            SELECT 1 FROM background_pdf WHERE kind=? AND url=? AND sha256=? AND http_status IS NULL
        """, (_SOURCE, _url(doc), documents[str(doc)]["sha256"])).fetchone()

    _port_union_2013(conn, buyer, groups, held)
    _loader_rate_2013(conn, buyer, groups, held)


def _loader_rate_2013(conn, buyer, groups, held):
    """The opening expressly says No Bid for one loader despite B6/13's printed zero."""
    ref = "RSD13-01"
    where, params = "buyer_id=? AND native_ref=?", (buyer, ref)
    old = AgencyBid(
        buyer, ref, "TMI Contracting", "$0.00", report_url=_url(1025737), source=_SOURCE,
        hst_basis="excluding", price_header="Hourly rates (excluding HST)", status="not_stated",
        result_stage="Tender submissions", lot="Front end loader crawler mounted, 13,500 KG",
    )
    found = conn.execute(f"""
        SELECT id FROM agency_bid WHERE {where} AND bidder_name_raw=? AND bid_price=? AND lot=?
    """, (*params, old.bidder_name_raw, old.bid_price, old.lot)).fetchone()
    if not found:
        return
    prior = {table: [r for r in rows if r.native_ref == ref] for table, rows in groups.items()}
    prior["agency_bid"].append(old)
    if (not held(1025737) or not held(1026074)
            or any(missing_rows(conn, table, rows, where, params) for table, rows in prior.items())):
        raise ValueError(f"Conflicting reviewed reference {ref} in 2013 TRCA minutes")
    conn.execute("DELETE FROM agency_bid WHERE id=?", (found[0],))


def _port_union_2013(conn, buyer, groups, held):
    """Upgrade the release's six Port Union openings in place when adding the approval."""
    ref = "RSD13-096"
    where, params = "buyer_id=? AND native_ref=?", (buyer, ref)
    if not conn.execute(f"SELECT 1 FROM agency_solicitation WHERE {where} AND status IS NULL", params).fetchone():
        return
    # The old transcription prefixed each price with a dollar sign and used the
    # default submission stage. T p. 18 prints the numbers without the prefix.
    call, = (s for s in groups["agency_solicitation"] if s.native_ref == ref)
    previous = [replace(b, bid_price="$" + b.bid_price, result_stage="Tender submissions")
                for b in groups["agency_bid"] if b.native_ref == ref]
    if (not held(1046313) or len(previous) != 6
            or missing_rows(conn, "agency_solicitation", [replace(call, status=None)], where, params)
            or missing_rows(conn, "agency_bid", previous, where, params)
            or conn.execute(f"SELECT 1 FROM agency_award WHERE {where}", params).fetchone()):
        raise ValueError(f"Conflicting reviewed reference {ref} in 2013 TRCA minutes")
    conn.execute(f"UPDATE agency_solicitation SET status='awarded' WHERE {where}", params)
    conn.execute(f"UPDATE agency_bid SET bid_price=substr(bid_price, 2), result_stage='Tender opening' "
                 f"WHERE {where}", params)


def _locust_hill(conn, buyer, groups):
    """B133/16 supplies the opening table. A17/17 separately approves the award."""
    ref = "10003342"
    calls = groups["agency_solicitation"]
    current = next((s for s in calls if s.native_ref == ref), None)
    if not current:
        return
    # Only accept an already imported counterpart. Never supply its facts
    # from an unrequested collection or equate the two printed BRC names.
    if current.status == "awarded":
        year, other, own = 2016, "agency_bid", "agency_award"
    else:
        year, other, own = 2017, "agency_award", "agency_bid"
    where = "buyer_id=? AND native_ref=?"
    if not conn.execute(f"SELECT 1 FROM {other} WHERE {where}", (buyer, ref)).fetchone():
        return
    peer = _minute_books(f"trca_history_{year}.toml")
    item = peer["items"][ref]
    doc = item["document"]
    held = conn.execute("""
        SELECT 1 FROM background_pdf WHERE kind=? AND url=? AND sha256=? AND http_status IS NULL
    """, (_SOURCE, _url(doc), peer["documents"][doc]["sha256"])).fetchone()
    expected = _history_rows(buyer, {"documents": peer["documents"], "items": {ref: item}})
    prior, = expected["agency_solicitation"]
    if not held or current.title != prior.title or missing_rows(conn, other, expected[other], where, (buyer, ref)):
        raise ValueError(f"Conflicting reviewed reference {ref} in {year} TRCA minutes")
    groups[other].extend(expected[other])
    combined = replace(current, status="awarded", posted_date=current.posted_date or prior.posted_date)
    calls[calls.index(current)] = combined
    # Upgrade only a complete standalone import. A drifted combined row must
    # still fail the normal conflict check, even if one field has become NULL.
    conn.execute(f"""
        UPDATE agency_solicitation SET posted_date=?, status='awarded'
        WHERE buyer_id=? AND native_ref=? AND source=? AND title=?
          AND posted_date IS ? AND status IS ? AND closing_date IS NULL AND portal_url IS NULL
          AND NOT EXISTS (SELECT 1 FROM {own} WHERE {where})
    """, (combined.posted_date, buyer, ref, _SOURCE, prior.title,
          prior.posted_date, prior.status, buyer, ref))


def _import_history(conn, data_dir, data, *, reconcile=None):
    """Verify every PDF and conflicting reference before writing. Caller owns the transaction."""
    from toronto_bids.sources import trca_costs

    buyer = conn.execute("SELECT id FROM buyer WHERE slug='trca'").fetchone()
    if not buyer:
        raise ValueError("The TRCA buyer is missing")
    directory = Path(data_dir) / "agencies" / _SOURCE
    documents = _new_documents(conn, directory, data["documents"])
    groups = _history_rows(buyer[0], data)
    # A conflict must also roll back any reviewed migration. Keep the caller's
    # transaction open even if we had to start it before creating the savepoint.
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT trca_history")
    try:
        _locust_hill(conn, buyer[0], groups)
        if reconcile:
            reconcile(conn, buyer[0], groups)
        trca_historical_decisions.reconcile_import(conn, buyer[0], groups)
        counts = import_agency_rows(
            conn, buyer[0], documents, groups, lambda ref: normalize_agency_reference("trca", ref),
        )
        trca_costs.reconcile_import(conn, buyer[0])
        return counts
    except Exception:
        conn.execute("ROLLBACK TO trca_history")
        raise
    finally:
        conn.execute("RELEASE trca_history")
