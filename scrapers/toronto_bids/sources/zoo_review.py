"""Reconcile reviewed Zoo Board decisions, bid schedules and subsequent updates."""

from decimal import Decimal
from importlib import resources
import tomllib

from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.models import AgencySolicitation
from toronto_bids.sources import zoo_history
from toronto_bids.sources.reviewed import remove_orphan, retire_empty_meetings


def _url(key):
    year, number = key.split("/")
    return f"https://www.toronto.ca/legdocs/mmis/{year}/zb/bgrd/backgroundfile-{number}.pdf"


_DOCUMENTS = tomllib.loads(
    resources.files("toronto_bids.data").joinpath("zoo_review.toml").read_text(encoding="utf-8")
)
_KEYS = {(_url(key), doc["sha256"]): key for key, doc in _DOCUMENTS.items()}
_TABLES = {doc["table_for"]: key for key, doc in _DOCUMENTS.items() if "table_for" in doc}


def supplemental_rows(conn):
    """Include historical selections from reviewed Board reports before extraction."""
    for (url, digest), key in _KEYS.items():
        if "prior_supplier" not in _DOCUMENTS[key]:
            continue
        if conn.execute(
            """SELECT 1 FROM background_pdf p WHERE url=? AND sha256=?
               AND kind='agency_board' AND http_status IS NULL
               AND NOT EXISTS (SELECT 1 FROM extraction_cache e
                               WHERE e.sha256=p.sha256 AND e.extractor_version=?)""",
            (url, digest, EXTRACTOR_VERSION),
        ).fetchone():
            yield dict(url=url, sha256=digest, reference=None, document_number=None,
                       result_json=None, _zoo_history=True)


def _unlinked(conn, buyer_id, key, call):
    """Protect another use of the number, an existing link or subsequent named evidence."""
    return conn.execute(
        """SELECT 1 FROM background_pdf p
           LEFT JOIN agency_solicitation s ON s.buyer_id=:buyer AND s.native_ref=:ref
           WHERE p.url=:url AND p.sha256=:sha AND p.kind='agency_board' AND p.http_status IS NULL
             AND (s.id IS NULL OR (
                   s.source='zoo_board' AND s.portal_url IS NULL AND s.title IN (:title, :old_title)
                   AND (s.posted_date IS NULL OR s.posted_date=:posted)
                   AND (s.closing_date IS NULL OR s.closing_date=:closing)
                   AND (s.status IS NULL OR s.status=:status)))
             AND NOT EXISTS (SELECT 1 FROM agency_bid WHERE buyer_id=:buyer AND native_ref=:ref)
             AND NOT EXISTS (SELECT 1 FROM agency_award WHERE buyer_id=:buyer AND native_ref=:ref)""",
        dict(buyer=buyer_id, ref=call["ref"], url=_url(key), sha=_DOCUMENTS[key]["sha256"],
             title=call["title"], old_title=call.get("old_title"), posted=call.get("posted_date"),
             closing=call.get("closing_date"), status="awarded" if call.get("portal_status") == "Awarded" else None),
    ).fetchone()


def unnamed_solicitations(conn, buyer_id, rows, solicitations):
    """Keep public calls whose staff reports provide no supplier rows."""
    named = {s.native_ref for s in solicitations}
    for row in rows:
        key = _KEYS.get((row["url"], row["sha256"]))
        call = _DOCUMENTS[key].get("unnamed") if key else None
        if call and call["ref"] not in named and _unlinked(conn, buyer_id, key, call):
            yield AgencySolicitation(
                buyer_id, call["ref"], title=call["title"], source="zoo_board",
                posted_date=call.get("posted_date"), closing_date=call.get("closing_date"),
            )


def _complete_unnamed(conn, buyer_id, key, call):
    # These notices lack a supplier fact for the usual Board-to-portal join.
    if "portal_url" not in call or not _unlinked(conn, buyer_id, key, call):
        return
    notices = conn.execute(
        """SELECT portal_url, title, posted_date, closing_date, status, source, buyer_label
           FROM portal_listing WHERE buyer_id=? AND native_ref=? AND portal_url IS NOT ?""",
        (buyer_id, call["ref"], call.get("other_notice_url")),
    )
    expected = (call["portal_url"], call["portal_title"], call["portal_posted_date"],
                call["portal_closing_date"], call["portal_status"], "bids_tenders", None)
    link = call["portal_url"] if list(map(tuple, notices)) == [expected] else None
    status = "awarded" if link and call["portal_status"] == "Awarded" else None
    conn.execute(
        """UPDATE agency_solicitation SET title=?, portal_url=?, status=COALESCE(status,?)
           WHERE buyer_id=? AND native_ref=? AND source='zoo_board' AND portal_url IS NULL
             AND NOT EXISTS (SELECT 1 FROM agency_solicitation taken
                             WHERE taken.buyer_id=? AND taken.portal_url=?)""",
        (call["title"], link, status, buyer_id, call["ref"], buyer_id, link),
    )


