// The send pause banner on the console (RR-25; PRD 11 stop conditions).
//
// Polls GET /api/pause. While sending is paused it shows a red banner at the top of the console:
// each stop condition, why, and the evidence ids (audit, message or policy rows), plus the review
// form. Only that form lifts the pause: POST /api/pause/resume with the reviewer's name and a note.
// When nothing is paused the banner stays hidden and the console looks as it always did.
//
// Text only: everything is written with textContent, never as markup.

import { ApiError, getJSON, poll, postJSON } from "/js/api.js";

const POLL_MS = 5000;
const banner = document.getElementById("pause-banner");

const STYLE = {
  background: "#b3261e",
  color: "#ffffff",
  padding: "10px 16px",
  borderBottom: "2px solid #7a1a14",
  fontSize: "14px",
  lineHeight: "1.4",
};

function el(tag, text, style) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) {
    node.textContent = String(text);
  }
  if (style) {
    Object.assign(node.style, style);
  }
  return node;
}

let shown = "";
let details = null;
let message = null;

function buildForm() {
  const form = el("form", null, { display: "flex", flexWrap: "wrap", gap: "8px", alignItems: "center", marginTop: "8px" });
  form.setAttribute("aria-label", "Resume sending after a review");
  const reviewer = el("input");
  reviewer.type = "text";
  reviewer.name = "reviewer";
  reviewer.placeholder = "Reviewer name";
  reviewer.maxLength = 80;
  reviewer.required = true;
  reviewer.setAttribute("aria-label", "Reviewer name");
  const note = el("input", null, { flex: "1 1 260px" });
  note.type = "text";
  note.name = "note";
  note.placeholder = "What was found and what was fixed";
  note.maxLength = 1000;
  note.required = true;
  note.setAttribute("aria-label", "Review note");
  const button = el("button", "Reviewed: resume sending");
  button.type = "submit";
  message = el("span", "", { fontWeight: "600" });
  message.setAttribute("role", "status");
  form.append(reviewer, note, button, message);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    message.textContent = "";
    button.disabled = true;
    try {
      const body = await postJSON("/api/pause/resume", { reviewer: reviewer.value, note: note.value });
      reviewer.value = "";
      note.value = "";
      render(body);
    } catch (error) {
      if (!(error instanceof ApiError)) {
        throw error;
      }
      message.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
  return form;
}

function build() {
  Object.assign(banner.style, STYLE);
  banner.setAttribute("role", "alert");
  banner.append(el("strong", "Sending is paused. No message goes to any owner until a reviewer resumes sending."));
  details = el("ul", null, { margin: "6px 0 0", paddingLeft: "20px" });
  banner.append(details);
  banner.append(el("div", "The opt-out confirmation and the “messages are stopped” reply still go out. "
    + "Messages from owners are still received, and payments are still confirmed.", { marginTop: "6px" }));
  banner.append(buildForm());
}

function render(status) {
  const key = JSON.stringify(status && status.paused ? status.triggers : null);
  if (key === shown) {
    return;
  }
  shown = key;
  if (!status || !status.paused) {
    banner.hidden = true;
    return;
  }
  if (!details) {
    build();
  }
  details.replaceChildren();
  for (const item of status.triggers || []) {
    const line = el("li");
    const evidence = (item.evidence || []).join(", ") || "none";
    const more = item.more_evidence ? " and " + item.more_evidence + " more" : "";
    line.append(el("strong", item.label || item.condition));
    line.append(document.createTextNode(" (stop condition " + item.condition + "). " + (item.reason || "")));
    line.append(document.createTextNode(" Evidence: " + evidence + more + "."));
    line.append(document.createTextNode(" Since " + (item.at || "unknown") + ", by " + (item.by || "system") + "."));
    details.append(line);
  }
  banner.hidden = false;
}

if (banner) {
  poll(async () => render(await getJSON("/api/pause")), POLL_MS);
}
