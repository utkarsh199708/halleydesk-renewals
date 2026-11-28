// The operations console (/console): PRD section 6, FR-39 to FR-47, FR-53, FR-57 to FR-60.
//
// * Polls GET /api/console/summary (header, the live strip, funnel, TAT, needs a person,
//   dealers, insurer mix) and GET /api/console/renewals (the book) every two seconds, and
//   the Integration or Audit data while that tab is open. Calls markReady() after the
//   first full render.
// * The pinned "This renewal" strip ticks every second from the reminder, using the
//   server's clock (the summary's `now`), until the policy is issued.
// * The renewal detail panel lives in /js/console-detail.js.
//
// Every piece of text from the server is written with textContent. Nothing here builds
// HTML from a string. Insurers are plain text badges.

import { getJSON, postJSON, poll, markReady } from "/js/api.js";
import {
  STATE_LABELS,
  button,
  closeDetail,
  detailId,
  errorText,
  formatClock,
  formatDays,
  formatDuration,
  formatShare,
  formatTime,
  initDetail,
  insurerBadge,
  jsonBlock,
  make,
  openDetail,
  refreshDetail,
  resetDetail,
  stateBadge,
} from "/js/console-detail.js";

const POLL_MS = 2000;
const NO_REMINDER = "Send a reminder to start the clock.";
const BOOK_SOURCE = "Source: v2.0 adapter (mock file)";
const MOCK_LABEL = "Mock v2.0 adapter. No real system called.";
const PROPOSED = "Proposed, not in this demo";
const BASELINE_LABEL = "entered by you, not measured";
const SAMPLE_HISTORY = "sample history";
const DEALER_SORTS = [
  ["dealer_name", "Dealer"], ["due", "Due"], ["sent", "Sent"], ["issued", "Issued"],
  ["completion_rate", "Completion"], ["median_engaged_seconds", "Median engaged TAT"],
  ["open_handoffs", "Handoffs"], ["opt_outs", "Opt-outs"],
];
// Modes shown exactly as the server words them; the others start with a capital letter.
const LOWERCASE_MODES = new Set(["prices", "issuance"]);
const MODE_FALLBACK = {
  prices: "sample rate card (stand-in for v2.0)",
  issuance: "simulated (stand-in for v2.0)",
};

const el = {
  partner: document.getElementById("partner-name"),
  modes: document.getElementById("hdr-modes"),
  dealer: document.getElementById("dealer-filter"),
  reset: document.getElementById("reset-demo"),
  notice: document.getElementById("notice"),
  stripWho: document.getElementById("strip-who"),
  stripOpen: document.getElementById("strip-open"),
  stripMarks: document.getElementById("strip-marks"),
  stripClock: document.getElementById("strip-clock"),
  strip: document.getElementById("this-renewal"),
  funnelRows: document.getElementById("funnel-rows"),
  engagedMedian: document.getElementById("tat-engaged-median"),
  engagedSub: document.getElementById("tat-engaged-sub"),
  renewalTat: document.getElementById("tat-renewal"),
  completion: document.getElementById("tat-completion"),
  beforeExpiry: document.getElementById("tat-before-expiry"),
  baselineValue: document.getElementById("baseline-value"),
  baselineLabel: document.getElementById("baseline-label"),
  bookSource: document.getElementById("book-source"),
  baselineForm: document.getElementById("baseline-form"),
  baselineInput: document.getElementById("baseline-input"),
  baselineError: document.getElementById("baseline-error"),
  stages: document.getElementById("tat-stages"),
  needsList: document.getElementById("needs-list"),
  needsCount: document.getElementById("needs-count"),
  bookRows: document.getElementById("book-rows"),
  bookCount: document.getElementById("book-count"),
  stateFilter: document.getElementById("state-filter"),
  dealerHead: document.getElementById("dealer-head"),
  dealerRows: document.getElementById("dealer-rows"),
  mixRows: document.getElementById("mix-rows"),
  mixStayed: document.getElementById("mix-stayed"),
  costNote: document.getElementById("cost-note"),
  costTiles: document.getElementById("cost-tiles"),
  costSplit: document.getElementById("cost-split"),
  costRenewalRows: document.getElementById("cost-renewal-rows"),
  costDayRows: document.getElementById("cost-day-rows"),
  integrationLabel: document.getElementById("integration-label"),
  integrationCalls: document.getElementById("integration-calls"),
  integrationIn: document.getElementById("integration-in"),
  integrationOut: document.getElementById("integration-out"),
  integrationPilot: document.getElementById("integration-pilot"),
  pilotNotice: document.querySelector("#pilot-notice strong"),
  pilotDefinitions: document.getElementById("pilot-definitions"),
  pilotWeek: document.getElementById("pilot-report-week"),
  pilotAssignment: document.getElementById("pilot-assignment"),
  pilotRows: document.getElementById("pilot-group-rows"),
  pilotSource: document.getElementById("pilot-report-source"),
  auditRows: document.getElementById("audit-rows"),
  auditCount: document.getElementById("audit-count"),
  tabs: Array.from(document.querySelectorAll(".tab")),
};

