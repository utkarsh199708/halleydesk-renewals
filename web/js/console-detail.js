// The renewal detail drawer of the operations console (PRD section 6 item 6, FR-43, FR-34,
// FR-61), and the small helpers the console's main script shares.
//
// The drawer (#detail) opens one click from a book row, a handoff row, the pinned strip or an
// audit row and shows: the six-mark timeline, the conversation with who said what, sends that
// were refused with their reason, the next reminder with its Send button, the consent record,
// quotes, payment, policy with its document link, and the audit entries. While a person holds
// the conversation it also shows a reply box and a Hand back button. Opening an assistant reply
// shows the figures with their source and the tool calls (name, input, result) behind it.
//
// The drawer is a modal dialog: focus moves in, Tab cycles inside, Esc closes, and focus
// returns to the row or button that opened it.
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
  system: "Assistant",
};

/** The words on the buttons and rows of the fixed cards, for a tap whose text was not stored. */
const TAP_LABELS = {
  see_options: "See renewal options",
  remind_later: "Remind me later",
  not_my_car: "Not my car",
  compare: "Compare these options",
  help_me_choose: "Help me choose",
  see_all: "See all insurers",
  change_cover: "Change cover",
  something_wrong: "Something is wrong",
  talk_to_person: "Talk to a person",
  confirm_pay: "Confirm and pay",
  change: "Change something",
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

/** A button with its text and, optionally, an icon from the page's inline sprite. */
export function button(text, className = "btn btn-small", iconName = null) {
  const node = make("button", className);
  node.type = "button";
  if (iconName) {
    node.append(icon(iconName));
  }
  node.append(make("span", "btn-label", text));
  return node;
}

/** An icon cloned from the hidden template, pointing at one symbol of the inline sprite. */
export function icon(name) {
  const template = document.getElementById("tpl-icon");
  const node = template.content.firstElementChild.cloneNode(true);
  node.querySelector("use").setAttribute("href", `#i-${name}`);
  return node;
}

/** Set the words on a button built by `button()`, keeping its icon. */
export function setLabel(node, text) {
  if (!node) {
    return;
  }
  const label = node.querySelector(".btn-label");
  if (label) {
    label.textContent = text;
  } else {
    node.textContent = text;
  }
}

/** A column heading, with its scope, for the tables the scripts build. */
export function header(text, className = "") {
  const node = make("th", className, text);
  node.setAttribute("scope", "col");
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

/** A journey state as a badge. Issued and paid are ok; payment pending is info; the rest neutral. */
export function stateBadge(stateName) {
  const kind = { issued: " badge-ok", paid: " badge-ok", payment_pending: " badge-info" }[stateName] || "";
  return make("span", "badge" + kind, STATE_LABELS[stateName] || stateName || "-");
}

/** The initials of an owner's name, for the drawer avatar: "Rohan Mehta" -> "RM". */
function initials(name) {
  const words = String(name || "").trim().split(/\s+/).filter(Boolean);
  if (!words.length) {
    return "";
  }
  if (words.length === 1) {
    return words[0].slice(0, 2).toUpperCase();
  }
  return (words[0][0] + words[words.length - 1][0]).toUpperCase();
}

/** A value as formatted JSON in a code block. */
export function jsonBlock(value) {
  return make("pre", "code-block", JSON.stringify(value, null, 2));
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
function sameOriginLink(value) {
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

function simLine(text) {
  return make("span", "sim-line", text);
}

/** Set a control busy: disabled, spinner, and a plain pending label. */
function setBusy(control, label) {
  if (!control) {
    return;
  }
  control.disabled = true;
  control.classList.add("is-loading");
  control.setAttribute("aria-busy", "true");
  if (label) {
    setLabel(control, label);
  }
}

function clearBusy(control, label) {
  if (!control) {
    return;
  }
  control.disabled = false;
  control.classList.remove("is-loading");
  control.removeAttribute("aria-busy");
  if (label) {
    setLabel(control, label);
  }
}

function focusable(root) {
  const selector = [
    "a[href]",
    "button:not([disabled])",
    "textarea:not([disabled])",
    "input:not([disabled])",
    "select:not([disabled])",
    "summary",
    "[tabindex]:not([tabindex=\"-1\"])",
  ].join(",");
  return Array.from(root.querySelectorAll(selector)).filter((node) => node.offsetParent !== null || node === document.activeElement);
}

// ---- the drawer -------------------------------------------------------------

const panel = {
  root: null,
  panelEl: null,
  id: null,            // the renewal shown
  key: "",             // the last data drawn, to skip redrawing when nothing changed
  data: null,
  selected: null,      // the message id open in the message view
  note: null,          // {text, kind} after an action in the drawer
  docLinks: new Map(), // renewal v2 id -> signed policy document link from the Integration data
  trigger: null,       // the row or button that opened the drawer
  closing: false,
  closeTimer: null,
  onChange: () => {},
  onVisibility: () => {},
  els: {},
};

/** Build the drawer's fixed parts once. `options.onChange` runs after an action that changes data. */
export function initDetail(options = {}) {
  panel.onChange = options.onChange || (() => {});
  panel.onVisibility = options.onVisibility || (() => {});
  panel.root = document.getElementById("detail");
  const root = panel.root;
  root.replaceChildren();

  const backdrop = make("div", "drawer-backdrop");
  backdrop.setAttribute("aria-hidden", "true");
  backdrop.addEventListener("click", () => closeDetail());

  const panelEl = make("div", "drawer-panel");
  panelEl.setAttribute("role", "dialog");
  panelEl.setAttribute("aria-modal", "true");
  panelEl.setAttribute("aria-labelledby", "detail-title");
  panelEl.setAttribute("aria-describedby", "detail-sub");

  const head = make("div", "drawer-head");
  const avatar = make("span", "drawer-avatar");
  avatar.setAttribute("aria-hidden", "true");
  const titles = make("div", "drawer-titles");
  const title = make("h2", "drawer-title", "Renewal");
  title.id = "detail-title";
  title.tabIndex = -1;
  const meta = make("div", "drawer-meta");
  const state = make("span", "drawer-state");
  const sub = make("div", "drawer-sub");
  sub.id = "detail-sub";
  meta.append(state, sub);
  titles.append(title, meta);
  const close = button("Close", "btn btn-secondary btn-small drawer-close", "close");
  close.setAttribute("aria-label", "Close the renewal detail");
  close.addEventListener("click", () => closeDetail());
  head.append(avatar, titles, close);

  const body = make("div", "drawer-body detail-body");
  const badges = make("div", "detail-badges");
  const note = make("div", "notice detail-note");
  note.hidden = true;
  const actions = make("div", "detail-actions");
  const reply = buildReplyForm();
  const content = make("div", "detail-content");

  body.append(badges, note, actions, reply, content);
  panelEl.append(head, body);
  root.append(backdrop, panelEl);
  panel.panelEl = panelEl;
  panel.els = { avatar, title, sub, state, close, body, badges, note, actions, reply, replyInput: reply.fields.replyInput, replySend: reply.fields.replySend, content };

  root.hidden = true;
  document.addEventListener("keydown", onKeydown);
}

function buildReplyForm() {
  const reply = make("form", "reply-box");
  reply.autocomplete = "off";
  reply.hidden = true;
  const label = make("label", "field-label", "Reply as a team member");
  label.htmlFor = "detail-reply-input";
  const input = make("textarea", "textarea reply-input");
  input.id = "detail-reply-input";
  input.name = "replyInput";
  input.maxLength = 2000;
  input.rows = 3;
  input.placeholder = "Your message to the owner";
  const row = make("div", "reply-row");
  const send = make("button", "btn btn-primary btn-small", "Send reply");
  send.type = "submit";
  const handBack = button("Hand back to the assistant", "btn btn-secondary btn-small", "handback");
  handBack.addEventListener("click", () => act("release", handBack));
  row.append(send, handBack);
  reply.append(label, input, row);
  reply.fields = { replyInput: input, replySend: send };
  reply.addEventListener("submit", (event) => {
    event.preventDefault();
    sendReply(send);
  });
  return reply;
}

function onKeydown(event) {
  if (!panel.root || panel.root.hidden) {
    return;
  }
  if (event.key === "Escape") {
    event.preventDefault();
    closeDetail();
    return;
  }
  if (event.key !== "Tab" || panel.closing) {
    return;
  }
  const items = focusable(panel.panelEl);
  if (!items.length) {
    return;
  }
  const first = items[0];
  const last = items[items.length - 1];
  const inside = panel.panelEl.contains(document.activeElement);
  if (event.shiftKey && (!inside || document.activeElement === first)) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && (!inside || document.activeElement === last)) {
    event.preventDefault();
    first.focus();
  }
}

/** Open the drawer on one renewal and load it. `trigger` is the row or button to return focus to. */
export async function openDetail(renewalId, trigger = null) {
  if (panel.closing) {
    window.clearTimeout(panel.closeTimer);
    panel.root.classList.remove("is-closing");
    panel.closing = false;
  }
  const same = panel.id === renewalId && !panel.root.hidden;
  if (!same) {
    panel.id = renewalId;
    panel.key = "";
    panel.data = null;
    panel.selected = null;
    panel.note = null;
    panel.trigger = trigger || (document.activeElement instanceof HTMLElement ? document.activeElement : null);
    panel.els.replyInput.value = "";
    panel.els.body.scrollTop = 0;  // a new renewal opens at its own top, not the last one's place
    showLoading();
  }
  panel.root.hidden = false;
  document.documentElement.classList.add("drawer-open");
  const shell = document.querySelector(".console-body");
  if (shell) {
    shell.inert = true;
  }
  panel.els.close.focus({ preventScroll: true });
  try {
    await refreshDetail();
  } catch (error) {
    if (panel.id !== renewalId) {
      return;
    }
    setNote(errorText(error), "danger");
    panel.els.content.replaceChildren(make("p", "muted", "The renewal could not be loaded. Trying again..."));
    renderNote();
  }
  panel.onVisibility(true);
}

/** Close the drawer. Focus returns to the trigger when it was inside the drawer. */
export function closeDetail() {
  if (!panel.root || panel.root.hidden || panel.closing) {
    return;
  }
  const active = document.activeElement;
  const restore = panel.root.contains(active) || active === document.body || active === null;
  panel.closing = true;
  panel.root.classList.add("is-closing");
  panel.closeTimer = window.setTimeout(() => {
    panel.root.hidden = true;
    panel.root.classList.remove("is-closing");
    panel.closing = false;
    panel.id = null;
    panel.key = "";
    panel.data = null;
    panel.selected = null;
    panel.note = null;
    document.documentElement.classList.remove("drawer-open");
    const shell = document.querySelector(".console-body");
    if (shell) {
      shell.inert = false;
    }
    if (restore) {
      const target = panel.trigger && panel.trigger.isConnected
        ? panel.trigger
        : document.getElementById("book-title");
      if (target) {
        target.focus({ preventScroll: true });
      }
    }
    panel.trigger = null;
    panel.onVisibility(false);
  }, 170);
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

function showLoading() {
  const els = panel.els;
  els.title.textContent = "Renewal";
  els.avatar.textContent = "";
  els.state.replaceChildren();
  els.sub.textContent = "";
  els.badges.replaceChildren();
  els.note.hidden = true;
  els.actions.replaceChildren();
  els.reply.hidden = true;
  const skeleton = make("div", "detail-skeleton");
  skeleton.setAttribute("aria-hidden", "true");
  for (let index = 0; index < 3; index += 1) {
    skeleton.append(make("span", "skeleton skeleton--text"));
  }
  els.content.replaceChildren(skeleton);
}

/** A note for the drawer. `at: "remind"` draws it right under the Send reminder button (RR-122). */
function setNote(text, kind, at = "top") {
  panel.note = text ? { text, kind, at } : null;
}

function renderNote() {
  const els = panel.els;
  // A note about the reminder is drawn right under the Send reminder button instead (RR-122).
  const topNote = panel.note && panel.note.at !== "remind" ? panel.note : null;
  els.note.hidden = !topNote;
  const kind = topNote ? topNote.kind : "info";
  els.note.className = "notice detail-note" + (topNote ? ` notice--${kind}` : "");
  els.note.replaceChildren();
  if (!topNote) {
    return;
  }
  const mark = icon(kind === "ok" ? "check" : kind === "danger" || kind === "warn" ? "alert" : "info");
  mark.classList.add("notice-icon");
  const text = make("span", "notice-text", panel.note.text);
  text.setAttribute("role", kind === "danger" ? "alert" : "status");
  text.setAttribute("aria-live", kind === "danger" ? "assertive" : "polite");
  const dismiss = make("button", "notice-dismiss");
  dismiss.type = "button";
  dismiss.setAttribute("aria-label", "Dismiss");
  dismiss.append(icon("close"));
  dismiss.addEventListener("click", () => {
    panel.note = null;
    renderNote();
  });
  els.note.append(mark, text, dismiss);
}

function redraw() {
  panel.key = "";
  if (panel.data) {
    draw();
  } else {
    renderNote();
  }
}

// ---- actions in the drawer ------------------------------------------------------

async function act(what, control) {
  const id = panel.id;
  if (id === null) {
    return;
  }
  const routes = {
    takeover: `/api/console/conversations/${id}/takeover`,
    release: `/api/console/conversations/${id}/release`,
    remind: `/api/console/renewals/${id}/remind`,
  };
  const labels = { takeover: "Taking over...", release: "Handing back...", remind: "Sending..." };
  const restore = { takeover: "Take over", release: "Hand back to the assistant", remind: "Send reminder" };
  setBusy(control, labels[what]);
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
  } finally {
    clearBusy(control, restore[what]);
  }
  redraw();
  await refreshDetail();
  if (what === "takeover" && !panel.els.reply.hidden) {
    panel.els.replyInput.focus({ preventScroll: true });
  } else if (what === "release") {
    panel.els.title.focus({ preventScroll: true });
  }
  panel.onChange();
}

async function sendReply(control) {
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
  setBusy(control, "Sending...");
  try {
    const result = await postJSON(`/api/console/conversations/${id}/reply`, { text });
    if (result && result.sent && result.text_sent) {
      setNote("Sent to the owner, marked as from a team member.", "ok");
      panel.els.replyInput.value = "";
    } else if (result && result.sent) {
      setNote(result.reason || FOLLOWUP_NOTE, "warn");
    } else {
      setNote(`Refused: ${(result && result.reason) || "the message was refused"}.`, "danger");
    }
  } catch (error) {
    setNote(errorText(error), "danger");
  } finally {
    clearBusy(control, "Send reply");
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
    const link = row && row.payload && row.payload.documents && row.payload.documents.policy_pdf_url;
    panel.docLinks.set(v2Id, sameOriginLink(link));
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

  const owner = renewal.owner_name || "Renewal";
  els.title.textContent = owner;
  els.avatar.textContent = initials(owner);
  const state = stateBadge(renewal.state);
  state.classList.add("badge-dot");
  els.state.replaceChildren(state);
  els.sub.textContent = [summary.registration, summary.dealer_name].filter(Boolean).join(" · ");

  els.badges.replaceChildren();
  if (summary.luxury) {
    els.badges.append(make("span", "badge badge-outline", "Luxury"));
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
  els.badges.append(make("span", "detail-id", renewal.v2_renewal_id || ""));
  renderNote();

  els.actions.replaceChildren();
  const withPerson = renewal.handled_by === "operator";
  // Offer Take over until a person has acted, even after an automatic handoff (RR-122).
  if (!withPerson || data.taken_over === false) {
    const take = button("Take over", "btn btn-primary btn-small", "takeover");
    take.addEventListener("click", () => act("takeover", take));
    els.actions.append(take);
  }
  els.reply.hidden = !withPerson;

  const scroll = els.body.scrollTop;
  els.content.replaceChildren(
    drawTimeline(data.timeline || []),
    drawNcbRescue(data.ncb_rescue),
    drawConversation(data),
    drawNextReminder(data),
    drawConsent(data.consent || {}),
    drawConnectedCar(data.connected_car || {}),
    drawQuotes(data.quotes),
    drawPayment(data.payment),
    drawPolicy(data),
    drawAudit(data.audit || []),
  );
  markTimelineRail();
  els.body.scrollTop = scroll;
}

/** Paint the vertical rail accent down to the last reached mark. */
function markTimelineRail() {
  const list = panel.els.content.querySelector(".detail-timeline");
  if (!list) {
    return;
  }
  const dots = list.querySelectorAll(".stepper-step.is-done .stepper-dot");
  if (dots.length < 2) {
    return;
  }
  const last = dots[dots.length - 1];
  const listRect = list.getBoundingClientRect();
  const dotRect = last.getBoundingClientRect();
  list.style.setProperty("--rail-done", `${Math.round(dotRect.top - listRect.top + dotRect.height / 2)}px`);
}

function drawTimeline(marks) {
  const list = make("ol", "stepper stepper--vertical detail-timeline");
  let currentFound = false;
  for (const mark of marks) {
    const current = !mark.reached && !currentFound;
    if (current) {
      currentFound = true;
    }
    const item = make("li", "stepper-step timeline-step" + (mark.reached ? " is-done" : current ? " is-current" : ""));
    item.dataset.mark = mark.name || "";
    if (current) {
      item.setAttribute("aria-current", "step");
    }
    const dot = make("span", "stepper-dot");
    dot.setAttribute("aria-hidden", "true");
    const body = make("div", "timeline-body");
    body.append(make("span", "stepper-label", mark.label));
    if (mark.reached && mark.name !== "T0") {
      body.append(make("span", "timeline-gap", `+${formatDuration(mark.seconds_from_reminder)} from the reminder`));
    }
    item.append(dot, body, make("span", "stepper-time", mark.reached ? formatTime(mark.at, true) : "not yet"));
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
  const hint = make("p", "panel-note", "Open an assistant reply to see the tool calls and results behind it.");
  return section("Conversation", hint, list);
}

function refusedRow(row) {
  const detail = row.detail || {};
  const node = make("div", "msg msg-refused");
  const notice = make("div", "notice notice--danger msg-refused");
  notice.append(
    make("span", "notice-title", row.action === "reminder_refused" ? "Reminder not sent" : "Message not sent"),
    document.createTextNode(" "),
    make("span", "notice-text", `Refused: ${detail.reason || "no reason given"} · ${formatTime(row.at)}`),
  );
  node.append(notice);
  return node;
}

function isAssistantReply(message) {
  return message.direction === "out" && (message.answered_by === "model" || message.answered_by === "simulated");
}

function messageRow(message) {
  const body = message.body && typeof message.body === "object" ? message.body : {};
  const fromOwner = message.direction === "in";
  const who = SPEAKERS[message.answered_by] || (fromOwner ? "Owner" : "Assistant");
  // msg-row, is-owner / is-out and by-<answered_by> are kept from the earlier thread markup:
  // other scripts and the checks read them (RR-135).
  const node = make(
    "div",
    "msg msg-row " + (fromOwner ? "msg-out-owner is-owner" : "msg-in is-out") + ` by-${message.answered_by || "unknown"}`,
  );
  node.dataset.id = String(message.id);

  const bubble = make("div", "bubble msg-bubble");
  if (!fromOwner && ["simulated", "operator", "model"].includes(message.answered_by)) {
    const label = make("span", "bubble-label", message.answered_by === "model" ? "Claude" : who);
    if (message.answered_by === "simulated") {
      label.classList.add("is-simulated");
    }
    bubble.append(label);
  }

  if (fromOwner && (message.kind === "button" || message.kind === "list")) {
    const tapped = body.text || TAP_LABELS[body.id] || body.id || "";
    bubble.append(make("div", "bubble-text", `Tapped "${tapped}"`));
  } else if (body.text) {
    const selected = panel.selected === message.id;
    if (selected) {
      const mark = highlighted(String(body.text), message.sources || []);
      mark.classList.add("bubble-text");
      bubble.append(mark);
    } else {
      bubble.append(make("div", "bubble-text", body.text));
    }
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
    bubble.append(make("div", "msg-extra", text));
  }
  if (message.answered_by === "operator" && message.template_name === "person_followup") {
    bubble.append(make("div", "msg-warn", FOLLOWUP_NOTE));
  }
  if (message.status && !["sent", "received", "delivered"].includes(message.status)) {
    bubble.append(make("div", "msg-warn", `Status: ${message.status}`));
  }

  const meta = make("div", "bubble-meta");
  if (message.template_name) {
    meta.append(make("span", "bubble-tag" + (/^[a-z_]+$/.test(message.template_name) ? " is-template" : ""), message.template_name));
  } else if (message.category) {
    meta.append(make("span", "bubble-tag", message.category));
  }
  // RR-135: who answered, rules or model. Owner and person rows get no label.
  if (!fromOwner && message.answered_by !== "operator") {
    const kind = message.answered_by === "model" ? "model" : "rules";
    const tag = make("span", "answered-by", `answered by ${kind}`);
    tag.dataset.kind = kind;
    meta.append(tag);
  }
  meta.append(make("span", "", formatTime(message.at)));
  bubble.append(meta);
  node.append(bubble);

  if (isAssistantReply(message)) {
    const count = (message.tool_calls || []).length;
    bubble.classList.add("msg-bubble-clickable");
    bubble.tabIndex = 0;
    bubble.setAttribute("role", "button");
    bubble.setAttribute("aria-expanded", panel.selected === message.id ? "true" : "false");
    bubble.title = "Show the tool calls and results behind this reply";
    const toggle = () => {
      panel.selected = panel.selected === message.id ? null : message.id;
      redraw();
    };
    bubble.addEventListener("click", toggle);
    bubble.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        toggle();
      }
    });
    const meta = make("div", "msg-row-meta");
    meta.append(make("span", "msg-more", `${count} tool ${count === 1 ? "call" : "calls"}`));
    node.append(meta);
    if (panel.selected === message.id) {
      node.append(messageView(message));
    }
  }
  return node;
}

/** The reply text with each figure from `sources` marked and numbered (FR-43, P1). */
function highlighted(text, sources) {
  const node = make("div");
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
    head.append(header("#"), header("Figure"), header("Tool"), header("Field"));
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
    const wrap = make("div", "table-wrap");
    wrap.append(table);
    view.append(wrap);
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
    const summary = make("summary");
    summary.append(make("span", "mono", `${index + 1}. ${call.name}`));
    box.append(summary);
    box.append(make("div", "tool-call-label", "Input"), jsonBlock(call.input || {}));
    box.append(make("div", "tool-call-label", "Result"), jsonBlock(call.result === undefined ? null : call.result));
    view.append(box);
  });
  return view;
}

/** RR-169: days until NCB is lost and the rupee value at stake from the owner's quote. */
function drawNcbRescue(view) {
  if (!view) {
    return section("No Claim Bonus rescue", make("p", "muted", "No NCB rescue data."));
  }
  const outcomeLabels = {
    renewed: "Renewed (before expiry)",
    recovered: "Recovered (renewed after lapse)",
    lapsed: "Lapsed (NCB window ended)",
    at_risk: "At risk (NCB still keepable)",
    none: "None",
  };
  const days = view.days_until_ncb_loss;
  const daysLabel =
    days === null || days === undefined
      ? null
      : days < 0
        ? `Lost ${Math.abs(days)} day${Math.abs(days) === 1 ? "" : "s"} ago`
        : days === 0
          ? "Lost today if not renewed"
          : `${days} day${days === 1 ? "" : "s"} left`;
  const stake =
    view.ncb_rupees_at_stake || view.ncb_rupees_at_stake === 0
      ? `₹${Number(view.ncb_rupees_at_stake).toLocaleString("en-IN")}`
      : null;
  const note = view.windows_confirmed_against_irdai
    ? null
    : "Grace windows are configurable placeholders; confirm against IRDAI text before production.";
  const children = [
    facts([
      ["Days until NCB lost", daysLabel],
      ["Rupee value at stake", stake],
      ["NCB on policy", view.ncb_percent != null ? `${view.ncb_percent}%` : null],
      ["NCB loss date", view.ncb_loss_date],
      ["Vehicle class", view.vehicle_class],
      ["Grace window", view.grace_days != null ? `${view.grace_days} days` : null],
      ["Outcome", outcomeLabels[view.outcome] || view.outcome],
    ]),
  ];
  if (note) {
    children.push(make("p", "panel-note", note));
  }
  return section("No Claim Bonus rescue", ...children);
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
      retrying: `${step} is waiting for a retry: the channel did not take it. It is tried again at ${when}, if it is still owed.`,
    };
    children.push(make("p", "msg-warn", words[queued.state] || `A reminder (step ${queued.step}) is queued.`));
    if (queued.retry) {
      const retry = queued.retry;
      children.push(
        make(
          "p",
          "muted",
          `Try ${retry.tries} of ${retry.max_tries} failed: ${retry.last_reason} After try ${retry.max_tries} it is dropped with its last reason.`,
        ),
      );
    }
  }
  if (!data.contactable && data.reason) {
    children.push(make("p", "msg-warn", `No reminder can be sent now: ${data.reason}`));
  }
  const send = button("Send reminder", "btn btn-secondary btn-small", "send");
  send.addEventListener("click", () => act("remind", send));
  children.push(send);
  if (panel.note && panel.note.at === "remind") {
    const kind = panel.note.kind;
    const note = make("div", `notice detail-note notice--${kind} remind-note`);
    note.append(make("span", "notice-text", panel.note.text));
    note.setAttribute("role", kind === "danger" ? "alert" : "status");
    children.push(note);
  }
  const node = section("Next reminder", ...children);
  node.classList.add("next-reminder");
  return node;
}

