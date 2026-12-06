// The owner's phone (/phone): a simulated chat channel in the browser (PRD 4.4, 8, D-2, D-3).
//
// * The owner switcher lists the conversations from GET /api/sim/conversations, the
//   demo's lead owners first.
// * The chat polls GET /api/sim/conversations/{id}/messages?after=<last id> every second.
//   Its X-Demo-Reset header changes with every demo reset; when it does, the chat is
//   drawn again from the new seed on that same poll.
// * Typed text posts {kind: "text"}; a tap on a quick reply or a sheet row posts
//   {kind: "button" | "list", id}. The owner's own message shows at once in a pending
//   state, and a typing indicator runs while the post is pending.
//
// Every piece of message text is written with textContent. Nothing here builds HTML
// from a string, so text in a message can never become markup or a script.

import { getJSON, getJSONWithHeaders, postJSON, poll, markReady, ApiError } from "/js/api.js";

const POLL_MS = 1000;
const RESET_HEADER = "X-Demo-Reset";  // changes with every demo reset: checked on every poll
const FULL_CHECK_EVERY = 10;     // every tenth poll also re-reads the whole chat, a backstop for a lost message
const MAX_TEXT = 2000;           // characters, the same cap as the server (FR-56)
const COUNT_FROM = 1800;         // show the character count from here
const COUNT_WARN = 1900;         // amber count from here
// Ananya first: her chat is already seeded, so a forwarded link never opens on an empty phone
// (RR-191). The founder switches to Rohan Mehta before sending his reminder in the live script.
const LEAD_OWNERS = ["Ananya Deshpande", "Rohan Mehta"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const SHEET_CLOSE_MS = 160;      // the sheet's leave animation in base.css (--dur-2)

const LABELS = {
  simulated: "Simulated assistant",
  operator: "Team member",
};

// A tap during a handoff is answered with this line; the handoff message asks the owner to wait.
const PAUSED_TEXT = /buttons are paused|stay quiet until .*hand/i;

const el = {
  switcher: document.getElementById("owner-switcher"),
  chat: document.getElementById("chat"),
  empty: document.getElementById("chat-empty"),
  composer: document.getElementById("composer"),
  input: document.getElementById("composer-input"),
  count: document.getElementById("composer-count"),
  send: document.querySelector(".composer-send"),
  notice: document.getElementById("notice"),
  paused: document.getElementById("paused"),
  app: document.querySelector(".phone-app"),
  sheet: document.getElementById("sheet"),
  sheetTitle: document.getElementById("sheet-title"),
  sheetRows: document.getElementById("sheet-rows"),
};

const state = {
  conversations: [],
  current: null,     // the conversation shown: {id, gen, lastId, ids: Set, lastDay, loaded}
  gen: 0,            // bumped on every switch, so late answers for another chat are dropped
  pending: [],       // the owner's messages shown before the server has stored them: {text, node}
  sending: false,
  typing: null,      // the typing indicator's node while it is shown
  polls: 0,
  resetMark: null,   // the X-Demo-Reset value the chat on screen was drawn from
  ready: false,
  noticeKind: null,  // "poll" or "send": which problem the notice is about
  paused: false,     // a team member holds the conversation, so taps answer with a pause note
  sheetOpener: null, // the list button that opened the sheet, so focus can return
  sheetTimer: null,
};

// ---- small helpers ------------------------------------------------------

/** Make an element with a class and, optionally, its text (always as textContent). */
function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) {
    node.className = className;
  }
  if (text !== undefined && text !== null) {
    node.textContent = String(text);
  }
  return node;
}

/** Clone a static inline-SVG icon from the hidden templates in phone.html (never built in JS). */
function icon(name) {
  const template = document.getElementById("tpl-" + name);
  if (!template) {
    const spacer = make("span", "icon-fallback");
    spacer.setAttribute("aria-hidden", "true");
    return spacer;
  }
  return template.content.firstElementChild.cloneNode(true);
}

