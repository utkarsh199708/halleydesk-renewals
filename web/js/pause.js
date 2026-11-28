// The red banner of the send pause (RR-25; PRD 11, the pilot's stop conditions).
//
// Polls GET /api/console/pause. While sending is paused the banner shows why (the stop
// conditions, each with its detail) and the evidence ids, with the reviewed resume: the
// reviewer's name and a note are both required, and the server checks them again. When
// nothing is paused the banner stays hidden. Text only: no HTML is built from strings.

import { ApiError, getJSON, postJSON, poll } from "/js/api.js";

const POLL_MS = 2000;
const ROUTE = "/api/console/pause";
const banner = document.getElementById("send-pause");
let shown = "";

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) {
    node.textContent = text;
  }
  if (className) {
    node.className = className;
  }
  return node;
}

function field(label, name, maxLength) {
  const wrap = element("label", "", "pause-field");
  wrap.append(element("span", label + " "));
  const input = element("input", "", "input");
  input.type = "text";
  input.name = name;
  input.required = true;
  input.maxLength = maxLength;
  wrap.append(input);
  return [wrap, input];
}

function resumeForm() {
  const form = element("form", "", "pause-resume");
  const [reviewerWrap, reviewer] = field("Reviewer", "reviewer", 80);
  const [noteWrap, note] = field("What was found and fixed", "note", 500);
  const button = element("button", "Resume sending after review", "btn btn-small");
  button.type = "submit";
  const message = element("span", "", "pause-message");
  message.setAttribute("role", "status");
  form.append(reviewerWrap, " ", noteWrap, " ", button, " ", message);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!reviewer.value.trim() || !note.value.trim()) {
      message.textContent = "Both the reviewer and the note are needed.";
      return;
    }
    button.disabled = true;
    try {
      render(await postJSON(ROUTE + "/resume", { reviewer: reviewer.value, note: note.value }));
    } catch (error) {
      message.textContent = error instanceof ApiError ? error.message : "The resume did not go through.";
      button.disabled = false;
    }
  });
  return form;
}

function render(status) {
  if (!banner) {
    return;
  }
  if (!status || !status.paused) {
    banner.hidden = true;
    banner.replaceChildren();
    shown = "";
    return;
  }
  if (status.banner === shown) {
    return; // the same pause: keep what the reviewer is typing
  }
  shown = status.banner;
  const details = element("ul", "", "pause-details");
  for (const item of status.pause.conditions || []) {
    const ids = (item.evidence || []).map((row) => `${row.table}:${row.id}`).join(", ");
    details.append(element("li", `${item.label}: ${item.detail}` + (ids ? ` (evidence ${ids})` : "")));
  }
  banner.replaceChildren(element("strong", "Sending is paused. "), element("span", status.banner), details, resumeForm());
  banner.hidden = false;
}

if (banner) {
  poll(async () => render(await getJSON(ROUTE)), POLL_MS);
}
