// The operations console (/console): PRD section 6, FR-39 to FR-47, FR-53, FR-57 to FR-60.
//
// * Polls GET /api/console/summary (header, the live strip, funnel, TAT, needs a person,
//   dealers, insurer mix) and GET /api/console/renewals (the book) every two seconds, and
//   the Integration or Audit data while that tab is open. Calls markReady() after the
//   first full render.
// * The pinned "This renewal" strip ticks every second from the reminder, using the
//   server's clock (the summary's `now`), until the policy is issued.
// * The renewal detail drawer lives in /js/console-detail.js. It opens from a book row,
//   a handoff, the strip, or an audit row.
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
  header,
  initDetail,
  insurerBadge,
  jsonBlock,
  make,
  openDetail,
  refreshDetail,
  resetDetail,
  setLabel,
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
const DEFAULT_MARKS = [
  "Reminder sent", "First reply", "Quotes shown", "Insurer chosen", "Payment confirmed", "Policy issued",
];

const el = {
  body: document.querySelector(".console-body"),
  shellMain: document.querySelector(".shell-main"),
  partner: document.getElementById("partner-name"),
  modes: document.getElementById("hdr-modes"),
  dealer: document.getElementById("dealer-filter"),
  resets: Array.from(document.querySelectorAll("[data-reset]")),
  notice: document.getElementById("notice"),
  noticeText: document.getElementById("notice-text"),
  noticeIcon: document.querySelector("#notice .notice-icon use"),
  noticeDismiss: document.getElementById("notice-dismiss"),
  liveTime: document.getElementById("live-time"),
  kpiBand: document.getElementById("kpi-band"),
  kpiDue: document.getElementById("kpi-due"),
  kpiSent: document.getElementById("kpi-sent"),
  kpiCompletion: document.getElementById("kpi-completion"),
  kpiCompletionSub: document.getElementById("kpi-completion-sub"),
  kpiTat: document.getElementById("kpi-tat"),
  strip: document.getElementById("this-renewal"),
  stripWho: document.getElementById("strip-who"),
  stripOpen: document.getElementById("strip-open"),
  stripMarks: document.getElementById("strip-marks"),
  stripClock: document.getElementById("strip-clock"),
  funnelSection: document.getElementById("funnel"),
  funnelRows: document.getElementById("funnel-rows"),
  tatSection: document.getElementById("tat"),
  engagedMedian: document.getElementById("tat-engaged-median"),
  engagedSub: document.getElementById("tat-engaged-sub"),
  renewalTat: document.getElementById("tat-renewal"),
  completion: document.getElementById("tat-completion"),
  beforeExpiry: document.getElementById("tat-before-expiry"),
  baselineValue: document.getElementById("baseline-value"),
  baselineLabel: document.getElementById("baseline-label"),
  baselineForm: document.getElementById("baseline-form"),
  baselineInput: document.getElementById("baseline-input"),
  baselineSave: document.getElementById("baseline-save"),
  baselineError: document.getElementById("baseline-error"),
  baselineSaved: document.getElementById("baseline-saved"),
  stages: document.getElementById("tat-stages"),
  needsSection: document.getElementById("needs-person"),
  needsList: document.getElementById("needs-list"),
  needsCount: document.getElementById("needs-count"),
  bookSection: document.getElementById("book"),
  bookRows: document.getElementById("book-rows"),
  bookCount: document.getElementById("book-count"),
  bookSource: document.getElementById("book-source"),
  bookSearch: document.getElementById("book-search"),
  bookSearchClear: document.getElementById("book-search-clear"),
  stateFilter: document.getElementById("state-filter"),
  dealerHead: document.getElementById("dealer-head"),
  dealerRows: document.getElementById("dealer-rows"),
  dealersSection: document.getElementById("dealers"),
  mixRows: document.getElementById("mix-rows"),
  mixStayed: document.getElementById("mix-stayed"),
  costNote: document.getElementById("cost-note"),
  costTiles: document.getElementById("cost-tiles"),
  costSplit: document.getElementById("cost-split"),
  costRenewalRows: document.getElementById("cost-renewal-rows"),
  costDayRows: document.getElementById("cost-day-rows"),
  mixSection: document.getElementById("insurer-mix"),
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
  integrationPanels: Array.from(document.querySelectorAll("#tab-integration .panel")),
  auditRows: document.getElementById("audit-rows"),
  auditCount: document.getElementById("audit-count"),
  auditPanel: document.querySelector("#tab-audit .panel"),
  tabs: Array.from(document.querySelectorAll(".tab")),
  tablist: document.querySelector(".console-tabs"),
  glider: document.querySelector(".tab-glider"),
  panels: {
    "tab-renewals": document.getElementById("tab-renewals"),
    "tab-integration": document.getElementById("tab-integration"),
    "tab-pilot": document.getElementById("tab-pilot"),
    "tab-audit": document.getElementById("tab-audit"),
  },
};

