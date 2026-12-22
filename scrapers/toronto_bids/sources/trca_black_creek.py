"""TRCA received reports on a competition run by CreateTO for Black Creek."""

from toronto_bids.sources.reviewed import retire_empty_alias

_BASE = "https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId="
REPORT = _BASE + "15739"
_MINUTES = _BASE.replace("filestream", "FileStream") + "15799"
_UPDATE = _BASE + "20685"
# Staff pp. 1–2, A15/24 p. 11, follow-up pp. 1–2, and two records of the site's address.
DOCUMENTS = {
    REPORT: "7b151968d3dbf199496e47c7e69fc56e225989de13a877b773aec3f5604b321e",
    _MINUTES: "ceebcd6a96c9e391756f94226eee3d51047b62a9ebd1fcc8eea05c34d3aaf035",
    _UPDATE: "33e54cd831bb73a8aac027110a464a1e84f523878b555ce39ce585b912e2c2d2",
    _BASE + "3191": "85d79da719130821f074d8923747789cf0f9d1db9870f6b726a21cfa254579c6",
    _BASE + "6656": "5a104365641066bb8df1708b6b512018122948cab22d4d3436a1cb3828817cb6",
}
ARCHITECT = "Hariri Pontarini Architects"
POSTED, CLOSED = "2023-09-26", "2023-10-24"
_PROJECT = "design development options and feasibility analysis for the Black Creek Pioneer Village parking facility"
_CLIENT = "on behalf of Toronto and Region Conservation Authority (TRCA)"
# One-based contract slot, raw reference, source title, stated buyer and previous key.
_CLAIMS = {
    REPORT: (1, "RFP", "Architectural services, " + _PROJECT, "CreateTO " + _CLIENT, REPORT),
    _MINUTES: (6, None, "Architectural services and " + _PROJECT, "CreateTO, " + _CLIENT, _MINUTES + "#6"),
    _UPDATE: (1, "RFP for Architectural Services",
              "Architectural Services for The Village at Black Creek parking facility feasibility analysis "
              "and potential planning application process", "CreateTO", "RFP FOR ARCHITECTURAL SERVICES"),
}


class Review:
    def __init__(self):
        self.retired = {}

    def apply(self, row, contracts):
        url = row["url"]
        if url not in _CLAIMS:
            return
        slot, reference, title, buyer, key = _CLAIMS[url]
        matches = [i for i, c in enumerate(contracts, 1) if c.get("title") == title or any(
            a["supplier_name"].startswith(ARCHITECT) for a in c.get("awards", []))]
        if not matches:
            return  # Partial minutes can cover unrelated items only.
        claim = contracts[matches[0] - 1]
        posted, closed = (POSTED, CLOSED) if url == REPORT else (None, None)
        later = url == _UPDATE
        expected = dict(reference=reference, title=title, buyer=buyer, posted_date=posted, closed_date=closed,
                        decision_body="evaluation committee" if later else "Board of Directors",
                        decision_date=None if later else "2024-01-26", award_date=None,
                        declared_submissions=None if url == _MINUTES else 15, stage="single_stage",
                        solicitation_type="RFP")
        awards = [(a["supplier_name"], a.get("amount_raw"), a.get("amount_basis"), a.get("contingency_raw"),
                   bool(a.get("value_confidential"))) for a in claim.get("awards", [])]
        if (matches != [slot] or row["sha256"] != DOCUMENTS[url] or row["reference"]
                or (url != _MINUTES and len(contracts) != 1)
                or any(claim.get(k) != v for k, v in expected.items())
                or any(claim.get(k) for k in ("bids", "prequalified", "invited_to_tender"))
                or awards != [(ARCHITECT + (" (HPA)" if later else ""), None, None, None, False)]):
            raise ValueError(f"Reviewed Black Creek information report changed at {url}")
        # Preserve the slot so that other items keep their report-based references.
        claim["awards"] = []
        self.retired[key, title, posted, closed] = url, awards[0][0], claim.get("decision_date")

    def cleanup(self, conn, buyer_id):
        # When the only award was an information report, the general
        # reconstruction has no rows to write. Withdraw just the old claim.
        for alias, (url, supplier, day) in self.retired.items():
            conn.execute(
                """DELETE FROM agency_award WHERE buyer_id=? AND source='trca_board' AND native_ref=?
                   AND report_url=? AND staff_report_url IS NULL AND supplier_name_raw=?
                   AND award_amount IS NULL AND award_date IS ? AND lot IS NULL""",
                (buyer_id, alias[0], url, supplier, day),
            )
            retire_empty_alias(conn, buyer_id, "trca_board", *alias)
