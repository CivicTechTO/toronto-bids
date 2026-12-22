"""Resolve repeated TRCA reports using the voted decisions and printed submissions."""

from collections import defaultdict
from functools import cache
from importlib import resources
import tomllib

from toronto_bids.extract import cached_contracts
from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.sources import trca_annual, trca_black_creek, trca_cudmore, trca_qualifications
from toronto_bids.sources.reviewed import retire_empty_alias
from toronto_bids.store.db import RETRYABLE_PDF


@cache
def _evidence():
    path = resources.files("toronto_bids.data").joinpath("trca_decisions.toml")
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _observed(awards, override):
    if not override:
        return awards
    value, = override
    if isinstance(value, str):
        return [[name, value] for name, _ in awards]
    return value


def _bid(bid):
    return [bid["supplier_name"], bid.get("amount_raw") or "", bid.get("status") or ""]


_REVISION_TITLE = "Professional landscape architecture and design services."


def _numbered_award_retained(conn, case, pending):
    """The sweep may already protect the numbered version of the Meadoway award."""
    doc, _, _, date = case["motion"]
    url = _evidence()["documents"][str(doc)][0]
    (name, amount), = case["awards"]
    return any(staff in pending for staff, in conn.execute(
        """SELECT COALESCE(a.staff_report_url,a.report_url)
           FROM agency_award a JOIN buyer b ON b.id=a.buyer_id
           WHERE b.slug='trca' AND a.source='trca_board' AND a.native_ref=?
             AND a.report_url=? AND a.supplier_name_raw=? AND a.award_amount=? AND a.award_date IS ?
             AND a.value_confidential=0 AND a.lot IS NULL""",
        (case["ref"], url, name, amount, date or None),
    ))