const state = {
  dealer: "",
  stateFilter: "",
  dealerSort: { sort: "dealer_name", order: "asc" },
  dealers: [],
  search: "",
  book: { rows: [], count: 0 },
  tab: "tab-renewals",
  drawn: new Map(),       // section -> JSON of the data last drawn, to skip unchanged redraws
  rowNotes: new Map(),    // renewal id -> {text, kind}: the answer to the last Send reminder
  names: new Map(),       // renewal id -> owner name, for the audit tab
  handoffs: new Map(),    // renewal id -> whether a team member has taken the open handoff
  openJson: new Set(),    // keys of the JSON boxes opened on the Integration tab
  scroll: new Map(),      // tab -> scroll offset of the main column
  live: null,             // the summary's live block
  serverOffsetMs: 0,      // server clock minus this browser's clock
  offsetSet: false,       // true once the first server-clock estimate is taken (RR-121)
  announced: new Set(),   // live renewals whose issue was already announced politely
  resetting: false,
  noticeFromPoll: false,
  noticeTimer: null,
  savedTimer: null,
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
  el.noticeText.textContent = text;
  el.notice.className = `notice notice--${kind} con-notice`;
  el.noticeText.setAttribute("role", kind === "danger" ? "alert" : "status");
  el.noticeText.setAttribute("aria-live", kind === "danger" ? "assertive" : "polite");
  el.noticeIcon.setAttribute("href", kind === "ok" ? "#i-check" : kind === "danger" || kind === "warn" ? "#i-alert" : "#i-info");
  el.notice.hidden = false;
  state.noticeFromPoll = fromPoll;
  state.noticeTimer = window.setTimeout(hideNotice, kind === "danger" ? 10000 : 6000);
}

