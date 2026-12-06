// Console tools (RR-17): money-and-timing tiles, a sortable selection of the renewal book with bulk
// reminders and CSV downloads. Self-contained: it reads the same API as the rest of the console and
// writes text with textContent only, never HTML from strings.
//
// It does not poll. The console poller (console.js) owns the summary and book endpoints and
// re-publishes each refresh as a "console:data" event; this module renders the money tiles and
// the bulk table from that data, so every endpoint is fetched once.
import { getJSON, postJSON } from "/js/api.js";

const BOOK_SORTS = [
  ["owner_name", "Owner"], ["dealer_code", "Dealer"], ["expiry_date", "Expiry"],
  ["days_left", "Days left"], ["state", "State"], ["reminders_sent", "Reminders"],
];
const sortState = { book: { sort: "expiry_date", order: "asc" } };
const picked = new Set();
let lastSummary = null;
let lastBook = null;

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (className) node.className = className;
  return node;
}

function rupees(amount) {
  return "Rs " + Number(amount || 0).toLocaleString("en-IN");
}

function percent(value) {
  return value === null || value === undefined ? "-" : Math.round(value * 100) + "%";
}

function renderTiles(money) {
  const host = document.getElementById("money-tiles-body");
  if (!host || !money) return;
  const tiles = [
    ["Renewed (paid)", rupees(money.renewed_amount)],
    ["Pending payment", rupees(money.pending_amount)],
    ["Median time to renew", money.median_days_to_renew === null ? "-" : money.median_days_to_renew + " days"],
    ["Renewed before expiry", percent(money.renewed_before_expiry)],
  ];
  host.replaceChildren(
    ...tiles.map(([label, value]) => {
      const tile = el("div", null, "money-tile");
      tile.append(el("div", value, "money-value"), el("div", label, "money-label"));
      return tile;
    }),
  );
  const note = document.getElementById("money-label");
  if (note && money.label) note.textContent = money.label;
}

function sortHeader(group, columns, onChange) {
  const row = el("tr");
  for (const [key, label] of columns) {
    const cell = el("th");
    const button = el("button", label, "sort-btn");
    button.type = "button";
    const current = sortState[group];
    if (current.sort === key) {
      cell.setAttribute("aria-sort", current.order === "asc" ? "ascending" : "descending");
      button.textContent = label + (current.order === "asc" ? " ▲" : " ▼");
    }
    button.addEventListener("click", () => {
      current.order = current.sort === key && current.order === "asc" ? "desc" : "asc";
      current.sort = key;
      onChange();
    });
    cell.append(button);
    row.append(cell);
  }
  return row;
}

