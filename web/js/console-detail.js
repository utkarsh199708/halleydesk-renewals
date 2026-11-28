// The renewal detail panel of the operations console (PRD section 6 item 6, FR-43, FR-34, FR-61),
// and the small helpers the console's main script shares.
//
// The panel (#detail) opens one click from a book row or a "Needs a person" row and shows:
// the six-mark timeline, the conversation with who said what, sends that were refused with
// their reason, the next reminder with its Send button, the consent record, quotes, payment,
// policy with its document link, and the audit entries. While a person holds the conversation
// it also shows a reply box and a Hand back button. Clicking an assistant message opens the
// message view: the reply with each figure highlighted and matched to its source, and the
// tool calls (name, input, result) behind it.
//
// Every piece of text from the server is written with textContent. Nothing here builds HTML
// from a string.

import { getJSON, postJSON, ApiError } from "/js/api.js";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Who said what, as the console names them. */
export const SPEAKERS = {
  owner: "Owner",
  model: "Assistant",
  simulated: "Simulated assistant",
  operator: "Team member",
  system: "Assistant (fixed card)",
};

export const STATE_LABELS = {
  due: "Due",
  reminded: "Reminded",
  engaged: "Engaged",
  quotes_shown: "Quotes shown",
  insurer_chosen: "Insurer chosen",
  payment_pending: "Payment pending",
  paid: "Paid",
  issued: "Issued",
  closed: "Closed",
};

const FOLLOWUP_NOTE =
  "Your text was not sent: the 24-hour window was closed, so the follow-up template went out instead.";

// ---- shared helpers ---------------------------------------------------------

/** Make an element with a class and, optionally, its text (always as textContent). */
export function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) {
    node.className = className;
  }
  if (text !== undefined && text !== null) {
    node.textContent = String(text);
  }
  return node;
}

/** A button with its text. */
export function button(text, className = "btn btn-small") {
  const node = make("button", className, text);
  node.type = "button";
  return node;
}

/**
 * A duration in plain words: under an hour "4 min 12 s", under two days "5 h 20 min",
 * otherwise days with one decimal ("6.0 days"). "-" when there is no figure.
 * Seconds are always two digits ("0 min 09 s") so a live tick keeps its width (RR-24).
 */
export function formatDuration(seconds) {
  if (seconds === null || seconds === undefined || !Number.isFinite(Number(seconds))) {
    return "-";
  }
  const total = Math.max(0, Math.round(Number(seconds)));
  if (total < 3600) {
    return `${Math.floor(total / 60)} min ${String(total % 60).padStart(2, "0")} s`;
  }
  if (total < 2 * 86400) {
    return `${Math.floor(total / 3600)} h ${Math.floor((total % 3600) / 60)} min`;
  }
  return formatDays(total / 86400);
}

/** Days with one decimal: "6.0 days". */
export function formatDays(days) {
  if (days === null || days === undefined || !Number.isFinite(Number(days))) {
    return "-";
  }
  const value = Number(days).toFixed(1);
  return `${value} ${value === "1.0" ? "day" : "days"}`;
}

/** A share between 0 and 1 as a whole percentage; "-" when there is none. */
export function formatShare(rate) {
  if (rate === null || rate === undefined || !Number.isFinite(Number(rate))) {
    return "-";
  }
  return `${Math.round(Number(rate) * 100)}%`;
}

/** Rupees with Indian digit grouping: 237665 -> "₹2,37,665". */
export function formatRupees(amount) {
  if (amount === null || amount === undefined || !Number.isFinite(Number(amount))) {
    return "-";
  }
  return "₹" + Math.round(Number(amount)).toLocaleString("en-IN");
}

