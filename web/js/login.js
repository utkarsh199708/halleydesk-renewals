// The console sign-in page (RR-22). Served only while console sign-in is on (RENEWALS_AUTH=on).
//
// Signed out: the sign-in form posts to /api/auth/login (the form also works without this script,
// through POST /login). Signed in: who you are, sign-out, the tenant settings (an admin can edit them)
// and, for an admin, the users: their roles, adding a user, switching one off or on, and a password reset. Every state change sends the X-CSRF-Token header.
// Text from the server is written with textContent, never innerHTML.
//
// This file does not import /js/api.js: that helper sends a 401 to /login, which is this page.

const $ = (id) => document.getElementById(id);
let csrfToken = "";
let signedInAs = "";
let signOutAddress = "";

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
  if (signOutAddress) {
    // A Halley Desk sign-in (X-04): sign out here and at Halley Desk, which then sends the browser back.
    window.location.assign(signOutAddress);
    return;
  }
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

function done(text) {
  show($("users-error"), "");
  $("users-done").textContent = text;
}

async function changeRole(username, role, select, previous) {
  const result = await call("POST", `/api/auth/users/${encodeURIComponent(username)}/role`, { role });
  if (!result.ok) {
    select.value = previous;
    show($("users-error"), detail(result, "The role was not changed."));
    return;
  }
  select.dataset.previous = role;
  done(`${username} is now ${role}.`);
}

async function switchUser(username, active) {
  const result = await call("POST", `/api/auth/users/${encodeURIComponent(username)}/active`, { active });
  if (!result.ok) {
    show($("users-error"), detail(result, "The user was not changed."));
    return;
  }
  done(active ? `${username} is switched on.` : `${username} is switched off and signed out.`);
  await loadUsers();
}

async function addUser(event) {
  event.preventDefault();
  const form = event.target;
  const result = await call("POST", "/api/auth/users", {
    username: form.elements.new_username.value,
    role: form.elements.new_role.value,
    password: form.elements.new_password.value,
  });
  form.elements.new_password.value = "";
  if (!result.ok) {
    show($("users-error"), detail(result, "The user was not added."));
    return;
  }
  form.elements.new_username.value = "";
  done(`Added ${result.data.user.username} as ${result.data.user.role}.`);
  await loadUsers();
}

async function resetPassword(event) {
  event.preventDefault();
  const form = event.target;
  const username = form.elements.reset_username.value;
  const result = await call("POST", `/api/auth/users/${encodeURIComponent(username)}/password`, {
    password: form.elements.reset_password.value,
  });
  form.elements.reset_password.value = "";
  if (!result.ok) {
    show($("users-error"), detail(result, "The password was not changed."));
    return;
  }
  if (username === signedInAs) {
    // Your own password: this session has just ended, so sign in again with the new one.
    window.location.assign("/login?signed_out=password");
    return;
  }
  done(`${username} has a new password and was signed out.`);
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
    note.textContent = [user.disabled ? "switched off" : "on", user.is_demo ? "demo user" : ""].filter(Boolean).join(", ");
    const action = document.createElement("td");
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "btn btn-small";
    toggle.textContent = user.disabled ? "Switch on" : "Switch off";
    toggle.addEventListener("click", () => switchUser(user.username, Boolean(user.disabled)));
    action.append(toggle);
    row.append(name, roleCell, note, action);
    body.append(row);
  }
  const picker = $("reset-password-form").elements.reset_username;
  picker.replaceChildren();
  for (const user of listing.users) {
    const option = document.createElement("option");
    option.value = user.username;
    option.textContent = user.username;
    picker.append(option);
  }
  $("users-card").hidden = false;
}

async function loadUsers() {
  const users = await call("GET", "/api/auth/users");
  if (users.ok) fillUsers(users.data);
}

async function showAccount(me) {
  csrfToken = me.csrf_token || "";
  signedInAs = me.user.username;
  $("signin-card").hidden = true;
  $("account-name").textContent = me.user.username;
  $("account-role").textContent = me.user.role;
  $("account-tenant").textContent = me.tenant || me.user.tenant_id;
  if (me.sign_in === "halley-desk" && me.halley_desk && me.halley_desk.sign_out) {
    signOutAddress = me.halley_desk.sign_out;
    $("account-hd").hidden = false;
  }
  $("account-card").hidden = false;
  const settings = await call("GET", "/api/auth/tenant-settings");
  if (settings.ok) fillSettings(settings.data);
  if (me.user.role === "admin") await loadUsers();
}

async function start() {
  // The password form is not on the page while only the Halley Desk sign-in is allowed (HD_SSO_ONLY).
  if ($("signin-form")) $("signin-form").addEventListener("submit", signIn);
  $("signout-button").addEventListener("click", signOut);
  $("settings-form").addEventListener("submit", saveSettings);
  $("add-user-form").addEventListener("submit", addUser);
  $("reset-password-form").addEventListener("submit", resetPassword);
  const me = await call("GET", "/api/auth/me");
  if (me.ok && me.data.signed_in) {
    await showAccount(me.data);
  } else if (new URLSearchParams(window.location.search).get("signed_out") === "password") {
    show($("signin-error"), "Your password was changed and you were signed out. Sign in with the new password.");
  }
  document.documentElement.setAttribute("data-ready", "true");
}

start();