def _award_index(doc, contracts):
    supplier, *amount = doc["award"]
    matches = [
        i for i, contract in enumerate(contracts)
        if contract.get("reference") == doc.get("ref")
        and [[a.get("supplier_name"), a.get("amount_raw")] for a in contract.get("awards", [])]
        == [[supplier, amount[0] if amount else None]]
    ]
    if len(matches) != 1:
        raise RuntimeError(f"Reviewed Zoo award changed for {doc['item']}")
    return matches[0]


def _approved(contract, doc):
    result = dict(contract, decision_date=doc["date"].isoformat(),
                  award_report_url=f"https://secure.toronto.ca/council/agenda-item.do?item={doc['item']}")
    if "call" in doc:
        result["reference"] = doc["call"]
    if "approved" in doc:
        result["awards"] = [dict(contract["awards"][0], amount_raw=doc["approved"])]
    if "title" in doc:
        result["title"] = doc["title"]
    return result


def _capital_adjustments(doc, contracts):
    # ZB14.5, clauses 1a–3. Only the latter three adjust supplier commitments.
    expected = [
        (None, "PCL Constructors Canada Inc.", "$75.0 million"),
        (None, "Zeidler Architect", "$3,443,559.80"),
        ("RFP 68", "Twin Contracting Ltd", "$1,471,000.00"),
        ("RFP38", "Coolearth Architecture Inc.", "$585,000.00"),
    ]
    if len(contracts) != len(expected) or any(c.get("bids") for c in contracts):
        raise RuntimeError("Unexpected contracts in 2025.ZB14.5")
    for index, (ref, name, amount) in enumerate(expected):
        if _award_index(dict(doc, ref=ref, award=[name, amount]), contracts) != index:
            raise RuntimeError("Changed contract order in 2025.ZB14.5")
    result = [{}] + [
        _approved(contract, dict(doc, call=ref)) for contract, ref in
        zip(contracts[1:], ("RFP#02 (2019-04)", "RFP-68", "RFP38"), strict=True)
    ]
    # The initial purchase and the subsequent increase describe the same design contract.
    result[3]["title"] = _DOCUMENTS["2025/257571"]["title"]
    return result


def _bid(key, doc, bid):
    bid = dict(bid, price_header=doc["header"])
    # Appendix I prints the rejected price even though the score is withheld.
    if key == "2018/121842" and bid["supplier_name"] == "Royal Parking":
        if bid.get("amount_raw") not in (None, "$526,959"):
            raise RuntimeError("Conflicting Royal Parking price for 2018.ZB24.10")
        bid.update(amount_raw="$526,959", status="disqualified")
    # Page 2 explicitly confirms Zeidler met all requirements. The 70%
    # award threshold says nothing about procedural compliance of the others.
    if key == "2018/122143" and bid["supplier_name"] == doc["award"][0]:
        if bid.get("amount_raw") != "$350,075" or bid.get("status") not in ("not_stated", "compliant"):
            raise RuntimeError("Conflicting Zeidler proposal for 2018.ZB24.17")
        bid["status"] = "compliant"
    if not bid.get("amount_raw"):
        bid["amount_basis"] = None
    elif doc.get("excluding_hst"):
        bid["amount_basis"] = "plus_HST"
    return bid


def _amount(raw):
    return Decimal(raw.removeprefix("$").replace(",", ""))