const state = {
  dealer: "",
  stateFilter: "",
  dealerSort: { sort: "dealer_name", order: "asc" },
  dealers: [],
  tab: "tab-renewals",
  drawn: new Map(),       // section -> JSON of the data last drawn, to skip unchanged redraws
  rowNotes: new Map(),    // renewal id -> {text, kind}: the answer to the last Send reminder
  names: new Map(),       // renewal id -> owner name, for the audit tab
  openJson: new Set(),    // keys of the JSON boxes opened on the Integration tab
  live: null,             // the summary's live block
  serverOffsetMs: 0,      // server clock minus this browser's clock
  offsetSet: false,       // true once the first server-clock estimate is taken (RR-121)
  resetting: false,
  noticeFromPoll: false,
  noticeTimer: null,
  ready: false,
  running: null,          // the refresh in progress, so two never overlap
  again: false,
};

// ---- small helpers --------------------------------------------------------------

/** True when `value` differs from what `name` last drew (and remembers it). */
function changed(name, value) {
  const key = JSON.stringify(value);
  if (state.drawn.get(name) === key) {
    return false;
  }
  state.drawn.set(name, key);
  return true;
}

/** Show a line under the header. A problem with polling stays until a poll works again. */
function showNotice(text, kind = "info", fromPoll = false) {
  window.clearTimeout(state.noticeTimer);
  el.notice.textContent = text;
  el.notice.className = `con-notice is-${kind}`;
  el.notice.hidden = false;
  state.noticeFromPoll = fromPoll;
  if (!fromPoll && kind !== "danger") {
    state.noticeTimer = window.setTimeout(hideNotice, 5000);
  }
}

function hideNotice() {
  el.notice.hidden = true;
  el.notice.textContent = "";
  state.noticeFromPoll = false;
}

/** After a poll that worked: clear a polling problem, keep any other notice. */
function clearNotice() {
  if (state.noticeFromPoll) {
    hideNotice();
  }
}

function cell(text, className = "") {
  return make("td", className, text);
}

function emptyRow(columns, text) {
  const row = make("tr");
  const td = make("td", "muted", text);
  td.colSpan = columns;
  row.append(td);
  return row;
}

function bar(fraction, className = "bar") {
  const track = make("span", `${className}-track`);
  const fill = make("span", `${className}-fill`);
  const share = Number.isFinite(fraction) ? Math.max(0, Math.min(1, fraction)) : 0;
  fill.style.width = `${(share * 100).toFixed(1)}%`;
  track.append(fill);
  return track;
}

// ---- header -----------------------------------------------------------------------

function drawHeader(header) {
  if (!changed("header", header)) {
    return;
  }
  if (header.partner) {
    el.partner.textContent = header.partner;
  }
  const rows = Array.isArray(header.mode_rows) ? header.mode_rows : [];
  const modes = header.modes || {};
  el.modes.replaceChildren();
  for (const row of rows) {
    let text = row.text || "";
    if (LOWERCASE_MODES.has(row.key)) {
      text = modes[row.key] || MODE_FALLBACK[row.key] || text;
    }
    const item = make("li", "mode");
    item.dataset.mode = row.key;
    if (row.key === "assistant") {
      const status = header.assistant_status || {};
      const kind = status.last === "fallback" ? " is-warn" : status.mode === "simulated" ? " is-sim" : "";
      item.className += kind;
    }
    item.append(make("span", "mode-label", `${row.label}:`), document.createTextNode(" "), make("span", "mode-text", text));
    el.modes.append(item);
  }
}

function fillDealers(dealers) {
  const list = (dealers || []).map((item) => [item.dealer_code, item.dealer_name]);
  if (!changed("dealer-options", list)) {
    return;
  }
  const keep = state.dealer;
  el.dealer.replaceChildren(make("option", "", "All dealers"));
  el.dealer.firstChild.value = "";
  for (const [code, name] of list) {
    const option = make("option", "", name || code);
    option.value = code;
    el.dealer.append(option);
  }
  el.dealer.value = list.some(([code]) => code === keep) ? keep : "";
}

function fillStates() {
  for (const [key, label] of Object.entries(STATE_LABELS)) {
    const option = make("option", "", label);
    option.value = key;
    el.stateFilter.append(option);
  }
}

// ---- the "This renewal" strip ------------------------------------------------------

/**
 * The server's `now` has whole-second resolution, so a fresh estimate each poll wanders by up to a
 * second and makes the visible stopwatch skip or stall (RR-121). Keep the first estimate and only
 * only ever raise it (slow polls under-estimate), and start over if the clocks moved apart by 5 s.
 */
function nextOffset(previous, serverNow, receivedAt) {
  const estimate = serverNow - receivedAt;
  if (previous === null || previous === undefined || Math.abs(estimate - previous) > 5000) {
    return estimate;
  }
  // `serverNow` is truncated and `receivedAt` is taken after the response, so every estimate is at
  // or below the true offset and a slow poll only makes it lower: the largest one seen is the closest.
  return Math.max(previous, estimate);
}