/** A link target we are willing to open: http or https only, resolved against this page. */
function safeUrl(value) {
  if (typeof value !== "string" || !value) {
    return null;
  }
  try {
    const url = new URL(value, window.location.href);
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
  } catch (error) {
    return null;
  }
}

/** "2026-11-25T23:05:00+05:30" -> {day: "25 Nov 2026", time: "11:05 pm"}, read from the text itself. */
function when(at) {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(String(at || ""));
  if (!match) {
    return { day: "", time: "" };
  }
  const [, year, month, date, hours, minutes] = match;
  const hour = Number(hours);
  const twelve = hour % 12 === 0 ? 12 : hour % 12;
  return {
    day: `${Number(date)} ${MONTHS[Number(month) - 1] || ""} ${year}`,
    time: `${twelve}:${minutes} ${hour < 12 ? "am" : "pm"}`,
  };
}

function nearBottom() {
  const chat = el.chat;
  return chat.scrollHeight - chat.scrollTop - chat.clientHeight < 80;
}

function scrollToBottom() {
  el.chat.scrollTop = el.chat.scrollHeight;
}

// ---- the notice ---------------------------------------------------------

function showNotice(text, kind, isError = false) {
  el.notice.textContent = text;
  el.notice.className = "phone-notice notice " + (isError ? "notice--danger" : "notice--info");
  el.notice.setAttribute("role", isError ? "alert" : "status");
  el.notice.hidden = false;
  state.noticeKind = kind;
}

function clearNotice(kind) {
  if (!kind || state.noticeKind === kind) {
    el.notice.hidden = true;
    el.notice.textContent = "";
    state.noticeKind = null;
  }
}

function errorText(error) {
  if (error instanceof ApiError && error.status === 0) {
    return "Cannot reach the demo server. Trying again...";
  }
  if (error instanceof ApiError && error.status >= 500) {
    return "The demo server had a problem. Trying again...";
  }
  return (error && error.message) || "Something went wrong. Trying again...";
}

// ---- the handoff pause ---------------------------------------------------

/** Show or hide the "a team member has this conversation" strip for the current chat. */
function setPaused(on) {
  state.paused = Boolean(on);
  el.paused.hidden = !state.paused;
}

/** A person holding the conversation pauses the taps; an assistant reply resumes them. */
function notePaused(message) {
  if (message.direction === "in") {
    return;  // the owner's own message never changes who is handling the conversation
  }
  const body = message.body && typeof message.body === "object" ? message.body : {};
  if (message.answered_by === "operator") {
    setPaused(true);
  } else if (message.answered_by === "simulated" || message.answered_by === "model") {
    setPaused(false);
  } else if (PAUSED_TEXT.test(String(body.text || ""))) {
    setPaused(true);
  }
}

// ---- the owner switcher -------------------------------------------------

/** The lead owners first (in the demo script's order), then the rest as the server listed them. */
function ordered(list) {
  const leads = [];
  for (const name of LEAD_OWNERS) {
    const found = list.find((item) => item.owner_name === name);
    if (found) {
      leads.push(found);
    }
  }
  return [...leads, ...list.filter((item) => !leads.includes(item))];
}

function optionLabel(item) {
  return [item.owner_name, item.vehicle, item.registration].filter(Boolean).join(" · ");
}

function fillSwitcher(list, selectedId) {
  const select = el.switcher;
  select.replaceChildren();
  if (!list.length) {
    select.append(make("option", "", "No conversations yet"));
    select.disabled = true;
    return;
  }
  select.disabled = false;
  const cast = list.filter((item) => !item.is_sample_history);
  const history = list.filter((item) => item.is_sample_history);
  const groups = history.length ? [["Demo owners", cast], ["Sample history", history]] : [[null, cast]];
  for (const [label, items] of groups) {
    if (!items.length) {
      continue;
    }
    let parent = select;
    if (label) {
      parent = document.createElement("optgroup");
      parent.label = label;
      select.append(parent);
    }
    for (const item of items) {
      const option = make("option", "", optionLabel(item));
      option.value = String(item.id);
      parent.append(option);
    }
  }
  select.value = String(selectedId);
}

