"""Public buyer-scoped MERX listing and detail capture (incremental and historical backfill)."""
import ast
import fcntl
import hashlib
import json
import re
import time
import shutil
import warnings
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit

import httpx
from lxml import html

from toronto_bids import config
from toronto_bids.buyers import seed_buyers
from toronto_bids.models import AgencyAward, AgencyBid, PortalListing
from toronto_bids.store import db
from toronto_bids.sources.bonfire import _record, _retry_after

ORIGIN = 'https://www.merx.com'
USER_AGENT = 'toronto-bids (+https://github.com/CivicTechTO/toronto-bids; public procurement archive)'
SECTIONS = {'open': ('open-bids', 'Open Solicitations'),
            'closed': ('closed-bids', 'Closed Solicitations'),
            'results': ('bidresults-bids', 'Bid Results'),
            'awarded': ('awarded-bids', 'Awarded Solicitations')}


class NoticeScopeError(ValueError):
    """An advertised link, issuing organization or tab points to a different notice or buyer."""


class _NoticeRestricted(PermissionError):
    """A public page or route explicitly requires a MERX entitlement."""


def _class(name):
    return 'contains(concat(" ",normalize-space(@class)," ")," ' + name + ' ")'


def _text(element):
    return ' '.join(element.text_content().split())


def _tree(content):
    tree = html.fromstring(content)
    for e in tree.xpath('//script|//style'):
        e.drop_tree()
    text = _text(tree)
    if 'An action is required before access to this content is granted' in text:
        raise _NoticeRestricted('MERX detail requires account entitlement; listing retained')
    return tree


def _url(value):
    url = urljoin(ORIGIN, value)
    p = urlsplit(url)
    if p.scheme != 'https' or p.netloc != 'www.merx.com' or p.fragment:
        raise ValueError('MERX unexpected external/source URL')
    return url


def notice_identity(href, *, profile_url=None):
    """Extract the numeric MERX notice ID from a modern or legacy notice URL."""
    path = urlsplit(_url(href)).path
    modern = re.fullmatch(r'/(?:(?:[^/]+/){0,2})solicitations/(?:[^/]+/)*?(\d{10})', path)
    legacy = re.fullmatch(r'/public/supplier/interception/view-notice/(\d+)', path)
    if not (modern or legacy):
        raise ValueError('MERX unfamiliar public notice route: ' + path)
    # Generic links are common on named buyer pages. A scoped link must
    # belong to this profile, including its purchasing subdivisions.
    if modern and profile_url:
        profile = urlsplit(profile_url).path.rstrip('/') + '/'
        if not path.startswith(('/solicitations/', profile)):
            raise NoticeScopeError('MERX link outside configured buyer profile')
    return (modern or legacy)[1]


def _date(raw):
    if not re.fullmatch(r'\d{4}/\d{2}/\d{2}', raw):
        raise ValueError('MERX invalid date-only value: ' + raw)
    return datetime.strptime(raw, '%Y/%m/%d').date().isoformat()


def _index_date(row, section):
    markers = {'results': 'sol-bid-results-publication-date', 'awarded': 'sol-award-date'}
    if section not in markers:
        return None
    cells = [(name, cell) for name, marker in markers.items()
             for cell in row.xpath('.//*[' + _class(marker) + ']')]
    if not cells:
        return None
    fields = cells[0][1].xpath('.//*[' + _class('date-value') + ']')
    if len(cells) != 1 or cells[0][0] != section or len(fields) != 1:
        raise ValueError('MERX ambiguous publication date')
    raw = _text(fields[0])
    return None if raw == 'Not Available' else _date(raw)