function drawStrip(live, receivedAt) {
  state.live = live && live.active ? live : null;
  const serverNow = Date.parse((live && live.now) || "");
  if (Number.isFinite(serverNow)) {
    state.serverOffsetMs = nextOffset(state.offsetSet ? state.serverOffsetMs : null, serverNow, receivedAt);
    state.offsetSet = true;
  }
  const shape = state.live
    ? [live.renewal_id, live.owner_name, live.vehicle, live.registration, live.state, live.marks, live.issued,
       live.reminder_to_policy_seconds, live.reply_to_policy_seconds]
    : null;
  if (changed("strip", shape)) {
    el.strip.classList.toggle("is-live", Boolean(state.live));
    el.strip.classList.toggle("is-done", Boolean(state.live && state.live.issued));
    el.stripMarks.replaceChildren();
    const marks = state.live ? live.marks : [
      "Reminder sent", "First reply", "Quotes shown", "Insurer chosen", "Payment confirmed", "Policy issued",
    ].map((label, index) => ({ name: `T${index}`, label, reached: false }));
    for (const mark of marks) {
      const item = make("li", "strip-mark" + (mark.reached ? " is-reached" : ""));
      item.dataset.mark = mark.name;
      item.append(make("span", "strip-mark-dot", mark.reached ? "✓" : ""), make("span", "strip-mark-label", mark.label));
      item.append(make("span", "strip-mark-at", mark.reached ? formatClock(mark.at) : "-"));
      el.stripMarks.append(item);
    }
    if (state.live) {
      el.stripWho.replaceChildren(
        make("strong", "", live.owner_name),
        document.createTextNode(` · ${[live.vehicle, live.registration].filter(Boolean).join(" · ")} `),
        stateBadge(live.state),
      );
      el.stripOpen.hidden = false;
      el.stripOpen.dataset.id = String(live.renewal_id);
    } else {
      el.stripWho.replaceChildren();
      el.stripOpen.hidden = true;
    }
  }
  tickClock();
  placeDetail();
}

/** Redraw the strip's clock line: ticking until the policy, then the two final times. */
function tickClock() {
  const live = state.live;
  if (!live) {
    if (el.stripClock.textContent !== NO_REMINDER) {
      el.stripClock.replaceChildren(document.createTextNode(NO_REMINDER));
    }
    return;
  }
  if (live.issued) {
    const key = `done:${live.reminder_to_policy_seconds}:${live.reply_to_policy_seconds}`;
    if (el.stripClock.dataset.key !== key) {
      el.stripClock.dataset.key = key;
      el.stripClock.replaceChildren(
        make("div", "strip-total", `Reminder to policy: ${formatDuration(live.reminder_to_policy_seconds)}`),
        make("div", "strip-total", `First reply to policy: ${formatDuration(live.reply_to_policy_seconds)}`),
      );
    }
    return;
  }
  const started = Date.parse(live.started_at || "");
  if (!Number.isFinite(started)) {
    return;
  }
  const seconds = (Date.now() + state.serverOffsetMs - started) / 1000;
  const shown = formatDuration(seconds);
  if (el.stripClock.dataset.key === "ticking" && el.stripClock.dataset.shown === shown) {
    return;  // same second: no rebuild, no layout read
  }
  el.stripClock.dataset.key = "ticking";
  el.stripClock.dataset.shown = shown;
  el.stripClock.replaceChildren(
    make("span", "strip-tick", shown),
    document.createTextNode(" since the reminder. The clock stops when the policy is issued."),
  );
  // If the strip ever changes height, keep the detail panel just under it (RR-24).
  placeDetail();
}

/** Keep the detail panel just under the pinned strip, so the clock stays in view. */
function placeDetail() {
  const bottom = Math.max(0, Math.round(el.strip.getBoundingClientRect().bottom));
  document.documentElement.style.setProperty("--detail-top", `${bottom}px`);
}

// ---- funnel and TAT ----------------------------------------------------------------

function drawFunnel(funnel) {
  if (!changed("funnel", funnel)) {
    return;
  }
  const stages = (funnel && funnel.stages) || [];
  const top = Math.max(1, ...stages.map((stage) => stage.count || 0));
  el.funnelRows.replaceChildren();
  for (const stage of stages) {
    const item = make("li", "funnel-row");
    item.dataset.stage = stage.key;
    const rate = stage.rate_from_previous === null || stage.rate_from_previous === undefined
      ? "start"
      : `${formatShare(stage.rate_from_previous)} of previous`;
    item.append(
      make("span", "funnel-label", stage.label),
      bar((stage.count || 0) / top),
      make("span", "funnel-count", String(stage.count)),
      make("span", "funnel-rate muted", rate),
    );
    el.funnelRows.append(item);
  }
}

function drawTat(tat) {
  if (!changed("tat", tat)) {
    return;
  }
  const engaged = tat.engaged || {};
  const renewal = tat.renewal || {};
  if (engaged.count) {
    el.engagedMedian.textContent = `${formatDuration(engaged.median)} median`;
    el.engagedSub.textContent = `90th percentile ${formatDuration(engaged.p90)} · ${engaged.count} issued renewals`;
  } else {
    el.engagedMedian.textContent = "-";
    el.engagedSub.textContent = "No issued renewals yet.";
  }
  el.renewalTat.textContent = renewal.count
    ? `${formatDays(renewal.median_days)} median · ${formatDays(renewal.p90_days)} at the 90th percentile`
    : "-";
  el.completion.textContent = tat.completion_rate === null || tat.completion_rate === undefined
    ? "-"
    : `${formatShare(tat.completion_rate)} (${tat.issued} of ${tat.reminded})`;
  el.beforeExpiry.textContent = tat.renewed_before_expiry === null || tat.renewed_before_expiry === undefined
    ? "-"
    : `${formatShare(tat.renewed_before_expiry)} (${tat.renewed_before_expiry_count} of ${tat.issued})`;

  const baseline = tat.baseline || {};
  el.baselineLabel.textContent = baseline.label || BASELINE_LABEL;
  el.baselineValue.textContent = baseline.text || "Not entered yet";
  el.baselineValue.classList.toggle("is-empty", !baseline.text);

  const stages = tat.stages || [];
  const top = Math.max(1, ...stages.map((stage) => stage.median || 0));
  el.stages.replaceChildren();
  for (const stage of stages) {
    const item = make("li", "stage-row");
    item.dataset.stage = stage.key;
    item.append(
      make("span", "stage-label", stage.label),
      bar((stage.median || 0) / top, "stagebar"),
      make("span", "stage-value", stage.count ? formatDuration(stage.median) : "-"),
    );
    el.stages.append(item);
  }
}

