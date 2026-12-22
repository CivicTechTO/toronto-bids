"""Capture public Bonfire Open/Past listing JSON and store normalized PortalListing rows."""
from contextlib import nullcontext
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from lxml import etree, html

from toronto_bids import config
from toronto_bids.buyers import seed_buyers
from toronto_bids.models import PortalListing
from toronto_bids.store import db

USER_AGENT = 'toronto-bids (+https://github.com/CivicTechTO/toronto-bids)'
DOCUMENT_KINDS = ('solicitation', 'award_notice', 'addendum', 'supporting')
LISTING_RETRIES = 3
MAX_RETRY_WAIT = 60
LANDING = '/portal/?tab=openOpportunities'
SECTIONS = {'open': '/PublicPortal/getOpenPublicOpportunitiesSectionData',
            'past': '/PublicPortal/getPastPublicOpportunitiesSectionData'}


def _record(response, root, now, *, capture_id=None):
    """Content-address raw response bytes and write a JSON provenance manifest."""
    root.mkdir(parents=True, exist_ok=True)
    content = response.content
    digest = hashlib.sha256(content).hexdigest()
    path = root / (digest + '.bin')
    if path.exists():
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError('Bonfire held response failed hash verification')
    else:
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as held:
            temporary = Path(held.name)
            try:
                held.write(content)
                held.close()
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
    manifest = dict(url=str(response.request.url), status=response.status_code,
                    content_type=response.headers.get('Content-Type'),
                    retry_after=response.headers.get('Retry-After'), sha256=digest,
                    captured_at=now.isoformat())
    if capture_id is not None:
        manifest["capture_id"] = capture_id
    encoded = json.dumps(manifest, sort_keys=True, indent=2)
    key = hashlib.sha256(encoded.encode()).hexdigest()
    (root / (key + '.json')).write_text(encoded + '\n')


