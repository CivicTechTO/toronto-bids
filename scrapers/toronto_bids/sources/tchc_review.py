"""Reconcile TCHC reports, recorded decisions and repeated purchase histories."""

from decimal import Decimal, ROUND_HALF_UP
from importlib import resources
import tomllib

from toronto_bids.extract import EXTRACTOR_VERSION, cached_contracts
from toronto_bids.linking.agency_portal import reviewed_links
from toronto_bids.linking.agency_reference import comparison_reference, normalize_agency_reference
from toronto_bids.sources import tchc_awards, tchc_decisions
from toronto_bids.sources.reviewed import remove_orphan, retire_empty_alias

BASE = tchc_decisions.BASE
REPORTS = tomllib.loads(resources.files("toronto_bids.data").joinpath("tchc_review.toml").read_text())
_KEYS = {(BASE + doc["file"], doc["sha256"]): key for key, doc in REPORTS.items()}
_REVIEWED_URLS = {
    BASE + doc["file"] for doc in REPORTS.values()
    if {"selected", "sites", "purchases", "groups", "earlier", "expected_title"} & doc.keys()
    or doc.get("repeat") == "laundry"
}
_MINUTES = {
    "2021-05-18": "2023-11/item_2c_-_public_bifac_minutes_-_may_18_2021_final_a.pdf",
    "2021-06-15": "2023-11/item_2c_-_public_boad_of_directors_minutes_june_15_2021_final_a.pdf",
    "2021-06-23": "2023-11/item_2c_-_public_bifac_minutes_-_june_23_2021_final_a.pdf",
    "2021-10-07": "2023-11/item_2c_-_public_boad_of_directors_minutes_october_7_2021_-_final_a.pdf",
    "2021-12-09": "2023-11/item_2c_-_public_boad_of_directors_minutes_december_9_2021_a.pdf",
    "2022-04-08": "2023-11/item_4_-_public_bifac_minutes_-_april_8_2022_v2_0_a.pdf",
    "2022-04-25": "2023-11/item_4_-_public_bifac_minutes_-_april_25_2022_v2_0_a.pdf",
    "2022-09-29": "2023-11/item_4_-_public_boad_of_directors_minutes_-_september_29_2022_final1_a.pdf",
    "2022-12-08": "2023-11/item_4_-_public_boad_of_directors_minutes_-_december_8_2022_final_1_1_a.pdf",
    "2023-06-27": "2023-07/item_4_-_public_board_minutes_-_june_27_2023_r.pdf",
    "2023-10-27": "2023-11/item_4_-_public_board_minutes_-_october_27_2023_r.pdf",
    "2024-02-09": "2024-03/item_4_-_public_bifac_minutes_-_february_9_2024_2.pdf",
    "2025-07-07": "2025-09/item_4_-_bifac_public_meeting_minutes_of_july_7_2025.pdf",
}


def _observed(contracts):
    return [[a.get("supplier_name"), a.get("amount_raw")]
            for c in contracts for a in c.get("awards", [])]


def _fire_bids(doc, contracts):
    """Read the primary price table once. The backup table repeats every price."""
    names = doc["bidders"]
    groups = doc["groups"]
    contract = contracts[0] if len(contracts) == 1 else {}
    bids = [(b["supplier_name"], b.get("amount_raw"), b.get("status")) for b in contract.get("bids", [])]
    if (contract.get("reference") != doc["reference"] or contract.get("decision_date") != "2021-11-03"
            or contract.get("declared_submissions") != len(names) or contract.get("declared_compliant") is not None
            or contract.get("stage") != "single_stage" or contract.get("solicitation_type") != "RFP"
            or bids != [(name, None, "not_stated") for name in names]
            or _observed(contracts) != [[names[i], None] for i in (0, 2, 3)]
            or len(groups) != 5 or len({group[0] for group in groups}) != 5):
        raise RuntimeError("Changed TCHC fire services price matrix")
    priced = [
        dict(supplier_name=name, amount_raw=price, lot=lot, price_header="Final Distribution of Primary Vendors",
             result_stage="RFQ 21247, five groups", status="not_stated")
        for lot, *prices in groups for name, price in zip(names, prices, strict=True)
    ]
    return [dict(contract, reference=doc["primary"], bids=priced, awards=[])]


def _fire_history(doc, contracts):
    """Table 1 records two direct purchases and two changes to the original scope."""
    if len(contracts) != len(doc["original"]):
        raise RuntimeError("Changed TCHC fire service purchase history")
    for contract, (ref, date, suppliers) in zip(contracts, doc["original"], strict=True):
        if (contract.get("reference") != ref or contract.get("decision_date") != (date or None)
                or contract.get("bids") or contract.get("declared_submissions") is not None
                or contract.get("stage") != "single_stage" or contract.get("solicitation_type") != "RFP"
                or _observed([contract]) != [[name, None] for name in suppliers]):
            raise RuntimeError(f"Changed TCHC fire service purchase history for {ref}")
    result = contracts.copy()
    _register_lots(doc["register"], result)
    return result + [
        dict(reference=ref, title=title, decision_date=date,
             award_report_url=BASE + doc["file"] + f"#page={page}",
             awards=[dict(supplier_name=name, amount_raw=amount)])
        for ref, page, date, name, amount, title in doc["purchases"]
    ]


_SITE_SERVICES = "RFP 21116-PP"
_SITE_TITLE = "Site Services Retrofit at East Mall, Edgeley Village Driftwood, Sheppard Birchmount 1"