function idFromHash() {
  const match = /(?:^#|&)c=(\d+)/.exec(window.location.hash || "");
  return match ? Number(match[1]) : null;
}

function defaultConversationId(list) {
  // Prefer a lead with messages already, then any cast with messages, then the first lead.
  const cast = list.filter((item) => !item.is_sample_history);
  const withMessages = (items) => items.find((item) => (item.message_count || 0) > 0);
  const leadHit = withMessages(LEAD_OWNERS.map((name) => cast.find((item) => item.owner_name === name)).filter(Boolean));
  if (leadHit) {
    return leadHit.id;
  }
  const anyHit = withMessages(cast) || withMessages(list);
  if (anyHit) {
    return anyHit.id;
  }
  return list.length ? list[0].id : null;
}

async function loadConversations() {
  const list = await getJSON("/api/sim/conversations");
  state.conversations = ordered(Array.isArray(list) ? list : []);
  const ids = state.conversations.map((item) => item.id);
  const wanted = [state.current && state.current.id, idFromHash()].find((id) => id && ids.includes(id));
  const selected = wanted || defaultConversationId(state.conversations);
  fillSwitcher(state.conversations, selected);
  return selected;
}

// ---- switching conversations ------------------------------------------------

function setEmptyState(kind) {
  // kind: "loading" | "none" — keep first paint and empty chats intentional (RR-191).
  const title = el.empty.querySelector(".empty-title");
  const text = el.empty.querySelector(".empty-text");
  if (kind === "loading") {
    if (title) title.textContent = "Loading conversation";
    if (text) {
      text.textContent = "Sample messages appear here in a moment. If this owner has none yet, send the first reminder from the operations console.";
    }
  } else {
    if (title) title.textContent = "No messages yet";
    if (text) {
      text.textContent = "The first reminder is sent from the operations console.";
    }
  }
}

function resetChat() {
  closeSheet(false);
  state.pending = [];
  hideTyping();
  setPaused(false);
  setEmptyState("loading");
  el.chat.replaceChildren(el.empty);
  el.empty.hidden = false;
  el.chat.scrollTop = 0;
}

function select(id) {
  state.gen += 1;
  resetChat();
  state.current = id
    ? { id, gen: state.gen, lastId: 0, ids: new Set(), lastDay: "", loaded: false }
    : null;
  clearNotice();
  if (id) {
    try {
      window.history.replaceState(null, "", "#c=" + id);
    } catch (error) {
      // Not allowed in some embedded views; the switcher still works.
    }
  } else {
    el.empty.hidden = false;
  }
  setBusy(false);
  updateSendState();
}

// ---- drawing messages -------------------------------------------------------

function addDay(conv, at) {
  const { day } = when(at);
  if (day && day !== conv.lastDay) {
    conv.lastDay = day;
    const row = make("div", "chat-day");
    row.append(make("span", "", day));
    el.chat.append(row);
  }
}

function metaLine(message) {
  const meta = make("div", "bubble-meta");
  if (message.direction === "out" && message.category) {
    const tag = make("span", "bubble-tag" + (message.category === "template" ? " is-template" : ""), message.category);
    tag.title = message.category === "template"
      ? "An approved template: can be sent at any time"
      : "A session message: only inside the 24-hour window";
    meta.append(tag);
  }
  meta.append(make("span", "", when(message.at).time));
  return meta;
}

/** A tap-only option under a bubble: quick replies, not part of the message text. */
function quickReplies(buttons) {
  const wrap = make("div", "quick-replies");
  for (const button of buttons.slice(0, 3)) {
    const node = make("button", "quick-reply", button.title);
    node.type = "button";
    node.disabled = state.sending;
    node.addEventListener("click", () => {
      send({ kind: "button", id: String(button.id), text: String(button.title) }, button.title);
    });
    wrap.append(node);
  }
  return wrap;
}

function listButton(body) {
  const label = body.list_button || "Options";
  const node = make("button", "ctl ctl-list");
  node.type = "button";
  node.disabled = state.sending;
  node.append(icon("list"), make("span", "ctl-label", label), icon("chevron"));
  node.setAttribute("aria-haspopup", "dialog");
  node.setAttribute("aria-expanded", "false");
  node.addEventListener("click", () => openSheet(label, Array.isArray(body.rows) ? body.rows : [], node));
  return node;
}

function linkButton(body) {
  const href = safeUrl(body.link_url);
  const title = body.link_title || "Open link";
  if (!href) {
    return make("span", "ctl", title + " (link not available)");
  }
  const node = make("a", "ctl");
  node.href = href;
  node.target = "_blank";
  node.rel = "noopener noreferrer";
  node.append(icon("external"), make("span", "ctl-label", title));
  return node;
}

function documentLink(body) {
  const href = safeUrl(body.document_url);
  const node = make(href ? "a" : "div", "doc");
  if (href) {
    node.href = href;
    node.target = "_blank";
    node.rel = "noopener noreferrer";
  }
  const text = make("span", "doc-text");
  text.append(
    make("span", "doc-name", body.document_name || "Document.pdf"),
    make("span", "doc-sub", href ? "PDF document. Tap to open." : "PDF document (link not available)"),
  );
  node.append(make("span", "doc-icon", "PDF"), text);
  return node;
}

/** One stored message as a chat row: bubble, then any controls under it. */
function messageNode(message, isNew) {
  const body = message.body && typeof message.body === "object" ? message.body : {};
  const fromOwner = message.direction === "in";
  const row = make("div", "msg " + (fromOwner ? "msg-out-owner" : "msg-in"));
  row.dataset.id = String(message.id);
  row.dataset.kind = String(message.kind || "");
  if (message.category) {
    row.dataset.category = String(message.category);
  }
  if (message.answered_by === "operator") {
    row.classList.add("msg-operator");
  }
  if (isNew) {
    row.classList.add("is-new");
    row.addEventListener("animationend", () => row.classList.remove("is-new"), { once: true });
  }

  const bubble = make("div", "bubble");
  const label = !fromOwner && LABELS[message.answered_by];
  if (label) {
    bubble.append(make("span", "bubble-label" + (message.answered_by === "simulated" ? " is-simulated" : ""), label));
  }
  if (!fromOwner && body.document_url !== undefined) {
    bubble.append(documentLink(body));
  }
  if (body.text) {
    bubble.append(make("div", "bubble-text", body.text));
  }
  bubble.append(metaLine(message));
  row.append(bubble);

  if (!fromOwner) {
    const controls = make("div", "controls");
    if (Array.isArray(body.rows) && body.rows.length) {
      controls.append(listButton(body));
    }
    if (body.link_url) {
      controls.append(linkButton(body));
    }
    if (controls.childElementCount) {
      row.append(controls);
    }
    if (Array.isArray(body.buttons) && body.buttons.length) {
      row.append(quickReplies(body.buttons));
    }
  }
  return row;
}

/** Remove the shown-at-once copy of an owner's message once the stored one arrives. */
function settlePending(message) {
  if (!state.pending.length) {
    return false;
  }
  const text = String((message.body && message.body.text) || "").trim();
  let index = state.pending.findIndex((item) => item.text.trim() === text);
  if (index < 0) {
    index = 0;
  }
  const [item] = state.pending.splice(index, 1);
  item.node.remove();
  return true;
}

/** Keep the not-yet-stored owner messages and the typing indicator at the bottom. */
function keepTailLast() {
  for (const item of state.pending) {
    el.chat.append(item.node);
  }
  if (state.typing) {
    el.chat.append(state.typing);
  }
}

function render(conv, messages) {
  if (!messages.length) {
    return;
  }
  const stick = nearBottom();
  for (const message of messages) {
    if (conv.ids.has(message.id)) {
      continue;
    }
    conv.ids.add(message.id);
    conv.lastId = Math.max(conv.lastId, Number(message.id) || 0);
    const body = message.body && typeof message.body === "object" ? message.body : {};
    if (message.direction === "in" && !String(body.text || "").trim()) {
      continue;  // a tap stored without its label: nothing to show on the owner's side
    }
    const settled = message.direction === "in" ? settlePending(message) : false;
    notePaused(message);
    addDay(conv, message.at);
    el.chat.append(messageNode(message, conv.loaded && !settled));
  }
  conv.loaded = true;
  el.empty.hidden = true;
  keepTailLast();
  if (stick) {
    scrollToBottom();
  }
}

// ---- polling ------------------------------------------------------------

let chain = Promise.resolve();

/** Fetch and draw what is new. Runs one at a time, so a refresh after a send sees the replies. */
function refresh(full = false) {
  const run = chain.then(() => fetchNew(full));
  chain = run.catch(() => {});
  return run;
}

async function fetchNew(full) {
  const conv = state.current;
  if (!conv) {
    return;
  }
  const after = full ? 0 : conv.lastId;
  const { data: messages, headers } = await getJSONWithHeaders(`/api/sim/conversations/${conv.id}/messages?after=${after}`);
  if (conv !== state.current) {
    return;  // the owner was switched while this was on its way
  }
  const mark = headers.get(RESET_HEADER);
  if (mark) {
    if (state.resetMark !== null && mark !== state.resetMark) {
      // The demo was reset since the chat was drawn: the ids start over, so an
      // incremental poll would show nothing new. Draw the chat again now.
      await reloadAfterReset();
      return;
    }
    state.resetMark = mark;
  }
  const list = Array.isArray(messages) ? messages : [];
  if (full) {
    const seen = new Set(list.map((message) => message.id));
    const lost = [...conv.ids].some((id) => !seen.has(id));
    if (lost) {
      // The demo was reset: draw the chat again from what the server has now.
      await reloadAfterReset();
      return;
    }
  }
  render(conv, list);
  if (!conv.ids.size) {
    setEmptyState("none");
    el.empty.hidden = false;
  }
  clearNotice("poll");
}

async function reloadAfterReset() {
  const selected = await loadConversations();
  select(selected);
  if (state.current) {
    const conv = state.current;
    const { data: messages, headers } = await getJSONWithHeaders(`/api/sim/conversations/${conv.id}/messages?after=0`);
    if (conv === state.current) {
      state.resetMark = headers.get(RESET_HEADER) || state.resetMark;
      render(conv, Array.isArray(messages) ? messages : []);
      if (conv.ids.size > 0) {
        el.empty.hidden = true;
      } else {
        setEmptyState("none");
        el.empty.hidden = false;
      }
    }
  }
}

async function tick() {
  state.polls += 1;
  const full = state.polls % FULL_CHECK_EVERY === 0;
  try {
    await refresh(full);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      await reloadAfterReset();  // the conversation is gone, most likely after a demo reset
      return;
    }
    throw error;
  }
}

