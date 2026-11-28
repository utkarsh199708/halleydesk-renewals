// RR-135: a small plain label on each message of the thread: "answered by rules" or "answered by model".
// The thread is drawn by console-detail.js, which this file does not change. It reads the class that file puts on
// each row (by-model, by-system, by-simulated, by-operator, is-owner, is-refused) and adds one label to the header.
// Rows of the owner and of a person get no label. A row with an old or unknown value reads as rules.
const detail = document.getElementById("detail");

function kindOf(row) {
  if (row.classList.contains("is-owner") || row.classList.contains("by-operator")) return null;
  return row.classList.contains("by-model") ? "model" : "rules";
}

function label(root) {
  for (const row of root.querySelectorAll(".msg-row")) {
    if (row.querySelector(".answered-by")) continue;
    const kind = kindOf(row);
    const head = row.querySelector(".msg-head");
    if (!kind || !head) continue;
    const tag = document.createElement("span");
    tag.className = "answered-by";
    tag.dataset.kind = kind;
    tag.textContent = `answered by ${kind}`;
    tag.style.cssText = "font-size:11px;opacity:.7;margin-left:6px";
    head.append(tag);
  }
}

if (detail) {
  new MutationObserver(() => label(detail)).observe(detail, { childList: true, subtree: true });
  label(detail);
}
