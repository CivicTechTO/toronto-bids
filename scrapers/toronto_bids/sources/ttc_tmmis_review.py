"""Current TTC approvals and submissions verified against TMMIS reports and decisions."""

from importlib import resources
import tomllib

from toronto_bids.extract import EXTRACTOR_VERSION, cached_contracts
from toronto_bids.models import AgencySolicitation
from toronto_bids.sources.reviewed import retire_empty_alias
from toronto_bids.store.db import upsert_row


_ITEM = "https://secure.toronto.ca/council/agenda-item.do?item="
_DATA = resources.files("toronto_bids.data").joinpath("ttc_tmmis_review.toml")
_REPORTS = {int(k): v for k, v in tomllib.loads(_DATA.read_text(encoding="utf-8")).items()}
_BY_URL = {v["url"]: doc for doc, v in _REPORTS.items()}
_SOURCE = "ttc_tmmis_board"
_CLEANING = ("https://www.toronto.ca/legdocs/mmis/2026/ttc/bgrd/backgroundfile-289561.pdf",
             "e1fb68bba4275a6e62fa0dec37ad231260b42df66cfa9b4006e75fbd56746c21")
_NOVEMBER = "https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2023/November-22/"
_HYDRO_DECISION = (
    _NOVEMBER + "2077_7_Bloor_Yonge_Capacity_Improvements_Procurement.pdf"
    "?rev=6caf5137e3e04341984d0fd4d3741e7e&hash=87CB8C63397296B467F921906F7C9907",
    "d8787e216aa92dcee799951a9c61b627f051bc2e4121c295a67c9dd6922b832c", "ttc_archive_decision",
)
_HYDRO_OFFER = (
    _NOVEMBER + "7_BYCI_PA_for_Toronto_Hydro_Offer_to_Connect_Agreement.pdf"
    "?rev=f952bf9ea48b44249e3940234f3038c7&hash=57431744A4FF5EF56826199108B35528",
    "1143d87cb99f23de9d418c1e004843893aee2b9458398feb1fc9373064d568c9", "ttc_archive_report",
)
_HYDRO_REF = "THO2022-00035C"
_SAP_REF = "P25SY23276"
_SAP_DATES = ("2023-11-03", "2024-01-29")
_SAP_APPENDIX = (
    "https://www.toronto.ca/legdocs/mmis/2025/ttc/bgrd/backgroundfile-254394.pdf",
    "5fcc43ba88be599718100eee1199991c245a3d553b3c671f90fd8e6f4828a88b",
)
_PRIOR_AWARDS = {
    "S85-45": ("2022-05-18", "$22,500,000.00"),
    "S40-14": ("2023-07-12", "$9,914,055.00"),
}


def _validate(doc, row, contracts):
    expected = _REPORTS[doc]
    refs = [c.get("reference") for c in contracts]
    awards = [(i, a["supplier_name"], a.get("amount_raw"), bool(a.get("value_confidential")))
              for i, c in enumerate(contracts, 1) for a in c.get("awards", [])]
    bids = [(i, b["supplier_name"], b.get("amount_raw"), b.get("status"))
            for i, c in enumerate(contracts, 1) for b in c.get("bids", [])]
    if (row["sha256"] != expected["sha256"] or refs != [r or None for r in expected["references"]]
            or awards != [(i, n, p or None, expected.get("confidential", False)) for i, n, p in expected["awards"]]
            or bids != [(1, n, p or None, s) for n, p, s in expected.get("bids", [])]):
        raise RuntimeError(f"Reviewed TTC record changed in report {doc}")


def _submissions(doc, bids):
    if doc in (252205, 252232):
        for b in bids:
            b["price_header"] = "Total Bid Price" if doc == 252205 else "Total Bid price"
    elif doc == 253276:
        # All three qualified. Only Damera and CityView submitted final forms.
        for b in bids:
            b["result_stage"] = ("Stage 1 qualification, withdrew before final submissions"
                                 if b["status"] == "withdrawn" else "Stage 3 final submissions")
    elif doc == 253278:
        # Both commercially compliant proposals were ranked for negotiations.
        for b in bids:
            b.update(status="compliant", result_stage="Ranked development phase proposals")
    elif doc == 254393:
        for b, stage in zip(bids, ("Stage II rated criteria", "Stage V ranking and selection for negotiations",
                                   "Stage IV pricing", "Stage IV pricing"), strict=True):
            b["result_stage"] = stage
    elif doc in (254395, 254414):
        # The approved initial limits include demand contingency. Neither
        # report prints the amounts in the original submissions.
        for b in bids:
            b.update(amount_raw=None, amount_basis=None, price_header=None)
    elif doc == 285843:
        for b in bids:
            b["result_stage"] = ("Stage VI negotiations" if b["status"] == "compliant"
                                 else "Passed mandatory requirements")