function onPollError(error) {
  showNotice(errorText(error), "poll", true);
}

// ---- sending ------------------------------------------------------------

function showTyping(stick) {
  if (state.typing) {
    return;
  }
  const row = make("div", "msg msg-in typing");
  row.setAttribute("aria-label", "The assistant is typing");
  const bubble = make("div", "bubble");
  bubble.append(make("span", "typing-dot"), make("span", "typing-dot"), make("span", "typing-dot"));
  row.append(bubble);
  state.typing = row;
  el.chat.append(row);
  if (stick) {
    scrollToBottom();
  }
}

function hideTyping() {
  if (state.typing) {
    state.typing.remove();
    state.typing = null;
  }
}

function updateSendState() {
  const hasText = el.input.value.trim().length > 0;
  // Not `disabled` while busy: a form whose submit button is disabled ignores Enter, so the
  // "a reply is still arriving" cue would never run (RR-126). The submit handler gates on
  // state.sending instead, and aria-disabled tells assistive technology the button is inert.
  // An empty box only looks inert (is-empty): the submit handler ignores empty text, and the
  // button keeps one enabled state for every kind of input.
  el.send.disabled = !state.current;
  el.send.setAttribute("aria-disabled", state.sending ? "true" : "false");
  el.send.classList.toggle("is-empty", !hasText);
}

