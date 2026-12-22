"""Attach reviewed Waterfront Toronto submissions and roster appointments to their original calls."""

from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path
import re

from lxml import html

from toronto_bids.linking.agency_reference import comparison_reference
from toronto_bids.models import AgencyAward, AgencyBid
from toronto_bids.sources import waterfront
from toronto_bids.sources.reviewed import missing_rows, verify_pdf
from toronto_bids.store import db


_REPORTS = {
    "bridge.pdf": "e92cff55d3872d2d473476d211aac244e962ebbec1ac4b39cd4518ef95dfefdd",
    "parks.pdf": "10ee724596aed03344957790a7ea8b63ad67c12495c73ba2be32d66772c636dd",
}
_BRIDGE = ("https://www.waterfrontoronto.ca/news/tell-us-what-you-think-of-keating-channel-"
           "pedestrian-bridge-design-competition-proposals")
_BONFIRE = "https://waterfrontoronto.bonfirehub.ca/opportunities/66605"
_LEADS = [
    ("Maamawi' Bridge", "Entuitive"),
    ("Nda-Nwendaaganag", "EXP"),
    ("The Salmon Run", "Henning Larsen"),
    ("The Harbour Eye", "RJC Engineers"),
    ("Equinox Bridge", "Zeidler Architecture Inc."),
]
_PARKS = {
    "York": ("https://www.ccc.umontreal.ca/fiche_concours.php?cId=520&lang=en", [
        "Claude Cormier et Associés (Winner)",
        "MJMA, Stephen Stimson Associates Landscape Architects (Honourable mention)",
        "Hapa Collaborative",
        "Agency Landscape + Planning, David Rubin collective",
        "PLANT Architects, Mandaworks",
    ]),
    "Rees": ("https://ccc.umontreal.ca/fiche_concours.php?cId=530&lang=en", [
        "wHY Architecture, Brook Mclloroy (Winner)",
        "Stoss Landscape Urbanism, DTAH",
        "Snohetta, PMA Landscape Architects",
        "SCAPE Landscape Architecture, BSN Architects",
        "Public City Architecture",
    ]),
}
_LEDGER = {
    "2024-01#2": ("Keating Channel Pedestrian Bridge", "Zeidler Architecture", "$2,346,000"),
    "2019-03#2": ("Design Competition for York Street Park", "Claude Cormier et Associes Inc", "$1,067,500"),
    "2020-05#2": ("Design Competition – Rees Street Park", "wHY Architecture", "$900,000"),
}
_ART_LEDGER = {
    "2022-06#3": (
        "Permanent Indigenous Public Art opportunity at the King/Queen Triangle in West Don Lands",
        "IOTA Studios Inc.", "$1,000,000",
    ),
    "2022-06#5": (
        "Permanent Indigenous Public Art at the southwest plaza of the new Indigenous Hub at Anishinawbe "
        "Health Toronto in West Don Lands", "Ludovic Boney", "$750,000",
    ),
    "2023-07#1": ("Sherbourne Water’s Edge Public Art", "Recherche Antimodular Inc.", "$4,550,000"),
}
_ART_REPORTS = {
    "sherbourne-proposals.pdf": "e701cfdb504039b0fff0d9cdf0173eb47ca92051ed7868d6964ee550d4601515",
    "sherbourne-report.pdf": "decdb6a05fe2674e78eb4c725b042383c844a0111fd99bca404ee3de6761a7b4",
    "west-don-lands-rfq.pdf": "484804c86829e65c48da3ff08f67ef7bfeeeb6e87eb6d514054f44f8ba035528",
    "west-don-lands-applications.pdf": "030e876cca8848fe5d7a1bea8361bbd9600a0f7c794882895af00826d62df509",
    "west-don-lands-selection.pdf": "b64f64073293e7c2caece55c70a5c12179fe39c03426647cab4aae7a2bd8d31c",
}
_SHERBOURNE = ("https://www.waterfrontoronto.ca/sites/default/files/documents/"
               "rolling-five-year-strategic-plan-2021-2022---2025-26-.pdf#page=27")