def _primary(available, doc):
    record = _REPORTS[doc]
    _, supplier, price = record["awards"][0]
    return available(record["url"], record["sha256"], award=(supplier, price))


def _approval(contract, doc):
    approved = _REPORTS[doc]
    contract.update(decision_date=approved["date"], award_report_url=_ITEM + approved["item"])


def _bloor_recap(contract, available):
    # The presentation and project updates repeat the February 2025 decision.
    # Even a partial archive can identify it under the contract's printed key.
    if _primary(available, 253278):
        contract["awards"] = []
        return
    _approval(contract, 253278)
    contract.update(reference="C82PB24097",
                    title="Bloor-Yonge Capacity Improvements Progressive Design-Build Development Phase",
                    awards=[{"supplier_name": "Kenaidan Murphy Joint Venture", "amount_raw": "$154,600,000.00"}])


def _hydro_documents(conn):
    return all(conn.execute(
        "SELECT 1 FROM background_pdf WHERE url=? AND sha256=? AND kind=? AND http_status IS NULL", evidence,
    ).fetchone() for evidence in (_HYDRO_DECISION, _HYDRO_OFFER))


def _bloor_history(conn, contracts, available):
    legal, engineer, early_works, hydro, development = contracts
    _bloor_recap(development, available)
    for contract in (engineer, early_works):
        date, price = _PRIOR_AWARDS[contract["reference"]]
        # These two awards may already be covered by the earlier TTC archive.
        if conn.execute(
            """SELECT 1 FROM agency_award a JOIN buyer b ON a.buyer_id=b.id
               WHERE b.slug='toronto-transit-commission' AND a.source='ttc_board' AND a.native_ref=?
               AND a.supplier_name_raw=? AND a.award_date=? AND a.award_amount=?""",
            (contract["reference"], contract["awards"][0]["supplier_name"], date, price),
        ).fetchone():
            contract["awards"] = []
        else:
            contract["decision_date"] = date

    hydro["decision_date"] = "2023-11-22"
    if _hydro_documents(conn):
        if conn.execute(
            """SELECT 1 FROM agency_solicitation s JOIN buyer b ON b.id=s.buyer_id
               WHERE b.slug='toronto-transit-commission' AND s.native_ref=?
                 AND (s.source IS NOT ? OR s.title IS NOT ?)""",
            (_HYDRO_REF, _SOURCE, hydro.get("title")),
        ).fetchone():
            raise RuntimeError(f"Conflicting TTC offer reference {_HYDRO_REF}")
        hydro.update(reference=_HYDRO_REF, award_report_url=_HYDRO_DECISION[0])
        hydro["awards"][0]["amount_raw"] = "$5,666,370.79"

    # Attachment 1 separates the original limit, a March 2024 increase
    # under staff authority and a further Board amendment in February 2025.
    legal["decision_date"] = "2022-05-01"
    contracts.append({
        "title": "March 2024 increase for Bloor-Yonge Capacity Improvements legal services",
        "awards": [{"supplier_name": legal["awards"][0]["supplier_name"], "amount_raw": "$1 million"}],
    })


def _sap_reference(conn, buyer_id, contract):
    # The fairness monitor names this procurement on the cover of Appendix A.
    # The contract and its four submissions come from the staff report.
    if not conn.execute(
        "SELECT 1 FROM background_pdf WHERE url=? AND sha256=? AND kind='agency_board' AND http_status IS NULL",
        _SAP_APPENDIX,
    ).fetchone():
        return
    dates = contract.get("posted_date"), contract.get("closed_date")
    prior = conn.execute(
        "SELECT posted_date, closing_date, source, title, portal_url FROM agency_solicitation "
        "WHERE buyer_id=? AND native_ref=?",
        (buyer_id, _SAP_REF),
    ).fetchone()
    if dates != _SAP_DATES or (prior and tuple(prior) != (*_SAP_DATES, _SOURCE, contract.get("title"), None)):
        raise RuntimeError(f"Conflicting TTC competition for {_SAP_REF}")
    contract["reference"] = _SAP_REF