function setBusy(busy) {
  state.sending = busy;
  for (const node of el.chat.querySelectorAll("button.ctl, button.quick-reply")) {
    node.disabled = busy;
  }
  for (const node of el.sheetRows.querySelectorAll("button")) {
    node.disabled = busy;
  }
  updateSendState();
}

function pendingNode(text) {
  const row = make("div", "msg msg-out-owner msg-pending");
  const bubble = make("div", "bubble");
  const meta = make("div", "bubble-meta");
  meta.append(make("span", "", "Sending..."));
  bubble.append(make("div", "bubble-text", text), meta);
  row.append(bubble);
  return row;
}

/** Post the owner's message or tap; show it at once and a typing indicator until the answer. */
async function send(payload, shownText) {
  const conv = state.current;
  if (!conv || state.sending) {
    return;
  }
  closeSheet();
  const text = String(shownText || payload.text || "");
  const stick = nearBottom();
  const item = { text, node: pendingNode(text) };
  state.pending.push(item);
  el.empty.hidden = true;
  el.chat.append(item.node);
  setBusy(true);
  showTyping(stick);
  clearNotice("send");

  let failed = null;
  try {
    await postJSON(`/api/sim/conversations/${conv.id}/inbound`, payload);
  } catch (error) {
    failed = error;
  }
  if (conv !== state.current) {
    return;  // switched away meanwhile; the new chat has its own state
  }
  hideTyping();
  try {
    await refresh();
  } catch (error) {
    // The regular poll shows a notice and tries again.
  }
  if (conv !== state.current) {
    return;
  }
  setBusy(false);
  clearNotice("busy");
  if (state.pending.includes(item)) {
    state.pending.splice(state.pending.indexOf(item), 1);
    if (failed) {
      item.node.classList.remove("msg-pending");
      item.node.classList.add("msg-failed");
      const meta = item.node.querySelector(".bubble-meta");
      meta.replaceChildren(make("span", "", "Not sent"));
    } else {
      item.node.remove();
    }
  }
  if (failed) {
    showNotice(errorText(failed).replace(" Trying again...", ""), "send", true);
  }
  if (nearBottom()) {
    scrollToBottom();
  }
}