_NEWS = "https://www.waterfrontoronto.ca/news/"
_WEST_DON = _NEWS + "waterfront-toronto-announces-shortlist-artists-major-public-indigenous-artworks"
_ART_PAGES = {
    "sherbourne-results.html": (
        _NEWS + "waterfront-toronto-announces-destination-art-piece-for-sherbourne-common",
        "3b205a12024307262de5e811a4bdd574b95cc82c34334800a2e8f0e83bef088f",
    ),
    "west-don-lands-shortlist.html": (
        _WEST_DON, "7cb07d7c3f67c67c4545333ac9bde9ba66707325e056bb1e8d43b843b1eb9720",
    ),
    "west-don-lands-results.html": (
        _NEWS + "Winning-designs-revealed-for-major-Indigenous-public-artworks",
        "033c5512ecfe54b1e23c7fae4bcfd150ddee1c2d3419504f44848386cc0989d2",
    ),
}
_PILOT_REPORT = (
    "https://trcaca.s3.ca-central-1.amazonaws.com/app/uploads/2021/10/15121423/"
    "20210126_Treatment-Technology-Evaluation-Program-Final-Report.pdf#page=14"
)
_PILOT_DIGEST = "a04a2e7bee5c7d51c53b1baf2b7a46aef21b5c8e21f4e0f9b2a8fa9ec33e87e2"
_PILOT_REF = "2017-09#1"
_PILOT_TITLE = (
    "Port Lands Area – Soil & Groundwater Remediation and Treatment Technologies – "
    "Part B: Field-Scale Pilot Testing"
)
_PILOT_AWARDS = [
    ("Ethical Solutions", "$278,100"),
    ("Geosyntec Consultants", "$869,110"),
    ("Groundwater Technology BV", "$313,022"),
    ("WSP Canada", "$340,335"),
]
# TRCA p. 14 lists these six selected pilot technologies after reviewing proposals.
# The earlier bench tests and the four grouped ledger payments have different scopes.
_PILOT_TEAMS = [
    ("Biological Soil Stabilization", "Groundwater Technology BV"),
    ("Block and Adsorb Technology", "WSP Canada Inc. and Vertex Environmental"),
    ("Surfactant and Oxidant Treatment", "EthicalChem"),
    ("STAR", "Geosyntec Limited"),
    ("STARx", "Geosyntec Limited"),
    ("Enhanced Aerobic Biodegradation", "WSP Canada Inc."),
]
_PHOTO_REF = "2019-07#2"
_PHOTO_URL = (
    "https://www.torontomu.ca/the-creative-school/news-events/news/2019/10/"
    "ima-faculty-alumni-duo-take-the-lead-on-five-year-project-for-wa/"
)
_PHOTO_DIGEST = "2bd738bf11a4501258c1bdd56536350331b988556fb2b50e90b519067134266b"
_PHOTO_AWARD = ("Photography Services for Port Lands Flood Protection Project", "Vid Ingelevics", "$150,000")


@dataclass(frozen=True)
class _ArtSelection:
    award: tuple[str, str, str]
    team: str
    stage: str
    pages: tuple[tuple[str, str, str], ...]