def parse_page(content, portal, section, buyer_id):
    """Parse a MERX buyer listing page into {total, page, listings, links}."""
    tree = _tree(content)
    title = tree.xpath('//title/text()')
    if len(title) != 1 or portal['body'] not in title[0]:
        raise ValueError('MERX unexpected buyer page')
    label = SECTIONS[section][1]
    text = _text(tree)
    matches = re.findall(r'(?<!\d)([\d,]+)\s+' + re.escape(label[:-1]) + r's?\b', text)
    if len(set(matches)) != 1:
        raise ValueError('MERX missing/ambiguous listing total for ' + section)
    total = int(matches[0].replace(',', ''))
    selected = tree.xpath('//option[@data-page-number and @selected]/@data-page-number')
    pages = tree.xpath('//option[@data-page-number]/@data-page-number')
    page = int(selected[0]) if len(selected) == 1 else 1 if not pages else None
    if page is None:
        raise ValueError('MERX missing selected page')
    listings, links = {}, {}
    for anchor in tree.xpath('//a[' + _class('solicitation-link') + ']'):
        nid = notice_identity(anchor.get('href', ''), profile_url=portal['portal_url'])
        if nid in listings:
            raise ValueError('MERX duplicate notice within page')
        row = anchor.xpath('ancestor::tr[1]')
        if (len(row) != 1 or not _text(anchor)
                or len(row[0].xpath('.//a[' + _class('solicitation-link') + ']')) != 1):
            raise ValueError('MERX malformed listing row')
        buyer = row[0].xpath('.//*[' + _class('sol-buyer-name') + ']')
        if ((portal.get('listing_buyer_label', True) and len(buyer) != 1)
                or (buyer and (len(buyer) != 1 or not _text(buyer[0]).startswith(portal['body'])))):
            raise ValueError('MERX listing outside configured buyer scope')
        dates = []
        for name in ('sol-publication-date', 'sol-closing-date'):
            fields = row[0].xpath('.//*[' + _class(name) + ']//*[' + _class('date-value') + ']')
            if not fields and name == 'sol-closing-date' and section in ('results', 'awarded'):
                dates.append(None)
            elif len(fields) != 1:
                raise ValueError('MERX missing listing date')
            else:
                dates.append(_date(_text(fields[0])))
        references = row[0].xpath('.//*[' + _class('sol-num') + ']')
        if len(references) > 1:
            raise ValueError('MERX ambiguous printed reference')
        native_ref = _text(references[0]) if references else None
        page_url = _url(anchor.get('href')).split('?')[0]
        published = _index_date(row[0], section)
        listings[nid] = PortalListing(buyer_id=buyer_id, portal_url=page_url,
            bid_results_publication_date=published if section == 'results' else None,
            award_publication_date=published if section == 'awarded' else None,
            title=_text(anchor), native_ref=native_ref, status={'open': 'Open', 'closed': 'Closed'}.get(section),
            posted_date=dates[0], closing_date=dates[1], source='merx',
            result_notice='legacy_gated' if '/public/supplier/interception/' in page_url else None)
        links[nid] = _url(anchor.get('href'))
    expected = min(25, max(0, total - (page - 1) * 25))
    if len(listings) != expected:
        raise ValueError(f'MERX page {page}: expected {expected} listings, got {len(listings)}')
    return dict(total=total, page=page, listings=listings, links=links)


_INDEX_FIELDS = {'results': 'bid_results_publication_date', 'awarded': 'award_publication_date'}


def _check_listing(conn, row, section):
    prior = conn.execute("""
        SELECT source, posted_date, bid_results_publication_date, award_publication_date
        FROM portal_listing WHERE buyer_id=? AND portal_url=?
    """, (row.buyer_id, row.portal_url)).fetchone()
    if not prior:
        return
    if prior['source'] != 'merx':
        raise NoticeScopeError(f'MERX listing belongs to another source: {row.portal_url}')
    dates = [prior[f] for f in _INDEX_FIELDS.values() if prior[f]]
    if (section in _INDEX_FIELDS or dates) and prior['posted_date'] and prior['posted_date'] != row.posted_date:
        raise NoticeScopeError(f'MERX posting date mismatch for {row.portal_url}')
    if dates and min(dates) < max(row.posted_date, row.closing_date or ''):
        raise NoticeScopeError(f'MERX listing conflicts with an earlier publication for {row.portal_url}')


def store_publications(conn, buyer_id, listings, *, failures=None):
    """Apply independent dates to exact buyer URLs after all listing pages have been checked."""
    observations = {}
    for row in listings:
        if row.buyer_id != buyer_id or row.source != 'merx':
            raise NoticeScopeError('MERX index belongs to another buyer or source')
        for field in _INDEX_FIELDS.values():
            published = getattr(row, field)
            if published:
                observations.setdefault((row.portal_url, field), set()).add((row.posted_date, published))
    changed = set()
    for (url, field), candidates in sorted(observations.items()):
        record = conn.execute("""
            SELECT id, posted_date, closing_date, bid_results_publication_date, award_publication_date
            FROM portal_listing WHERE buyer_id=? AND source='merx' AND portal_url=?
        """, (buyer_id, url)).fetchone()
        if record is None:
            continue
        if len(candidates) != 1:
            conflict = f'Conflicting MERX {field} observations for {url}'
        else:
            (posted, published), = candidates
            conflict = None if posted and posted == record['posted_date'] else f'MERX posting date mismatch for {url}'
        if conflict:
            if failures is None:
                warnings.warn(conflict, stacklevel=2)
            else:
                failures.append(conflict)
            continue
        if published < max(posted, (record['closing_date'] or '')[:10]):
            warnings.warn(f'MERX {field} {published} predates posting or closing for {url}', stacklevel=2)
        elif record[field]:
            if published != record[field]:
                warnings.warn(f'Keeping the different stored MERX {field} for {url}', stacklevel=2)
        else:
            conn.execute(f'UPDATE portal_listing SET {field}=? WHERE id=?', (published, record['id']))
            changed.add(url)
    return changed


