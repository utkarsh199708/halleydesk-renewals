// Shared helpers for every page of the demo. No build step: import this file as an ES module.
//
//   import { getJSON, postJSON, poll, markReady } from "/js/api.js";
//
// Importing it also does two things on the page:
//   1. installs error hooks: an uncaught error, a rejected promise nobody handled, or a
//      script or stylesheet that failed to load sets data-js-error on <html>. The smoke
//      test fails on that attribute (FR-63).
//   2. adds the class "embedded" to <html> when the page is shown inside the split view,
//      so the page's own copy of the demo banner is hidden there (see /css/base.css).
//
// Write message text with textContent, never innerHTML.

const root = document.documentElement;

/** A failed API call: the server answered with an error, or could not be reached. */
export class ApiError extends Error {
  constructor(message, status, detail) {
    super(message);
    this.name = "ApiError";
    this.status = status;   // HTTP status, or 0 when the server could not be reached
    this.detail = detail;   // the parsed error body, when there was one
  }
}

function noteError(text) {
  if (!root.hasAttribute("data-js-error")) {
    root.setAttribute("data-js-error", String(text || "error").slice(0, 300));
  }
}

window.addEventListener("error", (event) => {
  const target = event.target;
  if (target && target !== window && (target.tagName === "SCRIPT" || target.tagName === "LINK")) {
    noteError("failed to load " + (target.src || target.href || target.tagName.toLowerCase()));
  } else if (!target || target === window) {
    noteError(event.message || "script error");
  }
}, true);

window.addEventListener("unhandledrejection", (event) => {
  const reason = event.reason;
  noteError((reason && (reason.message || String(reason))) || "unhandled promise rejection");
});

if (window.self !== window.top) {
  root.classList.add("embedded");
}

async function request(method, url, body, withHeaders = false) {
  const options = {
    method,
    credentials: "same-origin",
    cache: "no-store",
    headers: { Accept: "application/json" },
  };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }

  let response;
  try {
    response = await fetch(url, options);
  } catch (error) {
    throw new ApiError("The server could not be reached.", 0, null);
  }

  if (response.status === 401) {
    // The access code is needed (or has timed out): go to the login page.
    window.top.location.assign("/login");
    throw new ApiError("An access code is needed.", 401, null);
  }

  let data = null;
  const text = await response.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (error) {
      data = null;
    }
  }

  if (!response.ok) {
    let message = "The request failed (" + response.status + ").";
    if (data && typeof data.detail === "string") {
      message = data.detail;
    }
    throw new ApiError(message, response.status, data);
  }
  return withHeaders ? { data, headers: response.headers } : data;
}

/** GET a JSON document. Throws ApiError when the server answers with an error. */
export function getJSON(url) {
  return request("GET", url);
}

/** GET a JSON document and the response headers: {data, headers}. Throws ApiError like getJSON. */
export function getJSONWithHeaders(url) {
  return request("GET", url, undefined, true);
}

/** POST a JSON body (default {}) and return the JSON answer. Throws ApiError on an error. */
export function postJSON(url, body = {}) {
  return request("POST", url, body);
}

/**
 * Call `task` now and then again `intervalMs` after each run finishes (runs never overlap).
 * Returns a function that stops the polling.
 *
 * A failed API call (ApiError) does not stop the polling: it is passed to `onError`
 * if given, and the next run goes ahead. Any other error is a bug in the page: it is
 * reported (which sets data-js-error) and the polling carries on.
 */
export function poll(task, intervalMs = 2000, onError = null) {
  let stopped = false;
  let timer = null;

  async function run() {
    if (stopped) {
      return;
    }
    try {
      await task();
    } catch (error) {
      if (error instanceof ApiError) {
        if (onError) {
          onError(error);
        }
      } else {
        noteError((error && error.message) || String(error));
        console.error(error);
      }
    }
    if (!stopped) {
      timer = window.setTimeout(run, intervalMs);
    }
  }

  run();
  return function stop() {
    stopped = true;
    if (timer !== null) {
      window.clearTimeout(timer);
    }
  };
}

/** Call once, after the page's first full render. Sets data-ready="1" on <html>. */
export function markReady() {
  root.setAttribute("data-ready", "1");
}
