"""Resolve City Council references without changing the identifiers printed on bids."""

from collections import Counter, defaultdict
from importlib import resources
import tomllib

from toronto_bids.linking import archived_calls


def _review_matches(conn, ref, review):
    target, panel = review["document_number"], review["panel_document_number"]
    if not conn.execute(
        "SELECT 1 FROM solicitation WHERE document_number=? AND odata_id=? AND source='odata' "
        "AND NOT EXISTS (SELECT 1 FROM solicitation WHERE document_number=?)",
        (target, review["odata_id"], panel),
    ).fetchone():
        return False
    reports = conn.execute(
        "SELECT document_number, url, sha256 FROM background_pdf WHERE reference=? "
        "AND kind='bgrd' AND (http_status IS NULL OR http_status NOT IN (404, 410))",
        (ref,),
    )
    if list(map(tuple, reports)) != [(target, review["report_url"], review["report_sha256"])]:
        return False

    # A new row on the same agenda item could be a different competition.
    bids = conn.execute(
        "SELECT document_number, source, bidder_name_raw FROM bid WHERE reference=?", (ref,)
    )
    return Counter(map(tuple, bids)) == Counter(
        (panel, "bid_award_panel", name) for name in review["bidders"]
    )


def council_document_links(conn) -> dict[str, str]:
    """Link only single-document council items or independently reviewed panel aliases."""
    candidates = defaultdict(set)
    for ref, doc in conn.execute(
        "SELECT reference, document_number FROM bid "
        "WHERE reference IS NOT NULL AND document_number IS NOT NULL "
        "UNION SELECT reference, document_number FROM solicitation_link WHERE method!=?",
        (archived_calls.METHOD,),
    ):
        candidates[ref].add(doc)
    for ref, target in archived_calls.verified_links(conn):
        candidates[ref] = {target}

    labels = resources.files("toronto_bids.data").joinpath("panel_aliases.toml")
    for ref, review in tomllib.loads(labels.read_text()).items():
        docs = candidates.get(ref, set())
        panel, target = review["panel_document_number"], review["document_number"]
        if panel in docs and docs <= {panel, target} and _review_matches(conn, ref, review):
            candidates[ref] = {target}
    return {ref: next(iter(docs)) for ref, docs in candidates.items() if len(docs) == 1}
