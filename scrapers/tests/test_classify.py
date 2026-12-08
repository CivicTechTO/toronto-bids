import pytest

from toronto_bids.classify import char_wb_ngrams, default_classifier
from toronto_bids.extraction import _count_uncached, extract_corpus


class FakeClient:
    def __init__(self):
        self.calls = []

    def extract(self, text):
        self.calls.append(text)
        return {"contracts": []}


PROCUREMENT_TEXT = (
    "STAFF REPORT\nAward of Contract - Request for Tender No. 10034756\n"
    "RECOMMENDATION: THAT the contract be awarded to Acme Construction Ltd., the lowest "
    "compliant bidder, at a total cost of $1,234,567.00, net of applicable taxes.\n"
    "Four (4) bids were received:\nAcme Construction Ltd. $1,234,567.00\n"
    "Beta Builders Inc. $1,300,000.00\nGamma Paving Ltd. $1,450,000.00\n"
)

PERMIT_TEXT = (
    "STAFF REPORT\nSECTION 28 PERMIT APPLICATIONS\n"
    "Ontario Regulation 166/06 — Development, Interference with Wetlands and Alterations "
    "to Shorelines and Watercourses.\n"
    "Application No. 0123/22/TOR — Residential addition and rear deck at 42 Maple Avenue, "
    "City of Toronto (Don River Watershed). Permit approved by Executive Committee.\n"
    "Conservation Authorities Act — Floodplain hazard line and setback review.\n"
)


def test_char_wb_ngrams_matches_scikit_learn():
    assert char_wb_ngrams("Hi", 3, 5) == [" hi", "hi ", " hi "]
    assert char_wb_ngrams("a  b", 3, 3) == [" a ", " b "]


def test_default_classifier_distinguishes_procurement_from_permit():
    clf = default_classifier()
    assert not clf.is_confidently_non_procurement(PROCUREMENT_TEXT)
    assert clf.is_confidently_non_procurement(PERMIT_TEXT)


def test_default_classifier_handles_long_preamble_and_governance_reports():
    clf = default_classifier()
    long_preamble = ("ROUTINE BACKGROUND INFORMATION AND CONTEXT.\n" * 120)  # > 5,000 chars
    assert not clf.is_confidently_non_procurement(long_preamble + PROCUREMENT_TEXT)
    governance_text = (
        "STAFF REPORT\n2026 Annual Operating Budget and Strategic Plan Update\n"
        "To: Board of Directors\nRECOMMENDATION: THAT the Board receive the 2026 "
        "year-to-date operating variance report and financial statements for information.\n"
        "Quarter 3 revenues were 2.4% above plan due to higher visitor attendance.\n"
    )
    assert clf.is_confidently_non_procurement(governance_text)


def _insert(conn, url, sha, text, kind="agency_board"):
    conn.execute(
        "INSERT INTO background_pdf (url, kind, sha256, text) VALUES (?, ?, ?, ?)",
        (url, kind, sha, text),
    )
    conn.commit()


TRCA = "https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId="


@pytest.mark.parametrize(
    "doc_kind, label, expected_calls, expected_clf_skip, expected_label_skip",
    [
        ("permit", None, 0, 1, 0),
        ("procurement", None, 1, 0, 0),
        ("permit", True, 1, 0, 0),
        ("procurement", False, 0, 0, 1),
    ],
)
def test_label_vs_classifier_precedence(
    conn, doc_kind, label, expected_calls, expected_clf_skip, expected_label_skip
):
    text = PERMIT_TEXT if doc_kind == "permit" else PROCUREMENT_TEXT
    url = f"{TRCA}{doc_kind}_{label}"
    _insert(conn, url, f"sha_{doc_kind}_{label}", text)
    labels = {} if label is None else {url: label}
    client = FakeClient()
    logged = []

    stats = extract_corpus(conn, "trca", client=client, labels=labels, log=logged.append)

    assert len(client.calls) == expected_calls
    assert stats["skipped_classifier"] == expected_clf_skip
    assert stats["skipped_classification"] == expected_label_skip
    assert any("classifier: skipped" in m for m in logged) is bool(expected_clf_skip)


def test_award_summary_corpus_is_never_classifier_gated(conn):
    _insert(conn, "https://example.com/form.pdf", "s5", PERMIT_TEXT, kind="award_summary")
    client = FakeClient()

    stats = extract_corpus(conn, "award_summary", client=client, labels={})

    assert len(client.calls) == 1
    assert stats["skipped_classifier"] == 0


def test_count_uncached_agrees_with_extract_corpus(conn):
    _insert(conn, TRCA + "6", "s6", PERMIT_TEXT)
    _insert(conn, TRCA + "7", "s7", PROCUREMENT_TEXT)
    _insert(conn, TRCA + "8", "s8", PROCUREMENT_TEXT)
    labels = {TRCA + "8": False}

    uncached = _count_uncached(conn, "trca", labels)
    client = FakeClient()
    stats = extract_corpus(conn, "trca", client=client, labels=labels)

    assert uncached == stats["extracted"] == len(client.calls) == 1


def test_keyless_run_with_only_classifier_skipped_docs_does_not_raise(conn, monkeypatch):
    from toronto_bids.extraction import extract_and_backfill

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    _insert(conn, TRCA + "9", "s9", PERMIT_TEXT)
    logged = []

    extract_and_backfill(conn, "trca", log=logged.append)

    assert any("all documents cached" in m for m in logged)
