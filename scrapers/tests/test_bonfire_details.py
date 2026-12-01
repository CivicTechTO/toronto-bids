from base64 import b64encode
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from toronto_bids.linking.procurement import resolve_procurements
from toronto_bids.models import Buyer, PortalListing
from toronto_bids.sources.bonfire_details import PortalAccessBlocked, _open_page, _read_opportunity, _store_awards
from toronto_bids.store import db

OPPORTUNITY = 'https://example.bonfirehub.ca/opportunities/97473'


def _fixture_download_page(download_action):
    return f"""<html><body>
    <h2>Project Details</h2><p>25Pr02</p>
    <h2>Supporting Documentation:</h2>
    <table><thead><tr><th>File</th><th>Type</th><th>Description</th><th>Date Created</th><th>Actions</th></tr></thead>
    <tbody><tr><td>Contract Award Notification.pdf</td><td>Other</td><td>Contract Award Notification</td>
    <td>Nov 25th 2025, 3:17 PM EST</td><td>{download_action}</td></tr></tbody></table>
    <h2>Award Notices:</h2>
    <table><thead><tr><th>Vendor</th><th>Date Awarded</th><th>Value</th><th>Actions</th></tr></thead>
    <tbody><tr><td>Buy Social Canada</td><td>-</td><td>-</td><td></td></tr></tbody></table>
    </body></html>"""


@pytest.fixture
def browser():
    with sync_playwright() as playwright:
        if not Path(playwright.chromium.executable_path).exists():
            pytest.skip('Install Playwright Chromium for browser capture tests')
        with playwright.chromium.launch() as instance:
            yield instance


def test_browser_archives_attachment_and_award_on_same_listing(tmp_path, browser):
    conn = db.connect(':memory:')
    db.init_db(conn)
    db.upsert_row(conn, Buyer(slug='example', name='Example'), overwrite=False)
    buyer_id = conn.execute('SELECT id FROM buyer').fetchone()[0]
    db.upsert_row(conn, PortalListing(buyer_id, OPPORTUNITY, native_ref='25Pr02',
                                     status='Awarded', source='bonfire'), overwrite=False)
    resolve_procurements(conn)
    conn.commit()
    listing = conn.execute('SELECT * FROM portal_listing').fetchone()
    document = b'%PDF-1.7 publisher award notice'
    page = browser.new_page(accept_downloads=True)
    page.route(OPPORTUNITY, lambda route: route.fulfill(
        content_type='text/html',
        body=_fixture_download_page(
            f'<a href="data:application/pdf;base64,{b64encode(document).decode()}" download>Download</a>'
        ),
    ))
    receipt = dict(documents=[], gaps=[])
    _read_opportunity(page, conn, tmp_path, listing, receipt, {})
    assert not receipt['gaps']
    assert receipt['award_rows'] == [('Buy Social Canada', None, None)]
    file = receipt['documents'][0]
    assert file['created'] == 'Nov 25th 2025, 3:17 PM EST'
    assert file['kind'] == 'award_notice'
    assert (tmp_path / file['archive_path']).read_bytes() == document
    # A repeat can reuse the already verified file and leave the award identity intact.
    first = tuple(conn.execute('SELECT id,procurement_id FROM agency_award').fetchone())
    repeat = dict(documents=[], gaps=[])
    _read_opportunity(page, conn, tmp_path, listing, repeat, receipt)
    assert repeat == receipt
    resolve_procurements(conn)
    award = dict(conn.execute('SELECT * FROM agency_award').fetchone())
    assert (award['id'], award['procurement_id']) == first
    assert award['procurement_id'] == listing['procurement_id']
    assert award['award_date'] is None and award['award_amount'] is None
    assert conn.execute('SELECT COUNT(*) FROM bonfire_document').fetchone()[0] == 1


def test_login_and_cloudflare_are_reported_separately(tmp_path, browser):
    conn = db.connect(':memory:')
    db.init_db(conn)
    db.upsert_row(conn, Buyer(slug='example', name='Example'), overwrite=False)
    buyer_id = conn.execute('SELECT id FROM buyer').fetchone()[0]
    db.upsert_row(conn, PortalListing(buyer_id, OPPORTUNITY, native_ref='25Pr02',
                                     status='Awarded', source='bonfire'), overwrite=False)
    resolve_procurements(conn)
    conn.commit()
    listing = conn.execute('SELECT * FROM portal_listing').fetchone()
    page = browser.new_page()
    page.route(OPPORTUNITY, lambda route: route.fulfill(
        status=403, headers={'cf-mitigated': 'challenge'}, body='Just a moment',
    ))
    with pytest.raises(PortalAccessBlocked, match='Cloudflare challenge'):
        _open_page(page, listing)
    assert conn.execute('SELECT COUNT(*) FROM agency_award').fetchone()[0] == 0
    page.unroute(OPPORTUNITY)
    page.route(OPPORTUNITY, lambda route: route.fulfill(
        content_type='text/html',
        body=_fixture_download_page('-').replace('</table>', '</table><p>Log in or Register</p>', 1),
    ))
    receipt = dict(documents=[], gaps=[])
    _read_opportunity(page, conn, tmp_path, listing, receipt, {})
    assert receipt['gaps'][0]['reason'] == 'sign-in required for supporting files'
    assert receipt['award_rows'] == [('Buy Social Canada', None, None)]
    assert conn.execute('SELECT COUNT(*) FROM bonfire_document').fetchone()[0] == 0



def test_store_awards_replays_portal_key_and_refuses_ambiguous_update():
    conn = db.connect(':memory:')
    db.init_db(conn)
    db.upsert_row(conn, Buyer(slug='example', name='Example'), overwrite=False)
    buyer_id = conn.execute('SELECT id FROM buyer').fetchone()[0]
    db.upsert_row(conn, PortalListing(buyer_id, OPPORTUNITY, native_ref='25Pr02',
                                     status='Awarded', source='bonfire'), overwrite=False)
    resolve_procurements(conn)
    conn.commit()
    listing = conn.execute('SELECT * FROM portal_listing').fetchone()
    expected = [('Buy Social Canada', None, None)]
    _store_awards(conn, listing, expected)
    with pytest.raises(ValueError, match='ambiguous repeated award'):
        _store_awards(conn, listing, [('Buy Social Canada', '2025-11-25', None),
                                      ('Buy Social Canada', '2025-11-26', None)])
    with pytest.raises(ValueError, match='omits or changes'):
        _store_awards(conn, listing, [('Different supplier', None, None)])
    resolve_procurements(conn)
    award = conn.execute('SELECT procurement_id, supplier_name_raw, award_amount, award_date FROM agency_award').fetchone()
    assert tuple(award) == (listing['procurement_id'], 'Buy Social Canada', None, None)
