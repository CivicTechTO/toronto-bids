import json

import pytest

from toronto_bids import cli, config
from toronto_bids.models import AgencyBid
from toronto_bids.sources import (
    ttc_authorizations, ttc_changes, ttc_commission, ttc_confirmations, ttc_direct, ttc_expenditures, ttc_review, ttc_schedules,
    ttc_submissions,
    tchc_awards, tchc_consulting, tchc_pac, tchc_votes, tshc_review,
    tpl_archives, tpl_highlights, tpl_history, tpsb_minutes, tpsb_review,
    ep_consulting, ep_history, ep_review, zoo_calls, zoo_consulting, zoo_history,
    createto_history, createto_review, highland_creek, joint_fuel, tpasc_review, tplc_history, trca_review, waterfront_review,
)
from toronto_bids.store import db


@pytest.fixture
def archive(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "bids.sqlite")
    return tmp_path


@pytest.mark.parametrize("collection,module,function,slug", [
    ("createto", createto_review, "import_history", "createto"),
    ("createto-history", createto_history, "import_history", "createto"),
    ("tplc-history", tplc_history, "import_history", "createto"),
    ("tpasc", tpasc_review, "import_history", "toronto-pan-am-sports-centre"),
    ("trca", trca_review, "import_history", "trca"),
    ("trca-1983-2012", trca_review, "import_minute_books", "trca"),
    *[(f"trca-{year}", trca_review, "import_year", "trca") for year in trca_review.HISTORY_YEARS],
    ("joint-fuel", joint_fuel, "import_joint_fuel", "toronto-transit-commission"),
    ("ttc-history", ttc_review, "import_history", "toronto-transit-commission"),
    ("ttc-minutes", ttc_review, "import_minutes", "toronto-transit-commission"),
    ("ttc-confirmations", ttc_confirmations, "import_history", "toronto-transit-commission"),
    ("ttc-commission", ttc_commission, "import_history", "toronto-transit-commission"),
    ("ttc-changes", ttc_changes, "import_history", "toronto-transit-commission"),
    ("ttc-direct", ttc_direct, "import_history", "toronto-transit-commission"),
    ("ttc-submissions", ttc_submissions, "import_history", "toronto-transit-commission"),
    ("ttc-schedules", ttc_schedules, "import_history", "toronto-transit-commission"),
    ("ttc-expenditures", ttc_expenditures, "import_history", "toronto-transit-commission"),
    ("ttc-authorizations", ttc_authorizations, "import_history", "toronto-transit-commission"),
    ("tshc", tshc_review, "import_history", "toronto-community-housing"),
    ("tchc-awards", tchc_awards, "import_awards", "toronto-community-housing"),
    ("tchc-history", tchc_awards, "import_legacy", "toronto-community-housing"),
    ("tchc-votes", tchc_votes, "import_votes", "toronto-community-housing"),
    ("tchc-pac", tchc_pac, "import_pac", "toronto-community-housing"),
    ("housing-consulting", tchc_consulting, "import_orders", "toronto-community-housing"),
    ("tpl", tpl_history, "import_history", "toronto-public-library"),
    ("tpl-history", tpl_archives, "import_history", "toronto-public-library"),
    ("tpl-tenders", tpl_archives, "import_tenders", "toronto-public-library"),
    ("tpl-highlights", tpl_highlights, "import_history", "toronto-public-library"),
    ("tpsb", tpsb_review, "import_history", "toronto-police-service"),
    ("tpsb-minutes", tpsb_minutes, "import_history", "toronto-police-service"),
    ("ep", ep_review, "import_results", "exhibition-place"),
    ("ep-history", ep_history, "import_history", "exhibition-place"),
    ("zoo", zoo_history, "import_history", "toronto-zoo"),
    ("zoo-calls", zoo_calls, "import_history", "toronto-zoo"),
    ("ep-consulting", ep_consulting, "import_orders", "exhibition-place"),
    ("zoo-consulting", zoo_consulting, "import_orders", "toronto-zoo"),
    ("waterfront", waterfront_review, "import_history", "waterfront-toronto"),
])
def test_import_reviewed_links_new_bids_and_reports_counts(
    archive, monkeypatch, capsys, collection, module, function, slug
):
    def import_one(conn, root, **kwargs):
        if function == "import_year":
            assert kwargs == {"year": int(collection[5:])}
        else:
            assert not kwargs
        assert root == archive
        buyer = conn.execute("SELECT id FROM buyer WHERE slug=?", (slug,)).fetchone()[0]
        db.upsert_row(conn, AgencyBid(buyer, "123", "A Supplier", source="reviewed"), overwrite=False)
        return {"agency_bid": 1}

    monkeypatch.setattr(module, function, import_one)
    assert cli.main(["import-reviewed", collection]) == 0
    assert json.loads(capsys.readouterr().out) == {"agency_bid": 1}
    with db.connect(config.DB_PATH) as conn:
        assert conn.execute("SELECT supplier_id FROM agency_bid").fetchone()[0] is not None


def test_missing_sources_roll_back_buyer_and_facts(archive, capsys):
    assert cli.main(["import-reviewed", "joint-fuel"]) == 1
    assert "joint-fuel" in capsys.readouterr().err
    with db.connect(config.DB_PATH) as conn:
        for table in ("buyer", "background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_city_only_import_has_no_agency_buyer(archive, monkeypatch, capsys):
    def import_city(conn, root):
        assert root == archive
        assert not conn.execute("SELECT 1 FROM buyer").fetchone()
        return {"bid": 0, "solicitation_link": 0}

    monkeypatch.setattr(highland_creek, "import_highland_creek", import_city)
    assert cli.main(["import-reviewed", "highland-creek"]) == 0
    assert json.loads(capsys.readouterr().out) == {"bid": 0, "solicitation_link": 0}