def _winning_bid(contract, opened, lots):
    """The early tables explicitly identify winning prices for the reviewed scopes."""
    lots = lots if isinstance(lots, list) else [lots]
    if (len(contract["awards"]) != len(lots) or not 0 < opened <= contract["declared_submissions"]
            or len(set(lots)) != len(lots) or (len(lots) > 1 and not all(lots))
            or contract.get("declared_compliant") is not None):
        raise RuntimeError(f"Unexpected TCHC PAC winner at {contract['reference']}")
    awards = [dict(a, lot=lot or None) for a, lot in zip(contract["awards"], lots, strict=True)]
    bids = [dict(supplier_name=a["supplier_name"], amount_raw=a["amount_raw"], lot=a["lot"],
                 result_stage="Winning bid (Procurement Awards Committee)", status="not_stated",
                 price_header="Total of Winning Bids (excl. taxes)") for a in awards]
    result = dict(contract, awards=awards, bids=bids)
    if contract["reference"] in ("21116-PP", "RFP 21116 PP"):
        # Both PAC reports and the annual register print RFP 21116 PP.
        result.update(reference=_SITE_SERVICES, title=_SITE_TITLE)
    if contract["reference"] == "20123-PP":
        # Four sites are labelled RFP. Two others on pp. 5–6 say RFQ.
        kind = contract["solicitation_type"]
        result["reference"] = kind + " 20123-PP"
        result["title"] = ("Tenant Service Hub construction and changes under RFP 20123-PP" if kind == "RFP"
                           else "Tenant Service Hub construction reported as RFQ 20123-PP")
    return result


def _elevators(review, result):
    """RFQ 21046 has three PAC prices and twenty executed awards on the annual page."""
    ref = "RFQ 21046"
    slots = {i for i, c in enumerate(result, 1) if c.get("reference") == ref}
    sites = review["sites"]
    if (len(sites) != 20 or len({row[1] for row in sites}) != 20 or sum(row[0] for row in sites) != 42
            or sorted(row[-1] for row in sites if row[-1]) != sorted(slots) or len(slots) != 3):
        raise RuntimeError("Conflicting TCHC PAC elevator allocations")
    report = tchc_awards.url(review["year"]) + f"#page={review['page']}"
    suppliers = {
        "965046 Ontario Inc. o/a Quality Allied Elevator": "Quality Allied Elevator",
        "TK Elevator (Canada) Limited": "Thyssen Krupp Elevator",
    }
    annual = []
    for _, location, firm, amount, slot in sites:
        award = dict(supplier_name=firm, amount_raw=amount, lot=location)
        if slot:
            contract = result[slot - 1]
            bid, = contract["bids"]
            if (location != bid["lot"] or firm != suppliers.get(bid["supplier_name"])
                    or contract["decision_date"] != "2021-05-13"):
                raise RuntimeError(f"Conflicting TCHC PAC elevator price at {location}")
            result[slot - 1] = dict(contract, awards=[award], award_report_url=report)
        else:
            annual.append(award)
    # No approved day or individual bid appears in the register. Keep the
    # two different elevator scopes at 140 The Esplanade as separate lots.
    result.append(dict(reference=ref, title=result[min(slots) - 1]["title"], awards=annual,
                       award_report_url=report))


def _register_lots(register, result):
    """Only the PAC entries establish specific bid prices and approval days."""
    ref, slot = register["reference"], register["slot"]
    contract = result[slot - 1]
    awards = [dict(supplier_name=name, amount_raw=amount, lot=lot) for lot, name, amount in register["lots"]]
    source = tchc_awards.url(register["year"]) + f"#page={register['page']}"
    if contract["reference"] != ref:
        raise RuntimeError(f"Changed TCHC register position for {ref}")
    if ref == "RFP 19390":
        # BIFAC:2021-108 names the single retender supplier. The annual
        # register splits this same award among three operating units.
        if _observed([contract]) != [["TBR Mechanical/Electrical Inc.", None]] or len(awards) != 3:
            raise RuntimeError("Changed TCHC fire service retender")
        result[slot - 1] = dict(contract, awards=awards, award_report_url=source)
    else:
        lots = [a.get("lot") for a in contract["awards"] + awards]
        if not all(lots) or len(set(lots)) != len(lots):
            raise RuntimeError(f"Conflicting TCHC register lots for {ref}")
        result[slot - 1] = dict(contract, title=register["title"])
        result.append(dict(reference=ref, title=register["title"], awards=awards, award_report_url=source))


def _order_identity(entry):
    year, page, printed, rounded = entry["register"]
    amount = entry["reported"][3]
    number = printed.removeprefix("CO-VAC-")
    value = Decimal(amount[1:].replace(",", ""))
    if (printed == number or len(number) != 5 or not number.isdigit()
            or rounded != f"${value.quantize(Decimal(1), rounding=ROUND_HALF_UP):,}"):
        raise RuntimeError(f"Changed TCHC register entry for {printed}")
    return "VAC " + number, "Change order – " + entry["scope"], tchc_awards.url(year) + f"#page={page}"


def _committee_change(entry, result):
    """The PAC supplies the precise price and decision day. The register supplies the VAC."""
    slot = entry["slot"]
    c = result[slot - 1]
    ref, day, supplier, amount = entry["reported"]
    if (c.get("reference") != (ref or None) or c.get("decision_date") != day or c.get("title") != entry["title"]
            or c.get("stage") != "single_stage" or c.get("solicitation_type") != "unknown"
            or c.get("decision_body") != "Procurement Awards Committee"
            or c.get("declared_submissions") is not None or c.get("declared_compliant") is not None
            or c.get("bids") or c.get("prequalified") or c.get("invited_to_tender")
            or _observed([c]) != [[supplier, amount]] or _observed(result).count([supplier, amount]) != 1):
        raise RuntimeError(f"Conflicting TCHC PAC change on p. {entry['page']} for {supplier}")
    key, scope, report = _order_identity(entry)
    result[slot - 1] = dict(c, reference=key, title=scope, award_report_url=report)


