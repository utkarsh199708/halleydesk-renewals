// The console sign-in page (RR-22). Served only while console sign-in is on (RENEWALS_AUTH=on).
//
// Signed out: the sign-in form posts to /api/auth/login (the form also works without this script,
// through POST /login). Signed in: who you are, sign-out, the tenant settings (an admin can edit them)
// and, for an admin, the users and their roles. Every state change sends the X-CSRF-Token header.
// Text from the server is written with textContent, never innerHTML.
//
// This file does not import /js/api.js: that helper sends a 401 to /login, which is this page.

const $ = (id) => document.getElementById(id);
let csrfToken = "";

function show(element, text) {
  element.textContent = text || "";
  element.hidden = !text;
}

async function call(method, url, body) {
  const options = { method, credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" } };
  if (csrfToken && method !== "GET") options.headers["X-CSRF-Token"] = csrfToken;
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(url, options);
  } catch (error) {
    return { ok: false, status: 0, data: { detail: "The server could not be reached." } };
  }
  let data = {};
  try {
    data = await response.json();
  } catch (error) {
    data = {};
  }
  return { ok: response.ok, status: response.status, data };
}

function detail(result, fallback) {
  return (result.data && typeof result.data.detail === "string" && result.data.detail) || fallback;
}

async function signIn(event) {
  event.preventDefault();
  const form = event.target;
  const button = form.querySelector("button[type=submit]");
  button.disabled = true;
  const result = await call("POST", "/api/auth/login", {
    username: form.elements.username.value,
    password: form.elements.password.value,
  });
  button.disabled = false;
  if (result.ok) {
    window.location.assign("/console");
    return;
  }
  form.elements.password.value = "";
  show($("signin-error"), detail(result, "The sign-in did not work. Please try again."));
}

async function signOut() {
  await call("POST", "/api/auth/logout");
  window.location.assign("/login");
}

function fillSettings(settings) {
  const form = $("settings-form");
  const select = form.elements.assistant_mode_default;
  select.replaceChildren();
  for (const choice of settings.choices.assistant_mode_default) {
    const option = document.createElement("option");
    option.value = choice;
    option.textContent = choice;
    select.append(option);
  }
  form.elements.display_name.value = settings.display_name;
  select.value = settings.assistant_mode_default;
  form.elements.quiet_hours.value = settings.quiet_hours;
  for (const element of form.elements) element.disabled = !settings.editable;
  $("settings-save").hidden = !settings.editable;
  const saved = settings.updated_by ? `Last saved by ${settings.updated_by} at ${settings.updated_at}.` : "Not saved yet: these are the running settings.";
  $("settings-note").textContent = (settings.editable ? "" : "Only an admin can change these. ") + saved;
  $("settings-card").hidden = false;
}

async function saveSettings(event) {
  event.preventDefault();
  const form = event.target;
  const result = await call("PUT", "/api/auth/tenant-settings", {
    display_name: form.elements.display_name.value,
    assistant_mode_default: form.elements.assistant_mode_default.value,
    quiet_hours: form.elements.quiet_hours.value,
  });
  if (!result.ok) {
    show($("settings-error"), detail(result, "The settings were not saved."));
    return;
  }
  show($("settings-error"), "");
  $("settings-saved").textContent = "Saved.";
  fillSettings(result.data);
}

async function changeRole(username, role, select, previous) {
  const result = await call("POST", `/api/auth/users/${encodeURIComponent(username)}/role`, { role });
  if (!result.ok) {
    select.value = previous;
    show($("users-error"), detail(result, "The role was not changed."));
    return;
  }
  show($("users-error"), "");
  select.dataset.previous = role;
}

function fillUsers(listing) {
  const body = $("users-table").querySelector("tbody");
  body.replaceChildren();
  for (const user of listing.users) {
    const row = document.createElement("tr");
    const name = document.createElement("td");
    name.textContent = user.username;
    const roleCell = document.createElement("td");
    const select = document.createElement("select");
    select.className = "input";
    select.setAttribute("aria-label", `Role of ${user.username}`);
    for (const role of listing.roles) {
      const option = document.createElement("option");
      option.value = role;
      option.textContent = role;
      select.append(option);
    }
    select.value = user.role;
    select.dataset.previous = user.role;
    select.addEventListener("change", () => changeRole(user.username, select.value, select, select.dataset.previous));
    roleCell.append(select);
    const note = document.createElement("td");
    note.textContent = [user.is_demo ? "demo user" : "", user.disabled ? "switched off" : ""].filter(Boolean).join(", ");
    row.append(name, roleCell, note);
    body.append(row);
  }
  $("users-card").hidden = false;
}

async function showAccount(me) {
  csrfToken = me.csrf_token || "";
  $("signin-card").hidden = true;
  $("account-name").textContent = me.user.username;
  $("account-role").textContent = me.user.role;
  $("account-tenant").textContent = me.user.tenant_id;
  $("account-card").hidden = false;
  const settings = await call("GET", "/api/auth/tenant-settings");
  if (settings.ok) fillSettings(settings.data);
  if (me.user.role === "admin") {
    const users = await call("GET", "/api/auth/users");
    if (users.ok) fillUsers(users.data);
  }
}

async function start() {
  $("signin-form").addEventListener("submit", signIn);
  $("signout-button").addEventListener("click", signOut);
  $("settings-form").addEventListener("submit", saveSettings);
  const me = await call("GET", "/api/auth/me");
  if (me.ok && me.data.signed_in) await showAccount(me.data);
  document.documentElement.setAttribute("data-ready", "true");
}

start();
