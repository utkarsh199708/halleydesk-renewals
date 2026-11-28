"""RR-82: ``app.v2.mock.FEED_PATH`` stays the demo tenant's feed file (main's tests read it),
while ``load_feed`` reads the active tenant's own feed. Synthetic data only."""

from __future__ import annotations

import json

from app.config import ROOT
from app.tenancy import tenant_scope
from app.v2 import mock


def test_feed_path_names_the_demo_feed() -> None:
    assert mock.FEED_PATH == ROOT / "app" / "data" / "v2_renewals_due.json"
    with tenant_scope("demo"):
        demo_ids = [item["renewal_id"] for item in mock.load_feed()]
    file_ids = [item["renewal_id"] for item in json.loads(mock.FEED_PATH.read_text(encoding="utf-8"))["items"]]
    assert demo_ids == file_ids


def test_load_feed_stays_tenant_scoped_and_ignores_feed_path() -> None:
    with tenant_scope("orchid-mobility"):
        orchid_ids = {item["renewal_id"] for item in mock.load_feed()}
    with tenant_scope("cedar-auto"):
        cedar_ids = {item["renewal_id"] for item in mock.load_feed()}
    assert orchid_ids and all(i.startswith("ORC-") for i in orchid_ids)
    assert cedar_ids and orchid_ids.isdisjoint(cedar_ids)