def _schedule(key, doc, bids):
    """Keep each reviewed price column once, including single rows for unpriced bidders."""
    if "columns" not in doc:
        return [_bid(key, doc, bid) for bid in bids]

    columns = doc["columns"]
    expected = {}
    result = []
    for name, *prices in doc["prices"]:
        if len(prices) > len(columns):
            total = prices.pop()
            if sum(map(_amount, prices)) != _amount(total):
                raise ValueError(f"Inconsistent Zoo bid components for {name} in {key}")
            expected[name] = (total, "compliant")
        else:
            expected[name] = (prices[0], "compliant")
        for (lot, header), price in zip(columns, prices, strict=True):
            result.append(dict(supplier_name=name, lot=lot, price_header=header, amount_raw=price,
                               amount_basis="plus_HST" if doc.get("excluding_hst") else None,
                               status="compliant", result_stage=doc["price_stage"]))
    for status in ("non_compliant", "no_bid"):
        for name in doc.get(status, []):
            expected[name] = (None, status)
            result.append(dict(supplier_name=name, status=status))
    observed = {b.get("supplier_name"): (b.get("amount_raw"), b.get("status")) for b in bids}
    if len(bids) != len(expected) or observed != expected:
        raise RuntimeError(f"Reviewed Zoo bid prices changed for {key}")
    return result


def _prior_contract(key, contracts):
    """The later project updates identify original contracts, without a new competition."""
    if key == "2022/198938":
        if contracts:
            raise RuntimeError("Unexpected contracts in the Zoo master plan report")
        return [dict(title="Toronto Zoo 2020 Master Plan design consortium led by Mandaworks",
                     decision_date="2020-09", awards=[dict(supplier_name="Mandaworks")])]
    study = key == "2017/101530"
    name = "Diamond Schmidt Architects Inc." if study else "Gillam Group"
    _award_index(dict(item=key, award=[name]), contracts)
    if len(contracts) != 1 or contracts[0].get("bids"):
        raise RuntimeError(f"Unexpected Zoo contract in {key}")
    if study:
        return [dict(contracts[0], reference="RFP 07 (2015-01)")]
    return [dict(contracts[0], reference=zoo_history.REFERENCE, title=zoo_history.TITLE,
                 posted_date=zoo_history.ISSUED, closed_date=zoo_history.CLOSED, decision_date=None, award_date=None)]