def _pac_positions(key, doc, contracts):
    if len(contracts) != doc["count"]:
        raise RuntimeError(f"Unexpected TCHC PAC contract count for {key}")
    # A reference may cover multiple sites or groups. Require every occurrence,
    # including spelling variants that would map to the same solicitation.
    positions = {}
    for index, contract in enumerate(contracts, 1):
        native = comparison_reference("toronto-community-housing", contract.get("reference"))
        positions.setdefault(native, []).append(index)
    return positions


def _priced_selection(name, amount, scope=None):
    return dict(supplier_name=name, amount_raw=amount, lot=scope, status="not_stated",
                result_stage="Selected bid (Procurement Awards Committee)",
                price_header="Total Value of Selected Bids (excl. taxes)")


def _site_selections(key, doc, contracts):
    """Keep each PAC price with the site or equipment group in its own row."""
    positions = _pac_positions(key, doc, contracts)
    result = contracts.copy()
    for slot, page, ref, kind, date, submitted, opened, status, title, lines in doc["sites"]:
        c = contracts[slot - 1]
        expected = [[name, amount] for name, amount, _ in lines]
        bids = c.get("bids", [])
        awards = c.get("awards", [])
        native = normalize_agency_reference("toronto-community-housing", ref)
        if (positions.get(native) != [r[0] for r in doc["sites"] if r[2] == ref]
                or c.get("reference") != ref or c.get("title") != title
                or c.get("solicitation_type") != kind or c.get("stage") != "single_stage"
                or c.get("decision_date") != date or c.get("declared_submissions") != submitted
                or not 0 < opened <= submitted or c.get("declared_compliant") is not None
                or c.get("prequalified") or c.get("invited_to_tender")
                or [[b.get("supplier_name"), b.get("amount_raw")] for b in bids] != expected
                or _observed([c]) != expected or any(b.get("status") != status for b in bids)
                or any(b.get("amount_basis") != "net_of_taxes" for b in bids + awards)
                or any(a.get("value_confidential") is not False or a.get("contingency_raw") for a in awards)):
            raise RuntimeError(f"Conflicting TCHC PAC site selection for {ref} in {key}, p. {page}")
        # The table names each selection, without stating individual compliance.
        result[slot - 1] = dict(
            c, bids=[_priced_selection(*line) for line in lines],
            awards=[dict(a, lot=line[2]) for a, line in zip(awards, lines, strict=True)],
        )
    return result


def align_site_lots(conn, buyer_id, bids, awards):
    """Assign verified scopes before combining reference aliases.

    A pending replacement has no reviewed scopes yet. Leave its aliases
    separate until the printed prices can be checked again.
    """
    sources = {BASE + doc["file"] for doc in REPORTS.values() if "sites" in doc or "price_lots" in doc}
    bid_lots = {(b.report_url, b.native_ref, b.bidder_name_raw, b.bid_price): b.lot
                for b in bids if b.lot and b.report_url in sources}
    award_lots = {(a.report_url, a.native_ref, a.supplier_name_raw, a.award_amount, a.award_date): a.lot
                  for a in awards if a.lot and a.report_url in sources}
    # The older unpriced observation lacks a scope. Keep its identity
    # at the first printed selection for this supplier in that same report.
    formerly_unpriced = {BASE + doc["file"] for doc in REPORTS.values() if "price_lots" in doc}
    for (url, ref, vendor, _), lot in list(bid_lots.items()):
        if url in formerly_unpriced:
            bid_lots.setdefault((url, ref, vendor, None), lot)
    ready = {key[0] for key in bid_lots}
    pending = set()
    for table, fields, lots in (
        ("agency_bid", "bidder_name_raw,bid_price,status,result_stage", bid_lots),
        ("agency_award", "supplier_name_raw,award_amount,award_date", award_lots),
    ):
        staff = "staff_report_url" if table == "agency_award" else "NULL"
        rows = conn.execute(f"""
            SELECT id, report_url, native_ref, {staff}, {fields} FROM {table}
            WHERE buyer_id=? AND source='tchc_board' AND COALESCE(lot,'')=''
        """, (buyer_id,)).fetchall()
        for row_id, url, raw, staff_url, *claim in rows:
            if url not in sources:
                continue
            ref = normalize_agency_reference("toronto-community-housing", raw)
            if url not in ready:
                pending.add(ref)
                continue
            if table == "agency_bid":
                owner, price, status, stage = claim
                lot = lots.get((url, ref, owner, price))
                if lot and price is None and (status, stage) != ("not_stated", "Selected bid (Procurement Awards Committee)"):
                    raise RuntimeError(f"Unexpected unpriced TCHC PAC bidder for {ref}")
            else:
                lot = lots.get((url, ref, *claim))
            if lot:
                if staff_url:
                    raise RuntimeError(f"Conflicting TCHC PAC award authority for {ref}")
                conn.execute(f"UPDATE {table} SET lot=? WHERE id=?", (lot, row_id))
    return pending


def _selection_prices(doc, slot, page, contract):
    """Read only itemized selected prices for a reviewed schedule position."""
    key = str(slot)
    if key not in doc.get("priced", {}):
        return None
    awards = contract["awards"]
    opened = doc["priced"][key]
    lots = doc.get("price_lots", {}).get(key, [None] * len(awards))
    openings = opened if isinstance(opened, list) else [opened]
    lots = lots if isinstance(lots, list) else [lots]
    names = [a["supplier_name"] for a in awards]
    if (key not in doc["allocation_titles"] or contract.get("declared_compliant") is not None
            or len(awards) != len(openings) or len(awards) != len(lots)
            or len(set(zip(names, lots))) != len(awards)
            or any(not 0 < n <= contract["declared_submissions"] for n in openings)
            or (len(awards) > 1 and slot not in doc.get("itemized_awards", ()))
            or any(not a.get("amount_raw") or a.get("value_confidential") is not False
                   or a.get("amount_basis") != "net_of_taxes" or a.get("contingency_raw") for a in awards)):
        raise RuntimeError(f"Conflicting TCHC PAC price for {contract['reference']}, p. {page}")
    priced = [dict(a, lot=lot) for a, lot in zip(awards, lots, strict=True)]
    return priced, [_priced_selection(a["supplier_name"], a["amount_raw"], a["lot"]) for a in priced]