def align_sap_reference(conn, buyer_id, bids, awards):
    """Keep row identity and any curated supplier IDs when the appendix appears or disappears."""
    url = _REPORTS[254393]["url"]
    keys = {b.native_ref for b in bids if b.report_url == url}
    keys.update(a.native_ref for a in awards if a.staff_report_url == url)
    if not keys:
        return
    if len(keys) != 1 or not keys <= {url, _SAP_REF}:
        raise RuntimeError(f"Inconsistent TTC keys for {_SAP_REF}")
    target, = keys
    original = url if target == _SAP_REF else _SAP_REF
    for table, report in (("agency_bid", "report_url"), ("agency_award", "coalesce(staff_report_url,report_url)")):
        found = conn.execute(
            f"""SELECT DISTINCT native_ref, {report} FROM {table}
                WHERE buyer_id=? AND source=? AND native_ref IN (?,?)""",
            (buyer_id, _SOURCE, url, _SAP_REF),
        ).fetchall()
        if len(found) > 1 or (found and found[0][1] != url):
            raise RuntimeError(f"Conflicting TTC records for {_SAP_REF}")
        if found and found[0][0] == original:
            conn.execute(f"UPDATE {table} SET native_ref=? WHERE buyer_id=? AND source=? AND native_ref=?",
                         (target, buyer_id, _SOURCE, original))


def review_contracts(row, contracts, *, conn, available, buyer_id):
    if (row["url"], row["sha256"]) == _CLEANING:
        # Page 3 explicitly mentions Cheema's original bid and identifies TBM
        # as the next lowest bidder. Awards in the two periods have different prices.
        matches = [c for c in contracts if c.get("reference") == "T62CZ25297"]
        if (len(matches) != 1 or matches[0].get("declared_submissions") != 6 or matches[0].get("bids")
                or matches[0].get("decision_date") != "2026-02-24"
                or [(a["supplier_name"], a.get("amount_raw")) for a in matches[0].get("awards", [])]
                != [("TBM SERVICE GROUP INC.", "$19,540,000")]):
            raise RuntimeError("Reviewed TTC washroom cleaning competition changed in report 289561")
        matches[0]["bids"] = [
            {"supplier_name": name, "status": "not_stated", "result_stage": "Original cleaning tender"}
            for name in ("Cheema Cleaning Services Ltd.", "TBM SERVICE GROUP INC.")
        ]
        return contracts
    doc = _BY_URL.get(row["url"])
    if doc is None:
        return contracts
    _validate(doc, row, contracts)
    first = contracts[0]
    if "item" in _REPORTS[doc]:
        for contract in contracts:
            _approval(contract, doc)
        _submissions(doc, first.get("bids", []))

    if doc == 254393:
        _sap_reference(conn, buyer_id, first)
    elif doc == 254422:
        if _primary(available, 252205):
            first["awards"] = []
        else:
            _approval(first, 252205)
            first["awards"][0]["amount_raw"] = "$15,029,000.00"
    elif doc == 253379:
        first["awards"] = []  # Presentation recommending the development phase.
    elif doc in (254430, 256387):
        _bloor_recap(first, available)
    elif doc == 287280:
        _bloor_history(conn, contracts, available)
    elif doc == 257192:
        first["decision_date"] = "2025-06-05"
    elif doc == 264670:
        # The earlier May motion delegated authority. The actual award came in June.
        if _primary(available, 257192):
            first["awards"] = []
        else:
            first["decision_date"] = "2025-06-05"
    elif doc == 257222:
        first["awards"] = []  # Forecast for 105 buses. The actual orders have their own keys.
    elif doc == 258222:
        for contract in contracts[4:]:
            contract["awards"] = []  # The last two increases cover seven unnamed companies.
    elif doc == 260684:
        first["awards"] = []  # Delegation subject to negotiations.
        first["bids"][0]["result_stage"] = "Advance contract award notice"
        contracts.append({
            "reference": "R01AD22728", "title": "Request for information on in-tunnel advertising",
            "bids": [{"supplier_name": name, "result_stage": "Request for information", "status": "not_stated"}
                     for name in ("Pattison", "adtrackmedia")],
        })
    return contracts


def _pending_hydro(conn, buyer_id, prior, hydro):
    # The previous history justifies the dated recipient while its replacement
    # is pending. Both original documents still have to support the deposit.
    if _hydro_documents(conn):
        return
    ref = prior["url"] + "#4"
    if conn.execute(
        """UPDATE agency_award SET native_ref=?, award_amount=NULL, award_amount_numeric=NULL,
               report_url=?, staff_report_url=NULL
           WHERE buyer_id=? AND source=? AND native_ref=? AND supplier_name_raw=?
             AND award_date='2023-11-22' AND award_amount='$5,666,370.79' AND value_confidential=0
             AND report_url=? AND staff_report_url=?""",
        (ref, prior["url"], buyer_id, _SOURCE, _HYDRO_REF, hydro["awards"][0]["supplier_name"],
         _HYDRO_DECISION[0], prior["url"]),
    ).rowcount:
        title = hydro.get("title")
        upsert_row(conn, AgencySolicitation(buyer_id, ref, title, status="awarded", source=_SOURCE), overwrite=False)
        retire_empty_alias(conn, buyer_id, _SOURCE, _HYDRO_REF, title)