# Each work has one documented submission. Artists and payees can differ.
_SELECTIONS = {
    "2017-03#2": _ArtSelection(
        ("Public Artwork for Aitken Place Park in East Bayfront", "Studio North Inc.", "$300,000"),
        "Caitlind Brown & Wayne Garrett with Studio North Inc.",
        "Public art application (selected team)",
        (
            ("aitken-park.html", "https://www.waterfrontoronto.ca/our-projects/aitken-place-park",
             "3fe7ec73e7820908c4f3b664392a1d19d588b440881a970428a19faf123af7a0"),
            ("aitken-application.html", "https://incandescentcloud.com/2019/12/09/light-keeper/",
             "9b42b724572a39005d5bce83606b1f98fdf503096f2dc7f6e317eaa39a3a8300"),
            ("aitken-proposal.html", "https://lightkeeperca.wordpress.com/2019/09/06/light-keepers/",
             "adcddfa1b53acc269e70e8e17e27316b319fb6a2cf34a8de7d297e251e978dbb"),
        ),
    ),
    "2024-06#1": _ArtSelection(
        ("Harbour Square Park Basin Floating Art 2024", "Javid Jah Art & Design Inc.", "$80,000"),
        "Javid Jah",
        "Open public art call (selected proposal, one of 30 submissions)",
        (
            ("floating-2024.html", _NEWS + "new-floating-artwork-features-messages-about-water",
             "adc6dbcdc0a6a6686c2c955b6690e167979e5964ad06a7e0d67d31fe4c67346a"),
        ),
    ),
    "2025-06#1": _ArtSelection(
        ("Harbour Square Park Basin Floating Art 2025", "Everyday Studio Inc.", "$80,000"),
        "Ben Johnston",
        "Invited public art proposals (selected artist, one of seven submissions)",
        (
            ("floating-2025.html", _NEWS + "new-floating-artwork-animates-torontos-inner-harbour",
             "314de170e873844e60413d854858a626cb63637d4d7132189834cd82a1dc700f"),
        ),
    ),
    "2026-05#3": _ArtSelection(
        ("Temporary Floating Public Art Project in Harbour Square Park Basin", "TF Dean Studio Inc.", "$100,000"),
        "Trevor Wheatley and Cosmo Dean in collaboration with Puncture",
        "Open public art call (selected proposal team)",
        (
            ("floating-2026.html", _NEWS + "introducing-global-convenience-torontos-new-floating-artwork",
             "8a3dd21f493ec803e8e3b9197db9b94b0c1294f9d81bd249a8a612b77eb7e475"),
            ("floating-2026-interview.html", _NEWS + "inside-global-convenience-conversation-artists",
             "632408bbc853758b1614b8180c288cf2f1a69357c32b35441df4075083d73a24"),
        ),
    ),
}


@dataclass(frozen=True)
class _Qualification:
    ref: str
    title: str
    close: str
    teams: tuple[str, ...]
    stage: str
    article: tuple[str, str, str]
    papers: tuple[tuple[str, str], ...] = ()
    status: str = "not_stated"
    project: tuple[str, str, str] | None = None


# These submissions belong directly to the original notices. The monthly
# ledger's later design contract and the Quayside infrastructure work are separate.
_QUAYSIDE = "https://waterfrontoronto.bonfirehub.ca/opportunities/39388"
_QUALIFICATIONS = {
    "https://waterfrontoronto.bonfirehub.ca/opportunities/107633": _Qualification(
        "RFQ #2026-10", "RFQ #2026-10: Ookwemin Minising Block A Development Opportunity",
        "2026-08-14T18:00:00+00:00",
        ("Hazelview Developments Inc.", "The Rose Corporation", "Tricon Lifestyle Rentals Investment LP",
         "Windmill Developments", "WoodGreen & EllisDon Community Builders Block A Consortium"),
        "RFQ submissions (five shortlisted proponents)",
        ("block-a-rfq.html", "https://www.waterfrontoronto.ca/node/6574",
         "2fa751ac61ba12a9a7a3af6c589bd0e38055738d29af07c004e8c9d462060fc7"),
        project=("block-a-project.html", "https://www.waterfrontoronto.ca/our-projects/ookwemin-minising",
                 "2ff1863bf6fee0182cde501952245583f02c6cf90c6531a1162f2e0b6d36a2bb"),
    ),
    _QUAYSIDE: _Qualification(
        "RFQ #2020-14", "RFQ #2020-14: Quayside Development Opportunity", "2021-05-28T18:00:00+00:00",
        ("Hines Canada Management II ULC", "KMT Quayside Developments Inc.",
         "Quayside Impact LP", "The Daniels Corporation and Hullmark Developments Ltd."),
        "RFQ submissions (four shortlisted teams of ten compliant submissions)",
        ("quayside.html", _NEWS + "waterfront-toronto-announces-shortlist-proponents-quayside-development-opportunity",
         "1f0cf96eb15ac710972797b58645676f7718d16a2c409677359873f2e4f1c49b"),
        (("quayside-rfq.pdf", "2033accf3bd2694cb58c133bfeb7ab17f346dfb50bfa6b6e26b823504b874179"),
         ("quayside.pdf", "41d3b0d6497e9a5bccf1ca320d99f59dea911e843c9d9f1e21c25376196557b1")),
        status="compliant",
    ),
    _BONFIRE: _Qualification(
        "RFQ #2023-12", "RFQ #2023-12: Keating Channel Pedestrian Bridge", "2023-06-19T18:00:00+00:00",
        ("Entuitive", "EXP", "Henning Larsen", "RJC Engineers", "Zeidler Architecture Inc."),
        "RFQ submissions (lead firms of five shortlisted teams from 13 entries)",
        ("keating-rfq.html", _NEWS + "shortlisted-proponents-keating-channel-pedestrian-bridge",
         "338c690ff23866947f09e81470d2c4a137e03e2229d1774c8506d3c54ffdee12"),
    ),
}


