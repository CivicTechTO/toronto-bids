"""Conservative per-agency reference normalization."""
import re
import uuid


_TCHC_RFX = re.compile(
    r"\b(RF(?:P|Q|VQ|PQ|T|R|S|QL|EOI|I))[\s-]*"
    r"([0-9]{4,5}(?:\s*-\s*[0-9]+)?|RP-?[0-9]+|[0-9]{2}-[0-9]{3})"
    r"(?:[\s-]+(PP))?\b",
    re.I,
)
_TPL_MODERN_RFX = re.compile(
    r"\b(\d{2,4}-\d{2}-TPL-RF(?:P|T|Q|SQ|VQ|PQ|I|EOI))\b",
    re.I,
)
_TPL_LEGACY_RFX = re.compile(r"\bTPL[\s-]+(\d{2,4}-20\d{2})\b", re.I)
_TPS_RFX = re.compile(r"\b(\d{8})\s*(?:[-–—]|â\x80\x93)\s*(\d{2})\b")


def normalize_agency_reference(buyer_slug, raw):
    text = " ".join(str(raw or "").split()).strip()
    if text.lower() in {"", "unknown", "none", "null", "n/a", "not stated", "not provided",
                        "not applicable", "rfp", "rft", "rfq", "request for quotation",
                        "new agreement", "direct award", "sole source", "single source",
                        "change order", "non-competitive"}:
        return None
    if re.match(r"https?://", text, re.I):
        return text  # Report-URL fallbacks are case-sensitive.
    # Portal GUIDs are opaque; do not match embedded 8-digit TRCA numbers.
    try:
        uuid.UUID(text)
        return text.upper()
    except ValueError:
        pass
    if buyer_slug == "trca":
        refs = set(re.findall(r"(?<![A-Za-z0-9_])\d{8}(?:[_-]\d+)?(?![A-Za-z0-9_])", text))
        if len(refs) > 1:
            raise ValueError(f"ambiguous TRCA reference {text!r}")
        if refs:
            return refs.pop()
    elif buyer_slug == "exhibition-place":
        refs = set(re.findall(r"\bEP\d+-\d{4}\b", text.upper()))
        if len(refs) > 1:
            raise ValueError(f"ambiguous EP reference {text!r}")
        if refs:
            return refs.pop()
        match = re.fullmatch(r"Contract\s+(?:No\.?|#)\s*([0-9][0-9A-Za-z-]{3,})", text, re.I)
        if match:
            return match[1].upper()
    elif buyer_slug == "toronto-community-housing":
        refs = set()
        for prefix, num, suffix in _TCHC_RFX.findall(text):
            clean_num = re.sub(r"\s*-\s*", "-", num.upper())
            if clean_num.startswith("RP") and not clean_num.startswith("RP-"):
                clean_num = "RP-" + clean_num[2:]
            canon = f"{prefix.upper()} {clean_num}"
            if suffix:
                canon += f"-{suffix.upper()}"
            refs.add(canon)
        if len(refs) > 1:
            raise ValueError(f"ambiguous TCHC reference {text!r}")
        if refs:
            return refs.pop()
    elif buyer_slug == "toronto-public-library":
        refs = {m.upper() for m in _TPL_MODERN_RFX.findall(text)}
        refs.update(f"TPL {m.upper()}" for m in _TPL_LEGACY_RFX.findall(text))
        if len(refs) > 1:
            raise ValueError(f"ambiguous TPL reference {text!r}")
        if refs:
            return refs.pop()
    elif buyer_slug == "toronto-police-service":
        refs = {f"{num}-{yr}" for num, yr in _TPS_RFX.findall(text)}
        if len(refs) > 1:
            raise ValueError(f"ambiguous TPS reference {text!r}")
        if refs:
            return refs.pop()
    return text.upper()