/** "2026-11-25T21:02:31+05:30" -> "25 Nov 2026, 9:02 pm", read from the text itself (India time). */
export function formatTime(at, withSeconds = false) {
  const match = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})(?::(\d{2}))?)?/.exec(String(at || ""));
  if (!match) {
    return "-";
  }
  const [, year, month, day, hours, minutes, secs] = match;
  const date = `${Number(day)} ${MONTHS[Number(month) - 1] || ""} ${year}`;
  if (hours === undefined) {
    return date;
  }
  const hour = Number(hours);
  const twelve = hour % 12 === 0 ? 12 : hour % 12;
  const tail = withSeconds && secs !== undefined ? `:${secs}` : "";
  return `${date}, ${twelve}:${minutes}${tail} ${hour < 12 ? "am" : "pm"}`;
}

/** Only the time of day: "9:02:31 pm". */
export function formatClock(at) {
  const match = /T(\d{2}):(\d{2}):?(\d{2})?/.exec(String(at || ""));
  if (!match) {
    return "-";
  }
  const hour = Number(match[1]);
  const twelve = hour % 12 === 0 ? 12 : hour % 12;
  return `${twelve}:${match[2]}${match[3] ? ":" + match[3] : ""} ${hour < 12 ? "am" : "pm"}`;
}

/** An insurer as a plain text badge (never a logo). */
export function insurerBadge(name) {
  return make("span", "badge insurer", name || "Unknown insurer");
}

/** A journey state as a badge. */
export function stateBadge(stateName) {
  const kind = { issued: " badge-ok", paid: " badge-ok", closed: "", payment_pending: " badge-info" }[stateName] || "";
  return make("span", "badge" + kind, STATE_LABELS[stateName] || stateName || "-");
}

/** A value as formatted JSON in a <pre>. */
export function jsonBlock(value) {
  return make("pre", "json", JSON.stringify(value, null, 2));
}

/** The plain words of an ApiError (or any error) for a notice line. */
export function errorText(error) {
  if (error instanceof ApiError && error.status === 0) {
    return "Cannot reach the demo server. Trying again...";
  }
  if (error instanceof ApiError && error.status >= 500) {
    return "The demo server had a problem. Please try again.";
  }
  return (error && error.message) || "Something went wrong.";
}

/** A same-origin link we are willing to open, or null. */
function sameOriginUrl(value) {
  if (typeof value !== "string" || !value) {
    return null;
  }
  try {
    const url = new URL(value, window.location.href);
    return url.origin === window.location.origin ? url.href : null;
  } catch (error) {
    return null;
  }
}

function section(title, ...children) {
  const node = make("section", "detail-section");
  node.append(make("h3", "detail-section-title", title), ...children);
  return node;
}

function facts(pairs) {
  const list = make("dl", "facts");
  for (const [label, value] of pairs) {
    if (value === null || value === undefined || value === "") {
      continue;
    }
    const row = make("div", "fact");
    const dd = make("dd");
    if (value instanceof Node) {
      dd.append(value);
    } else {
      dd.textContent = String(value);
    }
    row.append(make("dt", "", label), dd);
    list.append(row);
  }
  return list;
}

// ---- the panel --------------------------------------------------------------

const panel = {
  root: null,
  id: null,            // the renewal shown
  key: "",             // the last data drawn, to skip redrawing when nothing changed
  data: null,
  selected: null,      // the message id open in the message view
  note: null,          // {text, kind} after an action in the panel
  docLinks: new Map(), // renewal v2 id -> signed policy document link from the Integration data
  onChange: () => {},
  els: {},
};