def _selected(key, doc, contracts, available):
    """The PAC tables explicitly identify winning or selected bids and vendors."""
    positions = _pac_positions(key, doc, contracts)
    titles = doc.get("allocation_titles", {})
    participants = set()
    result = contracts.copy()
    for slot, page, ref, kind, date, submitted, amount, names in doc["selected"]:
        c = contracts[slot - 1]
        native = normalize_agency_reference("toronto-community-housing", ref)
        slots = [r[0] for r in doc["selected"] if r[2] == ref]
        amounts = amount if isinstance(amount, list) else [amount] * len(names)
        expected = [[name, value or None] for name, value in zip(names, amounts, strict=True)]
        cached = ([[name, value, doc["cached_bids"]] for name, value in expected] if "cached_bids" in doc else [])
        observed = [[b.get("supplier_name"), b.get("amount_raw"), b.get("status")] for b in c.get("bids", [])]
        if (c.get("reference") != ref or c.get("solicitation_type") != kind
                or c.get("stage") != "single_stage" or c.get("decision_date") != (date or None)
                or c.get("declared_submissions") != submitted or observed != cached
                or (cached and c.get("declared_compliant") is not None)
                or c.get("prequalified") or c.get("invited_to_tender")
                or _observed([c]) != expected or positions.get(native) != slots
                or (len(slots) > 1 and str(slot) not in titles)
                or (str(slot) in titles and c.get("title") != titles[str(slot)])):
            raise RuntimeError(f"Conflicting TCHC PAC selection for {ref} in {key}, p. {page}")
        selection = _selection_prices(doc, slot, page, c)
        if str(slot) in doc.get("winning", {}):
            winner = _winning_bid(c, *doc["winning"][str(slot)])
            if ref == "RFQ 21250" and not date:
                # Both reports give Enform the same Jane Street price but
                # disagree on the date. Prefer the return identifying both sites.
                later = key == "pac_2022_q1"
                other = REPORTS["pac_2021_q4" if later else "pac_2022_q1"]
                source = BASE + other["file"], other["sha256"]
                current = available(*source, cached_only=True)
                if (current and not later) or (not current and available(*source, award=(names[0], amount))):
                    winner = dict(winner, bids=[], awards=[])
            result[slot - 1] = winner
            continue
        # RFP 24017-PP in October covers another site. Keep both prices
        # even though Trinity also won a July allocation on this call.
        # Q4 repeats six September competitions and distinguishes the two
        # joint vendor lists. Preserve the Q3 fallback for partial archives.
        if key == "onx" and slot in (20, 21, 22, 23, 24, 26):
            recap = REPORTS["onx_recap"]
            if available(BASE + recap["file"], recap["sha256"], cached_only=True):
                result[slot - 1] = dict(c, awards=[])
                continue
        if selection:
            awards, bids = selection
        else:
            awards = c["awards"]
            if len(names) > 1 and slot not in doc.get("itemized_awards", ()):
                # Only a combined price is printed for these selected vendors.
                awards = [{"supplier_name": name.removesuffix(":")} for name in names]
            bids = []
            for award in awards:
                name = award["supplier_name"]
                if (native, name) not in participants:
                    participants.add((native, name))
                    bids.append(dict(supplier_name=name, status="not_stated",
                                     result_stage="Selected bid (Procurement Awards Committee)"))
        selected = dict(c, awards=awards, bids=bids)
        if key == "pac_2022_q1" and ref == "Vendor Award":
            # The annual register names this same three-firm prequalification.
            selected["reference"] = "RFPQ 21215"
            for bid in bids:
                bid["result_stage"] = "Named prequalification submission"
        # Both reports print the sites. Keep the Q3 descriptions even on a
        # fresh build with only the Q4 summary available.
        if key == "onx_recap" and slot == 3:
            selected["title"] = "CCTV Upgrade and Intercom System - 7 Capri Road, 44 Willowridge Road"
        if key == "onx_recap" and slot == 7:
            selected["title"] = "Site Service Retrofit - 410 McCowan Road"
        result[slot - 1] = selected
    for entry in doc.get("changes", []):
        _committee_change(entry, result)
    if "register" in doc:
        _register_lots(doc["register"], result)
    if "elevators" in doc:
        _elevators(doc["elevators"], result)
    return result


def _swansea(contracts, available, *, recap):
    # Both snapshots list eight amounts, but page 4 says only the first
    # seven awards had been issued. The Board meeting was informational.
    doc = REPORTS["swansea"]
    if ([len(c.get("awards", [])) for c in contracts] != ([8] if recap else [1] * 8)
            or any(c.get("reference") or c.get("bids") for c in contracts)
            or _observed(contracts) != doc["observed"]):
        raise RuntimeError("Unexpected Swansea Mews commitments")
    if recap:
        missing = [claim for claim in contracts[0]["awards"][:-1]
                   if not available(BASE + doc["file"], doc["sha256"],
                                    award=(claim["supplier_name"], claim["amount_raw"]))]
        if not missing:
            return []
        contracts = [dict(contracts[0], awards=missing)]
    else:
        contracts = contracts[:-1]
    return [dict(c, decision_date=None, award_date=None) for c in contracts]