// ---- the list sheet -------------------------------------------------------

function sheetFocusables() {
  return [...el.sheet.querySelectorAll("button:not([disabled]), a[href]")];
}

function closeSheet(restore = true) {
  if (el.sheet.hidden) {
    el.app.inert = false;
    return;
  }
  if (state.sheetTimer !== null) {
    return;  // already leaving
  }
  const opener = state.sheetOpener;
  el.sheet.classList.add("is-closing");
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  state.sheetTimer = window.setTimeout(() => {
    el.sheet.hidden = true;
    el.sheet.classList.remove("is-closing");
    el.app.inert = false;
    state.sheetTimer = null;
    state.sheetOpener = null;
    if (opener) {
      opener.setAttribute("aria-expanded", "false");
    }
    if (restore) {
      if (opener && opener.isConnected && !opener.disabled) {
        opener.focus();
      } else {
        el.input.focus();
      }
    }
  }, reduce ? 0 : SHEET_CLOSE_MS);
}

function openSheet(title, rows, opener) {
  if (state.sheetTimer !== null) {
    window.clearTimeout(state.sheetTimer);
    state.sheetTimer = null;
  }
  el.sheet.classList.remove("is-closing");
  if (state.sheetOpener && state.sheetOpener !== opener) {
    state.sheetOpener.setAttribute("aria-expanded", "false");
  }
  state.sheetOpener = opener || null;
  if (opener) {
    opener.setAttribute("aria-expanded", "true");
  }
  el.sheetTitle.textContent = title;
  el.sheetRows.replaceChildren();
  for (const row of rows) {
    const node = make("button", "sheet-row");
    node.type = "button";
    node.disabled = state.sending;
    const text = make("span", "sheet-row-text");
    text.append(make("span", "sheet-row-title", row.title));
    if (row.description) {
      text.append(make("span", "sheet-row-desc", row.description));
    }
    node.append(text, icon("chevron"));
    node.addEventListener("click", () => {
      send({ kind: "list", id: String(row.id), text: String(row.title) }, row.title);
    });
    const item = document.createElement("li");
    item.append(node);
    el.sheetRows.append(item);
  }
  el.sheet.hidden = false;
  el.app.inert = true;
  const firstRow = el.sheetRows.querySelector("button:not([disabled])");
  if (firstRow) {
    firstRow.focus();
  } else {
    const close = el.sheet.querySelector(".sheet-close");
    if (close) {
      close.focus();
    }
  }
}