/** Build the panel's fixed parts once. `onChange` is called after an action that changes data. */
export function initDetail(onChange) {
  panel.root = document.getElementById("detail");
  panel.onChange = onChange || (() => {});
  const root = panel.root;
  root.replaceChildren();

  const head = make("div", "detail-head");
  const titles = make("div", "detail-titles");
  const title = make("h2", "detail-title", "Renewal");
  const sub = make("div", "detail-sub");
  titles.append(title, sub);
  const close = button("Close", "btn btn-small detail-close");
  close.setAttribute("aria-label", "Close the renewal detail");
  close.addEventListener("click", closeDetail);
  head.append(titles, close);

  const badges = make("div", "detail-badges");
  const note = make("div", "detail-note");
  note.setAttribute("role", "status");
  note.hidden = true;

  const actions = make("div", "detail-actions");

  // The reply box is built once so a half-typed reply survives the two-second refresh.
  const reply = make("form", "reply-box");
  reply.autocomplete = "off";
  reply.hidden = true;
  const replyLabel = make("label", "reply-label", "Reply as a team member");
  replyLabel.htmlFor = "detail-reply-input";
  const replyInput = make("textarea", "input reply-input");
  replyInput.id = "detail-reply-input";
  replyInput.maxLength = 2000;
  replyInput.rows = 3;
  replyInput.placeholder = "Your message to the owner";
  const replyRow = make("div", "reply-row");
  const replySend = make("button", "btn btn-primary btn-small", "Send reply");
  replySend.type = "submit";
  const handBack = button("Hand back to the assistant");
  handBack.addEventListener("click", () => act("release"));
  replyRow.append(replySend, handBack);
  reply.append(replyLabel, replyInput, replyRow);
  reply.addEventListener("submit", (event) => {
    event.preventDefault();
    sendReply();
  });

  const body = make("div", "detail-body");
  root.append(head, badges, actions, note, reply, body);
  panel.els = { title, sub, badges, note, actions, reply, replyInput, replySend, body };

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !root.hidden) {
      closeDetail();
    }
  });
}

/** Open the panel on one renewal and load it. */
export async function openDetail(renewalId) {
  if (panel.id !== renewalId) {
    panel.id = renewalId;
    panel.key = "";
    panel.data = null;
    panel.selected = null;
    panel.note = null;
    panel.els.replyInput.value = "";
    panel.els.body.replaceChildren(make("p", "muted", "Loading..."));
  }
  panel.root.hidden = false;
  document.documentElement.classList.add("detail-open");
  await refreshDetail();
}

/** Close the panel. */
export function closeDetail() {
  panel.root.hidden = true;
  panel.id = null;
  panel.key = "";
  panel.data = null;
  panel.selected = null;
  document.documentElement.classList.remove("detail-open");
}

/** The renewal shown, or null. */
export function detailId() {
  return panel.id;
}

/** Forget everything (after a demo reset). */
export function resetDetail() {
  panel.docLinks.clear();
  closeDetail();
}

/** Re-read the open renewal and redraw it if anything changed. Called on every poll. */
export async function refreshDetail() {
  const id = panel.id;
  if (id === null) {
    return;
  }
  let data;
  try {
    data = await getJSON(`/api/console/renewals/${encodeURIComponent(id)}`);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      closeDetail();  // the renewal is gone (a reset renumbers the book)
      return;
    }
    throw error;
  }
  if (panel.id !== id) {
    return;  // another renewal was opened while this one loaded
  }
  if (data.policy) {
    await findDocumentLink(data);
  }
  const key = JSON.stringify([data, panel.selected, panel.note, panel.docLinks.get(data.renewal.v2_renewal_id) || null]);
  if (key === panel.key) {
    return;
  }
  panel.key = key;
  panel.data = data;
  draw();
}

function setNote(text, kind, at = "top") {
  panel.note = text ? { text, kind, at } : null;
}

function redraw() {
  panel.key = "";
  if (panel.data) {
    draw();
  }
}

// ---- actions in the panel ------------------------------------------------------

async function act(what) {
  const id = panel.id;
  if (id === null) {
    return;
  }
  const routes = {
    takeover: `/api/console/conversations/${id}/takeover`,
    release: `/api/console/conversations/${id}/release`,
    remind: `/api/console/renewals/${id}/remind`,
  };
  try {
    const result = await postJSON(routes[what], {});
    if (what === "remind") {
      if (result && result.sent) {
        setNote(`Reminder sent (step ${result.step}).`, "ok", "remind");
      } else {
        setNote(`Not sent: ${(result && result.reason) || "refused"}.`, "danger", "remind");
      }
    } else if (what === "takeover") {
      setNote("You have the conversation. The assistant stays silent until you hand back.", "ok");
    } else {
      setNote("Handed back. The assistant answers the owner again.", "ok");
    }
  } catch (error) {
    setNote(errorText(error), "danger", what === "remind" ? "remind" : "top");
  }
  redraw();
  await refreshDetail();
  panel.onChange();
}