def _previous(previous, supplier, source):
    # History tables identify earlier commitments separately. Avoid copying
    # dates, prices or the scope of the later change onto the original.
    result = {
        "reference": previous["reference"],
        "title": previous["title"],
        "awards": [{"supplier_name": previous.get("supplier", supplier), "amount_raw": previous["amount"]}],
    }
    if "lot" in previous:
        result["awards"][0]["lot"] = previous["lot"]
    if "page" in previous:
        result["award_report_url"] = source + f"#page={previous['page']}"
    if "decision" in previous:
        result["decision_date"] = previous["decision"].isoformat()
    if "minutes" in previous:
        result["award_report_url"] = previous["minutes"]
    return result


def _purchase(key, doc, contracts, available):
    approved = REPORTS[doc["repeat"]] if "repeat" in doc else doc
    i = doc.get("position", 1) - 1
    if len(contracts) != doc.get("count", 1):
        raise RuntimeError(f"Unexpected TCHC contract count for {key}")
    contract = contracts[i]
    if (contract.get("reference") != doc.get("reference")
            or _observed([contract]) != doc.get("observed", approved["observed"])
            or ("reported" in doc and contract.get("decision_date") != doc["reported"].isoformat())
            or (contract.get("bids") and key not in ("care", "care_committee"))):
        raise RuntimeError(f"Conflicting TCHC purchase in {key}")

    if "expected_title" in doc and (
            contract.get("title") != doc["expected_title"] or contract.get("solicitation_type") != doc["kind"]
            or contract.get("stage") != "single_stage" or contract.get("prequalified") or contract.get("invited_to_tender")
            or contract.get("declared_compliant") is not None or contract.get("declared_submissions") is not None):
        raise RuntimeError(f"Unexpected TCHC scope in {key}")

    result = contracts.copy()
    if "confirmation" in doc:
        # The earlier committee forwarded this change. Only its subsequent
        # approval month and amount are known from the later contract history.
        proof, page = doc["confirmation"]
        url = BASE + REPORTS[proof]["file"]
        result[i] = dict(contract, decision_date=None, award_date=None, award_report_url=f"{url}#page={page}")
        return result
    if key in ("invoice_committee", "invoice_board"):
        return []  # Payment of an outstanding 2024 invoice, no new contract.
    if "repeat" in doc and not approved.get("earlier"):
        supplier, amount = approved["observed"][0]
        claim = (approved.get("supplier", supplier), approved.get("amount", amount))
        if available(BASE + approved["file"], approved["sha256"], award=claim):
            # Preserve independent bids and the URL#N keys of later PAC purchases.
            result[i] = dict(contract, awards=[])
            return result
    if key == "niche":
        result[i] = dict(contract, awards=[{"supplier_name": name} for name in doc["suppliers"]])
        return result
    if key in ("onx", "onx_recap"):
        # A change percentage is not a contract number.
        result[i] = dict(contract, reference=None)
        return result

    date = approved["decision"].isoformat()
    minutes = approved.get("minutes") or BASE + _MINUTES[date] + f"#page={approved['page']}"
    decision = dict(contract, decision_date=date, award_report_url=minutes)
    if key == "appliance_changes":
        # Two independent $800k ceilings. The later purchase history only
        # identifies the VAC for Midnorthern.
        canada, brick = contract["awards"]
        return [dict(decision, awards=[canada], reference=BASE + doc["file"]),
                dict(decision, awards=[brick], reference="VAC 21130")]
    decision["reference"] = approved.get("primary") or approved.get("reference")
    award = contract["awards"][0]
    amount = approved.get("amount", approved["observed"][0][1])
    decision["awards"] = [dict(award, amount_raw=amount,
                               supplier_name=approved.get("supplier", award["supplier_name"]))]
    if "offer" in doc:
        price, stage, lot, _page = doc["offer"]
        decision["bids"] = [dict(supplier_name=award["supplier_name"], amount_raw=price, status="not_stated",
                                 result_stage=stage, lot=lot)]
    result[i] = decision
    # Only repeat the history when the alternate report also prints it.
    # A PAC summary of the Microsoft renewal cannot establish the 2019 commitment.
    history = approved if key in ("midnorthern_committee_2023", "laundry_committee") else doc
    if "previous" in history:
        result.append(_previous(history["previous"], award["supplier_name"], BASE + doc["file"]))
    for row in history.get("earlier", ()):
        result.append(_previous(row, award["supplier_name"], BASE + doc["file"]))
    if "repeat" in doc and approved.get("earlier"):
        # A pending primary report may retain only part of this history.
        # Fill each missing approval separately from the alternate report.
        result = [c for c in result if not available(
            BASE + approved["file"], approved["sha256"],
            award=(c["awards"][0]["supplier_name"], c["awards"][0]["amount_raw"]),
        )]
    return result