async function saveBaseline(event) {
  event.preventDefault();
  const text = el.baselineInput.value.trim();
  el.baselineError.hidden = true;
  try {
    const result = await postJSON("/api/console/baseline", { text });
    el.baselineValue.textContent = (result && result.text) || "Not entered yet";
    el.baselineValue.classList.toggle("is-empty", !(result && result.text));
    el.baselineInput.value = "";
    state.drawn.delete("tat");
  } catch (error) {
    el.baselineError.textContent = errorText(error);
    el.baselineError.hidden = false;
  }
}

// ---- needs a person ------------------------------------------------------------------

function drawNeeds(rows) {
  const list = rows || [];
  // The wait moves every poll; redraw only when the list itself changes, and update waits in place.
  const shape = list.map((row) => [row.renewal_id, row.reason, row.handled_by, row.since, row.summary, row.taken_over]);
  if (changed("needs", shape)) {
    el.needsList.replaceChildren();
    el.needsCount.textContent = list.length ? `${list.length} open` : "";
    if (!list.length) {
      el.needsList.append(make("p", "muted", "No conversation needs a person right now."));
    }
    const table = make("table", "table");
    if (list.length) {
      const head = make("tr");
      for (const label of ["Owner", "Reason", "Waiting", "With", ""]) {
        head.append(make("th", "", label));
      }
      const thead = make("thead");
      thead.append(head);
      const tbody = make("tbody");
      for (const row of list) {
        const tr = make("tr");
        tr.dataset.id = String(row.renewal_id);
        const who = make("td");
        who.append(make("strong", "", row.owner_name), make("div", "muted", row.dealer_code || ""));
        const reason = make("td");
        reason.append(make("div", "", row.reason));
        if (row.summary) {
          reason.append(make("div", "needs-summary muted", row.summary));
        }
        const actions = make("td", "nowrap");
        const open = button("Open");
        open.addEventListener("click", () => openDetail(row.renewal_id));
        if (!row.taken_over) {
          // Nobody from the team has acted yet: offer the takeover here.
          const take = button("Take over", "btn btn-primary btn-small");
          take.addEventListener("click", () => takeOver(row.renewal_id));
          actions.append(take, document.createTextNode(" "));
        }
        actions.append(open);
        tr.append(
          who,
          reason,
          make("td", "needs-wait nowrap", formatDuration(row.wait_seconds)),
          cell(row.taken_over ? "A team member" : "Waiting for a person"),
          actions,
        );
        tbody.append(tr);
      }
      table.append(thead, tbody);
      el.needsList.append(table);
    }
  } else {
    for (const row of list) {
      const node = el.needsList.querySelector(`tr[data-id="${row.renewal_id}"] .needs-wait`);
      if (node) {
        node.textContent = formatDuration(row.wait_seconds);
      }
    }
  }
}

async function takeOver(renewalId) {
  try {
    await postJSON(`/api/console/conversations/${renewalId}/takeover`, {});
    await openDetail(renewalId);
  } catch (error) {
    showNotice(errorText(error), "danger");
  }
  refreshSoon();
}

// ---- the renewal book ------------------------------------------------------------------

function drawBook(book) {
  const allRows = (book && book.rows) || [];
  for (const row of allRows) {
    state.names.set(row.id, row.owner_name);
  }
  // The state filter is applied here so the bulk table (console-tools.js) can show the whole
  // dealer-filtered book while the book panel shows one state, all from a single /renewals fetch.
  const rows = allRows.filter((row) => !state.stateFilter || row.state === state.stateFilter);
  if (!changed("book", [rows, [...state.rowNotes]])) {
    return;
  }
  el.bookSource.textContent = book && book.source ? `Source: ${book.source}` : BOOK_SOURCE;
  el.bookCount.textContent = `${rows.length} ${rows.length === 1 ? "renewal" : "renewals"}`;
  const body = document.createDocumentFragment();
  if (!rows.length) {
    body.append(emptyRow(8, "No renewal matches these filters."));
  }
  for (const row of rows) {
    const tr = make("tr", "book-row" + (detailId() === row.id ? " is-open" : ""));
    tr.dataset.id = String(row.id);
    tr.tabIndex = 0;
    tr.addEventListener("click", (event) => {
      if (!event.target.closest("button")) {
        openDetail(row.id);
      }
    });
    tr.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && event.target === tr) {
        openDetail(row.id);
      }
    });

    const owner = make("td");
    owner.append(make("strong", "", row.owner_name));
    if (row.is_sample_history) {
      owner.append(document.createTextNode(" "), make("span", "sim-label", SAMPLE_HISTORY));
    }
    // The masked mobile sits under the name, so the table fits the split view at 1280 px.
    owner.append(make("div", "muted mono nowrap book-mobile", row.mobile));
    const vehicle = make("td");
    vehicle.append(make("div", "", row.vehicle), make("div", "muted mono", row.registration));
    const dealer = make("td");
    dealer.append(make("div", "", row.dealer_name));
    if (row.luxury) {
      dealer.append(make("span", "badge", "Luxury"));
    }
    const expiry = make("td", "nowrap");
    const days = Number(row.days_left);
    expiry.append(
      make("div", "", formatTime(row.expiry_date)),
      make("div", "muted", days < 0 ? `ended ${-days} days ago` : days === 0 ? "ends today" : `in ${days} days`),
    );
    const stateCell = make("td");
    stateCell.append(stateBadge(row.state));
    if (row.handled_by === "operator") {
      stateCell.append(make("div", "muted", "with a person"));
    }
    const consent = make("td", "", row.consent && row.consent.opted_in ? "Yes" : "No");
    if (row.consent && row.consent.opted_out_at) {
      consent.textContent = "Opted out";
    }
    const contact = make("td", row.contactable ? "" : "muted", row.contactable ? "Can be contacted" : row.reason || "-");

    const actions = make("td", "nowrap");
    const send = button("Send reminder");
    send.addEventListener("click", () => sendReminder(row.id, send));
    actions.append(send);
    const note = state.rowNotes.get(row.id);
    if (note) {
      actions.append(make("div", `row-note is-${note.kind}`, note.text));
    }
    tr.append(owner, vehicle, dealer, expiry, stateCell, consent, contact, actions);
    body.append(tr);
  }
  el.bookRows.replaceChildren(body);
}