def comparison_reference(buyer_slug, raw):
    """Recognize possible reposts or overlapping awards without re-keying the source."""
    if buyer_slug == "exhibition-place" and raw:
        # The service calls use EXP yyyy-nn or RFP #yyyy-nn. Construction
        # tenders use EPnnn-yyyy. Keep the printed series distinct.
        number = re.fullmatch(
            r"(?:RF[A-Z]+\s+)?(EXP|EP|RF[A-Z]+)\s*#?\s*(\d{3,4})\s*[-–—]\s*(\d{2,4})",
            raw.strip(), re.I,
        )
        if number:
            return f"{number[1].upper()}{number[2]}-{number[3]}"
    if buyer_slug == "toronto-community-housing" and raw:
        # Housing's annual reports and Board agendas vary in how they introduce
        # the number. Keep the call type, phase and PP suffix in the comparison.
        raw = re.sub(r"\b(RF[A-Z]{1,3})\s*(?:#|No\.?\s*)\s*(?=\d)", r"\1 ", raw, flags=re.I)
    return normalize_agency_reference(buyer_slug, raw)


def report_reference(council_reference, url):
    """Return an uppercase council item reference if present, else the report URL."""
    ref = " ".join((council_reference or "").split()).upper()
    if re.fullmatch(r"\d{4}\.(?:EP|ZB|PA|TTC)\d+\.\d+(?:\.\d+)*", ref):
        return ref
    return url


def normalize_stored_references(conn, buyer_slug, buyer_id, source, *, deferred_refs=()):
    """Re-key deterministic reference aliases inside the caller's transaction.

    Merges colliding rows by keeping canonical non-null values, filling NULLs from the
    alias, and spanning min(first_seen)/max(last_seen). Defer calls with pending
    lot evidence so that distinct prices cannot collapse under one flat key.
    """
    keys = {
        "agency_solicitation": ("buyer_id", "native_ref"),
        "agency_bid": ("buyer_id", "native_ref", "bidder_name_raw", "source", "lot"),
        "agency_award": ("buyer_id", "native_ref", "supplier_name_raw", "award_amount", "source", "lot"),
    }
    counts = {"normalized": 0, "merged": 0}
    for table, key in keys.items():
        ids = conn.execute(f"SELECT id FROM {table} WHERE buyer_id=? AND source=? ORDER BY id",
                           (buyer_id, source)).fetchall()
        for (row_id,) in ids:
            row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (row_id,)).fetchone()
            if row is None:
                continue
            old = dict(row)
            try:
                ref = normalize_agency_reference(buyer_slug, old["native_ref"])
            except ValueError:
                continue  # Keep ambiguous references unchanged.
            if not ref or ref == old["native_ref"] or ref in deferred_refs:
                continue
            new = old | {"native_ref": ref}
            # Match the expression indexes in schema.sql, including a missing lot.
            where = " AND ".join(
                f"COALESCE({column}, '') = COALESCE(?, '')"
                if column in ("lot", "supplier_name_raw", "award_amount") else f"{column} IS ?"
                for column in key
            )
            found = conn.execute(f"SELECT * FROM {table} WHERE {where}",
                                 tuple(new[column] for column in key)).fetchone()
            if found is None:
                conn.execute(f"UPDATE {table} SET native_ref=? WHERE id=?", (ref, row_id))
            else:
                canonical = dict(found)
                merged = {column: value if column in key or value is not None else old[column]
                          for column, value in canonical.items() if column != "id"}
                if table == "agency_bid" and canonical["bid_price"] is not None:
                    merged["bid_price_numeric"] = canonical["bid_price_numeric"]
                if table == "agency_award" and (canonical["staff_report_url"] or old["staff_report_url"]):
                    decision = canonical if canonical["staff_report_url"] else old
                    for column in ("award_date", "report_url", "staff_report_url", "value_confidential"):
                        merged[column] = decision[column]
                merged["first_seen"] = min(old["first_seen"], canonical["first_seen"])
                merged["last_seen"] = max(old["last_seen"], canonical["last_seen"])
                conn.execute(f"UPDATE {table} SET " + ", ".join(f"{c}=?" for c in merged)
                             + " WHERE id=?", (*merged.values(), canonical["id"]))
                conn.execute(f"DELETE FROM {table} WHERE id=?", (row_id,))
                counts["merged"] += 1
            counts["normalized"] += 1
    return counts