def review_contracts(row, contracts, *, available):
    """Apply only to the reviewed PDF and the expected contract or PAC entry."""
    contracts = tchc_decisions.review_contracts(row, contracts, available)
    key = _KEYS.get((row["url"], row["sha256"]))
    if key is None:
        if row["url"] in _REVIEWED_URLS:
            raise RuntimeError(f"Reviewed TCHC report changed at {row['url']}")
        return contracts
    doc = REPORTS[key]
    if key == "fire_bids":
        return _fire_bids(doc, contracts)
    if key == "fire_history":
        return _fire_history(doc, contracts)
    if "sites" in doc:
        contracts = _site_selections(key, doc, contracts)
        if "position" not in doc:
            return contracts
    if "selected" in doc:
        contracts = _selected(key, doc, contracts, available)
        if "position" not in doc:
            return contracts
    if key in ("swansea", "swansea_recap"):
        return _swansea(contracts, available, recap=key == "swansea_recap")
    if "entries" in doc:
        if len(contracts) != len(doc["entries"]):
            raise RuntimeError(f"Unexpected TCHC contract count for {key}")
        return [_purchase(key, entry, [contract], available)[0]
                for entry, contract in zip(doc["entries"], contracts, strict=True)]
    if "observed" in doc or "repeat" in doc:
        return _purchase(key, doc, contracts, available)
    if len(contracts) != 1 or contracts[0].get("reference") != doc["reference"]:
        return contracts
    ref = doc.get("primary", doc["reference"])
    if key == "previous_roster":
        # TCHC:2021-82 covers the original roster and a replacement vendor
        # under RFP 19390. Use the report key for this shared change order.
        ref = row["url"]
    contract = dict(contracts[0], reference=ref, bids=[], awards=[])
    if key == "appliance_bids":
        contract["bids"] = [
            {"supplier_name": name, "result_stage": "RFQ 23145, compliant submissions", "status": "compliant"}
            for name in doc["bidders"]
        ]
    if "decision" not in doc:
        # The fire roster was deferred. Recommendations for appliances and
        # the Eurotech increase are superseded by the Board's recorded votes.
        return [contract]

    date = doc["decision"].isoformat()
    contract.update(
        decision_date=date,
        award_report_url=BASE + _MINUTES[date] + f"#page={doc['page']}",
        awards=[{"supplier_name": name, "amount_raw": doc.get("amount"),
                 "value_confidential": key == "appliance_award"} for name in doc["suppliers"]],
    )
    if "direct_award" not in doc:
        return [contract]
    # Each April 2022 change-order report also identifies the preceding
    # one-month award and its own VAC number. It was a separate decision.
    direct = dict(
        contracts[0], reference=ref, decision_date=doc["direct_award"].isoformat(), bids=[],
        awards=[{"supplier_name": doc["suppliers"][0], "amount_raw": doc.get("direct_amount")}],
    )
    return [contract, direct]


def _retire_combined_amounts(conn, buyer_id):
    """Upgrade a previously published Q3 while its replacement is pending."""
    previous, recap = REPORTS["onx"], REPORTS["onx_recap"]
    old_url, recap_url = BASE + previous["file"], BASE + recap["file"]
    old = conn.execute(
        """SELECT bp.url, ec.result_json FROM background_pdf bp
           JOIN extraction_cache ec ON ec.sha256=? AND ec.extractor_version=?
           WHERE bp.url=? AND bp.kind='agency_board' AND bp.sha256 IS NOT ec.sha256
             AND NOT EXISTS (SELECT 1 FROM extraction_cache
                             WHERE sha256=bp.sha256 AND extractor_version=ec.extractor_version)
             AND EXISTS (SELECT 1 FROM background_pdf r JOIN extraction_cache e USING(sha256)
                         WHERE r.url=? AND r.sha256=? AND r.kind='agency_board'
                           AND r.http_status IS NULL AND e.extractor_version=ec.extractor_version)""",
        (previous["sha256"], EXTRACTOR_VERSION, old_url, recap_url, recap["sha256"]),
    ).fetchone()
    if not old:
        return
    contracts = cached_contracts(old)
    for slot, _, ref, _, date, _, amount, names in previous["selected"]:
        if len(names) != 2 or len(contracts) != previous["count"]:
            continue
        c = contracts[slot - 1]
        if (c.get("reference") != ref or c.get("decision_date") != date
                or _observed([c]) != [[name, amount] for name in names]):
            continue
        native = normalize_agency_reference("toronto-community-housing", ref)
        for name in names:
            conn.execute(
                """DELETE FROM agency_award AS a
                   WHERE buyer_id=? AND native_ref=? AND source='tchc_board' AND report_url=?
                     AND staff_report_url IS NULL AND supplier_name_raw=? AND award_amount=? AND award_date=?
                     AND EXISTS (SELECT 1 FROM agency_award r WHERE r.buyer_id=a.buyer_id
                                 AND r.native_ref=a.native_ref AND r.source=a.source AND r.award_date=a.award_date
                                 AND r.supplier_name_raw=? AND r.report_url=? AND r.award_amount IS NULL)""",
                (buyer_id, native, old_url, name, amount, date, name.removesuffix(":"), recap_url),
            )


def _check_annual(conn, buyer_id, ref, year):
    """Board-only replays can precede the annual import. Never ignore a damaged import."""
    url = tchc_awards.url(year)
    annual = conn.execute(
        "SELECT kind,sha256,http_status FROM background_pdf WHERE url=?", (url,),
    ).fetchone()
    if annual:
        if tuple(annual) != ("tchc_awards", tchc_awards.LEGACY_REPORTS[year]["sha256"], None):
            raise RuntimeError(f"Changed TCHC annual register for {ref}")
    elif conn.execute("""
        SELECT 1 FROM agency_award WHERE buyer_id=? AND source IN ('tchc_awards','tchc_history')
        AND instr(report_url,?)=1 LIMIT 1
    """, (buyer_id, url + "#page=")).fetchone():
        raise RuntimeError(f"Missing TCHC annual register for {ref}")


def _check_reviewed_link(conn, buyer_id, ref, year):
    """Keep the annual evidence and the ownership of an existing notice intact."""
    if year:
        _check_annual(conn, buyer_id, ref, year)
    link = next(entry for entry in reviewed_links("tchc_board") if entry["native_ref"] == ref)
    params = dict(link, buyer=buyer_id, ref=ref, url=link["portal_url"])
    if conn.execute("""
        SELECT 1 FROM agency_solicitation WHERE buyer_id=:buyer AND (
            (native_ref=:ref AND (source IS NOT 'tchc_board' OR (portal_url IS NOT NULL AND portal_url<>:url)))
            OR (portal_url=:url AND native_ref<>:ref))
        UNION ALL SELECT 1 FROM portal_listing p WHERE p.buyer_id=:buyer AND p.portal_url=:url AND (
            p.source IS NOT 'bonfire' OR (
                EXISTS (SELECT 1 FROM agency_solicitation WHERE buyer_id=:buyer AND native_ref=:ref AND portal_url=:url)
                AND (p.native_ref IS NOT :portal_ref OR p.title IS NOT :portal_title
                     OR p.closing_date IS NOT :portal_closing_date OR p.buyer_label IS NOT :portal_buyer_label)))
        UNION ALL SELECT 1 FROM agency_bid WHERE buyer_id=:buyer
            AND (native_ref=:url OR (native_ref=:ref AND source IS NOT 'tchc_board'))
        UNION ALL SELECT 1 FROM agency_award WHERE buyer_id=:buyer
            AND (native_ref=:url OR (native_ref=:ref AND source IS NOT 'tchc_board'))
    """, params).fetchone():
        raise RuntimeError(f"Conflicting TCHC notice or prior award for {ref}")