async function sendReminder(renewalId, control) {
  control.disabled = true;
  try {
    const result = await postJSON(`/api/console/renewals/${renewalId}/remind`, {});
    if (result && result.sent) {
      state.rowNotes.set(renewalId, { text: `Sent (reminder ${result.step})`, kind: "ok" });
    } else {
      const reason = result && result.reason;
      state.rowNotes.set(renewalId, { text: reason ? `Refused: ${reason}` : "Refused", kind: "danger" });
    }
  } catch (error) {
    state.rowNotes.set(renewalId, { text: errorText(error), kind: "danger" });
  }
  control.disabled = false;
  state.drawn.delete("book");
  refreshSoon();
}

// ---- dealers and insurer mix (P1) --------------------------------------------------------

/** Compare two dealer cell values; empty values go last in either direction, mixed types sort by type tag. */
function compareDealerCells(a, b, order) {
  const missingA = a === null || a === undefined;
  const missingB = b === null || b === undefined;
  if (missingA || missingB) return missingA && missingB ? 0 : missingA ? 1 : -1;
  const sign = order === "desc" ? -1 : 1;
  if (typeof a === "string" && typeof b === "string") {
    const left = a.toLowerCase();
    const right = b.toLowerCase();
    return sign * (left < right ? -1 : left > right ? 1 : 0);
  }
  if (typeof a !== typeof b) return sign * (typeof a < typeof b ? -1 : 1);
  return sign * (a < b ? -1 : a > b ? 1 : 0);
}

function sortedDealers(dealers) {
  const { sort, order } = state.dealerSort;
  return [...(dealers || [])].sort((x, y) => compareDealerCells(x[sort], y[sort], order));
}

let dealerHeadKey = "";

function dealerSortButton(key, label) {
  const th = make("th");
  const button = make("button", "sort-btn", label);
  button.type = "button";
  if (state.dealerSort.sort === key) {
    th.setAttribute("aria-sort", state.dealerSort.order === "asc" ? "ascending" : "descending");
    button.textContent = label + (state.dealerSort.order === "asc" ? " ▲" : " ▼");
  }
  button.addEventListener("click", () => {
    const current = state.dealerSort;
    current.order = current.sort === key && current.order === "asc" ? "desc" : "asc";
    current.sort = key;
    redrawDealers();
  });
  th.append(button);
  return th;
}

function renderDealerHeader() {
  const key = state.dealerSort.sort + state.dealerSort.order;
  if (key === dealerHeadKey) {
    return;
  }
  dealerHeadKey = key;
  el.dealerHead.replaceChildren(...DEALER_SORTS.map(([sortKey, label]) => dealerSortButton(sortKey, label)));
}

function renderDealerRows(dealers) {
  const rows = sortedDealers(dealers);
  el.dealerRows.replaceChildren();
  for (const item of rows) {
    const tr = make("tr");
    const name = make("td");
    name.append(make("div", "", item.dealer_name));
    const sub = make("div", "muted", [item.dealer_code, item.city].filter(Boolean).join(" · "));
    name.append(sub);
    if (item.luxury) {
      name.append(make("span", "badge", "Luxury"));
    }
    tr.append(
      name,
      cell(String(item.due), "num"),
      cell(String(item.sent), "num"),
      cell(String(item.issued), "num"),
      cell(formatShare(item.completion_rate), "num"),
      cell(formatDuration(item.median_engaged_seconds), "nowrap"),
      cell(String(item.open_handoffs), "num"),
      cell(String(item.opt_outs), "num"),
    );
    el.dealerRows.append(tr);
  }
  if (!rows.length) {
    el.dealerRows.append(emptyRow(8, "No dealers yet."));
  }
}

function redrawDealers() {
  renderDealerHeader();
  renderDealerRows(state.dealers);
}