def _pending_recaps(conn, buyer_id, active):
    # During the first upgrade the sweep can protect an old project recap
    # while a separate, complete approval is already available. Only remove
    # that exact historic claim after finding both the old cache and replacement.
    for doc, slots in {253379: [1], 254422: [1], 254430: [1], 256387: [1],
                       264670: [1], 287280: [2, 3, 5]}.items():
        if doc in active:
            continue
        report = _REPORTS[doc]
        prior = conn.execute(
            """SELECT p.url, e.sha256, e.result_json FROM background_pdf p
               JOIN extraction_cache e ON e.sha256=? AND e.extractor_version=?
               WHERE p.url=? AND p.kind='agency_board'
               AND NOT EXISTS (SELECT 1 FROM extraction_cache
                               WHERE sha256=p.sha256 AND extractor_version=e.extractor_version)""",
            (report["sha256"], EXTRACTOR_VERSION, report["url"]),
        ).fetchone()
        if not prior:
            continue
        contracts = cached_contracts(prior)
        _validate(doc, prior, contracts)
        if doc == 287280:
            _pending_hydro(conn, buyer_id, prior, contracts[3])
        for slot in slots:
            c = contracts[slot - 1]
            award = c["awards"][0]
            ref = c.get("reference")
            if ref in _PRIOR_AWARDS:
                source = "ttc_board"
                date, price = _PRIOR_AWARDS[ref]
                supplier = award["supplier_name"]
            else:
                source = _SOURCE
                ref = ref or "C82PB24097"
                primary = {"GR1-59": 252205, "C82PB24097": 253278, "J35-13": 257192}[ref]
                if primary not in active:
                    continue
                _, supplier, price = _REPORTS[primary]["awards"][0]
                date = _REPORTS[primary].get("date", "2025-06-05")
            old = c.get("reference") or (prior["url"] if len(contracts) == 1 else f"{prior['url']}#{slot}")
            conn.execute(
                """DELETE FROM agency_award WHERE buyer_id=? AND source=? AND native_ref=?
                   AND report_url=? AND staff_report_url IS NULL AND value_confidential=0
                   AND supplier_name_raw=? AND award_amount IS ? AND award_date IS ?
                   AND EXISTS (SELECT 1 FROM agency_award a WHERE a.buyer_id=? AND a.source=?
                               AND a.native_ref=? AND a.supplier_name_raw=? AND a.award_amount=? AND a.award_date=?)""",
                (buyer_id, _SOURCE, old, prior["url"], award["supplier_name"], award.get("amount_raw"),
                 c.get("decision_date"), buyer_id, source, ref, supplier, price, date),
            )
            if not c.get("reference"):
                retire_empty_alias(conn, buyer_id, _SOURCE, old, c.get("title"))


def cleanup_solicitations(conn, buyer_id, *, rows):
    # Preserve existing user titles, linked notices and other purchases.
    _pending_recaps(conn, buyer_id, {_BY_URL.get(r["url"]) for r in rows})
    aliases = {253379: [1], 254430: [1], 256387: [1], 257222: [1], 258222: [5, 6], 287280: [4, 5]}
    for row in rows:
        doc = _BY_URL.get(row["url"])
        if doc == 254393:
            title = cached_contracts(row)[0].get("title")
            for ref in (row["url"], _SAP_REF):
                retire_empty_alias(conn, buyer_id, _SOURCE, ref, title, *_SAP_DATES)
        if doc == 260684:
            conn.execute(
                """UPDATE agency_solicitation AS s SET status=NULL
                   WHERE buyer_id=? AND source=? AND native_ref='R01AD25638' AND status='awarded'
                     AND NOT EXISTS (SELECT 1 FROM agency_award a
                                     WHERE a.buyer_id=s.buyer_id AND a.native_ref=s.native_ref)""",
                (buyer_id, _SOURCE),
            )
        if doc in aliases:
            contracts = cached_contracts(row)
            for index in aliases[doc]:
                ref = row["url"] if len(contracts) == 1 else f"{row['url']}#{index}"
                retire_empty_alias(conn, buyer_id, _SOURCE, ref, contracts[index - 1].get("title"))
            if doc == 287280:
                # If either original document disappears the history still
                # proves the recipient, but cannot establish the offer number.
                retire_empty_alias(conn, buyer_id, _SOURCE, _HYDRO_REF, contracts[3].get("title"))
