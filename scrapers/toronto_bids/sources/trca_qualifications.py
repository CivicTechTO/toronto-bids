"""Keep named qualification applications separate from later TRCA tenders."""

from collections import defaultdict
from functools import cache
from importlib import resources
import tomllib

from toronto_bids.extract import cached_contracts


@cache
def _competitions():
    data = resources.files("toronto_bids.data").joinpath("trca_qualifications.toml")
    return tomllib.loads(data.read_text(encoding="utf-8"))["competition"]


def _matches_applicants(item, contract):
    """Check the extracted lists against the reviewed application and invitation tables."""
    invited = {name for name, outcome in item["applicants"] if outcome == "passed"}
    applicants = set(dict(item["applicants"]))
    if item["ref"] == "10021138":
        # The tender invitation list uses shorter names than the applicant list.
        for name, short in (("McNally Construction Inc.", "McNally Construction"),
                            ("Dean Construction Company Ltd.", "Dean Construction")):
            for names in (invited, applicants):
                names.remove(name)
                names.add(short)
    if item["ref"] == "10042488":
        # The cache repeats R&M, losing Buildscapes from the first table.
        applicants.remove("Buildscapes Construction Ltd.")
        if "560789 Ontario Limited o/a R&M Construction" not in contract.get("prequalified", []):
            return False
    if item["ref"] == "10040440":
        # Page 4 names eleven submissions. Both cached arrays in the staff
        # report contain only the six firms that advanced to tender.
        applicants = invited
        if set(contract.get("prequalified", [])) != invited:
            return False
    if "tender_submissions" in item and len(contract.get("bids", [])) != item["tender_submissions"]:
        return False
    actual = contract.get("invited_to_tender", [])
    return (
        contract.get("title") == item["title"]
        and contract.get("declared_submissions") == item.get("tender_submissions", len(item["applicants"]))
        and len(actual) == len(invited) and set(actual) == invited
        and set(contract.get("prequalified", [])) | invited == applicants
    )


def _applications(item):
    bids = []
    for name, outcome in item["applicants"]:
        stage = "Prequalification"
        if name in item.get("barred", ()):
            stage += " passed, then disqualified from tender at mandatory meeting"
        elif outcome == "passed":
            stage += " passed"
            if "master_title" in item:
                stage += " for Category A1"
        elif item["ref"] == "10045110":
            stage += " outside the five highest ranked"
        bids.append(dict(supplier_name=name, result_stage=stage,
                         status="not_stated" if outcome == "passed" else outcome))
    return dict(reference=item["ref"] if "master_title" in item else item["reports"][0][0],
                title=item.get("master_title", item["kind"] + " – " + item["title"]),
                posted_date=item.get("posted"), closed_date=item.get("closed"), bids=bids)


def _qualification_table(contract):
    return (contract.get("stage") == "prequalification_then_tender" or
            contract.get("prequalified") or contract.get("invited_to_tender"))


class Review:
    def __init__(self, conn, rows):
        self.by_url = defaultdict(list)
        self.active = []
        held = {r["url"]: r for r in rows}
        prior = set(map(tuple, conn.execute("""
            SELECT DISTINCT native_ref, report_url FROM agency_bid
            WHERE source='trca_board' AND result_stage LIKE 'Prequalification%'
        """)))
        for item in _competitions():
            for index, (url, sha, slot, raw, posted, closed) in enumerate(item["reports"]):
                if url not in held:
                    continue
                row = held[url]
                contracts = cached_contracts(row)
                contract = contracts[slot - 1] if len(contracts) >= slot else {}
                if "tender_submissions" in item and not _qualification_table(contract):
                    # Some responses cover only the award or another agenda item.
                    # A moved table or a disappearing earlier result needs review.
                    key = item["ref"] if "master_title" in item else url
                    published = index == 0 and (key, url) in prior
                    moved = any(_qualification_table(c) and c.get("reference") == raw for c in contracts)
                    if not published and not moved:
                        continue
                if (row["sha256"] != sha or contract.get("reference") != raw
                        or contract.get("stage") != "prequalification_then_tender"
                        or contract.get("posted_date") != posted or contract.get("closed_date") != closed
                        or (index == 0 and not _matches_applicants(item, contract))):
                    raise RuntimeError(f"Changed TRCA qualification for {item['ref']} at {url}")
                barred = item.get("barred", [])
                if barred:
                    entries = [(b["supplier_name"], b.get("status"), b.get("amount_raw"))
                               for b in contract.get("bids", []) if b["supplier_name"] in barred]
                    if sorted(entries) != sorted((name, "disqualified", None) for name in barred):
                        raise RuntimeError(f"Changed TRCA qualification site attendance at {url}")
                self.by_url[url].append((slot - 1, item, index == 0))
                if index == 0 and "previous_title" in item:
                    self.active.append(item)

    def apply(self, row, contracts):
        for pos, item, primary in self.by_url.get(row["url"], ()):
            if primary:
                contracts.append(_applications(item))
            if "master_title" in item:
                # Later calls draw on the same roster. Keep their own identifiers and dates.
                continue
            c = contracts[pos]
            if not (c.get("bids") or c.get("awards")):
                continue
            c.update(title=item["title"], posted_date=item.get("tender_posted"), closed_date=item.get("tender_closed"))
            if "barred" in item:
                # These applicants missed the mandatory site meeting. No tender is shown.
                c["bids"] = [b for b in c["bids"] if b["supplier_name"] not in item["barred"]]
            if item["ref"] == "10009279":
                # All three printed lists on pp. 24–25 use Inc.
                for bid in c.get("bids", []):
                    if (bid["supplier_name"], bid.get("amount_raw")) == ("Dagmar Construction Ltd.", "$ 4,484,785.00"):
                        bid["supplier_name"] = "Dagmar Construction Inc."

    def cleanup(self, conn, buyer_id):
        for item in self.active:
            # An existing heading may carry the qualification's issue date and
            # (Yellow Creek) closing date. Only repair the reviewed date pairs.
            for _, _, _, _, posted, closed in item["reports"]:
                conn.execute("""
                    UPDATE agency_solicitation SET title=?, posted_date=?, closing_date=?
                    WHERE buyer_id=? AND source='trca_board' AND native_ref=? AND portal_url IS NULL
                      AND title IN (?, ?) AND posted_date=? AND closing_date=?
                """, (item["title"], item.get("tender_posted"), item.get("tender_closed"),
                      buyer_id, item["ref"], item["previous_title"], item["title"], posted, closed))
