"""Keep TRCA annual schedules once and leave shared costs unallocated."""

from dataclasses import dataclass
from functools import cache
from importlib import resources
import tomllib

from toronto_bids.extract import cached_contracts
from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.sources.reviewed import retire_empty_alias
from toronto_bids.store.db import RETRYABLE_PDF

_BASE = "https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId="
SCHEDULES = (
    (_BASE + "16645", _BASE + "16696", "477d81ad00be923c8d044d2c07d04ed8c523e44b0a7ba33387e71cf8a6e8e8d1"),
    (_BASE + "16646", _BASE + "16697", "d41dd71c5b95ecd54ec109d278ce205117f653d6c4cffe03324f6372079214d1"),
)


@cache
def cost_register():
    path = resources.files("toronto_bids.data").joinpath("trca_costs.toml")
    return tomllib.loads(path.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class ScheduleRow:
    digest: str
    raw: str
    title: str
    claims: tuple[tuple[str, str], ...]
    date: str | None
    joined: tuple[str, ...] = ()
    individual: bool = False
    cost_as_bid: bool = False

    @property
    def suppliers(self):
        return self.joined or tuple(name for name, _ in self.claims)

    def expected_bids(self):
        if not self.cost_as_bid:
            return []
        (name, amount), = self.claims
        return [dict(supplier_name=name, amount_raw=amount, amount_basis="net_of_taxes", status="compliant", rank=1)]

    def matches(self, contract):
        if contract.get("title") != self.title:
            return False
        # A project can span several appointments with the same title.
        return not self.individual or any(
            (a["supplier_name"], a.get("amount_raw")) in self.claims for a in contract.get("awards", [])
        )

    def reference(self, url, pos):
        return normalize_agency_reference("trca", self.raw) or f"{url}#{pos}"


@cache
def shared_rows():
    """Return the reviewed positions, including those repeated in the purchase register."""
    data = cost_register()
    shared = data["shared"]
    entries = {}
    for doc, pos, _, raw, title, amount, names in shared["rows"]:
        claims = [(name, amount if i == 0 or doc not in shared["first_only"] else "")
                  for i, name in enumerate(names)]
        entries[doc, pos] = raw, title, claims
    for purchase in data["purchase"]:
        for doc, pos, _, raw, title, claims in purchase["schedules"]:
            if [doc, pos] in shared["purchases"]:
                entries[doc, pos] = raw, title, [tuple(c) for c in claims]
    joined = {}
    for roster in shared["joined"]:
        for doc, pos, _, title in roster["rows"]:
            entries[doc, pos] = "", title, [tuple(roster["claim"])]
            joined[doc, pos] = tuple(roster["suppliers"])
    copies = {first: second for first, second, _ in SCHEDULES}
    dates = {(n, i): date for n, i, date, _, _ in shared["copies"]}
    dates.update({(n, i): date for n, i, date in shared["reported_dates"]})
    by_url = {}
    for (doc, pos), (raw, title, claims) in entries.items():
        date = dates.get((doc, pos))
        first, digest, _ = data["documents"][str(doc)]
        for url in (first, copies.get(first)):
            if url:
                by_url.setdefault(url, {})[pos] = ScheduleRow(
                    digest, raw, title, tuple(claims), date, joined.get((doc, pos), ()),
                )
    return by_url


@cache
def schedule_rows():
    data = cost_register()
    rows = {url: dict(group) for url, group in shared_rows().items()}
    for group in data["individual"]:
        for doc, pos, _, raw, title, name, amount, date in group["rows"]:
            url, digest, _ = data["documents"][str(doc)]
            entry = ScheduleRow(
                digest, raw, title, ((name, amount),), date or None, individual=True,
                cost_as_bid=group.get("cost_as_bid") == [doc, pos],
            )
            rows.setdefault(url, {})[pos] = entry
            for first, second, _ in SCHEDULES:
                if first == url:
                    rows.setdefault(second, {})[pos] = entry
    return rows


def _checked(row, contracts):
    """Verify each reviewed cost against the source and the cached extraction."""
    url = row["url"]
    for pos, expected in schedule_rows()[url].items():
        entry = contracts[pos - 1] if len(contracts) >= pos else None
        if not entry:
            if any(expected.matches(c) for c in contracts):
                raise RuntimeError(f"Moved TRCA schedule at {url} position {pos}")
            continue
        awards = entry.get("awards", [])
        if expected.individual:
            # A packet slot may also include an unrelated appointment.
            awards = [a for a in awards if a["supplier_name"] == expected.suppliers[0]]
        if (row["sha256"] != expected.digest or entry.get("title") != expected.title
                or (entry.get("reference") or "") != expected.raw
                or entry.get("decision_date") != expected.date
                or any(entry.get(k) for k in ("posted_date", "closed_date", "award_date"))
                or entry.get("bids", []) != expected.expected_bids()
                or any(a.get("lot") or a.get("value_confidential") for a in awards)
                or tuple((a["supplier_name"], a.get("amount_raw") or "") for a in awards) != expected.claims):
            kind = "individual" if expected.individual else "shared"
            raise RuntimeError(f"Changed TRCA {kind} schedule at {url} position {pos}")
        yield pos, expected


def _retained(conn, url, date=None):
    """A pending replacement protects its previous facts during the sweep."""
    return set(map(tuple, conn.execute(f"""
        SELECT s.native_ref, s.title, a.supplier_name_raw, a.award_amount
        FROM agency_award a JOIN agency_solicitation s USING (buyer_id, native_ref)
        JOIN buyer b ON b.id=a.buyer_id
        WHERE b.slug='trca' AND a.source='trca_board' AND s.source=a.source
          AND a.report_url=? AND a.staff_report_url IS NULL AND (a.award_date IS NULL OR a.award_date=?)
          AND a.value_confidential=0 AND a.lot IS NULL
          AND EXISTS (SELECT 1 FROM background_pdf WHERE url=a.report_url
                      AND kind='agency_board' AND {RETRYABLE_PDF})
    """, (url, date))))


class Review:
    """Keep each position in the annual table once, even when supplier names repeat."""

    def __init__(self, conn, rows):
        current = {row["url"]: row["sha256"] for row in rows}
        self.schedules = {}
        for row in rows:
            if row["url"] in schedule_rows():
                self.schedules[row["url"]] = dict(_checked(row, cached_contracts(row)))
        self.copies = {}
        self.retire = set()
        self.embedded = {}
        self.numbered = {}
        data = cost_register()
        for doc, slot, _, first, pos in data["shared"]["copies"]:
            self._group(conn, data["documents"], [[first, pos], [doc, slot]])
        for group in data["shared"]["group"]:
            self._group(conn, data["documents"], **group)
        for group in data["individual"]:
            self._group(conn, data["documents"], [(r[0], r[1]) for r in group["rows"]])
        for first, second, digest in SCHEDULES:
            if any(current.get(url, digest) != digest for url in (first, second)):
                raise RuntimeError(f"Reviewed TRCA annual schedule changed at {first} or {second}")
            if first in current and second in current:
                # The two PDFs share one extraction_cache entry. A different
                # position within that entry can be a separate purchase.
                self.copies[second] = (first, None)
            elif first in current or second in current:
                active, other = (first, second) if first in current else (second, first)
                self.copies[active] = (other, _retained(conn, other))

    def _group(self, conn, documents, positions, *, ref=None, title=None, evidence=()):
        """Prefer the first available, independently verified row in the register."""
        keys = []
        for doc, pos in positions:
            url = documents[str(doc)][0]
            keys.append((url, pos))
            keys.extend((second, pos) for first, second, _ in SCHEDULES if first == url)
        active = [key for key in keys if key[1] in self.schedules.get(key[0], {})]
        if not active:
            return
        primary, *others = active
        for key in others:
            self.embedded[key] = None
        if ref:
            # Retire a previous identifier only if the evidence has gone
            # and there are no dependent bids, awards or listing links.
            self.retire.add((ref, title))
        if ref and any(conn.execute(
            "SELECT 1 FROM background_pdf WHERE url=? AND sha256=? AND kind=? AND http_status IS NULL",
            documents[str(doc)],
        ).fetchone() for doc, _ in evidence):
            self.numbered[primary] = ref, title
        # Another copy may still own rows while its replacement is pending.
        retained = set()
        for url, pos in keys:
            if (url, pos) in active:
                continue
            row = schedule_rows()[url][pos]
            alias = row.reference(url, pos)
            self.retire.add((alias, row.title))
            for key, heading, name, value in _retained(conn, url, row.date):
                if ((key, heading) == (alias, row.title) or (key, heading) == (ref, title)) and (
                        (value is None and not row.individual) or (name, value) in row.claims):
                    if row.individual:
                        # The printed supplier spelling can differ between years.
                        retained.update(schedule_rows()[primary[0]][primary[1]].suppliers)
                    elif row.joined and name == row.claims[0][0]:
                        # A pending legacy row may still contain all names in one cell.
                        retained.update(row.joined)
                    else:
                        retained.add(name)
        self.embedded[primary] = retained

    def apply(self, row, contracts):
        url = row["url"]
        for pos, reviewed in self.schedules.get(url, {}).items():
            entry = contracts[pos - 1]
            retained = self.embedded.get((url, pos), set())
            if reviewed.cost_as_bid:
                # The column identifies an awarded bidder. Its contract cost
                # establishes neither a bid price nor a compliance decision.
                entry["bids"] = [dict(supplier_name=reviewed.suppliers[0], status="not_stated")]
            if reviewed.individual:
                if retained is None or reviewed.suppliers[0] in retained:
                    entry["awards"] = [
                        a for a in entry["awards"] if a["supplier_name"] != reviewed.suppliers[0]
                    ]
            else:
                entry["awards"] = [
                    dict(supplier_name=name, amount_raw=None)
                    for name in reviewed.suppliers if retained is not None and name not in retained
                ]
            if not entry["awards"] or (url, pos) in self.numbered:
                self.retire.add((reviewed.reference(url, pos), reviewed.title))
            if (url, pos) in self.numbered:
                entry["reference"], entry["title"] = self.numbered[url, pos]
            entry["decision_date"] = None
        if url not in self.copies:
            return
        other, retained = self.copies[url]
        for index, contract in enumerate(contracts, 1):
            if (not contract.get("awards") or contract.get("reference") or contract.get("bids") or not contract.get("title")
                    or contract.get("posted_date") or contract.get("closed_date")
                    or contract.get("decision_date") or contract.get("award_date")):
                continue
            suffix = f"#{index}" if len(contracts) > 1 else ""
            key, title = other + suffix, contract["title"]
            if retained is None:
                contract["awards"] = []
            else:
                contract["awards"] = [
                    a for a in contract.get("awards", [])
                    if a.get("value_confidential") or (key, title, a["supplier_name"], a.get("amount_raw")) not in retained
                ]
            if not contract["awards"]:
                self.retire.add((url + suffix, title))
            elif retained is not None:
                # The other URL may have left an empty heading after being retired.
                self.retire.add((key, title))

    def cleanup(self, conn, buyer_id):
        for key, title in self.retire:
            retire_empty_alias(conn, buyer_id, "trca_board", key, title)