async function sendReply() {
  const id = panel.id;
  const text = panel.els.replyInput.value.trim();
  if (id === null) {
    return;
  }
  if (!text) {
    setNote("Please type a message first.", "danger");
    redraw();
    return;
  }
  panel.els.replySend.disabled = true;
  try {
    const result = await postJSON(`/api/console/conversations/${id}/reply`, { text });
    if (result && result.sent && result.text_sent) {
      setNote("Sent to the owner, marked as from a team member.", "ok");
      panel.els.replyInput.value = "";
    } else if (result && result.sent) {
      setNote(result.reason || FOLLOWUP_NOTE, "warn");
    } else {
      setNote(`Not sent: ${(result && result.reason) || "refused"}`, "danger");
    }
  } catch (error) {
    setNote(errorText(error), "danger");
  } finally {
    panel.els.replySend.disabled = false;
  }
  redraw();
  await refreshDetail();
  panel.onChange();
}

/** The signed policy document link, from the renewed-policy JSON sent to the mock v2.0. */
async function findDocumentLink(data) {
  const v2Id = data.renewal.v2_renewal_id;
  if (panel.docLinks.has(v2Id)) {
    return;
  }
  try {
    const integration = await getJSON("/api/console/integration");
    const row = (integration.out || []).find((item) => item.kind === "renewed_policy" && item.renewal_id === v2Id);
    const url = row && row.payload && row.payload.documents && row.payload.documents.policy_pdf_url;
    panel.docLinks.set(v2Id, sameOriginUrl(url));
  } catch (error) {
    panel.docLinks.set(v2Id, null);
  }
}

// ---- drawing -------------------------------------------------------------------

function draw() {
  const data = panel.data;
  const summary = data.summary || {};
  const renewal = data.renewal || {};
  const els = panel.els;

  els.title.textContent = renewal.owner_name || "Renewal";
  els.sub.textContent = [summary.vehicle, summary.registration, summary.dealer_name].filter(Boolean).join(" · ");

  els.badges.replaceChildren(stateBadge(renewal.state));
  if (summary.luxury) {
    els.badges.append(make("span", "badge", "Luxury"));
  }
  if (summary.is_sample_history) {
    els.badges.append(make("span", "sim-label", "sample history"));
  }
  if (renewal.handled_by === "operator") {
    els.badges.append(make("span", "badge badge-warn", "Handed to a person: the assistant is silent"));
  }
  if (renewal.handoff_reason) {
    els.badges.append(make("span", "badge badge-info", `Reason: ${renewal.handoff_reason}`));
  }
  els.badges.append(make("span", "muted mono", renewal.v2_renewal_id || ""));

  // A note about the reminder is drawn right under the Send reminder button instead (RR-122).
  const topNote = panel.note && panel.note.at !== "remind" ? panel.note : null;
  els.note.hidden = !topNote;
  els.note.className = "detail-note" + (topNote ? ` is-${topNote.kind}` : "");
  els.note.textContent = topNote ? topNote.text : "";

  els.actions.replaceChildren();
  const withPerson = renewal.handled_by === "operator";
  // Offer Take over until a person has acted, even after an automatic handoff (RR-122).
  if (!withPerson || data.taken_over === false) {
    const take = button("Take over");
    take.addEventListener("click", () => act("takeover"));
    els.actions.append(take);
  }
  els.reply.hidden = !withPerson;

  els.body.replaceChildren(
    drawTimeline(data.timeline || []),
    drawConversation(data),
    drawNextReminder(data),
    drawConsent(data.consent || {}),
    drawQuotes(data.quotes),
    drawPayment(data.payment),
    drawPolicy(data),
    drawAudit(data.audit || []),
  );
}

