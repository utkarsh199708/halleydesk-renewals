// Console tools (RR-17): money-and-timing tiles, a sortable selection of the renewal book with bulk
// reminders, a sortable dealer table and CSV downloads. Self-contained: it reads the same API as the
// rest of the console and writes text with textContent only, never HTML from strings.
import { getJSON, postJSON } from "/js/api.js";

const POLL_MS = 5000;
const BOOK_SORTS = [
  ["owner_name", "Owner"], ["dealer_code", "Dealer"], ["expiry_date", "Expiry"],
  ["days_left", "Days left"], ["state", "State"], ["reminders_sent", "Reminders"],
];
const DEALER_SORTS = [
  ["dealer_name", "Dealer"], ["due", "Due"], ["sent", "Sent"], ["issued", "Issued"],
  ["completion_rate", "Completion"], ["open_handoffs", "Handoffs"], ["opt_outs", "Opt-outs"],
];
const sortState = { book: { sort: "expiry_date", order: "asc" }, dealers: { sort: "dealer_name", order: "asc" } };
const picked = new Set();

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

async function loadBook() {
  const { sort, order } = sortState.book;
  const data = await getJSON(`/api/console/renewals?sort=${encodeURIComponent(sort)}&order=${order}`);
  const head = document.getElementById("bulk-head");
  const body = document.getElementById("bulk-rows");
  const pickAll = el("th");
  const all = el("input");
  all.type = "checkbox";
  all.setAttribute("aria-label", "Select the first rows, up to the batch limit");
  const visible = data.rows.slice(0, 25);
  all.checked = visible.length > 0 && visible.every((row) => picked.has(row.id));
  all.addEventListener("change", () => {
    for (const row of visible) all.checked ? picked.add(row.id) : picked.delete(row.id);
    renderBook(data);
  });
  pickAll.append(all);
  const header = sortHeader("book", BOOK_SORTS, loadBookSafe);
  header.prepend(pickAll);
  header.append(el("th", "Contact"));
  head.replaceChildren(header);
  renderBook(data, body);
}

function renderBook(data, bodyNode) {
  const body = bodyNode || document.getElementById("bulk-rows");
  body.replaceChildren(
    ...data.rows.map((row) => {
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

function updateCount() {
  const count = document.getElementById("bulk-count");
  const send = document.getElementById("bulk-send");
  if (count) count.textContent = picked.size + " selected (at most 25 at a time)";
  if (send) send.disabled = picked.size === 0 || picked.size > 25;
}

async function sendBulk() {
  const send = document.getElementById("bulk-send");
  const out = document.getElementById("bulk-result");
  const ids = [...picked];
  if (!ids.length || !window.confirm(`Send the next reminder to ${ids.length} selected renewals? Each one still goes through the reminder rules.`)) return;
  send.disabled = true;
  try {
    const result = await postJSON("/api/console/reminders/bulk", { renewal_ids: ids });
    out.replaceChildren(el("p", `Sent ${result.sent}, refused ${result.refused}.`));
    const list = el("ul", null, "bulk-list");
    for (const row of result.results) {
      list.append(el("li", `${row.owner_name || "Renewal " + row.renewal_id}: ${row.sent ? "sent" : "refused: " + (row.reason || "")}`));
    }
    out.append(list);
    picked.clear();
    await loadBook();
  } catch (error) {
    out.replaceChildren(el("p", "Could not send: " + (error && error.message ? error.message : "error")));
  } finally {
    updateCount();
  }
}

async function loadDealers() {
  const { sort, order } = sortState.dealers;
  const data = await getJSON(`/api/console/dealers?sort=${encodeURIComponent(sort)}&order=${order}`);
  document.getElementById("sortable-dealer-head").replaceChildren(sortHeader("dealers", DEALER_SORTS, loadDealersSafe));
  document.getElementById("sortable-dealer-rows").replaceChildren(
    ...data.rows.map((row) => {
      const tr = el("tr");
      tr.append(el("td", row.dealer_name), el("td", row.due), el("td", row.sent), el("td", row.issued),
        el("td", percent(row.completion_rate)), el("td", row.open_handoffs), el("td", row.opt_outs));
      return tr;
    }),
  );
}

const loadBookSafe = () => loadBook().catch(() => {});
const loadDealersSafe = () => loadDealers().catch(() => {});

async function loadTiles() {
  const summary = await getJSON("/api/console/summary");
  renderTiles(summary.money);
}

export function init() {
  if (!document.getElementById("bulk-tools")) return;
  document.getElementById("bulk-send").addEventListener("click", sendBulk);
  const refresh = () => {
    loadTiles().catch(() => {});
    loadBookSafe();
    loadDealersSafe();
  };
  refresh();
  setInterval(() => {
    if (!document.hidden && !document.activeElement?.matches?.("input[type=checkbox]")) refresh();
  }, POLL_MS);
}

init();