el.sheet.addEventListener("click", (event) => {
  if (event.target instanceof Element && event.target.closest("[data-close]")) {
    closeSheet();
  }
});

document.addEventListener("keydown", (event) => {
  if (el.sheet.hidden) {
    return;
  }
  if (event.key === "Escape") {
    event.preventDefault();
    closeSheet();
    return;
  }
  if (event.key !== "Tab") {
    return;
  }
  const focusables = sheetFocusables();
  if (!focusables.length) {
    return;
  }
  const first = focusables[0];
  const last = focusables[focusables.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
});

// ---- the composer ---------------------------------------------------------

function updateCount() {
  const length = el.input.value.length;
  el.count.hidden = length < COUNT_FROM;
  el.count.textContent = `${length}/${MAX_TEXT}`;
  el.count.classList.toggle("is-warn", length >= COUNT_WARN && length < MAX_TEXT);
  el.count.classList.toggle("is-danger", length >= MAX_TEXT);
}

el.input.addEventListener("input", () => {
  updateCount();
  updateSendState();
});

el.composer.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = el.input.value.slice(0, MAX_TEXT);
  if (!text.trim() || !state.current) {
    return;
  }
  if (state.sending) {
    // Keep the text and say why nothing was sent (RR-126).
    showNotice("A reply is still arriving. Your message is kept; press Send again in a moment.", "busy");
    return;
  }
  el.input.value = "";
  updateCount();
  updateSendState();
  send({ kind: "text", text }, text);
  el.input.focus();
});

el.switcher.addEventListener("change", () => {
  const id = Number(el.switcher.value);
  if (id && (!state.current || state.current.id !== id)) {
    select(id);
    refresh().catch(onPollError);
  }
});

window.addEventListener("hashchange", () => {
  const id = idFromHash();
  if (id && state.conversations.some((item) => item.id === id) && (!state.current || state.current.id !== id)) {
    el.switcher.value = String(id);
    select(id);
    refresh().catch(onPollError);
  }
});

// ---- start ------------------------------------------------------------------

async function boot() {
  let selected;
  try {
    selected = await loadConversations();
  } catch (error) {
    showNotice(errorText(error), "poll", true);
    window.setTimeout(boot, POLL_MS);
    return;
  }
  select(selected);
  try {
    await refresh();
  } catch (error) {
    onPollError(error);
  }
  markReady();
  state.ready = true;
  window.setTimeout(() => poll(tick, POLL_MS, onPollError), POLL_MS);
}

boot();