def _bridge_leads(path):
    page = html.fromstring(path.read_bytes())
    entries = []
    title = None
    for main in page.xpath("//main"):
        for kind, text in waterfront._events(main):
            if kind == "heading":
                title = text
            elif text.startswith("Lead Firm:"):
                entries.append((title, text.removeprefix("Lead Firm:").strip()))
    if page.xpath('//link[@rel="canonical"]/@href') != [_BRIDGE] or entries != _LEADS:
        raise ValueError("Keating Channel design proposals differ from the reviewed announcement")
    return [lead for _, lead in entries]


def _park_teams(path, park):
    page = html.fromstring(path.read_bytes())
    names = page.xpath(
        '//div[normalize-space(.)="List of Competitors"]/following-sibling::div[1]'
        '//li/a//span[@itemprop="name"]/text()'
    )
    title = page.findtext(".//title") or ""
    if not title.startswith(f"{park} Street Waterfront Park /") or names != _PARKS[park][1]:
        raise ValueError(f"{park} Street Park competitors differ from the reviewed results")
    return [n.removesuffix(" (Winner)").removesuffix(" (Honourable mention)") for n in names]


def _art_submissions(conn, buyer, folder):
    # The original five-file design archive remains valid until art is staged or imported.
    if not folder.exists():
        held = conn.execute(
            "SELECT native_ref, report_url FROM agency_bid WHERE buyer_id=? AND source='waterfront_design'",
            (buyer,),
        )
        if not any(ref in _ART_LEDGER or url in (_WEST_DON, _SHERBOURNE) for ref, url in held):
            return []
    for filename in (*_ART_REPORTS, *_ART_PAGES):
        if not (folder / filename).is_file():
            raise ValueError(f"Missing reviewed Waterfront art evidence at {folder / filename}")
    for filename, digest in _ART_REPORTS.items():
        verify_pdf(folder / filename, digest)
    for filename, (url, digest) in _ART_PAGES.items():
        _verify_article(folder / filename, url, digest)

    # One RFQ application could cover both sites. The seven site-specific
    # listings do not establish receipt of every second-stage proposal.
    rfq = "Public art RFQ submissions (shortlisted lead artists)"
    return [
        ("2022-06#3", _WEST_DON, ["Jay Havens", "Amy Malbeuf and Jordan Bennett", "Ludovic Boney"], rfq),
        ("2022-06#5", _WEST_DON, ["Jay Havens", "Lindsey Lickers", "Ludovic Boney", "Rolande Souliere"], rfq),
        # Sherbourne's initial submissions preceded the planned site visits.
        ("2023-07#1", _SHERBOURNE, [
            "Monica Bonvicini", "Olafur Eliasson", "Futurefarmers", "Rafael Lozano-Hemmer", "Adrian Villar Rojas",
        ], "Initial public art proposals (shortlisted artists)"),
    ]


def _optional_evidence(conn, buyer, path, ref, url, label):
    if path.is_file():
        return True
    if path.exists() or path.is_symlink() or conn.execute(
        """SELECT 1 FROM agency_bid WHERE buyer_id=? AND source='waterfront_design'
           AND (native_ref=? OR report_url=?)""",
        (buyer, ref, url),
    ).fetchone():
        raise ValueError(f"Missing reviewed Waterfront {label} evidence at {path}")
    return False