function drawDealers(dealers) {
  state.dealers = dealers || [];
  renderDealerHeader();
  if (!changed("dealers", state.dealers)) {
    return;
  }
  renderDealerRows(state.dealers);
}

function drawMix(mix) {
  if (!changed("mix", mix)) {
    return;
  }
  const rows = (mix && mix.rows) || [];
  const stayed = (mix && mix.stayed) || {};
  el.mixStayed.textContent = mix && mix.total
    ? `${mix.total} owners chose an insurer. ${stayed.count} of them (${formatShare(stayed.share)}) stayed with their current insurer.`
    : "No owner has chosen an insurer yet.";
  el.mixRows.replaceChildren();
  for (const row of rows) {
    const tr = make("tr");
    const name = make("td");
    name.append(insurerBadge(row.insurer_name || row.insurer_code));
    tr.append(name, cell(String(row.count), "num"), cell(formatShare(row.share), "num"));
    el.mixRows.append(tr);
  }
  if (!rows.length) {
    el.mixRows.append(emptyRow(3, "No choices yet."));
  }
}

// ---- cost (RR-100): estimates from list prices, numbers only ---------------------------------

function usd(value) {
  return value === null || value === undefined ? "-" : `$${Number(value).toFixed(4)}`;
}

function inr(value) {
  return value === null || value === undefined ? "-" : `Rs ${Number(value).toFixed(2)}`;
}

function drawCost(cost) {
  if (!changed("cost", cost)) {
    return;
  }
  if (!cost) {
    return;
  }
  const table = cost.price_table || {};
  el.costNote.textContent =
    `Estimate from list prices (price table ${table.version}, effective ${table.effective}; $1 = Rs ${table.usd_inr}). ` +
    "Simulated: the channel sends no real message and a simulated reply costs nothing, so the WhatsApp figure is " +
    "what the messages would cost.";
  const share = cost.cache_read_share;
  const tiles = [
    ["Total", inr(cost.total_inr)],
    ["Per 1,000 conversations", cost.per_1000_conversations_inr === null ? "-" : inr(cost.per_1000_conversations_inr)],
    ["Model turns", `${cost.llm.turns} (${usd(cost.llm.total_usd)})`],
    ["WhatsApp", inr(cost.whatsapp.total_inr)],
    ["Cache-read share", share === null ? "-" : formatShare(share)],
  ];
  el.costTiles.replaceChildren();
  for (const [label, value] of tiles) {
    const tile = make("div", "cost-tile");
    tile.append(make("span", "muted", label), make("strong", "", value));
    el.costTiles.append(tile);
  }
  const split = cost.answered_by || {};
  el.costSplit.textContent =
    `Answered by: model ${split.model || 0}, rules ${split.rules || 0}, simulated ${split.simulated || 0}, ` +
    `operator ${split.operator || 0} messages.`;
  fillCostRows(el.costRenewalRows, cost.per_renewal, (row) => `Renewal ${row.renewal_id}`, "No cost yet.");
  fillCostRows(el.costDayRows, cost.per_day, (row) => row.date, "No cost yet.");
}

function fillCostRows(body, rows, labelOf, emptyText) {
  body.replaceChildren();
  for (const row of rows || []) {
    const tr = make("tr");
    tr.append(cell(labelOf(row)), cell(usd(row.llm_usd), "num"), cell(inr(row.whatsapp_inr), "num"), cell(inr(row.total_inr), "num"));
    body.append(tr);
  }
  if (!(rows || []).length) {
    body.append(emptyRow(4, emptyText));
  }
}

// ---- the Integration tab ------------------------------------------------------------------

function jsonBox(key, summaryParts, value, openByDefault) {
  const box = make("details", "json-box");
  box.dataset.key = key;
  box.open = state.openJson.has(key) || (openByDefault && !state.openJson.has(`closed:${key}`));
  const summary = make("summary");
  for (const part of summaryParts) {
    summary.append(part instanceof Node ? part : make("span", "", part));
  }
  box.append(summary, jsonBlock(value));
  box.addEventListener("toggle", () => {
    if (box.open) {
      state.openJson.add(key);
      state.openJson.delete(`closed:${key}`);
    } else {
      state.openJson.delete(key);
      state.openJson.add(`closed:${key}`);
    }
  });
  return box;
}

function drawIntegration(data) {
  if (!changed("integration", data)) {
    return;
  }
  el.integrationLabel.textContent = data.label || MOCK_LABEL;

  el.integrationCalls.replaceChildren();
  for (const call of data.calls || []) {
    const item = make("div", "call");
    item.append(
      make("span", `badge ${call.direction === "IN" ? "badge-info" : "badge-ok"}`, call.direction),
      make("code", "call-sig", call.signature),
      make("div", "muted", call.description),
    );
    el.integrationCalls.append(item);
  }

  el.integrationIn.replaceChildren();
  const items = data.in || [];
  if (!items.length) {
    el.integrationIn.append(make("p", "muted", "Nothing read yet."));
  }
  items.forEach((item, index) => {
    const customer = item.customer || {};
    el.integrationIn.append(
      jsonBox(`in:${item.renewal_id}`, [make("span", "badge badge-info", "RenewalDue"), ` ${item.renewal_id} · ${customer.full_name || ""}`],
        item, index === 0),
    );
  });

  el.integrationOut.replaceChildren();
  const rows = data.out || [];
  if (!rows.length) {
    el.integrationOut.append(make("p", "muted", "Nothing sent yet."));
  }
  const newestPolicy = rows.find((row) => row.kind === "renewed_policy");
  rows.forEach((row, index) => {
    const event = row.kind === "status" && row.payload ? row.payload.event : null;
    const accepted = row.ack && row.ack.accepted;
    const parts = [
      make("span", `badge ${row.kind === "renewed_policy" ? "badge-ok" : ""}`, row.kind === "renewed_policy" ? "renewed_policy" : "status"),
      ` ${row.renewal_id}${event ? ` · ${event}` : ""}${row.payload && row.payload.dealer_code ? ` · dealer ${row.payload.dealer_code}` : ""} · ${formatTime(row.at, true)} `,
      make("span", `badge ${accepted ? "badge-ok" : "badge-danger"}`, accepted ? "accepted" : (row.ack && row.ack.code) || "no answer"),
    ];
    el.integrationOut.append(
      jsonBox(`out:${row.id}`, parts, { payload: row.payload, ack: row.ack }, index === 0 || row === newestPolicy),
    );
  });

  drawPilot(data.pilot || {});
}