class PublicSession:
    """Rate-limited (5.2s) HTTP session with cross-process locking, Retry-After persistence, and browser fallback."""
    def __init__(self, root, client=None, *, sleep=time.sleep,
                 clock=lambda: datetime.now(timezone.utc), max_requests=300, allowed_hosts=("www.merx.com",), browser_factory=None):
        self.browser_factory = browser_factory
        self.browser = None
        self.last_page = None
        self.allowed_hosts = allowed_hosts
        self.root, self.sleep, self.clock = Path(root), sleep, clock
        self.client = client or httpx.Client(timeout=config.HTTP_TIMEOUT, follow_redirects=False,
            headers={'User-Agent': USER_AGENT, 'X-Requested-With': 'XMLHttpRequest'})
        self.owned = client is None
        self.requests, self.max_requests = 0, max_requests
        self.root.mkdir(parents=True, exist_ok=True)

    def get(self, url):
        # Serialize requests across all processes sharing the parent data directory.
        host_key = hashlib.sha256(','.join(self.allowed_hosts).encode()).hexdigest()[:16]
        with (self.root.parent / ('.public-' + host_key + '.lock')).open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            return self._get(url, host_key)

    def _pace(self):
        if self.requests >= self.max_requests:
            raise RuntimeError('MERX request budget exhausted; capture is partial')
        self.sleep(5.2)
        self.requests += 1

    def _record_response(self, response):
        _record(response, self.root, self.clock())
        # Record allowlisted response headers only (omit cookies/auth).
        diagnostic = dict(url=str(response.request.url), status=response.status_code,
            captured_at=self.clock().isoformat(), bytes=len(response.content),
            headers={k:response.headers[k] for k in ('content-type', 'content-length',
                'retry-after', 'server', 'x-amzn-waf-action', 'x-cache') if k in response.headers})
        encoded = json.dumps(diagnostic, sort_keys=True)
        directory = self.root / 'diagnostics'
        directory.mkdir(exist_ok=True)
        (directory / (hashlib.sha256(encoded.encode()).hexdigest() + '.json')).write_text(encoded + '\n')

    def _incomplete_response(self, response, cooldown):
        delay = max(60, _retry_after(response.headers.get('Retry-After'), self.clock()))
        cooldown.write_text((self.clock() + timedelta(seconds=delay)).isoformat())
        if self.requests >= self.max_requests:
            raise RuntimeError(f'MERX HTTP {response.status_code}: request budget exhausted; capture is partial')
        if delay > 60 or urlsplit(str(response.request.url)).netloc != 'www.merx.com':
            raise RuntimeError(f'MERX HTTP {response.status_code}: incomplete response; retry deferred {delay:g}s')
        self.sleep(delay)
        try:
            if self.browser is None:
                if self.browser_factory is None:
                    from toronto_bids.sources.merx_browser import BrowserReader
                    self.browser = BrowserReader()
                else:
                    self.browser = self.browser_factory()
            result = self.browser.get(str(response.request.url), prepare=self.last_page,
                                      before_request=self._pace, record=self._record_response)
            if result.status_code != 200 or not result.content:
                raise RuntimeError(f'MERX browser HTTP {result.status_code}: incomplete public response')
            # Reuse anonymous browser cookies on subsequent HTTP requests.
            for cookie in self.browser.cookies():
                self.client.cookies.set(cookie['name'], cookie['value'],
                                        domain=cookie['domain'], path=cookie['path'])
            cooldown.unlink(missing_ok=True)
            return result
        except Exception as exc:
            cooldown.write_text((self.clock() + timedelta(seconds=delay)).isoformat())
            raise RuntimeError(f'MERX HTTP {response.status_code}: browser fallback incomplete; {exc}') from exc

    def _get(self, url, host_key):
        parsed = urlsplit(url)
        if (parsed.scheme != 'https' or parsed.netloc not in self.allowed_hosts
                or parsed.fragment or parsed.username or parsed.password):
            raise ValueError('Unexpected public capture origin')
        cooldown = self.root.parent / ('.retry-' + host_key + '.txt')
        if cooldown.exists() and datetime.fromisoformat(cooldown.read_text().strip()) > self.clock():
            raise RuntimeError('MERX deferred by held Retry-After deadline')
        for attempt in range(4):
            self._pace()
            try:
                response = self.client.get(url, headers={'User-Agent': USER_AGENT})
            except httpx.TransportError:
                if attempt == 3:
                    raise
                self.sleep(2 ** (attempt + 1))
                continue
            self._record_response(response)
            if response.status_code == 429 or 500 <= response.status_code < 600:
                delay = max(2 ** (attempt + 1), _retry_after(response.headers.get('Retry-After'), self.clock()))
                cooldown.write_text((self.clock() + timedelta(seconds=delay)).isoformat())
                if delay > 60:
                    raise RuntimeError('MERX retry deferred by server deadline')
                if attempt == 3:
                    response.raise_for_status()
                self.sleep(delay)
                continue
            response.raise_for_status()
            if response.status_code == 202 or not response.content:
                response = self._incomplete_response(response, cooldown)
            if '/abstract/' not in urlsplit(url).path:
                self.last_page = url
            return response
        raise AssertionError('Unreachable retry state')

    def close(self):
        if self.browser is not None:
            self.browser.close()
        if self.owned:
            self.client.close()


