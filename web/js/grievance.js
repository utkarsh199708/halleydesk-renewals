// Open grievances on the console (RR-75): who complained, days left on the 14-day clock, resolve.
// Own file: it adds its own section and stylesheet. Text from the server is written with textContent.

import { getJSON, postJSON } from "/js/api.js";

const POLL_MS = 5000;

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function daysText(item) {
  if (item.overdue) return `Overdue by ${-item.days_left} day${item.days_left === -1 ? "" : "s"}`;
  if (item.days_left === 0) return "Due today";
  return `${item.days_left} day${item.days_left === 1 ? "" : "s"} left`;
}

function mount() {
  if (!document.querySelector('link[href="/css/grievance.css"]')) {
    const link = make("link");
    link.rel = "stylesheet";
    link.href = "/css/grievance.css";
    document.head.appendChild(link);
  }
  const section = make("section", "grievances");
  section.id = "grievances";
  section.setAttribute("aria-label", "Open grievances");
  // In the console the list sits at the top of the Renewals tab, under its page header.
  const tab = document.getElementById("tab-renewals");
  const tabHead = tab && tab.querySelector(".tab-head");
  if (tabHead) {
    section.classList.add("panel");
    tabHead.after(section);
    return section;
  }
  const main = document.querySelector("main") || document.body;
  main.insertBefore(section, main.firstChild);
  return section;
}

function render(section, data) {
  section.replaceChildren();
  section.appendChild(make("h2", "", `Open grievances (${data.grievances.length})`));
  const officer = data.officer || {};
  section.appendChild(make("p", "gv-officer",
    `Grievance officer: ${officer.name || ""}, ${officer.email || ""}, ${officer.phone || ""}. Reply due within ${data.response_days} days.`));
  if (!data.grievances.length) {
    section.appendChild(make("p", "gv-empty", "No open grievances."));
    return;
  }
  const table = make("table", "table");
  const head = make("tr");
  ["Owner", "Complaint", "Opened", "Days left", ""].forEach((label) => head.appendChild(make("th", "", label)));
  table.appendChild(make("thead")).appendChild(head);
  const body = make("tbody");
  for (const item of data.grievances) {
    const row = make("tr");
    row.appendChild(make("td", "", `${item.owner_name} (${item.mobile})`));
    row.appendChild(make("td", "gv-text", item.text));
    row.appendChild(make("td", "", (item.opened_at || "").slice(0, 10)));
    const days = make("td", "gv-days " + (item.overdue ? "gv-overdue" : item.days_left <= 3 ? "gv-soon" : ""), daysText(item));
    row.appendChild(days);
    const cell = make("td");
    const button = make("button", "btn", "Mark resolved");
    button.type = "button";
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        await postJSON(`/api/console/grievances/${item.id}`, { status: "resolved" });
      } finally {
        refresh(section);
      }
    });
    cell.appendChild(button);
    row.appendChild(cell);
    body.appendChild(row);
  }
  table.appendChild(body);
  section.appendChild(table);
}

async function refresh(section) {
  try {
    render(section, await getJSON("/api/console/grievances"));
  } catch (error) {
    /* the next poll tries again */
  }
}

const section = mount();
refresh(section);
setInterval(() => refresh(section), POLL_MS);