function drawTimeline(marks) {
  const list = make("ol", "timeline");
  for (const mark of marks) {
    const item = make("li", "timeline-mark" + (mark.reached ? " is-reached" : ""));
    item.dataset.mark = mark.name || "";
    item.append(make("span", "timeline-dot"), make("span", "timeline-label", `${mark.name} ${mark.label}`));
    if (mark.reached) {
      item.append(make("span", "timeline-at", formatTime(mark.at, true)));
      if (mark.name !== "T0") {
        item.append(make("span", "timeline-gap muted", `+${formatDuration(mark.seconds_from_reminder)} from the reminder`));
      }
    } else {
      item.append(make("span", "timeline-at muted", "not yet"));
    }
    list.append(item);
  }
  const children = [list];
  const byName = Object.fromEntries(marks.map((mark) => [mark.name, mark]));
  if (byName.T5 && byName.T5.reached) {
    const total = byName.T5.seconds_from_reminder;
    const fromReply = byName.T1 && byName.T1.reached ? total - byName.T1.seconds_from_reminder : null;
    const lines = make("div", "timeline-totals");
    lines.append(
      make("div", "", `Reminder to policy: ${formatDuration(total)}`),
      make("div", "", `First reply to policy: ${formatDuration(fromReply)}`),
    );
    children.push(lines);
  }
  return section("Timeline", ...children);
}

/** The conversation with who said what, and refused sends in their place in time. */
function drawConversation(data) {
  const items = [];
  for (const message of data.conversation || []) {
    items.push({ at: message.at || "", order: 0, message });
  }
  for (const row of data.audit || []) {
    if (row.action === "send_refused" || row.action === "reminder_refused") {
      items.push({ at: row.at || "", order: 1, refused: row });
    }
  }
  items.sort((a, b) => (a.at < b.at ? -1 : a.at > b.at ? 1 : a.order - b.order));

  const list = make("div", "convo");
  if (!items.length) {
    list.append(make("p", "muted", "No messages yet."));
  }
  for (const item of items) {
    list.append(item.message ? messageRow(item.message) : refusedRow(item.refused));
  }
  const hint = make("p", "panel-note", "Click an assistant reply to see the tool calls and results behind it.");
  return section("Conversation", hint, list);
}

function refusedRow(row) {
  const detail = row.detail || {};
  const node = make("div", "msg-row is-refused");
  const head = make("div", "msg-head");
  head.append(
    make("span", "msg-who", row.action === "reminder_refused" ? "Reminder not sent" : "Message not sent"),
    make("span", "msg-at", formatTime(row.at)),
  );
  node.append(head, make("div", "msg-text", `Refused: ${detail.reason || "no reason given"}`));
  return node;
}

function isAssistantReply(message) {
  return message.direction === "out" && (message.answered_by === "model" || message.answered_by === "simulated");
}