def _fields(tree, wanted=None):
    values = {}
    for element in tree.xpath('.//*[' + _class('mets-field') + ']'):
        label = element.xpath('./*[' + _class('mets-field-label') + ']')
        body = element.xpath('./*[' + _class('mets-field-body') + ']')
        if len(label) == len(body) == 1:
            name, value = _text(label[0]), _text(body[0])
            if not name or (wanted is not None and name not in wanted):
                continue
            if name in values:
                raise ValueError('MERX repeated field: ' + name)
            values[name] = value
    return values


def fragment(content, tab):
    """Decode the HTML string passed to $("#innerTabContent").html(...) without executing JS."""
    matches = re.findall(r'\$\("#innerTabContent"\)\.html\((\'(?:\\.|[^\'\\])*\')\);', content.decode())
    if len(matches) != 1:
        raise ValueError('MERX unfamiliar public fragment envelope')
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', SyntaxWarning)
        body = ast.literal_eval(matches[0]).replace('\\/', '/')
    tree = _tree(body)
    if tree.xpath('//input[@id="currentTabId"]/@value') != [tab]:
        raise ValueError('MERX fragment does not identify requested tab')
    return tree


def parse_bids(content, buyer_id, page_url, source_url):
    tree = fragment(content, 'bid-results')
    stage_fields = tree.xpath('//*[' + _class('mets-field') + '][./*[' + _class('mets-field-label') + ' and normalize-space(.)="Publication Type"]]')
    if len(stage_fields) != 1:
        raise ValueError('MERX missing bid publication type')
    stage = _fields(stage_fields[0].getparent(), {'Publication Type'}).get('Publication Type')
    if stage not in ('Unofficial Results', 'Official Results', 'Bid Results'):
        raise ValueError('MERX unfamiliar bid publication type')
    rows = []
    for item in tree.xpath('//*[' + _class('bidResultItems') + ']'):
        names = item.xpath('./h3')
        fields = _fields(item, {'Bid Amount'})
        if len(names) != 1 or not _text(names[0]):
            raise ValueError('MERX malformed bidder/amount binding')
        price = fields.get('Bid Amount')
        if price not in (None, '', 'N/A', 'No Bid') and not re.fullmatch(r'\$[\d,]+\.\d{2}', price):
            raise ValueError('MERX unfamiliar bid amount; retained for review')
        rows.append(AgencyBid(buyer_id=buyer_id, native_ref=page_url,
            bidder_name_raw=_text(names[0]), bid_price=price if price not in (None, '', 'N/A', 'No Bid') else None,
            status='No Bid' if price == 'No Bid' else None, result_stage=stage,
            price_header='Bid Amount' if 'Bid Amount' in fields else None, report_url=source_url, source='merx'))
    if not rows:
        tables = tree.xpath('//table[@id="tblBidResultDocument"]')
        documents = tables[0].xpath('./tbody/tr') if len(tables) == 1 else []
        if (len(documents) == 1 and
                {'mets-table-row-empty', 'visible'} <= set(documents[0].get('class', '').split()) and
                _text(documents[0]) == 'No Files' and not tables[0].xpath('.//a[@href]')):
            return []  # Explicit "No Files" empty state (no disclosed bidders).
    if not rows or len({r.bidder_name_raw for r in rows}) != len(rows):
        raise ValueError('MERX empty/repeated bidder collection')
    return rows


