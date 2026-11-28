"""RR-118/121/122/126: console and phone UI bugs, tested by behaviour. No key, no network.

The browser tests drive real Chromium through the pre-installed Playwright (Node) against a demo
server on a free 127.0.0.1 port with a temporary database; they skip when Node, Playwright or a
browser is missing. The clock test runs the real `nextOffset` in Node.
"""
import json
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONSOLE = (ROOT / "web/js/console.js").read_text(encoding="utf-8")
NODE = shutil.which("node")


def _fn(text, name):
    start = re.search(rf"^(export )?function {name}\(", text, re.M).start()
    depth = 0
    for pos in range(text.index("{", start), len(text)):
        depth += {"{": 1, "}": -1}.get(text[pos], 0)
        if depth == 0:
            return text[start:pos + 1].replace("export ", "", 1)
    raise AssertionError(name)


# ---- RR-121: the offset must not move with slow or truncated polls -----------------------

def test_rr121_offset_stable_with_slow_polls_and_whole_second_server_clock():
    if not NODE:
        pytest.skip("node is not installed")
    rng = random.Random(7)
    polls = []
    clock = 1_000_000
    for _ in range(30):
        clock += 2000
        latency = rng.randint(1200, 1800) if rng.random() < 0.6 else rng.randint(20, 80)
        polls.append((clock, latency))
    script = _fn(CONSOLE, "nextOffset") + f"""
const trueOffset = 1234, polls = {json.dumps(polls)};
let prev = null, out = [];
for (const [start, latency] of polls) {{
  const generated = start + latency / 2;                      // the server stamps mid-request
  const serverNow = Math.floor((generated + trueOffset) / 1000) * 1000;
  const receivedAt = start + latency;                        // taken after the responses
  prev = nextOffset(prev, serverNow, receivedAt);
  out.push(prev);
}}
process.stdout.write(JSON.stringify({{out, trueOffset}}));
"""
    result = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True,
                                       timeout=60, check=True).stdout)
    offsets = result["out"]
    assert all(b >= a for a, b in zip(offsets, offsets[1:])), "the offset must never step back"
    assert max(offsets) <= result["trueOffset"], "an estimate may not run ahead of the real offset"
    # slow polls under-estimate and the server clock is truncated: after a few polls the offset has
    # settled within one second of its final value (no +2 s / -2 s pairs)
    assert offsets[-1] - offsets[6] < 1000


def test_rr121_tick_rebuilds_only_when_the_second_changes():
    body = _fn(CONSOLE, "tickClock")
    assert "dataset.shown" in body and body.index("dataset.shown ===") < body.index("placeDetail()")


# ---- browser behaviour --------------------------------------------------------------------