function messageRow(message) {
  const body = message.body && typeof message.body === "object" ? message.body : {};
  const fromOwner = message.direction === "in";
  const who = SPEAKERS[message.answered_by] || (fromOwner ? "Owner" : "Assistant");
  const node = make("div", "msg-row " + (fromOwner ? "is-owner" : "is-out") + ` by-${message.answered_by || "unknown"}`);
  node.dataset.id = String(message.id);

  const head = make("div", "msg-head");
  head.append(make("span", "msg-who", who));
  if (message.answered_by === "model") {
    head.append(make("span", "badge badge-info", "Claude"));
  }
  if (message.template_name) {
    head.append(make("span", "badge", `template ${message.template_name}`));
  } else if (message.category) {
    head.append(make("span", "badge", message.category));
  }
  head.append(make("span", "msg-at", formatTime(message.at)));
  node.append(head);

  if (fromOwner && (message.kind === "button" || message.kind === "list")) {
    node.append(make("div", "msg-text", `Tapped "${body.text || body.id || ""}"`));
  } else if (body.text) {
    const selected = panel.selected === message.id;
    node.append(selected ? highlighted(String(body.text), message.sources || []) : make("div", "msg-text", body.text));
  }
  const extras = [];
  if (Array.isArray(body.buttons) && body.buttons.length) {
    extras.push("Buttons: " + body.buttons.map((item) => item.title).join(" · "));
  }
  if (Array.isArray(body.rows) && body.rows.length) {
    extras.push(`List "${body.list_button || "Options"}": ` + body.rows.map((item) => item.title).join(" · "));
  }
  if (body.link_url) {
    extras.push(`${body.link_title || "Link"}: payment link (signed link hidden)`);
  }
  if (body.document_name) {
    extras.push(`Document: ${body.document_name}`);
  }
  for (const text of extras) {
    node.append(make("div", "msg-extra", text));
  }
  if (message.answered_by === "operator" && message.template_name === "person_followup") {
    node.append(make("div", "msg-warn", FOLLOWUP_NOTE));
  }
  if (message.status && !["sent", "received", "delivered"].includes(message.status)) {
    node.append(make("div", "msg-warn", `Status: ${message.status}`));
  }

  if (isAssistantReply(message)) {
    node.classList.add("is-clickable");
    node.tabIndex = 0;
    node.setAttribute("role", "button");
    const count = (message.tool_calls || []).length;
    node.setAttribute("aria-expanded", panel.selected === message.id ? "true" : "false");
    node.title = "Show the tool calls and results behind this reply";
    const toggle = () => {
      panel.selected = panel.selected === message.id ? null : message.id;
      redraw();
    };
    node.addEventListener("click", (event) => {
      if (!event.target.closest(".msg-view")) {
        toggle();
      }
    });
    node.addEventListener("keydown", (event) => {
      if ((event.key === "Enter" || event.key === " ") && event.target === node) {
        event.preventDefault();
        toggle();
      }
    });
    if (panel.selected === message.id) {
      node.append(messageView(message));
    } else {
      node.append(make("div", "msg-more", `${count} tool ${count === 1 ? "call" : "calls"}: click to see them`));
    }
  }
  return node;
}

/** The reply text with each figure from `sources` marked and numbered (FR-43, P1). */
function highlighted(text, sources) {
  const node = make("div", "msg-text");
  const figures = sources
    .map((source, index) => ({ ...source, n: index + 1 }))
    .filter((source) => typeof source.figure === "string" && source.figure);
  let pos = 0;
  while (pos < text.length) {
    let earliest = null;
    for (const figure of figures) {
      const at = text.indexOf(figure.figure, pos);
      if (at >= 0 && (!earliest || at < earliest.at || (at === earliest.at && figure.figure.length > earliest.figure.figure.length))) {
        earliest = { at, figure };
      }
    }
    if (!earliest) {
      node.append(document.createTextNode(text.slice(pos)));
      break;
    }
    if (earliest.at > pos) {
      node.append(document.createTextNode(text.slice(pos, earliest.at)));
    }
    const mark = make("mark", "fig", earliest.figure.figure);
    mark.title = `${earliest.figure.tool}: ${earliest.figure.field}`;
    node.append(mark, make("sup", "fig-n", String(earliest.figure.n)));
    pos = earliest.at + earliest.figure.figure.length;
  }
  return node;
}

