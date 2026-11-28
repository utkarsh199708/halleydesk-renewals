"""RR-82: review worksheets stay in their own tenant's folder.

The same week, seed and size drawn by two tenants must not collide, and a refusal never names
another tenant's file. The demo tenant keeps the configured folder as it is (RR-78). Synthetic data only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app import db
from app.review import sampling
from app.tenancy import tenant_scope

BODY = {"seed": "rr82-gate", "week": "2026-W47", "size": 3}


@pytest.fixture
def review_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "reviews"
    monkeypatch.setenv("RENEWALS_REVIEW_DIR", str(target))
    for tenant in ("demo", "orchid-mobility", "cedar-auto"):  # the review routes open each book read-only
        with tenant_scope(tenant):
            db.connect().close()
    return target


def _post(client: Any, tenant: str | None) -> Any:
    headers = {"X-Tenant-ID": tenant} if tenant else {}
    return client.post("/api/review/worksheets", json=BODY, headers=headers)


def test_two_tenants_with_the_same_seed_week_and_size_both_get_their_worksheet(client: Any, review_root: Path) -> None:
    orchid = _post(client, "orchid-mobility")
    demo = _post(client, None)
    cedar = _post(client, "cedar-auto")
    assert [orchid.status_code, demo.status_code, cedar.status_code] == [201, 201, 201]
    assert orchid.json()["file"] == demo.json()["file"] == cedar.json()["file"]

    name = orchid.json()["file"]
    assert (review_root / name).is_file()  # demo keeps the configured folder itself
    assert (review_root / "orchid-mobility" / name).is_file()
    assert (review_root / "cedar-auto" / name).is_file()
    assert (review_root / "cedar-auto" / name).with_suffix(".json").is_file()


def test_a_repeat_in_the_same_tenant_is_still_refused_and_kept(client: Any, review_root: Path) -> None:
    assert _post(client, "orchid-mobility").status_code == 201
    again = _post(client, "orchid-mobility")
    assert again.status_code == 409
    assert "cedar-auto" not in again.text
    assert _post(client, "cedar-auto").status_code == 201


def test_review_dir_is_per_tenant_and_unchanged_for_demo(review_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert sampling.review_dir() == review_root
    with tenant_scope("orchid-mobility"):
        assert sampling.review_dir() == review_root / "orchid-mobility"
    monkeypatch.setenv("RENEWALS_TENANT_ID", "cedar-auto")  # a pinned deployment sharing the folder
    assert sampling.review_dir() == review_root / "cedar-auto"


def test_the_default_folder_is_per_tenant_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RENEWALS_REVIEW_DIR", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    demo = sampling.review_dir()
    assert demo == tmp_path / "xdg" / "ria-renewals" / "review-worksheets"
    with tenant_scope("cedar-auto"):
        assert sampling.review_dir() == demo / "cedar-auto"