def review_contracts(row, contracts, *, available, conn=None):
    """Preserve contract positions so unrelated URL#N references remain stable."""
    def present(key, *, bids=False, award=None):
        evidence = _DOCUMENTS[key]
        if not bids and not award and "award" in evidence:
            name, *amount = evidence["award"]
            award = (name, evidence.get("approved", amount[0] if amount else None))
        return available(_url(key), evidence["sha256"], bids=bids, award=award)

    key = _KEYS.get((row["url"], row["sha256"]))
    if key is None:
        return contracts
    doc = _DOCUMENTS[key]
    if "prior_supplier" in doc:
        from toronto_bids.sources import zoo_calls

        # The reports alone lack a call number. An offline import can identify
        # the solicitation without changing the source of the decision.
        supplier = doc["prior_supplier"]
        if contracts:
            _award_index(dict(item=key, award=[supplier]), contracts)
            if len(contracts) != 1 or contracts[0].get("bids"):
                raise RuntimeError(f"Unexpected Zoo contract in {key}")
        selection = dict(reference=row["url"], title=doc["title"], awards=[dict(supplier_name=supplier)])
        selection.update(zoo_calls.selection(conn, key))
        return [selection]
    if key == "2025/253273":
        return _capital_adjustments(doc, contracts)
    if key in ("2015/81245", "2015/80353", "2017/101530", "2022/198938"):
        prior = _prior_contract(key, contracts)
        if key == "2015/80353" and present(doc["requires"]):
            return []
        return prior
    result = contracts.copy()
    if key == "2019/124312":
        # Both appendices give the same two prices. The February 12 item
        # contains only a recommendation, prior to the February 15 vote.
        final = _DOCUMENTS[doc["requires"]]
        i = _award_index(final, contracts)
        result[i] = dict(contracts[i], awards=[], bids=_schedule(key, final, contracts[i].get("bids", [])))
    if key == "2019/124313":
        # The earlier copy records a recommendation, even if the Board
        # package carrying the February decision is absent in this archive.
        i = _award_index(_DOCUMENTS["2019/126680"], contracts)
        result[i] = dict(contracts[i], awards=[])
    if key == "2017/108053":
        i = _award_index(dict(item=key, award=["EcoTrek Adventure Group"]), contracts)
        result[i] = dict(contracts[i], decision_date=None, award_date=None)
    if key == "2026/264838":
        # Page 2 dates the prior design engagement to January 2025.
        i = _award_index(dict(item=key, ref="RFS-08", award=["TWD Technologies"]), contracts)
        result[i] = dict(contracts[i], decision_date="2025-01")
    if "unnamed" in doc:
        # Only this exact call in this PDF lacks published supplier facts.
        # A separate quotation or an earlier agreement can name a supplier.
        for i, contract in enumerate(contracts):
            if contract.get("reference") == doc["unnamed"]["ref"]:
                result[i] = {}
    # A repeat can use a different reference or just the update's URL.
    if "omit" in doc and ("requires" not in doc or present(doc["requires"])):
        for i, contract in enumerate(contracts):
            ref = normalize_agency_reference("toronto-zoo", contract.get("reference"))
            fallback = "" if len(contracts) == 1 else f"#{i + 1}"
            if (ref or fallback) in doc["omit"]:
                result[i] = {}

    if "table_for" in doc:
        original = doc["table_for"]
        report = _DOCUMENTS[original]
        printed = doc.get("ref", report["ref"])
        reviewed = present(original)
        ref = report["ref"] if reviewed else printed
        bids = contracts[0].get("bids", []) if len(contracts) == 1 else []
        names = {bid["supplier_name"] for bid in bids if bid.get("supplier_name")}
        if (len(bids) != doc["count"] or len(names) != len(bids)
                or contracts[0].get("reference") != printed):
            raise RuntimeError(f"Reviewed Zoo bid schedule changed for {report['item']}")
        schedule = _schedule(key, doc, bids)
        if key == "2024/244293" and reviewed and available(
            _url(original), report["sha256"], bids=True, combined_with=row["url"],
        ):
            # Attachment 1 names the two technical finalists. Page 2 of the
            # report rules one out on the Form of Agreement and clears Stantec.
            observed = {b["supplier_name"]: (b.get("amount_raw"), b.get("status")) for b in schedule}
            if observed != {
                "DSAI": ("$3,604,205.00", "compliant"), "RDH": (None, "disqualified"),
                "Stantec": ("$3,439,913.00", "compliant"), "Zeidler": (None, "disqualified"),
            }:
                raise RuntimeError("Reviewed Zoo proposals changed for 2024.ZB9.3")
            for bid in schedule:
                if bid["supplier_name"] == "DSAI":
                    bid["status"] = "non_compliant"
        result[0] = dict(contracts[0], reference=ref, awards=[], bids=schedule)

    if key == "2025/257571":
        # The original purchase order is separate from the increased commitment.
        original = dict(item="2025.ZB17.6", ref="PO0100644", award=["Coolearth Architecture Inc.", "$311,252.50"])
        i = _award_index(original, contracts)
        result[i] = dict(contracts[i], reference=doc["ref"], title=doc["title"], decision_date="2024-02-07")
        # Suppress just the verified recap. The later report can stand in for
        # the carried amendment while the first report is being replaced.
        recap = dict(_DOCUMENTS[doc["requires"]], ref="RFP38",
                     award=["Coolearth Architecture Inc.", "$585,000"], approved="$585,000.00")
        j = _award_index(recap, contracts)
        if contracts[j].get("bids"):
            raise RuntimeError(f"Unexpected bids in recap of {recap['item']}")
        claim = (recap["award"][0], recap["approved"])
        result[j] = {} if present(doc["requires"], award=claim) else _approved(contracts[j], recap)
    if "item" in doc:
        i = _award_index(doc, contracts)
        contract = _approved(contracts[i], doc)
        if key in _TABLES:
            # The separately reviewed schedule supplies every submission.
            if present(_TABLES[key], bids=True):
                contract["bids"] = []
        elif key == "2015/83363":
            # This is the 2015 renewal. The original 2010 RFP supplies both
            # proposals and the initial decision. Annual payments go to the Zoo.
            if contract.get("bids"):
                raise RuntimeError("Unexpected bids in Zoo beverage renewal")
            contract["awards"] = [dict(supplier_name=doc["award"][0])]
        elif key == "2019/138924":
            # The amendment cites the original decision and a contribution due from Compass.
            contract.update(reference=doc["call"], bids=[],
                            awards=[{"supplier_name": doc["award"][0]}])
        elif "header" in doc or "columns" in doc:
            contract["bids"] = _schedule(key, doc, contract.get("bids", []))
        elif doc.get("bid_only"):
            # A named bid or an estimated project cost alone cannot supply an award.
            contract["awards"] = []
            if key == "2015/78756":
                bids = contract.get("bids", [])
                if [[b.get("supplier_name"), b.get("amount_raw")] for b in bids] != [doc["award"]]:
                    raise RuntimeError("Unexpected Augmented Reality Exhibit bid")
                contract["bids"] = [dict(bids[0], amount_basis="plus_HST")]
        elif key == "2026/286162":
            contract["awards"] = [{"supplier_name": firm} for firm in ("BlackJet Inc.", "TrueMedia")]
        if "bidder" in doc:
            # Each report names the submission. The amount is an estimate or an award.
            bids = contract.get("bids", [])
            if (len(bids) != 1 or bids[0].get("supplier_name") != doc["bidder"]
                    or bids[0].get("amount_raw") not in (None, doc["award"][1])):
                raise RuntimeError(f"Conflicting submitted price in {doc['item']}")
            contract["bids"] = [dict(bids[0], amount_raw=None, amount_basis=None)]
        result[i] = contract
        if key == "2021/165225":
            # Page 1 confirms two earlier roof awards. The $764,880.05 on p. 2
            # is the combined total after the Board approved Giraffe House.
            if len(contracts) != 1:
                raise RuntimeError("Unexpected contracts in the phased Zoo roof report")
            contract["awards"] = [dict(contract["awards"][0], lot="Giraffe House roof")]
            for lot, amount, date in (("Canopy Classroom roof", "$94,699.65", None),
                                      ("Education roof", "$356,622.35", "2021-03")):
                result.append(dict(reference=doc["ref"], title=contract.get("title"), decision_date=date,
                                   awards=[dict(supplier_name=doc["award"][0], amount_raw=amount, lot=lot)]))
        if "original" in doc:
            # The same report confirms an earlier purchase. Keep its own date and URL.
            result.append(dict(reference=doc["ref"], title=contract.get("title"),
                               decision_date=str(doc["original_date"]),
                               awards=[dict(supplier_name=doc["award"][0], amount_raw=doc["original"])]))
    return result