def parse_awards(content, buyer_id, page_url, source_url, notice_id):
    tree = fragment(content, 'award')
    headers = tree.xpath('//*[' + _class('awardSectionHeader') + ']')
    if len(headers) == 1 and _text(headers[0]) == 'No Award':
        if tree.xpath('//*[' + _class('awardeeItem') + ']'):
            raise ValueError('MERX contradictory No Award/awardee content')
        return []
    refs = tree.xpath('//*[' + _class('mets-field') + '][./*[' + _class('mets-field-label') + ' and normalize-space(.)="Reference Number"]]')
    if len(refs) != 1 or _fields(refs[0].getparent()).get('Reference Number') != notice_id:
        raise ValueError('MERX award reference differs from listing')
    publication = tree.xpath('//*[' + _class('mets-field') + '][./*[' + _class('mets-field-label') + ' and normalize-space(.)="Publication Date"]]')
    if len(publication) != 1:
        raise ValueError('MERX missing award publication date')
    published = _date(_fields(publication[0].getparent())['Publication Date'])
    rows = []
    for item in tree.xpath('//*[' + _class('awardeeItem') + ']'):
        fields = _fields(item)
        if not all(fields.get(k) for k in ('Supplier Awarded', 'Awarded Value', 'Award Date')):
            raise ValueError('MERX missing explicit award fields')
        date = fields['Award Date']
        # Keep date-only precision; do not infer UTC from EST/EDT text.
        if not re.fullmatch(r'\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2} [AP]M E[DS]T', date):
            raise ValueError('MERX unfamiliar award date')
        rows.append(AgencyAward(buyer_id=buyer_id, native_ref=page_url,
            supplier_name_raw=fields['Supplier Awarded'], award_amount=fields['Awarded Value'],
            award_date=_date(date[:10]), publication_date=published, report_url=source_url, source='merx'))
    if not rows:
        raise ValueError('MERX no explicit awardee collection')
    return rows


def _createto_client(tree):
    """Match the whole opening Client declaration on a shared CreateTO notice."""
    try:
        fields = _fields(tree, {'Issuing Organization', 'Description'})
    except ValueError:
        return None  # Repeated, ambiguous descriptions do not invalidate the result tabs.
    if fields.get('Issuing Organization') != 'CreateTO (Build Toronto, TPLC)':
        return None
    text = fields.get('Description', '').replace('“', '"').replace('”', '"').casefold()
    parts = re.split(r' \((?:the "client"|"the client")\)', text)
    if len(parts) != 2 or (parts[1] and not re.match(r' (?:is|invites)\b', parts[1])):
        return None
    # A project, property owner or list of organizations elsewhere does not
    # establish the Client. Both corporate spellings below refer to TPLC.
    return {
        'createto': 'CreateTO',
        'createto on behalf of build toronto inc.': 'Build Toronto Inc.',
        'createto on behalf of city of toronto economic development corporation': 'Toronto Port Lands Company',
        'createto on behalf of toronto economic development corporation': 'Toronto Port Lands Company',
        'createto on behalf of toronto economic development corporation, c.o.b. '
        'toronto port lands company ("tplc"),': 'Toronto Port Lands Company',
    }.get(parts[0])


def detail_metadata(content, notice_id, *, owner_labels=(), expected_issuer=None):
    """Read a verified public notice independently of any results in its tabs."""
    tree = _tree(content)
    wanted = {'Reference Number', 'Solicitation Number'}
    if expected_issuer:
        wanted.add('Issuing Organization')
    if owner_labels:
        wanted.add('Owner Organization')
    fields = _fields(tree, wanted)
    if fields.get('Reference Number') != notice_id:
        raise ValueError('MERX detail reference differs from listing')
    # TTC prints its purchasing branch after " - ". Reject an explicit
    # different profile, leaving historical names and subsidiary owners intact.
    issuer = fields.get('Issuing Organization', '').partition(' - ')[0]
    if expected_issuer and issuer != expected_issuer and any(issuer == p['body'] for p in config.MERX_PORTALS):
        raise NoticeScopeError(f'MERX issuing organization belongs to another profile ({issuer})')
    # On some profiles the owner field holds a contact name. Keep only reviewed organizations.
    owner = fields.get('Owner Organization')
    if not owner and 'CreateTO' in owner_labels:
        owner = _createto_client(tree)
    tabs = {}
    routes = set(tree.xpath('//*[@data-ajax-url]/@data-ajax-url'))
    # MERX's internal tab ID differs from the printed reference. All the
    # notice's tabs must agree before fetching a result without its own ID.
    internal_ids = {m[1] for path in routes if (m := re.match(r'/public/solicitations/(\d+)/abstract/', path))}
    if len(internal_ids) > 1:
        raise NoticeScopeError('MERX public tabs point to different notices')
    if expected_issuer and not issuer and not internal_ids:
        raise NoticeScopeError('MERX incomplete notice without issuer or public tabs')
    if internal_ids:
        base = f'/public/solicitations/{internal_ids.pop()}/abstract/'
        tabs = {tab: _url(base + tab) for tab in ('bid-results', 'award') if base + tab in routes}
    notice = {(): 'no_result_tabs', ('award',): 'award_tab', ('bid-results',): 'bid_results_tab',
              ('bid-results', 'award'): 'bid_results_and_award_tabs'}[tuple(tabs)]
    return fields.get('Solicitation Number'), owner if owner in owner_labels else None, notice, tabs


