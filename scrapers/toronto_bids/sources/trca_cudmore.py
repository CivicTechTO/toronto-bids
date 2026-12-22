"""Separate the Cudmore Creek award, change order and subsequent re-tender."""

from toronto_bids.extract import cached_contracts
from toronto_bids.sources.reviewed import retire_empty_alias
from toronto_bids.sources.trca_annual import SCHEDULES
from toronto_bids.store.db import RETRYABLE_PDF

_BASE = "https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId="
CHANGE = (_BASE + "16135", "ff3ed233de2f7831dbcfd2cc51fce371c38e796d653b5541f410dc1df8da0106")
RETENDER = (_BASE + "16854", "ebef72e62b35269df1a87c207deb9afbaf4a0477d77737f06d655a7e928f73f2")
TITLE = "Cudmore Creek Wetland and Trailhead Improvement Project"
OLD_TITLE = "CHANGE ORDER FOR CONTRACT 10035673 – CUDMORE CREEK WETLAND AND TRAILHEAD IMPROVEMENT PROJECT"
SCOPE = ("Cudmore Creek Wetland and Trailhead Project additional scope, including fabrication "
         "and installation of two look-out structures and one foot bridge")
_REVISION = "Cudmore Creek Regeneration Construction Services"
_CSL = "CSL Group Ltd."
_ORIGINAL = "$1,089,452.80"
_REF = "10035673"


def _matches(contract, ref, title, name, price, cost, basis, day):
    return (
        contract.get("reference") == ref and contract.get("title") == title
        and contract.get("decision_date") == day and not contract.get("award_date")
        and not contract.get("posted_date") and not contract.get("closed_date")
        and [(b["supplier_name"], b.get("amount_raw"), b.get("amount_basis"))
             for b in contract.get("bids", [])] == [(name, price, basis)]
        and [(a["supplier_name"], a.get("amount_raw"), bool(a.get("value_confidential")))
             for a in contract.get("awards", [])] == [(name, cost, False)]
    )


def _pending_cost(conn):
    return conn.execute(f"""
        SELECT 1 FROM agency_award a JOIN buyer b ON b.id=a.buyer_id
        WHERE b.slug='trca' AND a.source='trca_board' AND a.native_ref=? AND a.report_url=?
          AND a.supplier_name_raw IN (?,?) AND a.award_amount=? AND a.value_confidential=0
          AND EXISTS (SELECT 1 FROM background_pdf WHERE url=a.report_url
                      AND kind='agency_board' AND {RETRYABLE_PDF})
    """, (_REF, CHANGE[0], _CSL, _CSL + " (CSL)", _ORIGINAL)).fetchone()


class Review:
    def __init__(self, conn, rows):
        active = {r["url"]: r for r in rows}
        self.original = CHANGE[0] in active
        if self.original:
            row = active[CHANGE[0]]
            contracts = cached_contracts(row)
            if (row["sha256"] != CHANGE[1] or len(contracts) != 1 or not _matches(
                    contracts[0], _REF, TITLE, _CSL + " (CSL)", "$2,390,759.45", _ORIGINAL,
                    "unknown", "2024-01-11")):
                raise RuntimeError("Changed Cudmore Creek change order")
        self.numbered = self.original or bool(_pending_cost(conn))

    def apply(self, row, contracts):
        url = row["url"]
        if url == CHANGE[0]:
            # Pages 1–2 give three different amounts. January 11 is the CEO's
            # approval of additional scope. The March Board item was informational.
            contract, = contracts
            contract["bids"][0].update(supplier_name=_CSL, status="not_stated", result_stage="November 2022 tender")
            contract["awards"][0].update(supplier_name=_CSL, lot="Reduced construction scope")
            contract["decision_date"] = "2023-03-09"
            contracts.append(dict(
                reference=_REF, title=TITLE, decision_date="2024-01-11",
                awards=[dict(supplier_name=_CSL, amount_raw="$579,720.31",
                             lot="Change order for lookouts and footbridge")],
            ))
        elif url == RETENDER[0]:
            # Page 3 splits the two company names between Description and Value.
            if (row["sha256"] != RETENDER[1] or not contracts or not _matches(
                    contracts[0], None, SCOPE, "Pine Valley Structures Corporation Limited (CSL) (Pine)",
                    "$488,521.69", "$488,521.69", "plus_HST", None)):
                raise RuntimeError("Changed Cudmore Creek re-tender")
            for role in ("bids", "awards"):
                contracts[0][role][0]["supplier_name"] = "Pine Valley Corporation"
            contracts[0]["bids"][0].update(status="not_stated", result_stage="Replacement tender")
        elif self.numbered and url in SCHEDULES[1][:2] and len(contracts) >= 102:
            # The revisions appear against the original contract cost on p. 5.
            recap = contracts[101]
            if (recap.get("title") == _REVISION and not recap.get("reference") and not recap.get("bids")
                    and not recap.get("decision_date") and not recap.get("award_date")
                    and [(a["supplier_name"], a.get("amount_raw"), bool(a.get("value_confidential")))
                         for a in recap.get("awards", [])] == [(_CSL, _ORIGINAL, False)]):
                recap["awards"] = []

    def cleanup(self, conn, buyer_id):
        if self.numbered:
            for url in SCHEDULES[1][:2]:
                retire_empty_alias(conn, buyer_id, "trca_board", url + "#102", _REVISION)
        if self.original:
            conn.execute("""
                UPDATE agency_solicitation SET title=?
                WHERE buyer_id=? AND native_ref=? AND source='trca_board' AND title=? AND portal_url IS NULL
            """, (TITLE, buyer_id, _REF, OLD_TITLE))