def _retry_after(value, now):
    if not value:
        return 0
    if value.strip().isdigit():
        return int(value.strip())
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        return max(0, (date - now).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return 0


def check_retry_deadline(root, now):
    """Honor a buyer's outstanding deferral across listing and detail captures."""
    cooldown = root / 'retry-not-before.txt'
    if cooldown.exists():
        until = datetime.fromisoformat(cooldown.read_text().strip())
        if until.tzinfo is None:
            raise ValueError('Bonfire invalid held retry deadline')
        if until > now:
            raise RuntimeError('Bonfire retry deferred until ' + until.isoformat())
        cooldown.unlink()


def defer_retry(root, header, now):
    """Persist the server's retry deadline for a stopped browser session."""
    seconds = _retry_after(header, now)
    if seconds > 0:
        root.mkdir(parents=True, exist_ok=True)
        deadline = now + timedelta(seconds=seconds)
        path = root / 'retry-not-before.txt'
        if not path.exists() or datetime.fromisoformat(path.read_text().strip()) < deadline:
            path.write_text(deadline.isoformat() + '\n')


def listing_retry_delay(status, header, observed_at):
    """Return the server's delay on a retryable response, including any stop-length delay."""
    if status == 429 or 500 <= status < 600:
        return _retry_after(header, observed_at)
    return None


def _get(client, url, root, *, sleep, clock, capture_id, retries=LISTING_RETRIES):
    check_retry_deadline(root, clock())
    cooldown = root / 'retry-not-before.txt'
    for attempt in range(retries + 1):
        sleep(1.0)  # Space all requests and retries at least 1s apart.
        try:
            response = client.get(url)
        except httpx.TransportError:
            if attempt == retries:
                raise
            sleep(2 ** (attempt + 1))
            continue
        observed_at = clock()
        _record(response, root, observed_at, capture_id=capture_id)
        server_wait = listing_retry_delay(response.status_code, response.headers.get('Retry-After'), observed_at)
        if server_wait is not None:
            # Persist long Retry-After deadlines across runs.
            if server_wait > 0 and (server_wait > MAX_RETRY_WAIT or attempt == retries):
                cooldown.write_text((clock() + timedelta(seconds=server_wait)).isoformat() + '\n')
            if attempt == retries:
                response.raise_for_status()
            pause = max(2 ** (attempt + 1), server_wait)
            if pause > MAX_RETRY_WAIT:
                raise RuntimeError(f'Bonfire {response.status_code}: retry deferred; Retry-After requires {pause:g}s')
            sleep(pause)
            continue
        # Redirects and non-2xx responses fail rather than looking like empty datasets.
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError('Bonfire listing requests require HTTP 200')
        return response, observed_at
    raise AssertionError('Unreachable retry state')


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Bonfire duplicate JSON key: ' + key)
        result[key] = value
    return result


def parse_section(content):
    data = json.loads(content, object_pairs_hook=_unique_object)
    success = data.get('success') if isinstance(data, dict) else None
    if not (success is True or (type(success) is int and success == 1)):
        raise ValueError('Bonfire listing request did not report success=true/1')
    if set(data) - {'success', 'message', 'payload'}:
        raise ValueError('Bonfire unfamiliar response fields; check pagination/schema')
    payload = data.get('payload')
    if not isinstance(payload, dict) or 'projects' not in payload:
        raise ValueError('Bonfire missing projects collection')
    allowed = {'projects', 'departments', 'proposalsForVendorForOrganization',
               'pastScheduledProjectOpenPeriodsWhereNotIsReopen'}
    if set(payload) - allowed:
        raise ValueError('Bonfire unfamiliar collection fields; check pagination/schema')
    projects = payload['projects']
    if isinstance(projects, dict):
        for key, project in projects.items():
            if not isinstance(project, dict) or project.get('ProjectID') != key:
                raise ValueError('Bonfire project map key does not match ProjectID')
        projects = list(projects.values())
    elif not isinstance(projects, list):
        raise ValueError('Bonfire invalid projects collection')
    if any(not isinstance(project, dict) for project in projects):
        raise ValueError('Bonfire invalid project record')
    if payload.get('proposalsForVendorForOrganization'):
        raise ValueError('Bonfire unexpected account-specific proposals')
    return projects, payload


def _date(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}', value):
        raise ValueError(f'Bonfire invalid UTC close date: {value!r}')
    # Portal timestamps are UTC strings (BFUtil.createMomentFromUtcDateString).
    return datetime.strptime(value, '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)


def _department(record, payload, labels):
    """Department IDs are local to one profile. Report new labels without assigning a buyer."""
    department_id = record.get('DepartmentID')
    if not labels or not isinstance(department_id, str):
        return None, None
    departments = payload.get('departments')
    entry = departments.get(department_id) if isinstance(departments, dict) else None
    name = entry.get('DepartmentName') if isinstance(entry, dict) else None
    if name in labels:
        return name, None
    return None, {"id": department_id, "name": name if isinstance(name, str) else None}


def _listing(record, payload, base, buyer_id, now, *, buyer_label):
    pid = record.get('ProjectID')
    if not isinstance(pid, str) or not re.fullmatch(r'[1-9]\d*', pid):
        raise ValueError('Bonfire invalid/missing ProjectID')
    if record.get('ProjectVisibilityID') != '1':
        raise ValueError(f'Bonfire {pid}: refusing non-public project visibility')
    title = record.get('ProjectName')
    reference = record.get('ReferenceID')
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f'Bonfire {pid}: missing project title')
    if reference is not None and not isinstance(reference, str):
        raise ValueError(f'Bonfire {pid}: invalid printed reference')
    state, substate = record.get('ProjectStatusID'), record.get('ProjectSubStatusID')
    if state not in ('1', '2', '3', '4', '5', '6', '7') or substate not in ('1', '2', '3'):
        raise ValueError(f'Bonfire {pid}: unfamiliar project status {state!r}/{substate!r}')
    public_award = record.get('IsPublicAward', False)
    if type(public_award) is not bool:
        raise ValueError(f'Bonfire {pid}: invalid public-award indicator')
    close = _date(record.get('DateClose'))
    if state == '6':
        # Reopened projects use their original close date from the payload.
        originals = payload.get('pastScheduledProjectOpenPeriodsWhereNotIsReopen')
        if not isinstance(originals, list):
            raise ValueError(f'Bonfire {pid}: missing original close for reopened project')
        matches = [r for r in originals if isinstance(r, dict) and r.get('ProjectID') == pid]
        if len(matches) != 1:
            raise ValueError(f'Bonfire {pid}: ambiguous original close for reopened project')
        close = _date(matches[0].get('DateClose'))
    # Map workflow status codes to public UI labels.
    status = 'Open' if state == '2' and close > now else 'Closed'
    if status == 'Closed' and public_award and state in ('4', '5'):
        status = 'Awarded'
    if substate == '2':
        status = 'Cancelled'
    notice = None
    if 'IsPublicAward' in record:
        notice = 'public_award' if public_award else 'no_public_award'
    return PortalListing(buyer_id=buyer_id, portal_url=f'{base}/opportunities/{pid}',
                         native_ref=(reference.strip() or None) if reference is not None else None,
                         title=title, status=status, posted_date=None,
                         closing_date=close.isoformat(), source='bonfire',
                         buyer_label=buyer_label, result_notice=notice)


def listing_sections(landing, portal):
    """Check the issuer and the public endpoints advertised by its own landing page."""
    try:
        doc = html.fromstring(landing)
    except etree.ParserError as exc:
        raise ValueError('Bonfire invalid portal landing page') from exc
    titles = doc.xpath('//title/text()')
    if len(titles) != 1 or not titles[0].strip().endswith(' - ' + portal['body']):
        raise ValueError('Bonfire unexpected portal/buyer page')
    sections = ('open',) if portal.get('open_only') else ('open', 'past')
    for section in sections:
        endpoint = SECTIONS[section]
        if endpoint.encode('ascii') not in landing:
            raise ValueError('Bonfire public listing endpoint missing from page: ' + section)
    return sections


def listing_rows(portal, batches, buyer_id, observed_at):
    """Resolve section overlap and compute status at the final response time, including on replay."""
    base = portal['portal_url'].rstrip('/')
    by_url, unrecognized = {}, {}
    for projects, payload in batches:
        seen = set()
        for record in projects:
            label, unknown = _department(record, payload, portal.get('department_labels'))
            listing = _listing(record, payload, base, buyer_id, observed_at, buyer_label=label)
            if listing.portal_url in seen:
                raise ValueError('Bonfire repeated project within one collection')
            seen.add(listing.portal_url)
            url = listing.portal_url
            if url in by_url and (by_url[url] != listing or unrecognized.get(url) != unknown):
                raise ValueError('Bonfire project changed between Open and Past collections')
            by_url[url] = listing
            if unknown:
                unrecognized[url] = unknown
    return by_url, unrecognized


def capture_portal(conn, portal, *, client=None, data_dir=None, sleep=time.sleep,
                   clock=lambda: datetime.now(timezone.utc)):
    """Fetch landing page plus Open/Past JSON for one enabled Bonfire portal and upsert listings atomically."""
    if not portal.get('enabled') or not portal.get('permission'):
        raise PermissionError('Bonfire capture requires an enabled portal with recorded permission')
    base = portal['portal_url'].rstrip('/')
    parsed = urlsplit(base)
    if (parsed.scheme != 'https' or parsed.username or parsed.password or parsed.port
            or parsed.path or parsed.query or parsed.fragment
            or not re.fullmatch(r'[a-z0-9-]+\.bonfirehub\.(ca|com)', parsed.netloc)):
        raise ValueError('Bonfire config must name an HTTPS portal origin')
    root = Path(data_dir or config.DATA_DIR) / 'agencies' / 'bonfire' / portal['slug']
    owned = client is None
    client = client or httpx.Client(timeout=config.HTTP_TIMEOUT, follow_redirects=False,
                                   headers={'User-Agent': USER_AGENT, 'X-Requested-With': 'XMLHttpRequest'})
    capture_id = uuid4().hex
    try:
        landing, _ = _get(client, base + LANDING, root, sleep=sleep, clock=clock, capture_id=capture_id)
        batches = []
        for section in listing_sections(landing.content, portal):
            response, observed_at = _get(client, base + SECTIONS[section], root, sleep=sleep,
                                         clock=clock, capture_id=capture_id)
            batches.append(parse_section(response.content))
        buyer_id = seed_buyers(conn)[portal['slug']]
        by_url, _ = listing_rows(portal, batches, buyer_id, observed_at)
        with conn:
            for listing in by_url.values():
                db.upsert_row(conn, listing, overwrite=True)
        return len(by_url)
    finally:
        if owned:
            client.close()


def run_bonfire_capture(conn, *, only=None, log=lambda _m: None):
    """Capture all enabled Bonfire portals with per-buyer error isolation."""
    results = {}
    for portal in config.BONFIRE_PORTALS:
        if not portal['enabled'] or (only and portal['slug'] not in only):
            continue
        try:
            results[portal['slug']] = capture_portal(conn, portal)
            log(f"  {portal['slug']}: {results[portal['slug']]} Bonfire listings stored")
        except Exception as exc:
            results[portal['slug']] = f'FAILED: {exc}'
            log(f"  FAILED {portal['slug']}: {exc}")
    return results


def validate_document_pdf(path):
    """Reject login pages and incomplete PDFs before registering or trusting a file."""
    with path.open("rb") as stream:
        if stream.read(5) != b"%PDF-":
            raise ValueError("Supporting PDF has an invalid header")
        stream.seek(max(0, path.stat().st_size - 1024))
        if b"%%EOF" not in stream.read():
            raise ValueError("Supporting PDF is incomplete")
    try:
        info = subprocess.run(["pdfinfo", str(path)], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("Could not check the supporting PDF with pdfinfo") from None
    pages = re.search(rb"^Pages:\s+(\d+)\s*$", info.stdout, re.MULTILINE)
    if info.returncode or not pages or int(pages[1]) < 1:
        raise ValueError("Supporting PDF has no readable pages")


def archive_document(conn, data_dir, opportunity, source_url, kind, file, *, publisher_filename=False):
    """Keep original supporting bytes with provenance on an existing Bonfire listing."""
    origin = urlsplit(source_url)
    if (origin.scheme != 'https' or not origin.hostname or origin.username or origin.password
            or origin.query or origin.fragment or any(c.isspace() for c in source_url)):
        raise ValueError('Use a stable HTTPS publisher URL without session parameters')
    if kind not in DOCUMENT_KINDS:
        raise ValueError('Unknown Bonfire document kind')

    path = Path(file)
    filename = origin.path.rsplit("/", 1)[-1] if publisher_filename else path.name
    if publisher_filename and (not filename.lower().endswith(".pdf") or path.suffix.lower() != ".pdf"):
        raise ValueError("A publisher report needs a PDF filename")
    # A reviewed set of files shares the importer's transaction.
    with nullcontext() if conn.in_transaction else conn:
        if not conn.in_transaction:
            conn.execute('BEGIN IMMEDIATE')
        listings = conn.execute("""SELECT buyer_id FROM portal_listing
                                   WHERE source='bonfire' AND portal_url=?""", (opportunity,)).fetchall()
        if len(listings) != 1:
            raise ValueError('Opportunity must match exactly one archived Bonfire listing')
        buyer_id = listings[0]['buyer_id']
        root = Path(data_dir) / 'agencies' / 'bonfire' / 'documents'
        root.mkdir(parents=True, exist_ok=True)
        with path.open('rb') as source, tempfile.NamedTemporaryFile(dir=root, delete=False) as staged:
            temporary = Path(staged.name)
            try:
                shutil.copyfileobj(source, staged)
                size = staged.tell()
                if size == 0:
                    raise ValueError('Supporting document is empty')
                staged.flush()
                if path.suffix.lower() == '.pdf':
                    validate_document_pdf(temporary)
                staged.seek(0)
                digest = hashlib.file_digest(staged, 'sha256').hexdigest()
                prior = conn.execute("""SELECT kind, size_bytes, archive_path FROM bonfire_document
                    WHERE buyer_id=? AND portal_url=? AND source_url=? AND filename=? AND sha256=?""",
                                     (buyer_id, opportunity, source_url, filename, digest)).fetchone()
                target = root / (digest + '.bin')
                archive_path = target.relative_to(data_dir).as_posix()
                if prior and tuple(prior) != (kind, size, archive_path):
                    raise ValueError('Conflicting Bonfire file kind, size or archive path')
                if target.exists():
                    with target.open('rb') as held:
                        if hashlib.file_digest(held, 'sha256').hexdigest() != digest:
                            raise ValueError('Bonfire archived document failed hash verification')
                else:
                    os.replace(temporary, target)
                if prior is None:
                    conn.execute("""INSERT INTO bonfire_document
                        (buyer_id, portal_url, source_url, filename, kind, sha256, size_bytes, archive_path)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                                 (buyer_id, opportunity, source_url, filename, kind, digest, size, archive_path))
            finally:
                temporary.unlink(missing_ok=True)
    return dict(opportunity=opportunity, filename=filename, kind=kind, sha256=digest,
                size_bytes=size, archive_path=archive_path)