@dataclass
class _Detail:
    listing: PortalListing
    rows: list[AgencyBid | AgencyAward]
    notes: list[dict]
    bid_url: str | None

    @property
    def disclosure(self):
        # Only this capture counts. A held bid or a new award cannot
        # establish that this capture saw named bidder rows.
        if not self.bid_url:
            return self.listing.result_notice
        return 'empty_bid_results' if self.notes else 'bidder_rows'

    def save(self, conn):
        with conn:
            db.upsert_row(conn, self.listing, overwrite=True)
            for row in self.rows:
                db.upsert_row(conn, row, overwrite=True)


def _read_detail(listing, detail_url, notice_id, *, fetch, owner_labels, expected_issuer, bid_claims):
    if '/public/supplier/interception/' in urlsplit(detail_url).path:
        raise _NoticeRestricted('legacy detail entitlement unverified; public listing retained')
    native_ref, owner, notice, tabs = detail_metadata(
        fetch(detail_url), notice_id, owner_labels=owner_labels, expected_issuer=expected_issuer)
    bid_url = tabs.get('bid-results')
    if bid_url:
        claims = bid_claims.setdefault(bid_url, set())
        claims.add(notice_id)
        if len(claims) > 1:
            raise NoticeScopeError('MERX bid results shared by different notices')
    rows = []
    notes = []
    for tab, url in tabs.items():
        args = (fetch(url), listing.buyer_id, listing.portal_url, url)
        parsed = parse_bids(*args) if tab == 'bid-results' else parse_awards(*args, notice_id)
        rows.extend(parsed)
        if tab == 'bid-results' and not parsed:
            notes.append(dict(notice_id=notice_id, kind='no_bidder_disclosure', source_url=url,
                reason='Public result tab contains no bidder entries and explicitly reports no result files.'))
    return _Detail(replace(listing, native_ref=native_ref or listing.native_ref,
                           buyer_label=owner, result_notice=notice), rows, notes, bid_url)


def capture_details(conn, session, listing, detail_url, notice_id, *, fetch=None, observations=None,
                    owner_labels=(), expected_issuer=None):
    """Fetch and store the advertised results of one independent notice."""
    detail = _read_detail(listing, detail_url, notice_id, fetch=fetch or (lambda url: session.get(url).content),
                          owner_labels=owner_labels, expected_issuer=expected_issuer, bid_claims={})
    detail.save(conn)
    if observations is not None:
        observations.extend(detail.notes)
    return len(detail.rows)


def _capture_notices(conn, portal, listings, links, fetch, report):
    disclosure = report['bidder_disclosure']
    # Bid tabs have no printed reference. Wait until every checked
    # notice has claimed its tab before attaching any bidder names.
    pending, bid_claims = {}, {}
    try:
        for nid, listing in listings.items():
            try:
                pending[nid] = _read_detail(listing, links[nid], nid,
                    fetch=fetch, bid_claims=bid_claims,
                    owner_labels=portal.get('owner_labels', ()), expected_issuer=portal['body'])
            except _NoticeRestricted as exc:
                disclosure[nid] = 'access_required'
                report['detail_gaps'].append(dict(notice_id=nid, reason=str(exc)))
            except Exception as exc:
                disclosure[nid] = 'failed'
                report['failures'].append(f'detail:{nid}: {exc}')
                if not isinstance(exc, ValueError):
                    break
    finally:
        for nid, detail in pending.items():
            try:
                if detail.bid_url and len(bid_claims[detail.bid_url]) > 1:
                    raise NoticeScopeError('MERX bid results shared by different notices')
                detail.save(conn)
                report['detail_facts'] += len(detail.rows)
                report['detail_notes'].extend(detail.notes)
                disclosure[nid] = detail.disclosure
            except Exception as exc:
                disclosure[nid] = 'failed'
                report['failures'].append(f'detail:{nid}: {exc}')
                if not isinstance(exc, ValueError):
                    break