function hideNotice() {
  window.clearTimeout(state.noticeTimer);
  el.notice.hidden = true;
  el.noticeText.textContent = "";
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

/** A table row that says why there is nothing to show. */
function emptyRow(columns, title, text, action) {
  const row = make("tr", "table-empty");
  const td = make("td");
  td.colSpan = columns;
  const box = make("div", "empty");
  box.append(make("div", "empty-title", title));
  if (text) {
    box.append(make("div", "empty-text", text));
  }
  if (action) {
    const buttonNode = button(action.label, "btn btn-secondary btn-small empty-action");
    buttonNode.addEventListener("click", action.run);
    box.append(buttonNode);
  }
  td.append(box);
  row.append(td);
  return row;
}

/** A bar: a 6px track with a fill whose width is set after insertion so it animates. */
function bar(fraction, className, index = 0) {
  const track = make("span", `${className}-track`);
  const fill = make("span", `${className}-fill`);
  const share = Number.isFinite(fraction) ? Math.max(0, Math.min(1, fraction)) : 0;
  fill.style.width = "0%";
  fill.style.transitionDelay = `${Math.min(index, 8) * 20}ms`;
  fill.dataset.target = `${(share * 100).toFixed(1)}%`;
  track.append(fill);
  return track;
}

/** Move every pending bar to its final width, after the browser has painted 0. */
function releasingBars(root) {
  window.requestAnimationFrame(() => {
    for (const fill of root.querySelectorAll("[data-target]")) {
      fill.style.width = fill.dataset.target;
    }
  });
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
      if (status.last === "fallback") {
        item.classList.add("is-warn");
      }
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

// ---- page head and the KPI band ------------------------------------------------------

/** The "Updated HH:MM:SS" line: the server's own clock, refreshed on every poll. */
function drawLive(now) {
  const text = formatClock(now);
  if (el.liveTime.textContent !== text) {
    el.liveTime.textContent = text;
  }
}

/** Four measured facts about the renewals in view. No trends, no deltas. */
function drawKpi(summary, book) {
  const counts = (summary.funnel && summary.funnel.counts) || {};
  const tat = summary.tat || {};
  const engaged = tat.engaged || {};
  const due = book && typeof book.count === "number" ? book.count : ((book && book.rows) || []).length;
  const issued = tat.issued === undefined || tat.issued === null ? 0 : tat.issued;
  const reminded = tat.reminded === undefined || tat.reminded === null ? 0 : tat.reminded;
  el.kpiDue.textContent = String(due);
  el.kpiSent.textContent = counts.sent === undefined || counts.sent === null ? "-" : String(counts.sent);
  el.kpiCompletion.textContent = formatShare(tat.completion_rate);
  el.kpiCompletionSub.textContent = `${issued} of ${reminded} issued`;
  el.kpiTat.textContent = engaged.count ? formatDuration(engaged.median) : "-";
  el.kpiBand.removeAttribute("aria-busy");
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
    const marks = state.live ? live.marks : DEFAULT_MARKS.map((label, index) => ({ name: `T${index}`, label, reached: false }));
    let currentFound = false;
    for (const mark of marks) {
      const current = Boolean(state.live && !live.issued && !mark.reached && !currentFound);
      if (current) {
        currentFound = true;
      }
      const item = make("li", "stepper-step" + (mark.reached ? " is-done" : current ? " is-current" : ""));
      item.dataset.mark = mark.name;
      if (current) {
        item.setAttribute("aria-current", "step");
      }
      const dot = make("span", "stepper-dot", mark.reached ? "✓" : "");
      dot.setAttribute("aria-hidden", "true");
      item.append(dot, make("span", "stepper-label", mark.label), make("span", "stepper-time", mark.reached ? formatClock(mark.at) : ""));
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
      el.stripOpen.setAttribute("aria-label", `Open the renewal for ${live.owner_name}`);
    } else {
      el.stripWho.replaceChildren();
      el.stripOpen.hidden = true;
    }
    if (state.live && state.live.issued) {
      announceIssue(state.live);
    }
  }
  tickClock();
}

/** Announce a finished journey once, in words, not on every poll. */
function announceIssue(live) {
  const key = `${live.started_at}:${live.reminder_to_policy_seconds}`;
  if (state.announced.has(key)) {
    return;
  }
  state.announced.add(key);
  showNotice(
    `Policy issued. Reminder to policy: ${formatDuration(live.reminder_to_policy_seconds)}. First reply to policy: ${formatDuration(live.reply_to_policy_seconds)}.`,
    "ok",
  );
}

/** Redraw the strip's clock line: ticking until the policy, then the two final times. */
function tickClock() {
  const live = state.live;
  if (!live) {
    if (el.stripClock.textContent !== NO_REMINDER) {
      el.stripClock.replaceChildren(document.createTextNode(NO_REMINDER));
      delete el.stripClock.dataset.key;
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
  // If the strip ever changes height, keep the drawer just under it (RR-24).
  placeDetail();
}

/** Keep the renewal drawer just under the pinned strip, so the clock stays in view while it is open. */
function placeDetail() {
  const bottom = Math.max(0, Math.round(el.strip.getBoundingClientRect().bottom));
  if (document.documentElement.style.getPropertyValue("--detail-top") !== `${bottom}px`) {
    document.documentElement.style.setProperty("--detail-top", `${bottom}px`);
  }
}

// ---- funnel and TAT ----------------------------------------------------------------

function drawFunnel(funnel) {
  if (!changed("funnel", funnel)) {
    return;
  }
  const stages = (funnel && funnel.stages) || [];
  const top = Math.max(1, ...stages.map((stage) => stage.count || 0));
  el.funnelRows.replaceChildren();
  if (!stages.length) {
    el.funnelRows.append(make("li", "muted", "No stages yet."));
  }
  stages.forEach((stage, index) => {
    const item = make("li", "funnel-row");
    item.dataset.stage = stage.key;
    const rate = stage.rate_from_previous === null || stage.rate_from_previous === undefined
      ? "start"
      : `${formatShare(stage.rate_from_previous)} of previous`;
    item.append(
      make("span", "funnel-label", stage.label),
      make("span", "funnel-count", String(stage.count)),
      make("span", "funnel-rate", rate),
      bar((stage.count || 0) / top, "funnel", index),
    );
    el.funnelRows.append(item);
  });
  el.funnelSection.removeAttribute("aria-busy");
  releasingBars(el.funnelRows);
}

function drawTat(tat) {
  if (!changed("tat", tat)) {
    return;
  }
  const engaged = tat.engaged || {};
  const renewal = tat.renewal || {};
  if (engaged.count) {
    el.engagedMedian.textContent = formatDuration(engaged.median);
    el.engagedSub.textContent = `median · 90th percentile ${formatDuration(engaged.p90)} · ${engaged.count} issued renewals`;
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
  stages.forEach((stage, index) => {
    const item = make("li", "stage-row");
    item.dataset.stage = stage.key;
    item.append(
      make("span", "stage-label", stage.label),
      make("span", "stage-value", stage.count ? formatDuration(stage.median) : "-"),
      bar((stage.median || 0) / top, "stagebar", index),
    );
    el.stages.append(item);
  });
  el.tatSection.removeAttribute("aria-busy");
  releasingBars(el.stages);
}

async function saveBaseline(event) {
  event.preventDefault();
  const text = el.baselineInput.value.trim();
  el.baselineError.hidden = true;
  el.baselineError.textContent = "";
  el.baselineInput.removeAttribute("aria-invalid");
  window.clearTimeout(state.savedTimer);
  el.baselineSaved.textContent = "";
  el.baselineSave.disabled = true;
  el.baselineSave.classList.add("is-loading");
  el.baselineSave.setAttribute("aria-busy", "true");
  el.baselineSave.textContent = "Saving...";
  try {
    const result = await postJSON("/api/console/baseline", { text });
    el.baselineValue.textContent = (result && result.text) || "Not entered yet";
    el.baselineValue.classList.toggle("is-empty", !(result && result.text));
    el.baselineInput.value = "";
    el.baselineInput.removeAttribute("aria-invalid");
    el.baselineInput.removeAttribute("aria-describedby");
    el.baselineSaved.textContent = "Saved.";
    state.drawn.delete("tat");
    state.savedTimer = window.setTimeout(() => { el.baselineSaved.textContent = ""; }, 5000);
  } catch (error) {
    el.baselineError.textContent = errorText(error);
    el.baselineError.hidden = false;
    el.baselineInput.setAttribute("aria-invalid", "true");
    el.baselineInput.setAttribute("aria-describedby", "baseline-error");
  } finally {
    el.baselineSave.disabled = false;
    el.baselineSave.classList.remove("is-loading");
    el.baselineSave.removeAttribute("aria-busy");
    el.baselineSave.textContent = "Save";
  }
}

// ---- needs a person ------------------------------------------------------------------

function drawNeeds(rows) {
  const list = rows || [];
  // The book says who holds an open handoff, so keep the takeover state by renewal.
  const open = new Set(list.map((row) => row.renewal_id));
  for (const id of state.handoffs.keys()) {
    if (!open.has(id)) {
      state.handoffs.delete(id);
    }
  }
  for (const row of list) {
    state.handoffs.set(row.renewal_id, Boolean(row.taken_over));
  }
  // The wait moves every poll; redraw only when the list itself changes, and update waits in place.
  const shape = list.map((row) => [row.renewal_id, row.reason, row.handled_by, row.since, row.summary, row.taken_over]);
  if (changed("needs", shape)) {
    el.needsList.replaceChildren();
    el.needsCount.textContent = list.length ? `${list.length} open` : "";
    if (!list.length) {
      const empty = make("div", "empty");
      empty.append(
        make("div", "empty-title", "Nothing needs a person"),
        make("div", "empty-text", "No conversation needs a person right now."),
      );
      el.needsList.append(empty);
    } else {
      const table = make("table", "table");
      const head = make("tr");
      for (const label of ["Owner", "Reason", "Waiting", "With", ""]) {
        head.append(header(label));
      }
      const thead = make("thead");
      thead.append(head);
      const tbody = make("tbody");
      for (const row of list) {
        const tr = make("tr", "needs-row");
        tr.dataset.id = String(row.renewal_id);
        tr.tabIndex = 0;
        tr.setAttribute("aria-haspopup", "dialog");
        tr.setAttribute("aria-expanded", detailId() === row.renewal_id ? "true" : "false");
        tr.addEventListener("click", (event) => {
          if (!event.target.closest("button")) {
            openRow(row.renewal_id, tr);
          }
        });
        tr.addEventListener("keydown", (event) => {
          if ((event.key === "Enter" || event.key === " ") && event.target === tr) {
            event.preventDefault();
            openRow(row.renewal_id, tr);
          }
        });
        const who = make("td", "needs-owner");
        who.append(make("strong", "", row.owner_name), make("div", "needs-dealer", row.dealer_code || ""));
        const reason = make("td", "needs-reason");
        reason.append(make("div", "", row.reason));
        if (row.summary) {
          reason.append(make("div", "needs-summary", row.summary));
        }
        const actions = make("td", "needs-actions");
        if (!row.taken_over) {
          // Nobody from the team has acted yet: offer the takeover here.
          const take = button("Take over", "btn btn-primary btn-small", "takeover");
          take.addEventListener("click", () => takeOver(row.renewal_id, take));
          actions.append(take);
        }
        const open = button("Open", "btn btn-secondary btn-small");
        open.addEventListener("click", () => openRow(row.renewal_id, open));
        actions.append(open);
        tr.append(
          who,
          reason,
          make("td", "needs-wait", formatDuration(row.wait_seconds)),
          make("td", "needs-with", row.taken_over ? "A team member" : "Waiting for a person"),
          actions,
        );
        tbody.append(tr);
      }
      table.append(thead, tbody);
      el.needsList.append(table);
    }
    el.needsSection.removeAttribute("aria-busy");
  } else {
    for (const row of list) {
      const node = el.needsList.querySelector(`tr[data-id="${row.renewal_id}"] .needs-wait`);
      if (node) {
        node.textContent = formatDuration(row.wait_seconds);
      }
    }
  }
}

async function takeOver(renewalId, control) {
  control.disabled = true;
  control.classList.add("is-loading");
  control.setAttribute("aria-busy", "true");
  setLabel(control, "Taking over...");
  try {
    await postJSON(`/api/console/conversations/${renewalId}/takeover`, {});
    await openRow(renewalId, control);
  } catch (error) {
    showNotice(errorText(error), "danger");
  } finally {
    control.disabled = false;
    control.classList.remove("is-loading");
    control.removeAttribute("aria-busy");
    setLabel(control, "Take over");
    refreshSoon();
  }
}

// ---- the renewal book ------------------------------------------------------------------

/** True when one loaded book row matches the search over owner, masked mobile, registration, dealer and vehicle. */
function matchesSearch(row) {
  const needle = state.search.trim().toLowerCase();
  if (!needle) {
    return true;
  }
  return [row.owner_name, row.mobile, row.registration, row.dealer_name, row.vehicle]
    .some((value) => String(value || "").toLowerCase().includes(needle));
}

function drawBook(book) {
  state.book = book || { rows: [], count: 0 };
  const allRows = state.book.rows || [];
  for (const row of allRows) {
    state.names.set(row.id, row.owner_name);
  }
  // The state filter is applied here so the bulk table (console-tools.js) can show the whole
  // dealer-filtered book while the book panel shows one state, all from a single /renewals fetch.
  const rows = allRows.filter((row) => !state.stateFilter || row.state === state.stateFilter);
  if (!changed("book", [rows, [...state.rowNotes], [...state.handoffs], state.search])) {
    return;
  }
  const visible = rows.filter(matchesSearch);
  // A poll that changes the book must not drop the operator's place or focus.
  const active = document.activeElement;
  const focusedRow = active && active.closest ? active.closest("#book-rows tr[data-id]") : null;
  const focusedId = focusedRow ? focusedRow.dataset.id : null;
  const focusedSend = Boolean(active && active.classList && active.classList.contains("book-send"));
  el.bookSource.textContent = book && book.source ? `Source: ${book.source}` : BOOK_SOURCE;
  el.bookCount.textContent = `Showing ${visible.length} of ${rows.length}`;
  const body = document.createDocumentFragment();
  if (!visible.length) {
    const searching = Boolean(state.search.trim());
    const filtered = Boolean(state.dealer || state.stateFilter);
    body.append(emptyRow(
      8,
      searching ? "No renewals match this search." : "No renewal matches these filters.",
      searching
        ? "Try another owner, registration or dealer."
        : filtered ? "Change the dealer or state filter to see more." : "There are no renewals in the book.",
      searching ? { label: "Clear search", run: clearSearch } : filtered ? { label: "Clear filters", run: clearFilters } : null,
    ));
  }
  for (const row of visible) {
    const tr = make("tr", "book-row" + (detailId() === row.id ? " is-open" : ""));
    tr.dataset.id = String(row.id);
    tr.tabIndex = 0;
    tr.setAttribute("aria-haspopup", "dialog");
    tr.setAttribute("aria-expanded", detailId() === row.id ? "true" : "false");
    tr.addEventListener("click", (event) => {
      if (!event.target.closest("button")) {
        openRow(row.id, tr);
      }
    });
    tr.addEventListener("keydown", (event) => {
      if ((event.key === "Enter" || event.key === " ") && event.target === tr) {
        event.preventDefault();
        openRow(row.id, tr);
      }
    });

    const owner = make("td", "book-owner");
    owner.append(make("strong", "book-name", row.owner_name));
    if (row.is_sample_history) {
      owner.append(document.createTextNode(" "), make("span", "sim-label", SAMPLE_HISTORY));
    }
    // The masked mobile sits under the name, so the table fits the split view.
    const mobile = make("div", "muted mono", row.mobile);
    mobile.classList.add("book-mobile");
    owner.append(mobile);
    const vehicle = make("td", "book-vehicle");
    vehicle.append(make("div", "", row.vehicle), make("div", "book-reg", row.registration));
    const dealer = make("td", "book-dealer");
    dealer.append(make("div", "", row.dealer_name));
    if (row.luxury) {
      dealer.append(make("span", "badge badge-outline", "Luxury"));
    }
    const expiry = make("td", "book-expiry");
    const days = Number(row.days_left);
    expiry.append(
      make("div", "", formatTime(row.expiry_date)),
      make("div", "book-relative", days < 0 ? `ended ${-days} days ago` : days === 0 ? "ends today" : `in ${days} days`),
    );
    const stateCell = make("td");
    stateCell.append(stateBadge(row.state));
    if (row.handled_by === "operator") {
      const taken = state.handoffs.get(row.id);
      stateCell.append(make("div", "book-substate", taken === false ? "Waiting for a person" : "With a person"));
    }
    const consent = make("td", "book-consent");
    if (row.consent && row.consent.opted_out_at) {
      consent.append(make("span", "badge badge-warn", "Opted out"));
    } else {
      consent.textContent = row.consent && row.consent.opted_in ? "Yes" : "No consent, not contacted";
    }
    const contact = make("td", "book-contact" + (row.contactable ? "" : " muted"), row.contactable ? "Can be contacted" : row.reason || "-");

    const actions = make("td", "book-action");
    const send = button("Send reminder", "btn btn-secondary btn-small book-send", "send");
    send.setAttribute("aria-label", `Send reminder to ${row.owner_name}`);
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
  el.bookSection.removeAttribute("aria-busy");
  if (focusedId) {
    const row = el.bookRows.querySelector(`tr[data-id="${focusedId}"]`);
    const target = focusedSend && row ? row.querySelector(".book-send") : row;
    if (target) {
      target.focus({ preventScroll: true });
    }
  }
}

function clearFilters() {
  state.dealer = "";
  state.stateFilter = "";
  el.dealer.value = "";
  el.stateFilter.value = "";
  refreshSoon();
}

/** Filter the loaded rows by the search text; no extra request. */
function setSearch(value) {
  state.search = value;
  el.bookSearchClear.hidden = !value;
  state.drawn.delete("book");
  drawBook(state.book);
}

/** Reset the book search over the rows already loaded; no extra request. */
function clearSearch() {
  el.bookSearch.value = "";
  setSearch("");
  el.bookSearch.focus();
}

async function sendReminder(renewalId, control) {
  control.disabled = true;
  control.classList.add("is-loading");
  control.setAttribute("aria-busy", "true");
  setLabel(control, "Sending...");
  try {
    const result = await postJSON(`/api/console/renewals/${renewalId}/remind`, {});
    if (result && result.sent) {
      state.rowNotes.set(renewalId, { text: `Sent (reminder ${result.step})`, kind: "ok" });
    } else {
      const reason = result && result.reason;
      state.rowNotes.set(renewalId, { text: reason ? "Refused: " + reason : "Refused", kind: "danger" });
    }
  } catch (error) {
    state.rowNotes.set(renewalId, { text: errorText(error), kind: "danger" });
  } finally {
    control.disabled = false;
    control.classList.remove("is-loading");
    control.removeAttribute("aria-busy");
    setLabel(control, "Send reminder");
    state.drawn.delete("book");
    await refreshSoon();
    const again = el.bookRows.querySelector(`tr[data-id="${renewalId}"] .book-send`);
    if (again) {
      again.focus({ preventScroll: true });
    }
  }
}

// ---- dealers and insurer mix --------------------------------------------------------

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
    const name = make("td", "dealer-name");
    const dealerTitle = make("div", "dealer-title", item.dealer_name);
    dealerTitle.title = item.dealer_name;
    name.append(dealerTitle);
    name.append(make("div", "dealer-sub", [item.dealer_code, item.city].filter(Boolean).join(" · ")));
    if (item.luxury) {
      const tag = make("span", "badge badge-outline", "Luxury");
      name.append(tag);
    }
    tr.append(
      name,
      cell(String(item.due), "num"),
      cell(String(item.sent), "num"),
      cell(String(item.issued), "num"),
      cell(formatShare(item.completion_rate), "num"),
      cell(item.median_engaged_seconds === null || item.median_engaged_seconds === undefined ? "-" : formatDuration(item.median_engaged_seconds), "num nowrap"),
      cell(String(item.open_handoffs), "num"),
      cell(String(item.opt_outs), "num"),
    );
    el.dealerRows.append(tr);
  }
  if (!rows.length) {
    el.dealerRows.append(emptyRow(8, "No dealer data yet.", "Dealers come from the renewals due feed."));
  }
  el.dealersSection.removeAttribute("aria-busy");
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
    el.mixRows.append(emptyRow(3, "No choices yet.", "Insurer choices appear as owners reach that step."));
  }
  el.mixSection.removeAttribute("aria-busy");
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

// ---- the Integration tab ---------------------------------------------------------------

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
      make("div", "call-desc", call.description),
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
  for (const node of el.integrationPanels) {
    node.removeAttribute("aria-busy");
  }
}

function drawPilot(pilot) {
  const root = el.integrationPilot;
  root.replaceChildren();
  root.append(make("p", "pilot-title", pilot.title || "In the pilot: prices, payment and issuance stay in v2.0"));

  const table = make("table", "table");
  const head = make("tr");
  for (const label of ["Capability", "In this demo", "In the pilot", "Status"]) {
    head.append(header(label));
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
      make("div", "call-returns", `-> ${call.returns}`),
    );
    if (call.then) {
      item.append(make("div", "call-returns", call.then));
    }
    root.append(item);
  }
  if (pilot.deep_link) {
    root.append(make("h3", "pilot-sub", "If v2.0 has no such calls"));
    const item = make("div", "call proposed");
    item.append(make("span", "badge badge-warn", pilot.deep_link.label || PROPOSED), make("div", "call-desc", pilot.deep_link.text));
    root.append(item);
  }
  if (pilot.never) {
    root.append(make("p", "pilot-never", pilot.never));
  }
  if (pilot.outbox_note) {
    root.append(make("p", "muted pilot-note", pilot.outbox_note));
  }
}

// ---- the Audit tab ----------------------------------------------------------------------

function drawAudit(data) {
  if (!changed("audit", data)) {
    return;
  }
  const rows = (data && data.rows) || [];
  el.auditCount.textContent = rows.length ? `${rows.length} rows` : "";
  el.auditRows.replaceChildren();
  for (const row of rows) {
    const tr = make("tr");
    const renewal = make("td");
    if (row.renewal_id !== null && row.renewal_id !== undefined) {
      const link = button(state.names.get(row.renewal_id) || `#${row.renewal_id}`, "linkish");
      link.addEventListener("click", () => openRow(row.renewal_id, link));
      renewal.append(link);
    } else {
      renewal.textContent = "-";
    }
    tr.append(
      cell(formatTime(row.at, true), "nowrap audit-time"),
      renewal,
      cell(row.actor, "mono"),
      cell(row.action, "mono"),
      cell(JSON.stringify(row.detail || {}), "mono audit-detail"),
    );
    el.auditRows.append(tr);
  }
  if (!rows.length) {
    el.auditRows.append(emptyRow(5, "No audit rows yet.", "Actions in the demo appear here."));
  }
  el.auditPanel.removeAttribute("aria-busy");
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

/** The element that scrolls the main column: the body in compact, the main column on desktop. */
function mainScroller() {
  if (!el.body || !el.shellMain) {
    return null;
  }
  return getComputedStyle(el.body).overflowY === "auto" ? el.body : el.shellMain;
}

/** Move the indicator under (or beside) the active tab. */
function positionGlider(instant = false) {
  const active = el.tabs.find((tab) => tab.getAttribute("aria-selected") === "true");
  if (!active || !el.glider || !el.tablist) {
    return;
  }
  if (instant) {
    el.glider.style.transition = "none";
  }
  el.glider.style.width = `${active.offsetWidth}px`;
  el.glider.style.height = `${active.offsetHeight}px`;
  el.glider.style.transform = `translate(${active.offsetLeft}px, ${active.offsetTop}px)`;
  el.tablist.classList.add("is-placed");
  if (instant) {
    void el.glider.offsetWidth;
    el.glider.style.transition = "";
  }
}

function selectTab(name, focusTab = false) {
  const scroller = mainScroller();
  if (state.tab !== name) {
    state.scroll.set(state.tab, scroller ? scroller.scrollTop : 0);
  }
  state.tab = name;
  for (const tabNode of el.tabs) {
    const active = tabNode.dataset.tab === name;
    tabNode.classList.toggle("is-active", active);
    tabNode.setAttribute("aria-selected", active ? "true" : "false");
    tabNode.tabIndex = active ? 0 : -1;
    if (active && focusTab) {
      tabNode.focus();
    }
  }
  for (const [tabName, panelNode] of Object.entries(el.panels)) {
    const active = tabName === name;
    panelNode.hidden = !active;
    panelNode.tabIndex = active ? 0 : -1;
  }
  if (scroller) {
    scroller.scrollTop = state.scroll.get(name) || 0;
  }
  window.requestAnimationFrame(() => positionGlider());
  refreshSoon();
}

// ---- rows and the drawer ---------------------------------------------------------------

function syncOpenRows() {
  const openId = detailId();
  for (const selector of ["#book-rows tr[data-id]", "#needs-list tr[data-id]"]) {
    for (const tr of document.querySelectorAll(selector)) {
      const open = Number(tr.dataset.id) === openId;
      tr.classList.toggle("is-open", open);
      tr.setAttribute("aria-expanded", open ? "true" : "false");
    }
  }
}

async function openRow(renewalId, trigger) {
  try {
    await openDetail(renewalId, trigger);
  } catch (error) {
    showNotice(errorText(error), "danger");
  }
  syncOpenRows();
}

// ---- polling ---------------------------------------------------------------------------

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
  drawLive(summary.now);
  drawStrip(summary.live, receivedAt);
  drawFunnel(summary.funnel);
  drawTat(summary.tat || {});
  drawKpi(summary, book);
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
  return runRefresh().catch((error) => {
    showNotice(errorText(error), "danger", true);
    console.error(error);
  });
}

function setResetBusy(busy) {
  for (const buttonNode of el.resets) {
    buttonNode.disabled = busy;
    buttonNode.classList.toggle("is-loading", busy);
    if (busy) {
      buttonNode.setAttribute("aria-busy", "true");
      setLabel(buttonNode, "Resetting...");
    } else {
      buttonNode.removeAttribute("aria-busy");
      setLabel(buttonNode, "Reset demo");
    }
  }
}

async function resetDemo() {
  if (state.resetting) {
    return;
  }
  const sure = window.confirm(
    "Reset the demo? Every conversation, payment and policy goes back to the starting data set, and the typed-in baseline is cleared.",
  );
  if (!sure) {
    return;
  }
  state.resetting = true;
  setResetBusy(true);
  showNotice("Resetting the demo. This takes a few seconds...", "info");
  try {
    await postJSON("/api/demo/reset", {});
    resetDetail();
    state.rowNotes.clear();
    state.names.clear();
    state.handoffs.clear();
    state.openJson.clear();
    state.drawn.clear();
    state.announced.clear();
    state.scroll.clear();
    el.baselineInput.value = "";
    el.baselineError.hidden = true;
    el.baselineSaved.textContent = "";
    state.dealer = "";
    state.stateFilter = "";
    state.search = "";
    el.dealer.value = "";
    el.stateFilter.value = "";
    el.bookSearch.value = "";
    el.bookSearchClear.hidden = true;
    state.book = { rows: [], count: 0 };
    state.resetting = false;
    await runRefresh();
    showNotice("The demo is reset.", "ok");
  } catch (error) {
    showNotice(errorText(error), "danger");
  } finally {
    state.resetting = false;
    setResetBusy(false);
  }
}

// ---- start ------------------------------------------------------------------------------

function boot() {
  initDetail({
    onChange: () => {
      state.drawn.delete("book");
      refreshSoon();
    },
    onVisibility: () => syncOpenRows(),
  });
  fillStates();
  positionGlider(true);

  el.dealer.addEventListener("change", () => {
    state.dealer = el.dealer.value;
    refreshSoon();
  });
  el.stateFilter.addEventListener("change", () => {
    state.stateFilter = el.stateFilter.value;
    refreshSoon();
  });
  el.noticeDismiss.addEventListener("click", hideNotice);
  el.bookSearch.addEventListener("input", () => setSearch(el.bookSearch.value));
  el.bookSearch.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && el.bookSearch.value) {
      event.preventDefault();
      clearSearch();
    }
  });
  el.bookSearchClear.addEventListener("click", clearSearch);
  for (const buttonNode of el.resets) {
    buttonNode.addEventListener("click", resetDemo);
  }
  el.baselineForm.addEventListener("submit", saveBaseline);
  el.stripOpen.addEventListener("click", () => openRow(Number(el.stripOpen.dataset.id), el.stripOpen));
  for (const tab of el.tabs) {
    tab.addEventListener("click", () => {
      // The drawer lies over the right half of the console. Moving to another tab closes
      // it, so the Integration and Audit tabs are never read under a drawer left open.
      if (tab.dataset.tab !== state.tab) {
        closeDetail();
      }
      selectTab(tab.dataset.tab);
    });
  }
  // console-tools.js and pause.js ask for a refresh after they change something.
  window.addEventListener("console:refresh", refreshSoon);
  window.addEventListener("scroll", placeDetail, { passive: true });
  window.addEventListener("resize", placeDetail);
  placeDetail();
  for (const tab of el.tabs) {
    tab.addEventListener("keydown", (event) => {
      const index = el.tabs.indexOf(tab);
      let next = null;
      if (event.key === "ArrowRight" || event.key === "ArrowDown") {
        next = el.tabs[(index + 1) % el.tabs.length];
      } else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
        next = el.tabs[(index - 1 + el.tabs.length) % el.tabs.length];
      } else if (event.key === "Home") {
        next = el.tabs[0];
      } else if (event.key === "End") {
        next = el.tabs[el.tabs.length - 1];
      }
      if (next) {
        event.preventDefault();
        selectTab(next.dataset.tab, true);
      }
    });
  }
  // A quarter-second tick keeps the shown second steady (RR-121); a tick that would draw the same
  // second returns early, so this costs no layout work.
  window.setInterval(tickClock, 250);
  if (window.ResizeObserver && el.tablist) {
    new ResizeObserver(() => positionGlider(true)).observe(el.tablist);
  }
  window.addEventListener("resize", () => positionGlider(true));

  poll(runRefresh, POLL_MS, (error) => showNotice(errorText(error), "danger", true));
}

boot();