def _retire_order_slot(conn, buyer_id, doc, entry):
    url = BASE + doc["file"]
    old = url + f"#{entry['slot']}"
    ref, scope, register = _order_identity(entry)
    _check_annual(conn, buyer_id, ref, entry["register"][0])
    if conn.execute("""
        SELECT 1 FROM agency_solicitation WHERE buyer_id=:buyer AND (
            (native_ref=:old AND portal_url IS NOT NULL)
            OR (native_ref=:ref AND (source IS NOT 'tchc_board' OR title IS NOT :scope OR portal_url IS NOT NULL)))
        UNION ALL SELECT 1 FROM agency_bid WHERE buyer_id=:buyer AND native_ref=:ref
        UNION ALL SELECT 1 FROM agency_award WHERE buyer_id=:buyer AND native_ref=:ref
            AND (source IS NOT 'tchc_board' OR staff_report_url IS NOT :pac OR report_url IS NOT :register)
    """, dict(buyer=buyer_id, old=old, ref=ref, scope=scope, pac=url, register=register)).fetchone():
        raise RuntimeError(f"Conflicting TCHC change order for {ref}")
    retire_empty_alias(conn, buyer_id, "tchc_board", old, entry["title"])


def _reviewed_headings(conn, buyer_id):
    """Only a current, reviewed report can move an earlier heading."""
    def extracted(path, digest):
        return conn.execute(
            """SELECT 1 FROM background_pdf b JOIN extraction_cache e USING(sha256)
               WHERE b.url=? AND b.sha256=? AND b.kind='agency_board' AND b.http_status IS NULL
                 AND e.extractor_version=?""", (BASE + path, digest, EXTRACTOR_VERSION),
        ).fetchone()

    def current(key):
        doc = REPORTS[key]
        return extracted(doc["file"], doc["sha256"])

    def retitle(ref, title, previous):
        # Backfills preserve existing solicitation titles. Match only the
        # original single-site or extension titles, never a curated heading.
        conn.executemany(
            """UPDATE agency_solicitation SET title=?
               WHERE buyer_id=? AND source='tchc_board' AND native_ref=?
                 AND title=? AND portal_url IS NULL""",
            [(title, buyer_id, ref, old) for old in previous],
        )

    def retire(key, old, slot):
        title = REPORTS[key]["allocation_titles"][slot]
        if conn.execute(
            "SELECT 1 FROM agency_solicitation WHERE buyer_id=? AND native_ref=? AND title=? AND portal_url IS NOT NULL",
            (buyer_id, old, title),
        ).fetchone():
            raise RuntimeError(f"Linked TCHC heading requires review for {old}")
        retire_empty_alias(conn, buyer_id, "tchc_board", old, title)

    # The July 2023 extension and the 2024 roster history identify
    # the same underlying pest management procurement.
    evidence = tchc_decisions.EVIDENCE
    vote = next(item for item in evidence["decision"] if item["ref"] == "RFP 18037")
    reports = [*vote["reports"], evidence["pest"]["report"]]
    if any(extracted(*report[:2]) for report in reports):
        retitle(vote["ref"], vote["title"], [report[5]["title"] for report in reports])

    for purchase in evidence["purchase"].values():
        if "approved_sites" not in purchase:
            continue
        path, digest, *_ = purchase["report"]
        if not extracted(path, digest):
            continue
        _check_reviewed_link(conn, buyer_id, purchase["ref"], purchase.get("register", {}).get("year"))
        day, _ = purchase["approved"]
        file, sha = tchc_decisions.EVIDENCE["minutes"][day]
        held = conn.execute(
            "SELECT kind,sha256,http_status FROM background_pdf WHERE url=?", (BASE + file,),
        ).fetchone()
        if held and tuple(held) != ("tchc_votes", sha, None):
            raise RuntimeError(f"Changed TCHC approval minutes on {day}")
    for key, doc in REPORTS.items():
        if not ("register" in doc or "changes" in doc) or not current(key):
            continue
        for entry in doc.get("changes", []):
            _retire_order_slot(conn, buyer_id, doc, entry)
        if "register" not in doc:
            continue
        register = doc["register"]
        ref = register["reference"]
        _check_reviewed_link(conn, buyer_id, ref, register["year"])
        if "title" in register:
            previous = doc["allocation_titles"][str(register["slot"])]
            conn.execute("""
                UPDATE agency_solicitation SET title=?
                WHERE buyer_id=? AND source='tchc_board' AND native_ref=? AND title=?
            """, (register["title"], buyer_id, ref, previous))
    if current("pac_2020_q4"):
        retire_empty_alias(conn, buyer_id, "tchc_board", "20123-PP", REPORTS["pac_2020_q4"]["allocation_titles"]["5"])
    if current("pac_2021_q2"):
        _check_reviewed_link(conn, buyer_id, "RFQ 21046", "2021")
    september = current("pac_2021_q3")
    if september:
        retire("pac_2021_q3", "21116-PP", "15")
    if september or current("pac_2021_q4"):
        _check_reviewed_link(conn, buyer_id, _SITE_SERVICES, "2021")
        conn.execute("""
            UPDATE agency_solicitation SET title=?
            WHERE buyer_id=? AND source='tchc_board' AND native_ref=? AND title=?
        """, (_SITE_TITLE, buyer_id, _SITE_SERVICES, REPORTS["pac_2021_q4"]["allocation_titles"]["7"]))
    if current("pac_2022_q1"):
        _check_reviewed_link(conn, buyer_id, "RFPQ 21215", "2022")
        retire("pac_2022_q1", "VENDOR AWARD", "15")
        # Only the later return identifies both locations for this RFQ.
        sites = REPORTS["pac_2022_q1"]["allocation_titles"]
        retitle("RFQ 21250", "Comprehensive retrofit design services at 91 Augusta Avenue and 2999 Jane Street",
                [sites["7"], sites["14"], REPORTS["pac_2021_q4"]["allocation_titles"]["16"]])