def capture_portal(conn, portal, *, backfill=False, resume=False, details=False, sections=None,
                   queries=(), keyword=None, max_requests=300, client=None, data_dir=None,
                   sleep=time.sleep, clock=lambda: datetime.now(timezone.utc), log=lambda m: None):
    """Capture listings (and optionally detail tabs) for one enabled MERX buyer portal, resolving procurement identity once in finally (#305)."""
    if not portal.get('enabled') or not portal.get('permission'):
        raise PermissionError('MERX capture requires recorded permission and enabled buyer')
    if not re.fullmatch(r'https://www\.merx\.com/[a-z0-9]+', portal['portal_url']):
        raise ValueError('MERX config must name a buyer profile')
    buyer_id = seed_buyers(conn)[portal['slug']]
    root = Path(data_dir or config.DATA_DIR) / 'agencies' / 'merx' / portal['slug']
    session = PublicSession(root, client, sleep=sleep, clock=clock, max_requests=max_requests)
    cache = root / 'backfill-pages'
    if backfill and not resume and cache.exists():
        shutil.rmtree(cache)  # Clear pointer cache only; raw .bin responses stay archived.
    cache.mkdir(exist_ok=True)
    def fetch_page(url):
        pointer = cache / (hashlib.sha256(url.encode()).hexdigest() + '.json')
        if backfill and resume and pointer.exists():
            held = json.loads(pointer.read_text())
            if held['url'] != url or not re.fullmatch('[a-f0-9]{64}', held['sha256']):
                raise ValueError('MERX invalid resume pointer')
            data = (root / (held['sha256'] + '.bin')).read_bytes()
            if hashlib.sha256(data).hexdigest() != held['sha256']:
                raise ValueError('MERX held page failed hash verification')
            report['reused_pages'] += 1
            return data
        response = session.get(url)
        if backfill:
            pointer.write_text(json.dumps(dict(url=url, sha256=hashlib.sha256(response.content).hexdigest())))
        return response.content
    report = dict(buyer=portal['slug'], mode='backfill' if backfill else 'incremental',
                  started_at=clock().isoformat(), keyword=keyword, details_requested=details,
                  sections={}, failures=[], detail_gaps=[], detail_notes=[], detail_facts=0,
                  bidder_disclosure={}, reused_pages=0)
    all_listings, all_links = {}, {}
    def query(section, keyword='', direction='DESC', *, window=False):
        base = portal['portal_url'] + '/solicitations/' + SECTIONS[section][0]
        rows, links, total = {}, {}, None
        for number in range(1, 41):
            params = dict(selectedContent='BUYER', sortBy='publicationDate', sortDirection=direction, pageNumber=number)
            if keyword:
                params['keywords'] = keyword
            content = fetch_page(base + '?' + urlencode(params))
            page = parse_page(content, portal, section, buyer_id)
            if page['page'] != number or rows.keys() & page['listings'].keys():
                raise ValueError('MERX repeated/clamped page; incomplete query')
            if total is not None and page['total'] != total:
                raise ValueError('MERX changing query total; incomplete query')
            total = page['total']
            for nid, listing in page['listings'].items():
                held = conn.execute('SELECT portal_url FROM merx_notice WHERE buyer_id=? AND notice_id=?',
                                    (buyer_id, nid)).fetchone()
                if held:
                    page['listings'][nid] = replace(listing, portal_url=held['portal_url'])
            rows.update(page['listings']); links.update(page['links'])
            if len(rows) >= total or (not backfill and section != 'open'):
                break
        # The closing date can come from a later section. Hold publication
        # dates separately until all requested listing windows have run.
        listings = rows
        if section in _INDEX_FIELDS:
            listings = {nid: replace(row, bid_results_publication_date=None, award_publication_date=None)
                        for nid, row in rows.items()}
        # Upsert each validated window without deleting rows absent from a search.
        with conn:
            for nid, row in listings.items():
                _check_listing(conn, row, section)
                conn.execute('INSERT OR IGNORE INTO merx_notice VALUES(?,?,?)',
                             (buyer_id, nid, row.portal_url))
                db.upsert_row(conn, row, overwrite=True)
        if section in _INDEX_FIELDS:
            index_rows.update(rows.values())
        all_listings.update(listings); all_links.update(links)
        if not window and backfill and len(rows) != total:
            report['failures'].append(f'{section}: query {keyword!r} exceeds accessible result window ({len(rows)}/{total})')
        return total, rows
    index_rows = set()
    network_stopped = False
    try:
        for section in dict.fromkeys(sections or SECTIONS):
            try:
                total, rows = query(section, keyword or '', window=True)
                union = set(rows)
                if backfill and len(union) < total:
                    _, older = query(section, keyword or '', direction='ASC', window=True)
                    union.update(older)
                    # Run positive keyword queries within the same buyer profile to reach past the 1,000-row window.
                    codes = set(queries) if not keyword else set()
                    for row in [*rows.values(), *older.values()]:
                        if not keyword:
                            codes.update(re.findall(r'\b[A-Z]\d{2}(?=[A-Z])', row.title or ''))
                    for term in sorted(codes):
                        if len(union) == total:
                            break
                        _, part = query(section, term)
                        union.update(part)
                        log(f'{section}: query {term}: {len(part)}; {len(union)}/{total} unique')
                complete = len(union) == total
                if backfill:
                    base = portal['portal_url'] + '/solicitations/' + SECTIONS[section][0]
                    params = dict(selectedContent='BUYER', sortBy='publicationDate', sortDirection='DESC', pageNumber=1)
                    if keyword:
                        params['keywords'] = keyword
                    raw = session.get(base + '?' + urlencode(params))
                    final = parse_page(raw.content, portal, section, buyer_id)
                    final_total = final['total']
                    if section in _INDEX_FIELDS:
                        field = _INDEX_FIELDS[section]
                        revised = {rows[nid].portal_url for nid, last in final['listings'].items()
                                   if nid in rows and (last.posted_date, getattr(last, field)) !=
                                   (rows[nid].posted_date, getattr(rows[nid], field))}
                        if revised:
                            complete = False
                            report['failures'].append(f'{section}: publication changed on final page')
                            index_rows = {r for r in index_rows if r.portal_url not in revised or not getattr(r, field)}
                    if list(final['listings']) != list(rows)[:25]:
                        complete = False
                    if final_total != total:
                        complete = False
                    if not complete:
                        report['failures'].append(f'{section}: incomplete history: {len(union)} unique / {total} initial advertised; final total {final_total}')
                report['sections'][section] = dict(advertised=total, captured=len(union),
                    complete=complete, scope=('query history' if keyword else 'full history') if backfill else 'recent window')
                log(f'{section}: {len(union)}/{total} unique ({report["sections"][section]["scope"]})')
            except Exception as exc:
                report['failures'].append(f'{section}: {exc}')
                # Stop buyer capture on transport/budget errors; continue across parse ValueErrors.
                if not isinstance(exc, ValueError):
                    network_stopped = True
                    break
        with conn:
            store_publications(conn, buyer_id, index_rows, failures=report['failures'])
        if details and not network_stopped:
            _capture_notices(conn, portal, all_listings, all_links, fetch_page, report)
    except BaseException as exc:
        report['failures'].append(f'capture interrupted: {type(exc).__name__}')
        raise
    finally:
        report['requests'] = session.requests
        report['finished_at'] = clock().isoformat()
        report['listings'] = len(all_listings)
        report['complete'] = not report['failures'] and not report['detail_gaps'] and not report['detail_notes'] and all(
            s['complete'] for s in report['sections'].values())
        disclosure = report['bidder_disclosure']
        for nid in all_listings:
            disclosure.setdefault(nid, 'not_checked' if details else 'not_requested')
        report['bidder_disclosure_complete'] = (
            report['complete'] and bool(disclosure) and set(disclosure.values()) == {'bidder_rows'})
        encoded = json.dumps(report, sort_keys=True, indent=2) + '\n'
        digest = hashlib.sha256(encoded.encode()).hexdigest()
        (root / ('capture-' + digest + '.json')).write_text(encoded)
        (root / 'capture.json').write_text(encoded)
        session.close()
    return report


def run_merx_capture(conn, *, log=lambda m: None):
    """Run incremental MERX capture (with detail tabs) for all enabled portals with per-buyer isolation."""
    results = {}
    for portal in config.MERX_PORTALS:
        if not portal['enabled']:
            continue
        try:
            results[portal['slug']] = capture_portal(conn, portal, details=True, log=log)
        except Exception as exc:
            results[portal['slug']] = dict(
                listings=0, detail_facts=0, detail_gaps=[], failures=[str(exc)],
                bidder_disclosure={}, bidder_disclosure_complete=False, complete=False,
            )
            log(f"FAILED merx:{portal['slug']}: {exc}")
    return results