/** The message view: sources of each figure, then every tool call with its input and result. */
function messageView(message) {
  const view = make("div", "msg-view");
  const sources = message.sources || [];
  view.append(make("h4", "msg-view-title", "Where each figure comes from"));
  if (sources.length) {
    const table = make("table", "table sources-table");
    const head = make("tr");
    head.append(make("th", "", "#"), make("th", "", "Figure"), make("th", "", "Tool"), make("th", "", "Field"));
    table.append(make("thead"));
    table.firstChild.append(head);
    const tbody = make("tbody");
    sources.forEach((source, index) => {
      const row = make("tr");
      const figure = make("td");
      figure.append(make("mark", "fig", source.figure));
      row.append(make("td", "", String(index + 1)), figure, make("td", "mono", source.tool), make("td", "mono", source.field));
      tbody.append(row);
    });
    table.append(tbody);
    view.append(table);
  } else {
    view.append(make("p", "muted", "This reply states no figures."));
  }

  const calls = message.tool_calls || [];
  view.append(make("h4", "msg-view-title", `Tool calls (${calls.length})`));
  if (!calls.length) {
    view.append(make("p", "muted", "No tool was called for this reply."));
  }
  calls.forEach((call, index) => {
    const box = make("details", "tool-call");
    box.open = true;
    const summary = make("summary", "tool-call-name");
    summary.append(make("span", "mono", `${index + 1}. ${call.name}`));
    box.append(summary);
    box.append(make("div", "tool-call-label", "Input"), jsonBlock(call.input || {}));
    box.append(make("div", "tool-call-label", "Result"), jsonBlock(call.result === undefined ? null : call.result));
    view.append(box);
  });
  return view;
}

function drawNextReminder(data) {
  const preview = data.next_reminder;
  const queued = data.queued;
  const children = [];
  if (preview) {
    children.push(
      facts([
        ["Step", preview.step],
        ["Template", preview.template_name],
      ]),
      make("div", "preview-text", preview.text),
    );
  } else {
    children.push(make("p", "muted", "No reminder is left in the schedule."));
  }
  if (queued) {
    const at = formatTime(queued.release_at);
    const when = formatTime(queued.next_release_at || queued.release_at);
    const step = `A reminder (step ${queued.step})`;
    const words = {
      waiting: `${step} is queued and goes out at ${when}.`,
      scheduler_off: `${step} is queued for ${at}, but the scheduler is off, so it will not go out. It is checked again when the scheduler is on.`,
      sent_since: `${step} was queued, but that step has been sent since, so it will be dropped when the scheduler next runs. The schedule goes on with the next step.`,
      will_be_dropped: `${step} is queued but will be dropped when the scheduler next runs: ${queued.drop_reason || "it is no longer owed"}.`,
      paused: `${step} is queued, but a stop condition has paused the scheduler, so nothing goes out until it is reviewed.`,
      overdue: `${step} is queued. Its time (${at}) has passed and it goes out when the scheduler next runs, if it is still owed.`,
    };
    children.push(make("p", "msg-warn", words[queued.state] || `A reminder (step ${queued.step}) is queued.`));
  }
  if (!data.contactable && data.reason) {
    children.push(make("p", "msg-warn", `No reminder can be sent now: ${data.reason}`));
  }
  const send = button("Send reminder", "btn btn-primary btn-small");
  send.addEventListener("click", () => act("remind"));
  children.push(send);
  if (panel.note && panel.note.at === "remind") {
    const note = make("div", `detail-note is-${panel.note.kind} remind-note`, panel.note.text);
    note.setAttribute("role", "status");
    children.push(note);
  }
  return section("Next reminder", ...children);
}

function drawConsent(consent) {
  return section(
    "Consent record",
    facts([
      ["WhatsApp consent", consent.opted_in ? "Yes" : "No consent, not contacted"],
      ["Given on", consent.at ? formatTime(consent.at) : null],
      ["Source", consent.source],
      ["Opted out on", consent.opted_out_at ? formatTime(consent.opted_out_at) : null],
      ["Opt-out words", consent.opt_out_text],
    ]),
  );
}