/** Compare two cell values; empty values go last in either direction, mixed types sort by type tag. */
function compareCells(a, b, order) {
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

function sortedBookRows(rows, sort, order) {
  return [...rows].sort((x, y) => compareCells(x[sort], y[sort], order));
}

function renderBookRows(rows, bodyNode) {
  const body = bodyNode || document.getElementById("bulk-rows");
  body.replaceChildren(
    ...rows.map((row) => {
      const tr = el("tr");
      const box = el("input");
      box.type = "checkbox";
      box.checked = picked.has(row.id);
      box.setAttribute("aria-label", "Select " + row.owner_name);
      box.addEventListener("change", () => {
        box.checked ? picked.add(row.id) : picked.delete(row.id);
        updateCount();
      });
      const first = el("td");
      first.append(box);
      tr.append(first, el("td", row.owner_name), el("td", row.dealer_code), el("td", row.expiry_date),
        el("td", row.days_left), el("td", row.state), el("td", row.reminders_sent),
        el("td", row.contactable ? "Can be reminded" : row.reason || "Not now"));
      return tr;
    }),
  );
  updateCount();
}

/** Forget picks for renewals no longer in the shown book (a dealer change), so a send never reaches hidden rows. */
function prunePicked(rows) {
  const shown = new Set(rows.map((row) => row.id));
  let removed = 0;
  for (const id of [...picked]) {
    if (!shown.has(id)) {
      picked.delete(id);
      removed += 1;
    }
  }
  return removed;
}

let drawnKey = "";

/** Redraw only when the rows or sort changed (the checkboxes already show the picks), and never
 * while a bulk checkbox has keyboard focus, unless picks were just pruned and the table must catch up. */
function bulkRedrawNeeded(rows, pruned) {
  const key = JSON.stringify([rows, sortState.book.sort, sortState.book.order]);
  if (key === drawnKey && !pruned) return false;
  const active = document.activeElement;
  const focused = !!(active && active.matches && active.matches("input[type=checkbox]") && active.closest && active.closest("#bulk-tools"));
  if (focused && !pruned) return false;
  drawnKey = key;
  return true;
}

function renderBulk(book) {
  const rows = book && book.rows ? book.rows : [];
  const pruned = prunePicked(rows);
  if (!bulkRedrawNeeded(rows, pruned)) {
    updateCount();
    return;
  }
  const { sort, order } = sortState.book;
  const sorted = sortedBookRows(rows, sort, order);
  const head = document.getElementById("bulk-head");
  const body = document.getElementById("bulk-rows");
  const pickAll = el("th");
  const all = el("input");
  all.type = "checkbox";
  all.setAttribute("aria-label", "Select the first rows, up to the batch limit");
  const visible = sorted.slice(0, 25);
  all.checked = visible.length > 0 && visible.every((row) => picked.has(row.id));
  all.addEventListener("change", () => {
    for (const row of visible) all.checked ? picked.add(row.id) : picked.delete(row.id);
    renderBookRows(sorted, body);
  });
  pickAll.append(all);
  const header = sortHeader("book", BOOK_SORTS, () => {
    renderBulk(lastBook);
    updateCsvLinks();
  });
  header.prepend(pickAll);
  header.append(el("th", "Contact"));
  head.replaceChildren(header);
  renderBookRows(sorted, body);
}

function updateCount() {
  const count = document.getElementById("bulk-count");
  const send = document.getElementById("bulk-send");
  if (count) count.textContent = picked.size + " selected (at most 25 at a time)";
  if (send) send.disabled = picked.size === 0 || picked.size > 25;
}

function updateCsvLinks() {
  const dealer = (document.getElementById("dealer-filter") || {}).value || "";
  const { sort, order } = sortState.book;
  const params = [];
  if (dealer) params.push(["dealer", dealer]);
  params.push(["sort", sort], ["order", order]);
  const bookQuery = params.map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`).join("&");
  const book = document.getElementById("csv-book");
  if (book) book.href = "/api/console/renewals.csv" + (bookQuery ? "?" + bookQuery : "");
  // The audit trail is newest first, so the book's sort does not apply; it follows the dealer filter.
  const audit = document.getElementById("csv-audit");
  if (audit) audit.href = "/api/console/audit.csv" + (dealer ? "?dealer=" + encodeURIComponent(dealer) : "");
}

export async function sendBulk() {
  const send = document.getElementById("bulk-send");
  const out = document.getElementById("bulk-result");
  const ids = [...picked];
  if (!ids.length || !window.confirm(`Send the next reminder to ${ids.length} selected renewals? Each one still goes through the reminder rules.`)) return;
  send.disabled = true;
  let result;
  try {
    result = await postJSON("/api/console/reminders/bulk", { renewal_ids: ids });
  } catch (error) {
    out.replaceChildren(el("p", "Could not send: " + (error && error.message ? error.message : "error")));
    updateCount();
    return;
  }
  out.replaceChildren(el("p", `Sent ${result.sent}, refused ${result.refused}.`));
  const list = el("ul", null, "bulk-list");
  for (const row of result.results) {
    list.append(el("li", `${row.owner_name || "Renewal " + row.renewal_id}: ${row.sent ? "sent" : "refused: " + (row.reason || "")}`));
  }
  out.append(list);
  picked.clear();
  drawnKey = "";
  updateCount();
  // Reload the book outside the send's try: a failed refresh after a successful send must not
  // replace the "Sent" line with "Could not send".
  await refreshBook().catch(() => {});
}

/** Ask the console poller to refresh the book; it owns the fetches and reports its own errors. */
function refreshBook() {
  window.dispatchEvent(new CustomEvent("console:refresh"));
  return Promise.resolve();
}

function onData(event) {
  const detail = event.detail || {};
  lastSummary = detail.summary || null;
  lastBook = detail.book || null;
  renderTiles(lastSummary && lastSummary.money);
  renderBulk(lastBook);
  updateCsvLinks();
}

// ---- RR-168 Section II add-on campaign -------------------------------------------------

async function loadSectionIi() {
  const panel = document.getElementById("section-ii-campaign");
  if (!panel) return;
  const insurer = (document.getElementById("section-ii-insurer") || {}).value || "";
  const query = insurer ? ("?insurer_code=" + encodeURIComponent(insurer)) : "";
  let targets;
  let inbox;
  try {
    [targets, inbox] = await Promise.all([
      getJSON("/api/console/section-ii/targets" + query),
      getJSON("/api/console/section-ii/inbox"),
    ]);
  } catch (error) {
    const out = document.getElementById("section-ii-result");
    if (out) out.replaceChildren(el("p", "Could not load Section II campaign: " + (error && error.message ? error.message : "error")));
    return;
  }
  const mode = document.getElementById("section-ii-mode");
  if (mode) mode.textContent = targets.whatsapp_mock_mode ? "WhatsApp mock mode (sends stay simulated)" : "WhatsApp live channel";
  const count = document.getElementById("section-ii-count");
  if (count) {
    const ready = (targets.targets || []).filter((row) => row.can_send).length;
    count.textContent = `${ready} ready of ${targets.count} third-party-only`;
  }
  const select = document.getElementById("section-ii-insurer");
  if (select && select.options.length <= 1) {
    const codes = [...new Set((targets.targets || []).map((row) => row.insurer_code).filter(Boolean))].sort();
    for (const code of codes) {
      const option = document.createElement("option");
      option.value = code;
      const name = (targets.targets || []).find((row) => row.insurer_code === code);
      option.textContent = name ? name.insurer_name : code;
      select.append(option);
    }
  }
  const body = document.getElementById("section-ii-targets");
  if (body) {
    body.replaceChildren();
    for (const row of targets.targets || []) {
      const tr = document.createElement("tr");
      tr.append(
        el("td", row.owner_name || ""),
        el("td", row.insurer_name || row.insurer_code || ""),
        el("td", row.cover_label || row.cover_kind || ""),
        el("td", rupees(row.premium_inr)),
        el("td", row.can_send ? "Ready" : (row.blocked_reason || "Blocked")),
      );
      body.append(tr);
    }
    if (!(targets.targets || []).length) {
      const tr = document.createElement("tr");
      const td = el("td", "No third-party-only customers for this insurer.");
      td.colSpan = 5;
      tr.append(td);
      body.append(tr);
    }
  }
  const inboxBody = document.getElementById("section-ii-inbox");
  if (inboxBody) {
    inboxBody.replaceChildren();
    for (const row of inbox.cases || []) {
      const tr = document.createElement("tr");
      tr.append(
        el("td", row.case_id || ""),
        el("td", row.customer_name || ("Renewal " + row.renewal_id)),
        el("td", row.insurer_code || ""),
        el("td", rupees(row.premium_inr)),
        el("td", row.effective_at || row.created_at || ""),
      );
      inboxBody.append(tr);
    }
    if (!(inbox.cases || []).length) {
      const tr = document.createElement("tr");
      const td = el("td", "No Section II endorsements yet. Reply YES on the phone after sending an offer.");
      td.colSpan = 5;
      tr.append(td);
      inboxBody.append(tr);
    }
  }
}

async function sendSectionIi() {
  const send = document.getElementById("section-ii-send");
  const out = document.getElementById("section-ii-result");
  const insurer = (document.getElementById("section-ii-insurer") || {}).value || "";
  if (!window.confirm("Send Section II offers to eligible third-party-only customers" + (insurer ? (" of " + insurer) : "") + "? Premium comes from the insurer schedule; WhatsApp stays in mock mode until configured live.")) return;
  send.disabled = true;
  let result;
  try {
    result = await postJSON("/api/console/section-ii/send", {
      insurer_code: insurer || null,
      limit: 25,
    });
  } catch (error) {
    out.replaceChildren(el("p", "Could not send: " + (error && error.message ? error.message : "error")));
    send.disabled = false;
    return;
  }
  out.replaceChildren(el("p", `Sent ${result.sent} of ${result.attempted}. WhatsApp mock mode: ${result.whatsapp_mock_mode ? "yes" : "no"}.`));
  const list = el("ul", null, "bulk-list");
  for (const row of result.results || []) {
    list.append(el("li", `Renewal ${row.renewal_id}: ${row.sent ? ("sent, premium Rs " + Number(row.premium_inr || 0).toLocaleString("en-IN")) : ("refused: " + (row.reason || ""))}`));
  }
  out.append(list);
  send.disabled = false;
  await loadSectionIi();
  await refreshBook().catch(() => {});
}

export function init() {
  if (!document.getElementById("bulk-tools")) return;
  document.getElementById("bulk-send").addEventListener("click", sendBulk);
  window.addEventListener("console:data", onData);
  updateCsvLinks();
  const sectionSend = document.getElementById("section-ii-send");
  if (sectionSend) {
    sectionSend.addEventListener("click", sendSectionIi);
    document.getElementById("section-ii-refresh").addEventListener("click", () => loadSectionIi());
    document.getElementById("section-ii-insurer").addEventListener("change", () => loadSectionIi());
    loadSectionIi().catch(() => {});
  }
}

init();