def _verify_article(path, url, digest, kind="art"):
    if not path.is_file() or not (content := path.read_bytes()).strip():
        raise ValueError(f"Missing or empty Waterfront {kind} evidence at {path}")
    page = html.fromstring(content)
    # The artists' blogs also have rotating ads, comments and sharing widgets.
    if url.startswith("https://www.waterfrontoronto.ca/"):
        blocks = page.xpath('//main//article//div[@class="formatted-text"]')
    else:
        blocks = page.xpath('//article//div[@class="entry-content"]//p | '
                            '//article//div[@class="entry-content"]//figcaption')
    body = "\n".join(waterfront._clean(block.text_content()) for block in blocks)
    if page.xpath('//link[@rel="canonical"]/@href') != [url] or waterfront._sha(body) != digest:
        raise ValueError(f"Waterfront {kind} evidence changed at {url}")
    return page


def _selected_art(conn, buyer, folder):
    for ref, selection in _SELECTIONS.items():
        filename, url, _ = selection.pages[0]
        if not _optional_evidence(conn, buyer, folder / filename, ref, url, "art"):
            if not any((folder / extra).exists() for extra, _, _ in selection.pages[1:]):
                continue
        for filename, source, digest in selection.pages:
            _verify_article(folder / filename, source, digest)
        yield ref, url, [selection.team], selection.stage


def _photography_submissions(conn, buyer, path):
    if not _optional_evidence(conn, buyer, path, _PHOTO_REF, _PHOTO_URL, "photography"):
        return []
    content = path.read_bytes()
    if not content.strip():
        raise ValueError(f"Empty Waterfront photography evidence at {path}")
    page = html.fromstring(content)
    paragraphs = page.xpath("//main/article//p")
    body = "\n".join(waterfront._clean(p.text_content()) for p in paragraphs)
    if page.xpath('//meta[@property="og:url"]/@content') != [_PHOTO_URL] or waterfront._sha(body) != _PHOTO_DIGEST:
        raise ValueError(f"Waterfront photography evidence changed at {_PHOTO_URL}")
    # TMU names two of the four shortlisted proposals. Only Ingelevics appears on the award.
    return [(_PHOTO_REF, _PHOTO_URL, [
        "Vid Ingelevics and Ryan Walker", "Robert Burley and Eliot Wright",
    ], "Photography proposals (two of four shortlisted teams)")]


def _pilot_submissions(conn, buyer, path):
    if not _optional_evidence(conn, buyer, path, _PILOT_REF, _PILOT_REPORT, "pilot"):
        return []
    verify_pdf(path, _PILOT_DIGEST)
    return [
        AgencyBid(buyer, _PILOT_REF, team, report_url=_PILOT_REPORT, source="waterfront_design",
                  status="not_stated", result_stage="Part B pilot proposals (selected technologies, consortium leads)",
                  lot=technology)
        for technology, team in _PILOT_TEAMS
    ]


def _qualification_submissions(conn, buyer, folder):
    for portal, record in _QUALIFICATIONS.items():
        filename, url, digest = record.article
        path = folder / filename
        if not _optional_evidence(conn, buyer, path, portal, url, "RFQ"):
            if (any((folder / name).exists() for name, _ in record.papers)
                    or (record.project and (folder / record.project[0]).exists())):
                raise ValueError(f"Missing Waterfront RFQ results at {path}")
            continue
        _verify_article(path, url, digest, "RFQ")
        if record.project:
            name, project, sha = record.project
            page = _verify_article(folder / name, project, sha, "RFQ")
            # The issuer's article fingerprint covers the words but excludes link targets.
            anchors = page.xpath('//main//article//div[@class="formatted-text"]//a[@href=$target]', target=url)
            if len(anchors) != 1 or "Shortlisted Proponents" not in anchors[0].text_content():
                raise ValueError(f"Waterfront RFQ shortlist link changed for {record.ref}")
        for name, sha in record.papers:
            if not (folder / name).is_file():
                raise ValueError(f"Missing Waterfront RFQ evidence at {folder / name}")
            verify_pdf(folder / name, sha)
        rows = conn.execute(
            """SELECT portal_url, native_ref, title, closing_date, source
               FROM portal_listing WHERE buyer_id=?""", (buyer,),
        )
        key = comparison_reference("waterfront-toronto", record.ref)
        matches = [tuple(r) for r in rows if r[0] == portal or comparison_reference("waterfront-toronto", r[1]) == key]
        if matches != [(portal, record.ref, record.title, record.close, "bonfire")]:
            raise ValueError(f"Missing or conflicting Waterfront listing for {record.ref}")
        for team in record.teams:
            yield AgencyBid(buyer, portal, team, report_url=url, source="waterfront_design",
                            result_stage=record.stage, status=record.status)