function drawQuotes(quotes) {
  if (!quotes) {
    return section("Quotes", make("p", "muted", "No prices shown yet."));
  }
  const inputs = quotes.inputs || {};
  const table = make("table", "table");
  const head = make("tr");
  for (const label of ["Insurer", "Premium with GST", "Insured value", "Cashless at dealer workshop", ""]) {
    head.append(make("th", "", label));
  }
  const thead = make("thead");
  thead.append(head);
  const tbody = make("tbody");
  const rows = [...(quotes.quotes || [])].sort((a, b) => (a.premium?.total || 0) - (b.premium?.total || 0));
  for (const quote of rows) {
    const row = make("tr");
    const name = make("td");
    name.append(insurerBadge(quote.insurer_name || quote.insurer_code));
    const cashless = quote.cashless_at_dealer_workshop;
    row.append(
      name,
      make("td", "num", formatRupees(quote.premium && quote.premium.total)),
      make("td", "num", formatRupees(quote.idv)),
      make("td", "", cashless === true ? "Yes" : cashless === false ? "No" : "Not known"),
      make("td", "muted", quote.is_current_insurer ? "current insurer" : ""),
    );
    tbody.append(row);
  }
  table.append(thead, tbody);
  const children = [
    facts([
      ["Cover", inputs.cover_type],
      ["Add-ons", Array.isArray(inputs.addons) ? inputs.addons.join(", ") : null],
      ["No Claim Bonus", inputs.ncb_percent !== undefined ? `${inputs.ncb_percent}%` : null],
      ["Period", inputs.period_start ? `${formatTime(inputs.period_start)} to ${formatTime(inputs.period_end)}` : null],
      ["Prices held until", formatTime(quotes.valid_until)],
    ]),
    make("span", "sim-label", "Sample prices"),
    table,
  ];
  if (Array.isArray(inputs.unanswered) && inputs.unanswered.length) {
    children.push(make("p", "muted", `No price from: ${inputs.unanswered.join(", ")}`));
  }
  return section("Quotes", ...children);
}

function drawPayment(payment) {
  if (!payment) {
    return section("Payment", make("p", "muted", "No payment yet."));
  }
  return section(
    "Payment",
    facts([
      ["Status", payment.status],
      ["Amount", formatRupees(payment.amount)],
      ["Insurer", payment.insurer_code],
      ["Reference", payment.provider_ref],
      ["Attempts", payment.attempts],
      ["Method", payment.method],
      ["Paid at", payment.paid_at ? formatTime(payment.paid_at, true) : null],
    ]),
    make("span", "sim-label", "Simulated payment. No money moves."),
  );
}

function drawPolicy(data) {
  const policy = data.policy;
  if (!policy) {
    return section("Policy", make("p", "muted", "No policy issued yet."));
  }
  const info = policy.policy || {};
  const link = panel.docLinks.get((data.renewal || {}).v2_renewal_id);
  let doc;
  if (link) {
    doc = make("a", "", `${policy.policy_number}.pdf`);
    doc.href = link;
    doc.target = "_blank";
    doc.rel = "noopener noreferrer";
  } else {
    doc = make("span", "muted", `${policy.policy_number}.pdf (the signed link is in the owner's chat)`);
  }
  return section(
    "Policy",
    facts([
      ["Policy number", policy.policy_number],
      ["Insurer", info.insurer_name ? insurerBadge(info.insurer_name) : null],
      ["Period", info.start_date ? `${formatTime(info.start_date)} to ${formatTime(info.end_date)}` : null],
      ["Premium with GST", info.premium ? formatRupees(info.premium.total) : null],
      ["Issued at", formatTime(policy.issued_at, true)],
      ["Document", doc],
    ]),
    make("span", "sim-label", "Issuance: simulated (stand-in for v2.0)"),
  );
}

function drawAudit(rows) {
  const table = make("table", "table audit-mini");
  const head = make("tr");
  for (const label of ["Time", "Actor", "Action", "Detail"]) {
    head.append(make("th", "", label));
  }
  const thead = make("thead");
  thead.append(head);
  const tbody = make("tbody");
  for (const row of [...rows].reverse()) {
    const tr = make("tr");
    tr.append(
      make("td", "nowrap", formatTime(row.at, true)),
      make("td", "mono", row.actor),
      make("td", "mono", row.action),
      make("td", "mono audit-detail", JSON.stringify(row.detail || {})),
    );
    tbody.append(tr);
  }
  table.append(thead, tbody);
  const wrap = make("div", "table-wrap audit-wrap");
  wrap.append(table);
  return section(`Audit entries (${rows.length}, newest first)`, wrap);
}
