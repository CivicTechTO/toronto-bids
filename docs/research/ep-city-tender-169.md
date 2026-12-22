# Two 2016 tenders under one City identifier

The December 18, 2026 public SQLite release links `2016.BD92.4` to `1692016000` through the legacy `council_pre_ariba` method. The link supplies a recovered title and places three sewer rehabilitation bids inside an Exhibition Place record. The three original documents distinguish the competitions.

| Evidence | Toronto Water | Exhibition Place |
| --- | --- | --- |
| Tender | 69-2016, contract 16TW-OS-21CWD | 169-2016 |
| Subject | Gravity sewer rehabilitation | New chiller, Enercare Centre |
| Dates | Issued April 25, closed May 24 | Issued July 21, opened August 22 |
| Supplier | Clean Water Works Inc. | Bird Mechanical Ltd. |
| Amount | $7,230,965 before tax | $2,199,789 including a $37,000 contingency, before HST |
| Source | [Bid Committee report, pp. 1–2](https://www.toronto.ca/legdocs/mmis/2016/bd/bgrd/backgroundfile-95064.pdf) | [Report 14, pp. 1–2](https://www.explace.on.ca/files/file/58b5f8f0b2e3c/Item-14-New-Chiller-Enercare.pdf) and [September 30 minutes, p. 4, item 11](https://www.explace.on.ca/files/file/58b608e17bafc/Item-1-Minutes-Sept-30-16%282%29.pdf#page=4) |

The City's division, issue date and August 22 deadline correspond to the Exhibition Place record. Its OData and CKAN awards both identify Clean Water Works with the sewer contract amount on July 20, before the chiller tender was issued. The Bid Committee report identifies three sewer bidders and gives their prices including HST. The reported winning price of $8,170,990.45 is consistent with the net award.

## Reproduce the reviewed correction

Place the Bid Committee PDF at `documents/council/backgroundfile-95064.pdf` under the data directory. Save each Exhibition Place PDF at `agencies/ep/<sha256>.pdf`. The [three hashes](../../scrapers/toronto_bids/linking/ep_city.py) must match. Run `uv run tb import-reviewed ep-tender-169` from `scrapers` on a copy of the release. The correction runs in the import transaction. A conflicting title, identity, award, bidder, reference or report stops it before the updates.

The import clears only the recovered sewer title and its provenance marker and withdraws the inferred link. It preserves both raw award records, the City's identifiers and dates, and all three bids with the sewer title, report and Council reference. It supplies no substitute City contract number, title or award. The unresolved raw feed conflict still affects queries that group City awards by division. Use the [independent Exhibition Place evidence](ep-original-schedules.md) for the chiller purchase. [Regression tests](../../scrapers/tests/test_ep_city.py) verify the nested export and an unchanged second import.