def cleanup_solicitations(conn, buyer_id):
    """Retire obsolete meeting references and orphaned aliases and URL fallbacks."""
    retire_empty_meetings(conn, buyer_id, "zoo_board", "ZB")
    for key, doc in _DOCUMENTS.items():
        if "unnamed" in doc:
            _complete_unnamed(conn, buyer_id, key, doc["unnamed"])
        refs = [*doc.get("omit", []), *doc.get("obsolete", [])]
        # A second RFQ 43 was issued in 2025. Only the older project changes key.
        if ("call" in doc and key != "2025/253961") or ("table_for" in doc and "ref" in doc):
            refs.append(doc["ref"])
        for ref, title in doc.get("old_keys", []):
            if conn.execute(
                """SELECT 1 FROM agency_solicitation
                   WHERE buyer_id=? AND source='zoo_board' AND native_ref=? AND title=?
                     AND posted_date IS NULL AND closing_date IS NULL AND portal_url IS NULL""",
                (buyer_id, ref, title),
            ).fetchone():
                refs.append(ref)
        for ref in refs:
            if not ref or ref.startswith("#"):
                ref = _url(key) + ref
            remove_orphan(conn, buyer_id, "zoo_board", ref, _url(key), doc["sha256"])
        if doc.get("bid_only"):
            conn.execute(
                """UPDATE agency_solicitation AS s SET status=NULL
                   WHERE buyer_id=? AND source='zoo_board' AND native_ref=? AND status='awarded'
                     AND NOT EXISTS (SELECT 1 FROM agency_award a
                                     WHERE a.buyer_id=s.buyer_id AND a.native_ref=s.native_ref)
                     AND EXISTS (SELECT 1 FROM agency_bid b JOIN background_pdf p ON b.report_url=p.url
                                 WHERE b.buyer_id=s.buyer_id AND b.source=s.source AND b.native_ref=s.native_ref
                                   AND p.url=? AND p.sha256=? AND p.http_status IS NULL)""",
                (buyer_id, doc.get("call", doc["ref"]), _url(key), doc["sha256"]),
            )
        if "old_title" in doc:
            conn.execute(
                """UPDATE agency_solicitation AS s SET title=?
                   WHERE buyer_id=? AND source='zoo_board' AND native_ref=? AND title=?
                     AND EXISTS (SELECT 1 FROM agency_award a JOIN background_pdf p
                                 ON p.url=COALESCE(a.staff_report_url, a.report_url)
                                 WHERE a.buyer_id=s.buyer_id AND a.source=s.source AND a.native_ref=s.native_ref
                                   AND p.url=? AND p.sha256=? AND p.http_status IS NULL)""",
                (doc["title"], buyer_id, doc["ref"], doc["old_title"], _url(key), doc["sha256"]),
            )