def _reviewed_ledger():
    for ref, (title, supplier, cost) in (_LEDGER | _ART_LEDGER | {_PHOTO_REF: _PHOTO_AWARD}).items():
        yield ref, title, [(supplier, cost)]
    for ref, selection in _SELECTIONS.items():
        title, supplier, cost = selection.award
        yield ref, title, [(supplier, cost)]
    yield _PILOT_REF, _PILOT_TITLE, _PILOT_AWARDS


def _check_ledger(conn, buyer, refs):
    # A month and ordinal alone can change meaning if the monthly extract changes.
    for ref, title, awards in _reviewed_ledger():
        if ref not in refs:
            continue
        matches = conn.execute(
            """SELECT s.title, a.supplier_name_raw, a.award_amount, a.publication_date, a.award_date,
                      a.report_url, a.value_confidential, a.source, a.lot
               FROM agency_solicitation s JOIN agency_award a USING (buyer_id, native_ref)
               WHERE s.buyer_id=? AND s.native_ref=? AND s.source='waterfront'""",
            (buyer, ref),
        )
        expected = Counter(
            (title, name, cost, ref[:7], ref[:7], waterfront.URL, 0, "waterfront", None)
            for name, cost in awards
        )
        if Counter(map(tuple, matches)) != expected:
            raise ValueError(f"Missing or conflicting Waterfront ledger award for {ref}")
    portal = conn.execute(
        "SELECT native_ref,title FROM portal_listing WHERE buyer_id=? AND portal_url=?", (buyer, _BONFIRE),
    ).fetchone()
    bridge = _QUALIFICATIONS[_BONFIRE]
    if portal and tuple(portal) != (bridge.ref, bridge.title):
        raise ValueError("Conflicting Bonfire reference for the Keating Channel Pedestrian Bridge")


def check_design_awards(conn, buyer, month, solicitations, awards):
    """Keep a later monthly extract from assigning existing proposals to a different award."""
    for ref, title, expected in _reviewed_ledger():
        titles = [s.title for s in solicitations if s.native_ref == ref]
        if month != ref[:7] and not titles:
            continue
        if not conn.execute(
            "SELECT 1 FROM agency_bid WHERE buyer_id=? AND native_ref=? AND source='waterfront_design'",
            (buyer, ref),
        ).fetchone():
            continue
        # Test the incoming title directly. A fill-only solicitation upsert can retain an older title.
        recipients = Counter(
            (a.supplier_name_raw, a.award_amount, a.value_confidential) for a in awards if a.native_ref == ref
        )
        if month != ref[:7] or titles != [title] or recipients != Counter((name, cost, 0) for name, cost in expected):
            raise ValueError(f"Changed ledger entry for reviewed Waterfront proposals at {ref}")


def import_history(conn, data_dir):
    """Add one record per documented entry at its published stage, leaving awards intact."""
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='waterfront-toronto'").fetchone()
    if not buyer:
        raise ValueError("The Waterfront Toronto buyer is missing")
    folder = Path(data_dir) / "waterfront" / "design"
    for filename, digest in _REPORTS.items():
        verify_pdf(folder / filename, digest)
    entries = [
        ("2024-01#2", _BRIDGE, _bridge_leads(folder / "bridge.html"), "Design competition proposals (lead firms)"),
        ("2019-03#2", _PARKS["York"][0], _park_teams(folder / "york.html", "York"), "Design competition proposals"),
        ("2020-05#2", _PARKS["Rees"][0], _park_teams(folder / "rees.html", "Rees"), "Design competition proposals"),
        *_art_submissions(conn, buyer[0], folder / "art"),
        *_selected_art(conn, buyer[0], folder),
        *_photography_submissions(conn, buyer[0], folder / "port-lands-photography.html"),
    ]
    rows = [
        AgencyBid(buyer[0], ref, name, report_url=url, source="waterfront_design",
                  status="not_stated", result_stage=stage)
        for ref, url, teams, stage in entries for name in teams
    ]
    rows.extend(_pilot_submissions(conn, buyer[0], folder / "port-lands-pilots.pdf"))
    rows.extend(_qualification_submissions(conn, buyer[0], folder))
    # Check both sites together because their RFQ results share one source URL.
    refs, urls = zip(*{(row.native_ref, row.report_url) for row in rows})
    _check_ledger(conn, buyer[0], refs)
    marks = ",".join("?" for _ in refs)
    additions = missing_rows(
        conn, "agency_bid", rows,
        f"buyer_id=? AND (native_ref IN ({marks}) OR report_url IN ({marks}))", (buyer[0], *refs, *urls),
    )
    for row in additions:
        db.upsert_row(conn, row, overwrite=False)
    return {"agency_bid": len(additions)}