def _free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _api(url, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url + path, data=data, headers={"content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read())


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    folder = tmp_path_factory.mktemp("rr-ui-bugs")
    port = _free_port()
    env = {k: v for k, v in os.environ.items() if not k.startswith("RENEWALS_") and k != "ANTHROPIC_API_KEY"}
    env.update({"RENEWALS_DB_PATH": str(folder / "var" / "renewals.db"), "RENEWALS_BIND_HOST": "127.0.0.1",
                "RENEWALS_PORT": str(port), "RENEWALS_LLM": "simulated"})
    log = open(folder / "server.log", "wb")
    proc = subprocess.Popen([sys.executable, "-m", "app"], cwd=str(ROOT), env=env, stdout=log,
                            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 90
        while True:
            try:
                urllib.request.urlopen(url + "/healthz", timeout=3)
                break
            except (urllib.error.URLError, OSError):
                if proc.poll() is not None or time.monotonic() > deadline:
                    pytest.fail("the app did not start")
                time.sleep(0.25)
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()


def _browser(script, url, args=None):
    if not NODE:
        pytest.skip("node is not installed")
    probe = subprocess.run([NODE, "-e", "require('playwright')"], capture_output=True, text=True)
    if probe.returncode != 0:
        pytest.skip("playwright is not available for node")
    head = "const {chromium}=require('playwright');const BASE=%s;const ARGS=%s;" % (json.dumps(url), json.dumps(args or {}))
    wrapped = head + "(async()=>{const b=await chromium.launch();try{" + script + "}finally{await b.close()}})()" \
        ".then(r=>process.stdout.write(JSON.stringify(r))).catch(e=>{console.error(e);process.exit(1)});"
    done = subprocess.run([NODE, "-e", wrapped], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def test_rr126_enter_while_reply_pending_shows_a_cue_and_keeps_the_text(server):
    result = _browser("""
      const page = await b.newPage();
      await page.route('**/api/sim/conversations/*/inbound', async (route) => {
        await new Promise((r) => setTimeout(r, 2500)); await route.continue(); });
      await page.goto(BASE + '/phone');
      await page.waitForSelector('#composer-input');
      await page.waitForFunction(() => !document.querySelector('.composer-send').disabled);
      await page.fill('#composer-input', 'first question');
      await page.press('#composer-input', 'Enter');
      await page.waitForSelector('.msg-pending');
      await page.fill('#composer-input', 'second question');
      await page.press('#composer-input', 'Enter');
      await page.waitForTimeout(300);
      return { notice: await page.textContent('#notice'), noticeHidden: await page.$eval('#notice', n => n.hidden),
               kept: await page.inputValue('#composer-input') };
    """, server)
    assert result["noticeHidden"] is False and "still arriving" in result["notice"]
    assert result["kept"] == "second question"


def test_rr118_and_rr122_take_over_in_queue_and_detail(server):
    _api(server, "/api/sim/conversations/1/inbound", {"kind": "text", "text": "Please talk to a person"})
    _api(server, "/api/sim/conversations/14/inbound", {"kind": "text", "text": "Please talk to a person"})
    result = _browser("""
      const page = await b.newPage({ viewport: { width: 1400, height: 1000 } });
      await page.goto(BASE + '/console');
      const row = (id) => page.locator(`#needs-person tr[data-id="${id}"]`);
      await row(1).waitFor();
      const before = await row(1).innerText();
      await row(1).getByRole('button', { name: 'Take over' }).click();
      await page.waitForFunction(() => /A team member/.test(
        document.querySelector('#needs-person tr[data-id="1"]').innerText), null, { timeout: 8000 });
      const queueAfter = await row(1).innerText();
      const queueButtons = await row(1).getByRole('button', { name: 'Take over' }).count();
      // detail panel of a handed-off owner nobody has taken over yet
      await row(14).getByRole('button', { name: 'Open' }).evaluate((e) => e.click());
      await page.waitForSelector('.detail-actions button');
      const detailTake = await page.locator('.detail-actions').getByRole('button', { name: 'Take over' }).count();
      await page.locator('.detail-actions').getByRole('button', { name: 'Take over' }).evaluate((e) => e.click());
      await page.waitForFunction(() => !document.querySelector('.detail-actions button'), null, { timeout: 8000 });
      return { before, queueAfter, queueButtons, detailTake };
    """, server)
    assert "Waiting for a person" in result["before"]
    assert "A team member" in result["queueAfter"] and result["queueButtons"] == 0
    assert result["detailTake"] == 1


def test_rr122_refusal_sits_under_the_send_reminder_button(server):
    _api(server, "/api/sim/conversations/2/inbound", {"kind": "text", "text": "STOP"})
    result = _browser("""
      const page = await b.newPage({ viewport: { width: 1400, height: 1000 } });
      await page.goto(BASE + '/console');
      await page.waitForSelector('#book tbody tr[data-id="2"], #book tr[data-id="2"]');
      await page.locator('#book tr[data-id="2"] strong').evaluate((e) => e.click());
      await page.waitForSelector('.detail-body');
      const send = page.getByRole('button', { name: 'Send reminder' }).last();
      await send.waitFor();
      await send.evaluate((e) => e.click());
      const note = page.locator('.remind-note');
      await note.waitFor();
      const s = await send.boundingBox(), n = await note.boundingBox();
      return { text: await note.innerText(), gap: n.y - (s.y + s.height) };
    """, server)
    assert "Opted out" in result["text"]
    assert 0 <= result["gap"] < 120