function drawPilot(pilot) {
  const root = el.integrationPilot;
  root.replaceChildren();
  root.append(make("p", "pilot-title", pilot.title || "In the pilot: prices, payment and issuance stay in v2.0"));

  const table = make("table", "table");
  const head = make("tr");
  for (const label of ["Capability", "In this demo", "In the pilot", "Status"]) {
    head.append(make("th", "", label));
  }
  const thead = make("thead");
  thead.append(head);
  const tbody = make("tbody");
  for (const row of pilot.rows || []) {
    const tr = make("tr");
    const status = make("td");
    const proposed = row.status === PROPOSED;
    status.append(make("span", `badge ${proposed ? "badge-warn" : ""}`, row.status));
    tr.append(cell(row.capability), cell(row.in_demo), cell(row.in_pilot), status);
    tbody.append(tr);
  }
  table.append(thead, tbody);
  const wrap = make("div", "table-wrap");
  wrap.append(table);
  root.append(wrap);

  root.append(make("h3", "pilot-sub", "The two proposed calls"));
  for (const call of pilot.proposed_calls || []) {
    const item = make("div", "call proposed");
    item.append(
      make("span", "badge badge-warn", call.label || PROPOSED),
      make("code", "call-sig", call.signature),
      make("div", "call-returns mono", `-> ${call.returns}`),
    );
    if (call.then) {
      item.append(make("div", "call-returns mono", call.then));
    }
    root.append(item);
  }
  if (pilot.deep_link) {
    root.append(make("h3", "pilot-sub", "If v2.0 has no such calls"));
    const item = make("div", "call proposed");
    item.append(make("span", "badge badge-warn", pilot.deep_link.label || PROPOSED), make("div", "", pilot.deep_link.text));
    root.append(item);
  }
  if (pilot.never) {
    root.append(make("p", "pilot-never", pilot.never));
  }
  if (pilot.outbox_note) {
    root.append(make("p", "muted", pilot.outbox_note));
  }
}

// ---- the Audit tab (P1) -----------------------------------------------------------------

function drawAudit(data) {
  if (!changed("audit", data)) {
    return;
  }
  const rows = (data && data.rows) || [];
  el.auditCount.textContent = `${rows.length} newest rows`;
  el.auditRows.replaceChildren();
  for (const row of rows) {
    const tr = make("tr");
    const renewal = make("td");
    if (row.renewal_id !== null && row.renewal_id !== undefined) {
      const link = button(state.names.get(row.renewal_id) || `#${row.renewal_id}`, "linkish");
      link.addEventListener("click", () => openDetail(row.renewal_id));
      renewal.append(link);
    } else {
      renewal.textContent = "-";
    }
    tr.append(
      cell(formatTime(row.at, true), "nowrap"),
      renewal,
      cell(row.actor, "mono"),
      cell(row.action, "mono"),
      cell(JSON.stringify(row.detail || {}), "mono audit-detail"),
    );
    el.auditRows.append(tr);
  }
  if (!rows.length) {
    el.auditRows.append(emptyRow(5, "No audit rows yet."));
  }
}

function drawWeeklyPilot(report) {
  if (!changed("pilot-report", report)) {
    return;
  }
  const hours = (value) => (value == null ? "—" : `${Number(value).toFixed(1)} h`);
  const days = (value) => (value == null ? "—" : `${Number(value).toFixed(1)} days`);
  el.pilotNotice.textContent = report.synthetic_notice;
  el.pilotWeek.textContent = `Assignment week: ${report.week_start} to ${report.week_end} · ${report.assignment.cohort_size} synthetic participants`;
  el.pilotAssignment.textContent = `${report.assignment.method} Groups: ${report.assignment.treatment}; ${report.assignment.holdout}.`;
  el.pilotSource.textContent = report.data_source;
  el.pilotDefinitions.replaceChildren(...Object.values(report.definitions).map((text) => {
    const item = make("li");
    item.textContent = text;
    return item;
  }));
  el.pilotRows.replaceChildren();
  for (const group of report.groups) {
    const row = make("tr");
    row.append(
      cell(group.label),
      cell(String(group.assigned), "num"),
      cell(String(group.issued), "num"),
      cell(`${formatShare(group.completion_rate)} (${group.issued} of ${group.reminded})`, "num"),
      cell(formatShare(group.renewed_before_expiry), "num"),
      cell(hours(group.engaged_tat_median_hours), "num"),
      cell(hours(group.engaged_tat_p90_hours), "num"),
      cell(days(group.renewal_tat_median_days), "num"),
      cell(days(group.renewal_tat_p90_days), "num"),
    );
    el.pilotRows.append(row);
  }
  if (!report.groups.length) {
    el.pilotRows.append(emptyRow(9, "No synthetic pilot records for this week."));
  }
}

