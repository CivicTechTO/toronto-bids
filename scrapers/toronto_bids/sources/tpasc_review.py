"""TPASC agreements disclosed in annual reports, shareholder materials and Board minutes."""

from pathlib import Path

from toronto_bids.models import AgencyAward, AgencySolicitation
from toronto_bids.sources.reviewed import check_report_aliases, import_agency_rows, verified_reports

_SOURCE = "tpasc_review"
_CITY = "https://www.toronto.ca/legdocs/mmis/"
_FIRST = _CITY + "2015/ex/bgrd/backgroundfile-81552.pdf"
_OPTION = _CITY + "2019/ex/bgrd/backgroundfile-134809.pdf"
_LATER = _CITY + "2025/ex/bgrd/backgroundfile-257050.pdf"
_CONFIRMATION = _CITY + "2026/ex/bgrd/backgroundfile-289440.pdf"
_PARKING = _CITY + "2026/ex/bgrd/backgroundfile-289439.pdf"
_FOOD = "https://tpasc.ca/sites/default/files/resources/tpasc_f14_annual_report_final.pdf"
ANNUAL_REPORT = {_FOOD: "9a98e85e2c11bdd51e8e64402e1491ac7b531c38a7de79ea81a8d110669f8322"}
REPORTS = {
    _PARKING: "c374bffe8b0abcbf3de246c964f916b480a7558b4dea3e76b6e033e89e301a82",
    _FIRST: "fda66ebbce98b9257a5ca4b7d53785f25518f96ee8ad99326244220fba8a2b14",
    _OPTION: "73199ae298181f4405e9d4c6229c42aecad3b1b7511546ec739ae21aff294376",
    _LATER: "c8cf8e3fa3521aeb0449abc0cf7cfe77b06185bfbc63a12397ffe80c82748984",
    _CONFIRMATION: "b9680215ff5104d68f674218b612fb9f6140faf1fc6290df51d3e41d950ba94d",
}


def import_history(conn, data_dir):
    """Keep Board decisions separate from annual shareholder reappointments."""
    row = conn.execute("SELECT id FROM buyer WHERE slug='toronto-pan-am-sports-centre'").fetchone()
    if not row:
        raise ValueError("The Toronto Pan Am Sports Centre buyer is missing")
    buyer = row[0]
    # The reports identify procurements by year and scope, without printed call numbers.
    first = _FIRST + "#page=4"
    later = _LATER + "#page=2"
    parking = _PARKING + "#page=6"
    calls = [
        AgencySolicitation(buyer, first, "External auditor RFQ, 2014", "awarded", source=_SOURCE),
        AgencySolicitation(buyer, later, "External auditor RFQ, 2024", "awarded", source=_SOURCE),
        AgencySolicitation(buyer, parking, "Parking Management System, 2023", "awarded", source=_SOURCE),
    ]
    awards = [
        AgencyAward(buyer, first, "Welch LLP", award_date="2014-11-10", report_url=first,
                    source=_SOURCE, lot="Initial term, fiscal years 2014–2018"),
        AgencyAward(buyer, first, "Welch LLP", award_date="2019-03-14", report_url=_OPTION + "#page=4",
                    source=_SOURCE, lot="Option exercised, fiscal years 2019–2023"),
        # Both subsequent overviews confirm a new RFQ and the extension, without a Board day.
        AgencyAward(buyer, later, "Welch LLP", report_url=later, source=_SOURCE,
                    lot="Extension after 2024 RFQ, fiscal years 2024–2028"),
        # The 2026 minutes give the original term and a proposed termination penalty only.
        AgencyAward(buyer, parking, "LocoMobi World", report_url=parking, source=_SOURCE,
                    lot="Original term, November 1, 2023 to October 31, 2028"),
    ]
    folder = Path(data_dir) / "agencies/tpasc"
    reports = REPORTS.copy()
    # An optional publisher file supplements the original five City PDFs.
    # Once it has a receipt every replay must verify it again.
    if (folder / (ANNUAL_REPORT[_FOOD] + ".pdf")).exists() or conn.execute(
        "SELECT 1 FROM background_pdf WHERE url=?", (_FOOD,)
    ).fetchone():
        reports.update(ANNUAL_REPORT)
        food = _FOOD + "#page=17"
        calls.append(AgencySolicitation(buyer, food, "Food and beverage agency of record", "awarded", source=_SOURCE))
        awards.append(AgencyAward(buyer, food, "Aramark", report_url=food, source=_SOURCE))
    check_report_aliases(conn, buyer, {c.native_ref for c in calls}, REPORTS | ANNUAL_REPORT, _SOURCE)
    counts = import_agency_rows(
        conn, buyer, verified_reports(conn, folder, reports, _SOURCE),
        {"agency_solicitation": calls, "agency_award": awards, "agency_bid": []}, str.strip,
    )
    return {**counts, "agency_bid": 0}
