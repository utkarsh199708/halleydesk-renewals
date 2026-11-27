"""RR-24: the phone notices a demo reset on its next one-second poll, not up to ten seconds later.

A reset empties every table and builds the demo again, so the message ids start over and an
incremental poll (``?after=<last id>``) can see nothing new while the phone still shows the old
chat. The messages endpoint therefore says which reset the data comes from (``X-Demo-Reset``),
and the phone compares it on every poll.
"""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

from app import audit, clock

PHONE_JS = Path(__file__).resolve().parents[1] / "web" / "js" / "phone.js"
API_JS = Path(__file__).resolve().parents[1] / "web" / "js" / "api.js"
HEADER = "X-Demo-Reset"


def _record_reset(conn, at) -> None:
    """What a reset leaves behind: an emptied audit log whose last row is ``demo_reset``."""
    conn.execute("DELETE FROM audit_log")
    audit.record(conn, None, "system", "demo_reset", {"renewals": 1}, at=at)
    conn.commit()


def test_messages_carry_the_reset_fingerprint(client, conn, make_renewal) -> None:
    renewal = make_renewal()
    _record_reset(conn, clock.now())
    response = client.get(f"/api/sim/conversations/{renewal['id']}/messages", params={"after": 5})
    assert response.status_code == 200
    assert response.headers.get(HEADER)


def test_the_fingerprint_changes_with_every_reset(client, conn, make_renewal) -> None:
    renewal = make_renewal()
    url = f"/api/sim/conversations/{renewal['id']}/messages"
    _record_reset(conn, clock.now())
    first = client.get(url).headers.get(HEADER)
    assert first and client.get(url).headers.get(HEADER) == first  # steady between resets
    # The audit log is emptied by a reset, so the new row can get the same id: the mark must still change.
    _record_reset(conn, clock.now() + timedelta(seconds=7))
    second = client.get(url).headers.get(HEADER)
    assert second and second != first


def test_the_phone_checks_the_fingerprint_on_every_poll() -> None:
    js = PHONE_JS.read_text(encoding="utf-8")
    api = API_JS.read_text(encoding="utf-8")
    assert HEADER in js, "phone.js must read the reset fingerprint"
    assert re.search(r"export\s+(async\s+)?function\s+getJSONWithHeaders", api)
    # The incremental poll itself carries the fingerprint, so a reset is seen on the next tick.
    fetch_new = js[js.index("async function fetchNew"):js.index("async function reloadAfterReset")]
    assert "getJSONWithHeaders" in fetch_new and HEADER in js
    assert "reloadAfterReset" in fetch_new
    # The every-tenth-poll full re-read is no longer the only reset detector.
    assert "state.resetMark" in fetch_new


def test_two_resets_in_the_same_second_still_differ(client, conn, make_renewal, monkeypatch) -> None:
    from app import seed

    renewal = make_renewal()
    url = f"/api/sim/conversations/{renewal['id']}/messages"
    moment = clock.now()
    _record_reset(conn, moment)
    first = client.get(url).headers.get(HEADER)
    monkeypatch.setattr(seed, "_builds", seed.builds() + 1)  # what one more reset in this process does
    _record_reset(conn, moment)  # same id, same second
    assert client.get(url).headers.get(HEADER) != first