function drawConsent(consent) {
  return section(
    "Consent",
    facts([
      ["WhatsApp consent", consent.opted_in ? "Yes" : "No consent, not contacted"],
      ["Given on", consent.at ? formatTime(consent.at) : null],
      ["Source", consent.source],
      ["Opted out on", consent.opted_out_at ? formatTime(consent.opted_out_at) : null],
      ["Opt-out words", consent.opt_out_text],
    ]),
  );
}

/** RR-178: imported OEM driving score and the programme own-damage benefit (subject to the insurer). */
function drawConnectedCar(view) {
  if (!view || !view.enabled) {
    return section("Connected-car score", make("p", "muted", "Feature off (RENEWALS_CONNECTED_CAR_SCORE)."));
  }
  const score = view.score;
  if (!score) {
    return section("Connected-car score", make("p", "muted", "No imported OEM driving score on this renewal."));
  }
  const benefit = view.benefit || {};
  const rows = [
    ["Driving score", String(score.value)],
    ["OEM / programme", score.oem || score.programme_id || null],
    ["Score as of", score.as_of || null],
    ["Import source", score.mock_import ? "Mocked OEM import (demo)" : score.source],
    ["OEM data agreement", view.oem_agreement_in_place ? "In place" : "Not set — do not demo as live"],
    [
      "Eligible OD benefit",
      benefit.eligible
        ? `${benefit.range_label} (${benefit.subject_to_insurer_label || "Subject to the insurer"})`
        : benefit.range_label || "None under programme terms",
    ],
  ];
  const children = [facts(rows)];
  for (const line of view.lines || []) {
    children.push(make("p", "muted", line));
  }
  return section("Connected-car score", ...children);
}

