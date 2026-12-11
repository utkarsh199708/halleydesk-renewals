// The outcome-feed import (RR-155): renewals made outside Ria, from the customer's own system.
// Posts the chosen CSV file as it is (Content-Type text/csv) to /api/console/outcome-feed and shows the
// report: the counts, and one line per row with its outcome. Text only, written with textContent.
import { ApiError } from "/js/api.js";

const FEED_URL = "/api/console/outcome-feed";
const LABELS = {
  recorded: "Recorded",
  already_completed: "Already completed",
  not_in_book: "Not in the book",
  invalid: "Skipped: cannot be read",
  not_recorded: "Not recorded",
};
const BY = { whatsapp: "on WhatsApp", voice: "on a call", customer_process: "by an earlier feed" };

const input = document.getElementById("outcome-feed-file");
const button = document.getElementById("outcome-feed-import");
const status = document.getElementById("outcome-feed-status");
const wrap = document.getElementById("outcome-feed-results");
const rows = document.getElementById("outcome-feed-rows");

function cell(text, className) {
  const td = document.createElement("td");
  td.textContent = text === null || text === undefined ? "-" : String(text);
  if (className) td.className = className;
  return td;
}

function details(result) {
  if (result.problems && result.problems.length) return result.problems.join("; ");
  if (result.outcome === "already_completed") return "Completed " + (BY[result.completed_by] || "before") + "; not counted again";
  return "";
}

function show(report) {
  const parts = Object.keys(LABELS).map((key) => LABELS[key] + ": " + (report[key] || 0));
  const groups = report.recorded_by_group || {};
  let text = report.rows + " rows. " + parts.join(", ") + ".";
  if (report.recorded) text += " Recorded in the hold-out group: " + (groups.holdout || 0) + "; in the Ria group: " + (groups.ria || 0) + ".";
  if (report.note) text += " " + report.note;
  status.textContent = text;
  rows.replaceChildren();
  for (const result of report.results || []) {
    const tr = document.createElement("tr");
    tr.append(cell(result.line, "num"), cell(LABELS[result.outcome] || result.outcome), cell(result.renewal_ref),
      cell(result.group), cell(details(result)));
    rows.append(tr);
  }
  wrap.hidden = !(report.results || []).length;
}

async function send(file) {
  let response;
  try {
    response = await fetch(FEED_URL, {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: { Accept: "application/json", "Content-Type": "text/csv" },
      body: file,
    });
  } catch (error) {
    throw new ApiError("The server could not be reached.", 0, null);
  }
  let data = null;
  try {
    data = await response.json();
  } catch (error) {
    data = null;
  }
  if (!response.ok) {
    const message = data && typeof data.detail === "string" ? data.detail : "The import failed (" + response.status + ").";
    throw new ApiError(message, response.status, data);
  }
  return data;
}

if (input && button && status && wrap && rows) {
  input.addEventListener("change", () => {
    button.disabled = !(input.files && input.files.length);
    status.textContent = "";
  });
  button.addEventListener("click", async () => {
    const file = input.files && input.files[0];
    if (!file) return;
    button.disabled = true;
    status.textContent = "Importing " + file.name + "...";
    try {
      show(await send(file));
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      status.textContent = error.message;
      wrap.hidden = true;
    } finally {
      button.disabled = false;
    }
  });
}