_ROSTER_URL = "https://www.waterfrontoronto.ca/node/6573"
_ROSTER_ARTICLE = "2c1a48abb3aed3914ccb1c30aa7722dc1672021d4ab9a7e0edd6b9e90ea5469b"
# Printed RFP -> archived Bonfire ID, closing time and exact title.
_ROSTERS = {
    "RFP #2026-03": (
        "102151", "2026-02-25T19:00:00+00:00",
        "RFP #2026-03: Professional Land Surveying Services  - Vendor of Record",
    ),
    "RFP #2024-12": (
        "85020", "2024-11-14T19:00:00+00:00",
        "RFP #2024-12: Innovation and Sustainability Consulting Services  - Vendor of Record",
    ),
    "RFP #2024-09": (
        "81755", "2024-08-09T18:00:00+00:00",
        "RFP #2024-09 Cost Consulting and Quantity Surveying Services (Vendor of Record)",
    ),
    "RFP #2023-18": (
        "71207", "2023-11-09T19:00:00+00:00",
        "RFP #2023-18: Environmental, Geotechnical and Hydrogeological Services Vendor of Record",
    ),
    "RFP #2023-09": (
        "67169", "2023-06-15T18:00:00+00:00",
        "RFP #2023-09: Communication Services Vendor of Record ",
    ),
    "RFP #2022-30": (
        "61493", "2023-01-30T19:00:00+00:00",
        "RFP #2022-30: Operations and Maintenance Construction Services Vendor of Record (VOR) ",
    ),
    "RFP #2022-28": (
        "58470", "2022-10-25T18:00:00+00:00",
        "RFP #2022-28: Rendering and Visual Content Services (VOR)",
    ),
    "RFP #2022-17": (
        "54242", "2022-06-28T18:00:00+00:00",
        "RFP #2022-17 : Media Monitoring Services",
    ),
    "RFP #2022-11": (
        "53883", "2022-06-20T18:00:00+00:00",
        "RFP #2022-11: Scheduling Consulting Services",
    ),
    "RFP #2021-04": (
        "45460", "2021-09-29T18:00:00+00:00",
        "RFP #2021-04: Legal Services Vendor of Record",
    ),
}


_RFP = re.compile(r"(?<![A-Z0-9])RFP\s*(?:No\.?\s*)?#?\s*(\d{4})\s*-\s*(\d{2})(?!\d)", re.I)


def _roster_refs(text):
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", text or "").strip()
    # A bare solicitation number may be an alias. Do not conflate the
    # monthly award ledger's YYYY-MM#position keys with these numbers.
    if re.fullmatch(r"\d{4}-\d{2}", text):
        return {"RFP #" + text}
    return {f"RFP #{year}-{number}" for year, number in _RFP.findall(text)}


def _roster_url(text):
    return re.split(r"[?#]", (text or "").strip(), maxsplit=1)[0].rstrip("/").lower()