def cleanup_solicitations(conn, buyer_id):
    tchc_decisions.cleanup_purchases(conn, buyer_id)
    _retire_combined_amounts(conn, buyer_id)
    _reviewed_headings(conn, buyer_id)
    # In a partial archive a change report can be the only evidence under
    # the old RFP. Keep any original bids, awards and linked headings.
    for decision in tchc_decisions.EVIDENCE["decision"]:
        if "change" not in decision:
            continue
        for path, digest, _, ref, _, check in decision["reports"]:
            if conn.execute(
                """SELECT 1 FROM agency_award a JOIN background_pdf b ON b.url=a.staff_report_url
                   JOIN extraction_cache e ON e.sha256=b.sha256
                   WHERE a.buyer_id=? AND a.native_ref=? AND a.source='tchc_board'
                     AND b.url=? AND b.sha256=? AND b.http_status IS NULL AND e.extractor_version=?""",
                (buyer_id, decision["change"], BASE + path, digest, EXTRACTOR_VERSION),
            ).fetchone():
                retire_empty_alias(conn, buyer_id, "tchc_board", ref, check["title"])
    for doc in REPORTS.values():
        for entry in doc.get("entries", [doc]):
            if "retire" not in entry:
                continue
            url = BASE + doc["file"]
            ref = entry["retire"]
            if not ref or ref.startswith("#"):
                ref = url + ref
            remove_orphan(conn, buyer_id, "tchc_board", ref, url, doc["sha256"])
    # Earlier extensions supplied the stored title for a different purchase.
    # Repair just the reviewed titles when the original award is present.
    conn.executemany(
        """UPDATE agency_solicitation AS s SET title=?
           WHERE buyer_id=? AND source='tchc_board' AND native_ref=? AND title=?
             AND EXISTS (SELECT 1 FROM agency_award WHERE buyer_id=s.buyer_id AND native_ref=s.native_ref
                         AND source=s.source AND supplier_name_raw=? AND report_url=?)""",
        [
            ("Supply, delivery and installation of new appliances and removal and disposal of old appliances "
             "at various TCHC locations (East group)", buyer_id, "RFP 20314",
             "Eight-month contract extension (change order) for appliance supply and delivery, units west of "
             "Yonge Street, with secondary vendor role for units east of Yonge Street",
             REPORTS["care"]["observed"][0][0], BASE + _MINUTES["2021-06-15"] + "#page=7"),
            ("Direct Award: Mobile Devices Voice and Data Services (mobile device enrolment: voice and data "
             "plan, mobile device and accessories) for 49 months", buyer_id, "VAC 19662",
             "Change Order: Mobile Devices, Voice and Data Services - mobile devices and associated accessories",
             "Rogers Communications Canada Inc.", REPORTS["rogers_history"]["entries"][1]["minutes"]),
        ],
    )
    for key in ("fire_bids", "appliance_bids", "appliance_award"):
        doc = REPORTS[key]
        url = BASE + doc["file"]
        remove_orphan(conn, buyer_id, "tchc_board", url, url, doc["sha256"])
    conn.executemany(
        """UPDATE agency_solicitation AS s SET status=NULL
           WHERE buyer_id=? AND source='tchc_board' AND native_ref=? AND status='awarded'
             AND EXISTS (SELECT 1 FROM agency_bid
                         WHERE buyer_id=s.buyer_id AND native_ref=s.native_ref AND source=s.source
                           AND result_stage=?)
             AND NOT EXISTS (SELECT 1 FROM agency_award WHERE buyer_id=s.buyer_id AND native_ref=s.native_ref)""",
        [(buyer_id, "RFP 21125", "RFQ 21247, five groups"), (buyer_id, "RFP 24029", "Evaluated main roster"),
         (buyer_id, "RFP 25267", "Named submission")],
    )
    # Some upgrades kept an extension as the original purchase title. The
    # December Eurotech report also printed Greater Toronto's VAC number.
    for doc in REPORTS.values():
        if not (repair := doc.get("title_repair")):
            continue
        conn.executemany(
            """UPDATE agency_solicitation AS s SET title=?
               WHERE buyer_id=? AND source='tchc_board' AND native_ref=? AND title=?
                 AND EXISTS (SELECT 1 FROM agency_award a
                             JOIN background_pdf b ON b.url=a.report_url
                             JOIN extraction_cache e ON e.sha256=b.sha256
                             WHERE a.buyer_id=s.buyer_id AND a.native_ref=s.native_ref AND a.source=s.source
                               AND a.supplier_name_raw=? AND a.award_date=? AND b.url=? AND b.sha256=?
                               AND b.kind='agency_board' AND b.http_status IS NULL AND e.extractor_version=?)""",
            [(repair["title"], buyer_id, repair["reference"], old, repair["supplier"], repair["date"],
              BASE + doc["file"], doc["sha256"], EXTRACTOR_VERSION) for old in repair["previous"]],
        )