// ---- tabs -------------------------------------------------------------------------------

function selectTab(name) {
  state.tab = name;
  for (const tab of el.tabs) {
    const active = tab.dataset.tab === name;
    tab.classList.toggle("is-active", active);
    tab.setAttribute("aria-selected", active ? "true" : "false");
    document.getElementById(tab.dataset.tab).hidden = !active;
  }
  refreshSoon();
}

// ---- polling --------------------------------------------------------------------------------

function query(params) {
  const parts = Object.entries(params)
    .filter(([, value]) => value)
    .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`);
  return parts.length ? `?${parts.join("&")}` : "";
}

async function refresh() {
  if (state.resetting) {
    return;
  }
  const [summary, book] = await Promise.all([
    getJSON("/api/console/summary" + query({ dealer: state.dealer })),
    getJSON("/api/console/renewals" + query({ dealer: state.dealer })),
  ]);
  const receivedAt = Date.now();  // after the responses: a slow poll must not inflate the offset (RR-121)
  if (state.resetting) {
    return;
  }
  drawHeader(summary.header || {});
  fillDealers(summary.dealers);
  drawStrip(summary.live, receivedAt);
  drawFunnel(summary.funnel);
  drawTat(summary.tat || {});
  drawNeeds(summary.needs_person);
  drawBook(book);
  drawDealers(summary.dealers);
  drawMix(summary.insurer_mix);
  drawCost(summary.cost);
  window.dispatchEvent(new CustomEvent("console:data", { detail: { summary, book } }));
  if (state.tab === "tab-integration") {
    drawIntegration(await getJSON("/api/console/integration"));
  } else if (state.tab === "tab-pilot") {
    drawWeeklyPilot(await getJSON("/api/console/pilot-weekly"));
  } else if (state.tab === "tab-audit") {
    drawAudit(await getJSON("/api/console/audit?limit=200"));
  }
  await refreshDetail();
  clearNotice();
  if (!state.ready) {
    state.ready = true;
    markReady();
  }
}

/**
 * Refresh, never two at once. A call made while one is drawing asks for one more
 * round straight after it, so an action's result shows without waiting for the poll.
 */
async function runRefresh() {
  if (state.running) {
    state.again = true;
    return state.running;
  }
  state.running = (async () => {
    do {
      state.again = false;
      await refresh();
    } while (state.again);
  })();
  try {
    await state.running;
  } finally {
    state.running = null;
  }
}

/** Refresh now, after an action; a failure is shown in the notice line. */
function refreshSoon() {
  runRefresh().catch((error) => {
    showNotice(errorText(error), "danger", true);
    console.error(error);
  });
}

async function resetDemo() {
  const sure = window.confirm(
    "Reset the demo? Every conversation, payment and policy goes back to the starting data set, and the typed-in baseline is cleared.",
  );
  if (!sure) {
    return;
  }
  state.resetting = true;
  el.reset.disabled = true;
  el.reset.textContent = "Resetting...";
  showNotice("Resetting the demo. This takes a few seconds...", "info");
  try {
    await postJSON("/api/demo/reset", {});
    resetDetail();
    state.rowNotes.clear();
    state.names.clear();
    state.openJson.clear();
    state.drawn.clear();
    el.baselineInput.value = "";
    state.dealer = "";
    state.stateFilter = "";
    el.dealer.value = "";
    el.stateFilter.value = "";
    state.resetting = false;
    await runRefresh();
    showNotice("The demo is reset.", "ok");
  } catch (error) {
    showNotice(errorText(error), "danger");
  } finally {
    state.resetting = false;
    el.reset.disabled = false;
    el.reset.textContent = "Reset demo";
  }
}

// ---- start ------------------------------------------------------------------------------

function boot() {
  initDetail(() => {
    state.drawn.delete("book");
    refreshSoon();
  });
  fillStates();

  el.dealer.addEventListener("change", () => {
    state.dealer = el.dealer.value;
    refreshSoon();
  });
  el.stateFilter.addEventListener("change", () => {
    state.stateFilter = el.stateFilter.value;
    refreshSoon();
  });
  el.reset.addEventListener("click", resetDemo);
  el.baselineForm.addEventListener("submit", saveBaseline);
  el.stripOpen.addEventListener("click", () => openDetail(Number(el.stripOpen.dataset.id)));
  for (const tab of el.tabs) {
    tab.addEventListener("click", () => {
      // The detail panel lies over the right half of the console. Moving to another tab closes
      // it, so the Integration and Audit tabs are never read under a panel left open.
      if (tab.dataset.tab !== state.tab) {
        closeDetail();
      }
      selectTab(tab.dataset.tab);
    });
  }
  window.setInterval(tickClock, 250);
  window.addEventListener("scroll", placeDetail, { passive: true });
  window.addEventListener("resize", placeDetail);
  window.addEventListener("console:refresh", refreshSoon);
  placeDetail();

  poll(runRefresh, POLL_MS, (error) => showNotice(errorText(error), "danger", true));
}

boot();