function drawQuotes(quotes) {
  if (!quotes) {
    return section("Quote set", make("p", "muted", "No prices shown yet."));
  }
  const inputs = quotes.inputs || {};
  const table = make("table", "table");
  const head = make("tr");
  for (const label of ["Insurer", "Premium with GST", "Insured value", "Cashless at dealer workshop", ""]) {
    head.append(header(label));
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
  const wrap = make("div", "table-wrap");
  wrap.append(table);
  const children = [
    simLine("Sample prices: sample rate card (stand-in for v2.0)"),
    facts([
      ["Cover", inputs.cover_type],
      ["Add-ons", Array.isArray(inputs.addons) ? inputs.addons.join(", ") : null],
      ["No Claim Bonus", inputs.ncb_percent !== undefined ? `${inputs.ncb_percent}%` : null],
      ["Period", inputs.period_start ? `${formatTime(inputs.period_start)} to ${formatTime(inputs.period_end)}` : null],
      ["Prices held until", formatTime(quotes.valid_until)],
    ]),
    wrap,
  ];
  if (Array.isArray(inputs.unanswered) && inputs.unanswered.length) {
    children.push(make("p", "muted", `No price from: ${inputs.unanswered.join(", ")}`));
  }
  return section("Quote set", ...children);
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
      ["Reference", payment.provider_ref ? make("span", "mono", payment.provider_ref) : null],
      ["Attempts", payment.attempts],
      ["Method", payment.method],
      ["Paid at", payment.paid_at ? formatTime(payment.paid_at, true) : null],
    ]),
    simLine("Simulated payment. No money moves."),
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
    doc = make("a", "mono", `${policy.policy_number}.pdf`);
    doc.href = link;
    doc.target = "_blank";
    doc.rel = "noopener noreferrer";
  } else {
    doc = make("span", "muted mono", `${policy.policy_number}.pdf (the signed link is in the owner's chat)`);
  }
  return section(
    "Policy",
    facts([
      ["Policy number", make("span", "mono", policy.policy_number)],
      ["Insurer", info.insurer_name ? insurerBadge(info.insurer_name) : null],
      ["Period", info.start_date ? `${formatTime(info.start_date)} to ${formatTime(info.end_date)}` : null],
      ["Premium with GST", info.premium ? formatRupees(info.premium.total) : null],
      ["Issued at", formatTime(policy.issued_at, true)],
      ["Document", doc],
    ]),
    simLine("Issuance: simulated (stand-in for v2.0)"),
  );
}

function drawAudit(rows) {
  const table = make("table", "table");
  const head = make("tr");
  for (const label of ["Time", "Actor", "Action", "Detail"]) {
    head.append(header(label));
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
  const wrap = make("div", "table-wrap audit-mini-wrap");
  wrap.append(table);
  return section("Audit", wrap);
}