def _roster_portals(conn, buyer):
    # Weaken spacing and punctuation only to detect possible reposts.
    # Each accepted record still needs the exact archived listing.
    portals = {ref: "https://waterfrontoronto.bonfirehub.ca/opportunities/" + entry[0]
               for ref, entry in _ROSTERS.items()}
    by_url = {url: ref for ref, url in portals.items()}
    found = {}
    for row in conn.execute("""
        SELECT portal_url,native_ref,title,closing_date,status,source,buyer_label
        FROM portal_listing WHERE buyer_id=?
    """, (buyer,)):
        keys = _roster_refs(row[1]) | _roster_refs(row[2])
        if ref := by_url.get(_roster_url(row[0])):
            keys.add(ref)
        for ref in keys:
            found.setdefault(ref, set()).add(tuple(row))
    for ref, (_, close, title) in _ROSTERS.items():
        if found.get(ref) != {(portals[ref], ref, title, close, "Closed", "bonfire", None)}:
            raise ValueError(f"Missing or conflicting Waterfront roster listing for {ref}")
    return portals


def _check_roster_aliases(conn, buyer, portals):
    urls = set(portals.values())
    for table, columns in (("agency_award", "report_url,staff_report_url"),
                           ("agency_solicitation", "portal_url"), ("agency_bid", "report_url")):
        for key, source, *links in conn.execute(
            f"SELECT native_ref,source,{columns} FROM {table} WHERE buyer_id=?", (buyer,)
        ):
            if key in urls and table == "agency_award":
                continue  # missing_rows compares every field at these exact keys.
            evidence = {_roster_url(link) for link in links if link}
            conflict = source == "waterfront_roster" or _ROSTER_URL in evidence
            if key in urls:
                if table == "agency_solicitation" and evidence and evidence != {key}:
                    conflict = True
            elif (_roster_refs(key) & portals.keys() or _roster_url(key) in urls | {_ROSTER_URL}
                  or evidence & urls):
                conflict = True
            if conflict:
                raise ValueError(f"Conflicting Waterfront roster reference {key} in {table}")


def _placements(page):
    ref = service = None
    articles = page.xpath('//main//article//div[@class="formatted-text"]')
    if len(articles) != 2:
        raise ValueError("Missing Waterfront roster section")
    roster = articles[1]
    for block in roster:
        label = waterfront._clean(block.text_content())
        # The first RFP is a paragraph. Later agreements use headings,
        # including provincial lists with no matching Waterfront notice.
        if block.tag == "h3" or (block.tag == "p" and label.startswith("RFP")):
            ref = re.sub(r"\s*#\s*", " #", label.partition(":")[0])
            service = None
        elif ref in _ROSTERS and block.tag == "p":
            service = label
        elif ref in _ROSTERS and block.tag == "ul":
            for li in block.xpath("./li"):
                supplier = waterfront._clean(li.text_content())
                if ref == "RFP #2021-04":
                    # Legal specialties follow individual names in the same line.
                    supplier, service = re.split(r" [–-] ", supplier)
                yield ref, supplier, "Vendor of Record" + (f" – {service}" if service else "")


def import_rosters(conn, data_dir):
    """Add unpriced appointments without inferring bids, orders or renewals."""
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='waterfront-toronto'").fetchone()
    if not buyer:
        raise ValueError("The Waterfront Toronto buyer is missing")
    path = Path(data_dir) / "waterfront" / "vendors-of-record.html"
    page = _verify_article(path, _ROSTER_URL, _ROSTER_ARTICLE, "roster")
    portals = _roster_portals(conn, buyer[0])
    # The article digest excludes list boundaries. Bind each placement to
    # its category and exact notice as well, including the Bonfire ID.
    placements = list(_placements(page))
    signed = [(ref, *_ROSTERS[ref], firm, lot) for ref, firm, lot in placements]
    if waterfront._sha(json.dumps(signed, ensure_ascii=False)) != (
        "57dd9142d4d48a9bedb5b64d69d7da7b9cdca33897d292a92ac758ed6901e075"
    ):
        raise ValueError("Waterfront roster placements changed")
    rows = [
        AgencyAward(buyer[0], portals[ref], supplier, lot=lot, source="waterfront_roster", report_url=_ROSTER_URL)
        for ref, supplier, lot in placements
    ]
    urls = set(portals.values())
    _check_roster_aliases(conn, buyer[0], portals)
    marks = ",".join("?" for _ in urls)
    additions = missing_rows(
        conn, "agency_award", rows, f"buyer_id=? AND native_ref IN ({marks})", (buyer[0], *urls),
    )
    for row in additions:
        db.upsert_row(conn, row, overwrite=False)
    return {"agency_award": len(additions)}