class Review:
    """Plan corrections once per rebuild, before SQLite merges repeated supplier keys."""

    def __init__(self, conn, rows):
        self.annual = trca_annual.Review(conn, rows)
        self.black_creek = trca_black_creek.Review()
        self.cudmore = trca_cudmore.Review(conn, rows)
        self.qualifications = trca_qualifications.Review(conn, rows)
        data = _evidence()
        documents = {url: (int(n), sha, kind) for n, (url, sha, kind) in data["documents"].items()}
        archived = conn.execute(
            f"SELECT url, sha256, kind, http_status FROM background_pdf WHERE {RETRYABLE_PDF} "
            f"AND url IN ({','.join('?' for _ in documents)})", tuple(documents),
        ).fetchall()
        self.held = {documents[url][0]: url for url, sha, kind, status in archived
                     if status is None and documents[url][1:] == (sha, kind)}
        self.contracts = {}
        self.changes = defaultdict(dict)
        self.earlier = defaultdict(list)
        pending = {url for url, _, kind, _ in archived if kind == "agency_board"} - {row["url"] for row in rows}
        self.unconfirmed = set()
        self.revision = None
        self.minutes_aliases = set()
        self.master_dates = set()
        self.combined_titles = set()
        for row in rows:
            if row["url"] not in documents:
                continue
            doc, _, _ = documents[row["url"]]
            self.contracts[doc] = cached_contracts(row)
            for contract in self.contracts[doc]:
                for bid in contract.get("bids", []):
                    bid.pop("result_stage", None)
                    bid.pop("lot", None)
        self._winter_award()
        for arrangement in data["access"]:
            self._provincial_access(arrangement)
        for decision in data["decision"]:
            self._decision(conn, decision, pending)
        for table in data["prices"]:
            self._prices(conn, table, pending)
        for table in data["lot_table"]:
            self._lots(table)
        for finding in data["findings"]:
            self._findings(finding)

    def _slot(self, doc, index, raw):
        contracts = self.contracts.get(doc, ())
        if index <= len(contracts) and (contracts[index - 1].get("reference") or "") == raw:
            if doc not in self.held:
                raise RuntimeError(f"Reviewed TRCA document changed at {doc} slot {index}")
            return contracts[index - 1]
        if raw and any(c.get("reference") == raw for c in contracts):
            raise RuntimeError(f"Reviewed TRCA contract moved in {doc} at slot {index}")
        return None

    def _change(self, doc, index, **fields):
        changes = self.changes[self.held[doc]].setdefault(index - 1, {})
        changes.update(fields)

    def _winter_award(self):
        # Winter delegation report, p. 3. The description and value columns
        # both give the company name. "Erosion Risk Management" is staff's unit.
        if 19886 not in self.contracts:
            return
        entry = self._slot(19886, 1, "#10043887")
        awards = (entry or {}).get("awards", [])
        supplier = "560789 Ontario Limited o/a R&M Construction"
        if (len(awards) != 1 or awards[0].get("amount_raw") != "$215,352"
                or awards[0].get("supplier_name") not in (
                    supplier, "560789 Ontario Limited o/a R&M Erosion Risk Management Construction",
                )):
            raise RuntimeError("Reviewed TRCA winter award changed in 19886")
        self._change(19886, 1, awards=[dict(awards[0], supplier_name=supplier)])

    def _provincial_access(self, arrangement):
        # These reports list Ontario's eligible firms. The TRCA motions
        # change spending authority without selecting any particular firm.
        for doc, pos, _, raw, title, date, amount in arrangement["reports"]:
            entry = self._slot(doc, pos, raw)
            if entry is None:
                continue
            claims = entry.get("awards", [])
            if (entry.get("title") != title or (entry.get("decision_date") or "") != date
                    or any(entry.get(k) for k in ("bids", "posted_date", "closed_date", "award_date"))
                    or [a["supplier_name"] for a in claims] != arrangement["firms"]
                    or any(a.get("value_confidential") or a.get("lot") or (a.get("amount_raw") or "") != amount
                           for a in claims)):
                raise RuntimeError(f"Changed TRCA access arrangement in {doc} at slot {pos}")
            self._change(doc, pos, awards=[])
            self.minutes_aliases.add((arrangement["ref"], title))

    def _decision(self, conn, case, pending):
        doc, _, _, date = case["motion"]
        url = self.held.get(doc) or self.held.get(case.get("alternate"))
        if not url and "undated_summary" in case:
            url = self.held.get(case["undated_summary"][0])
            date = None
        # A pulled item can still have the entire award recommendation
        # attached to the minutes. Neither copy supplies a vote.
        if case.get("pulled") or any(n not in self.held for n in case.get("additional", ())):
            url = None
        if url in pending:
            # The sweep preserves the unpaired decision under its resolution
            # or minutes URL until extraction can verify the join again.
            for meeting, pos, raw, *_ in case.get("minutes_items", ()):
                if meeting != doc:
                    continue
                alias = normalize_agency_reference("trca", raw)
                if conn.execute("""
                    SELECT 1 FROM agency_award a JOIN buyer b ON b.id=a.buyer_id
                    WHERE b.slug='trca' AND a.source='trca_board' AND a.report_url=?
                      AND a.staff_report_url IS NULL AND a.native_ref IN (?, ?)
                """, (url, alias or f"{url}#{pos}", url if not alias and pos == 1 else None)).fetchone():
                    url = None
                    break
        chosen = False
        earlier_terms = {}
        for n, index, raw, day, *override in case["reports"]:
            contract = self._slot(n, index, raw)
            if contract is None:
                continue
            if not raw:
                # The revision schedule gives an agreement start and repeats
                # the original amount. Retire it only with a numbered award.
                if (contract.get("title") != _REVISION_TITLE or contract.get("bids")
                        or contract.get("posted_date") or contract.get("closed_date")):
                    continue
                if not chosen and not _numbered_award_retained(conn, case, pending):
                    continue
                chosen = True
                self.revision = f"{self.held[n]}#{index}"
            claims = contract.get("awards", [])
            observed = [[a["supplier_name"], a.get("amount_raw") or ""] for a in claims]
            if ((contract.get("decision_date") or "") != day or any(a.get("value_confidential") for a in claims)
                    or observed != _observed(case["awards"], override)):
                raise RuntimeError(f"Reviewed TRCA awards changed in {n} at slot {index}")
            if "scope" in case:
                scope = case.get("motion_scope", case["scope"]) if n == doc else case["scope"]
                if (contract.get("title") != scope
                        or any(contract.get(k) for k in ("bids", "posted_date", "closed_date", "award_date"))
                        or any(a.get("lot") for a in claims)):
                    raise RuntimeError(f"Changed TRCA scope at {n} slot {index}")
                if url and "combined_title" in case:
                    # Both A149/25 and its staff report print one number on
                    # the Unit4 and Rogers increases. Neither replaces the other.
                    self._change(n, index, title=case["combined_title"])
                    for previous in (case["scope"], case["motion_scope"]):
                        self.combined_titles.add((case["ref"], previous, case["combined_title"]))
                if url and not chosen and "original_roster" in case:
                    # The original membership can differ from the extension.
                    # An agreement start does not establish an award day.
                    _, label, firms = case["original_roster"]
                    original = dict(reference=case["ref"], title=case["scope"], awards=[
                        dict(supplier_name=name, amount_raw=None, lot=label) for name in firms
                    ])
                    if url != self.held[n]:
                        original["award_report_url"] = url
                    self.earlier[self.held[n]].append(original)
            if "master_dates" in case:
                # OECM posted the master RFP. TRCA selected firms later.
                dates = [contract.get("posted_date"), contract.get("closed_date")]
                if dates != case["master_dates"]:
                    raise RuntimeError(f"Changed TRCA co-operative dates at {n} slot {index}")
                self._change(n, index, posted_date=None, closed_date=None)
                self.master_dates.add((case["ref"], *dates))
            for source, _, original_date, term, *price in case.get("previous_terms", ()):
                if source != n:
                    continue
                # A change report can confirm a previous term even if the new
                # recommendation never passed. Only a single firm can receive
                # an explicitly reported price for that term.
                aliases = case.get("previous_aliases", {})
                names = [aliases.get(name, name) for name, _ in observed]
                expected = {aliases.get(name, name) for name, _ in case["awards"]}
                if (not raw or original_date >= date or set(names) != expected
                        or len(names) != len(set(names)) or (price and len(names) != 1)):
                    raise RuntimeError(f"Changed TRCA roster at {n} slot {index}")
                amount, = price or [None]
                key = original_date, term
                if key in earlier_terms:
                    if earlier_terms[key] != amount:
                        raise RuntimeError(f"Conflicting TRCA original value at {n} slot {index}")
                    continue
                earlier_terms[key] = amount
                self.earlier[self.held[n]].append(dict(
                    reference=case["ref"], title=contract.get("title"), decision_date=original_date or None,
                    awards=[dict(supplier_name=name, amount_raw=amount, lot=term or None) for name in names],
                ))
            if url and not chosen:
                if "original_schedule" in case:
                    # Only a checked schedule identifies the original firms.
                    # The later approval supplies the reference, not their award date.
                    book, position, _, term = case["original_schedule"]
                    schedule = trca_annual.cost_register()["documents"][str(book)][0]
                    row = self.annual.schedules.get(schedule, {}).get(position)
                    if row:
                        self.earlier[self.held[n]].append(dict(
                            reference=case["ref"], title=contract.get("title"), award_report_url=schedule,
                            awards=[dict(supplier_name=name, amount_raw=None, lot=term) for name, _ in row.claims],
                        ))
                awards = [{"supplier_name": name, "amount_raw": amount or None} for name, amount in case["awards"]]
                if "term" in case:
                    # A second unpriced term would otherwise share every
                    # supplier key with the original appointment.
                    for award in awards:
                        award["lot"] = case["term"]
                if "lots" in case:
                    for award, lot in zip(awards, case["lots"], strict=True):
                        award["lot"] = lot
                self._change(n, index, decision_date=date or None, award_date=None, awards=awards)
                if url != self.held[n]:
                    self._change(n, index, award_report_url=url)
                chosen = True
            else:
                self._change(n, index, awards=[])
                if not url:
                    self.unconfirmed.add(case["ref"])

        for record in case.get("minutes_items", ()):
            self._minutes_item(conn, case, record, pending, chosen)

    def _minutes_item(self, conn, case, record, pending, paired):
        """A motion without a call number can repeat a numbered staff report."""
        doc, position, raw, title, date, expected, *bids = record
        items = self.contracts.get(doc, ())
        entry = items[position - 1] if position <= len(items) else None
        if not entry:
            if any(c.get("title") == title for c in items):
                raise RuntimeError(f"Moved TRCA minutes item in {doc} at slot {position}")
            return
        awards = entry.get("awards", [])
        if (doc not in self.held or (entry.get("reference") or "") != raw or entry.get("title") != title
                or entry.get("decision_date") != date
                or [_bid(b) for b in entry.get("bids", [])] != (bids[0] if bids else [])
                or any(entry.get(k) for k in ("posted_date", "closed_date", "award_date"))
                or any(a.get("value_confidential") for a in awards)
                or [[a["supplier_name"], a.get("amount_raw") or ""] for a in awards] != expected):
            raise RuntimeError(f"Changed TRCA minutes item in {doc} at slot {position}")
        url = self.held[doc]
        fallback = f"{url}#{position}" if len(items) > 1 else url
        alias = normalize_agency_reference("trca", raw) or fallback
        self.minutes_aliases.add((alias, title))
        if bids:
            # A four-year award copied into the bids is not an annual fee.
            self._change(doc, position, bids=[])
        if doc != case["motion"][0] or paired:
            # A committee recommendation never substitutes for the Board's
            # approval. Preserve the slot so later URL keys keep their numbers.
            self._change(doc, position, awards=[])
            return
        # Without the staff table the vote still names recipients. Avoid a
        # second copy when an outstanding staff extraction protects old rows.
        retained = {(name, value or "") for name, value, staff in conn.execute("""
            SELECT supplier_name_raw, award_amount, staff_report_url
            FROM agency_award a JOIN buyer b ON b.id=a.buyer_id
            WHERE b.slug='trca' AND a.native_ref=? AND a.source='trca_board' AND a.report_url=?
              AND a.award_date=? AND a.lot IS NULL AND a.value_confidential=0
        """, (case["ref"], url, date)) if staff in pending}
        if retained:
            unpaired = [pair for pair in case["awards"] if tuple(pair) not in retained]
            self._change(doc, position, reference=case["ref"])
        elif len(expected) == 1 and expected == case["awards"]:
            unpaired = expected
        else:
            # The approved amount in a roster motion belongs to the group.
            unpaired = [(name, "") for name, _ in expected]
        self._change(doc, position, awards=[
            dict(supplier_name=name, amount_raw=value or None) for name, value in unpaired
        ])

    def _prices(self, conn, table, pending):
        # Rebuild protects a pending document's existing keys. Avoid introducing
        # a second key through a fallback that spells a name differently.
        retained = {name.casefold().rstrip(".") for name, url in conn.execute(
            """SELECT bidder_name_raw, report_url FROM agency_bid b JOIN buyer a ON a.id=b.buyer_id
               WHERE a.slug='trca' AND b.source='trca_board' AND b.native_ref=?""",
            (table["ref"],),
        ) if url in pending}
        chosen = False
        for doc, index, raw, day, role, expected in table["reports"]:
            contract = self._slot(doc, index, raw)
            if contract is None:
                continue
            bids = contract.get("bids", [])
            if (contract.get("decision_date") or "") != day or [_bid(b) for b in bids] != expected:
                raise RuntimeError(f"Reviewed TRCA bid table changed in {doc} at slot {index}")
            if chosen or role == "recap":
                self._change(doc, index, bids=[])
                continue
            if role == "proposals":
                # Use the submission table's spellings and eligibility findings.
                # The minutes can repeat a shorter list of selected firms.
                bids = [dict(supplier_name=name, status=status, result_stage=table["stage"])
                        for name, _, status in table["bids"]]
                if "categories" in table:
                    # The same proposal can pass one trade and fail another.
                    findings = {(lot, i): status for lot, i, status in table.get("category_findings", ())}
                    bids = [dict(bids[i - 1], lot=lot, status=findings.get((lot, i), bids[i - 1]["status"]))
                            for lot, members in table["categories"] for i in members]
            elif role == "table":
                bids = [{"supplier_name": name, "amount_raw": amount, "status": status,
                         "amount_basis": table["basis"], "price_header": table["header"]}
                        for name, amount, status in table["bids"]]
            else:
                # The early Meadoway table sorts fees independently of names.
                bids = [{"supplier_name": bid["supplier_name"], "status": "not_stated"} for bid in bids]
            self._change(doc, index, bids=[b for b in bids
                                            if b["supplier_name"].casefold().rstrip(".") not in retained])
            chosen = True

    def _lots(self, table):
        doc, index, raw, day = table["report"]
        contract = self._slot(doc, index, raw)
        if not contract or not contract.get("bids"):
            return
        observed = [[b["supplier_name"], b.get("amount_raw") or "", b.get("amount_basis") or "",
                     b.get("status") or "", b.get("rank") or 0] for b in contract["bids"]]
        if contract.get("decision_date") != day or observed != [r[:5] for r in table["rows"]]:
            raise RuntimeError(f"Reviewed TRCA lots changed for {raw} in {doc} at slot {index}")
        bids = []
        for name, price, _, _, _, lot, status in table["rows"]:
            amount = price if status != "no_bid" else None
            bids.append({"supplier_name": name, "lot": lot or None, "status": status, "amount_raw": amount or None,
                         "amount_basis": "plus_HST" if amount else None,
                         "price_header": table["header"] if amount else None})
        self._change(doc, index, bids=bids)

    def _findings(self, review):
        supported = (review["finding_document"] in self.held if "finding_document" in review
                     else all(doc in self.held for doc, _ in review["evidence"]))
        for name, status, *observations in review["rows"]:
            for doc, index, raw, previous, amount in observations:
                contract = self._slot(doc, index, raw)
                if contract is None:
                    continue
                bids = contract.get("bids", [])
                matches = [b for b in bids if b["supplier_name"] == name]
                if len(matches) != 1 or _bid(matches[0]) != [name, amount, previous]:
                    raise RuntimeError(f"Reviewed TRCA bidder changed in {doc} at slot {index}")
                # A missing corroborating report cannot establish eligibility or disqualification.
                matches[0]["status"] = status if supported else "not_stated"
                if name == review.get("ceiling"):
                    matches[0].update(amount_raw=None, amount_basis=None, price_header=None)
                self._change(doc, index, bids=bids)

    def apply(self, row, contracts):
        for index, fields in self.changes.get(row["url"], {}).items():
            contracts[index].update(fields)
        self.annual.apply(row, contracts)
        self.black_creek.apply(row, contracts)
        self.cudmore.apply(row, contracts)
        self.qualifications.apply(row, contracts)
        contracts.extend(self.earlier.get(row["url"], ()))

    def cleanup(self, conn, buyer_id):
        self.annual.cleanup(conn, buyer_id)
        self.black_creek.cleanup(conn, buyer_id)
        self.cudmore.cleanup(conn, buyer_id)
        self.qualifications.cleanup(conn, buyer_id)
        for alias, title in self.minutes_aliases:
            retire_empty_alias(conn, buyer_id, "trca_board", alias, title)
        for ref, previous, title in self.combined_titles:
            conn.execute("""UPDATE agency_solicitation SET title=?
                            WHERE source='trca_board' AND buyer_id=? AND native_ref=? AND title=?
                              AND portal_url IS NULL AND posted_date IS NULL AND closing_date IS NULL""",
                         (title, buyer_id, ref, previous))
        for ref, posted, closed in self.master_dates:
            conn.execute("""UPDATE agency_solicitation SET posted_date=NULL, closing_date=NULL
                            WHERE source='trca_board' AND buyer_id=? AND native_ref=? AND portal_url IS NULL
                              AND posted_date=? AND closing_date=?""", (buyer_id, ref, posted, closed))
        if self.revision:
            retire_empty_alias(conn, buyer_id, "trca_board", self.revision, _REVISION_TITLE)
        for ref in self.unconfirmed:
            conn.execute(
                """UPDATE agency_solicitation AS s SET status=NULL WHERE buyer_id=? AND source='trca_board'
                   AND native_ref=? AND status='awarded' AND NOT EXISTS (
                       SELECT 1 FROM agency_award a WHERE a.buyer_id=s.buyer_id AND a.native_ref=s.native_ref)""",
                (buyer_id, ref),
            )
