"""The web app: one process serving the API and the no-build frontend in ``web/``.

Routers are found, not listed: every module in ``app/api/`` that defines
``router`` is included, so a task adds a file there and never edits this one.
"""

from __future__ import annotations

import asyncio
import importlib
import logging
import mimetypes
import pkgutil
from contextlib import asynccontextmanager
from html import escape
from typing import Any, AsyncIterator

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from app import __version__, db
from app.auth import shared as shared_sign_in
from app.auth import topbar
from app.config import WEB_DIR, check_startable, get_settings
from app.security import AccessGateMiddleware, BodyLimitMiddleware, SecurityHeadersMiddleware, new_link_generation_if_the_book_is_empty
from app.tenancy import TenantScopeMiddleware, configured_tenant_ids, pinned_tenant_id, tenant_scope

log = logging.getLogger("renewals")

BANNER_TEXT = "Demo. Sample data. No real messages, payments or policies."

# Some Windows machines map .js to text/plain in the registry, and a browser will not run
# a module script served that way. Fix the two types the frontend needs.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")

_PLACEHOLDER = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}: Ria Renewals demo</title>
<link rel="stylesheet" href="/css/base.css">
</head>
<body>
<div class="demo-banner" role="note">{banner}</div>
<main class="placeholder">
<h1>{title}</h1>
<p>This page is temporarily unavailable. The rest of the demo is running on sample data.</p>
</main>
<script type="module">
import {{ markReady }} from "/js/api.js";
markReady();
</script>
</body>
</html>
"""


def _page(file_name: str, title: str, request: Request | None = None) -> HTMLResponse:
    """A page from ``web/``, or a plain placeholder while that page does not exist yet. For a person
    signed in with Halley Desk it carries the Halley Desk top bar (X-07, ``app/auth/topbar.py``)."""
    path = WEB_DIR / file_name
    if path.is_file():
        page = path.read_text(encoding="utf-8")
    else:
        page = _PLACEHOLDER.format(title=escape(title), banner=escape(BANNER_TEXT))
    return HTMLResponse(page if request is None else topbar.page_for(request.scope, page))


def _optional_module(name: str) -> Any | None:
    """Import a module that a later task builds; None while it does not exist."""
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as error:
        if error.name and (name == error.name or name.startswith(error.name + ".")):
            return None  # the module itself (or its package) is not there yet
        raise  # the module exists but one of its own imports is broken


def _start_data(problems: list[str]) -> None:
    """Fill the demo with its established cast and import synthetic tenant feeds."""
    try:
        tenant_ids = (get_settings().tenant_id,) if pinned_tenant_id() else configured_tenant_ids()
        for tenant_id in tenant_ids:
            with tenant_scope(tenant_id):
                # RR-101: no link of an earlier book opens the new one. The generation file sits
                # beside each tenant's own database, so this is per tenant.
                new_link_generation_if_the_book_is_empty()
                if tenant_id == "demo":
                    seed = _optional_module("app.seed")
                    if seed is not None and hasattr(seed, "seed_if_empty"):
                        seed.seed_if_empty()
                        continue
                importer = _optional_module("app.v2.importer")
                if importer is None or not hasattr(importer, "import_due"):
                    continue
                conn = db.connect()
                try:
                    if conn.execute("SELECT 1 FROM renewals LIMIT 1").fetchone() is None:
                        with db.transaction(conn):
                            importer.import_due(conn)
                finally:
                    conn.close()
    except Exception:
        log.exception("Loading the demo data failed. The app is running with what the database holds.")
        problems.append("demo data could not be loaded")


def _finish_interrupted_payments(problems: list[str]) -> None:
    """RR-333: once at every start-up, finish what a crash left after a committed payment, in each tenant's book.

    The steps are ``app.engine.payment_resume.START_UP_STEPS`` (paid with no policy; issued and never announced).
    It runs whether or not the scheduler is on, after the demo data and before the first request. A tenant
    whose database does not exist yet has nothing to finish, and none is created for it.
    """
    try:
        from app.engine import payment_resume

        tenant_ids = (get_settings().tenant_id,) if pinned_tenant_id() else configured_tenant_ids()
        for tenant_id in tenant_ids:
            with tenant_scope(tenant_id):
                if not payment_resume.book_exists():
                    continue
                done = payment_resume.run_start_up_pass()
                if any(done.values()):
                    log.warning("Tenant %s: interrupted payments finished at start-up: %s.", tenant_id, done)
    except Exception:
        log.exception("Interrupted payments could not be checked at start-up.")
        problems.append("interrupted payments could not be checked")


def _include_routers(web_app: FastAPI, problems: list[str]) -> list[str]:
    """Include the ``router`` of every module in ``app/api/``. Returns the module names included."""
    api_package = importlib.import_module("app.api")
    included = []
    for info in sorted(pkgutil.iter_modules(api_package.__path__), key=lambda item: item.name):
        if info.name.startswith("_"):
            continue
        try:
            module = importlib.import_module(f"{api_package.__name__}.{info.name}")
        except Exception:
            log.exception("Could not load the routes in app/api/%s.py. They are not served.", info.name)
            problems.append(f"routes in app/api/{info.name}.py could not be loaded")
            continue
        router = getattr(module, "router", None)
        if isinstance(router, APIRouter):
            web_app.include_router(router)
            included.append(info.name)
    return included


def create_app(*, seed_on_start: bool = True, warm_assistant: bool = False) -> FastAPI:
    """Build the app. Refuses (ConfigError) when open to other machines with no access code.

    ``seed_on_start=False`` leaves an empty database empty; tests use it.
    ``warm_assistant=True`` (the real server only) gets the Claude assistant ready in the
    background at start-up, so the first question of a demo is not the slow one.
    """
    check_startable()
    shared_sign_in.configure_from_env()  # X-04: HD_SSO_*; off by default, and then nothing changes
    topbar.configure_from_env()  # X-07: HD_HOME_URL*, HD_SSO_TENANT_NAME; read only while HD_SSO is on
    problems: list[str] = []

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        conn = db.connect()
        try:
            db.init_schema(conn)
        finally:
            conn.close()
        if seed_on_start:
            # In a worker thread: the seeder drives the (async) engine with its own event loop.
            await asyncio.to_thread(_start_data, problems)
        await asyncio.to_thread(_finish_interrupted_payments, problems)  # RR-333, scheduler on or off
        if warm_assistant:
            from app import ai

            ai.enable_warm_up()
            ai.request_warm_up()
        # The background scheduler runs only when RENEWALS_SCHEDULER is on (off by default: the demo
        # sends a reminder when a button is pressed, and never waits for a tick).
        runner = None
        if get_settings().scheduler:
            from app.scheduler import Runner

            runner = Runner()
            runner.start()
            log.info("The reminder scheduler is on: one tick every %s seconds.", runner.interval)
        app.state.scheduler = runner
        events_sender = None  # X-10: the outcome-event sender, only while HD_EVENTS is on
        from app import hd_events

        if hd_events.enabled():
            from app.hd_events.sender import Runner as EventsRunner

            events_sender = EventsRunner()
            events_sender.start()
            log.info("Outcome events are on: the outbox is sent every %s seconds.", events_sender.interval)
        app.state.hd_events_sender = events_sender
        try:
            yield
        finally:
            if events_sender is not None:
                await events_sender.stop()
            if runner is not None:
                await runner.stop()
            if warm_assistant:
                from app import ai

                ai.disable_warm_up()

    app = FastAPI(
        title="Ria Renewals (demo)",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.problems = problems
    app.state.scheduler = None  # the running app.scheduler.Runner, set at start-up when the scheduler is on

    # The middleware added last runs first: headers, then the shared sign-in's session (X-04: it names
    # the session's tenant, whatever X-Tenant-ID the browser sent), then the tenant scope, then the body
    # cap, then the access gate. A refused tenant's 404 still carries the safety headers.
    # Bodies are capped at 64 KB; only the outcome-feed import (a CSV file) may be larger.
    from app.hd_events import outside_feed

    app.add_middleware(AccessGateMiddleware)
    app.add_middleware(BodyLimitMiddleware, larger={
        ("POST", "/api/console/outcome-feed"): (outside_feed.MAX_BYTES, outside_feed.TOO_LARGE),  # RR-155
    })
    app.add_middleware(TenantScopeMiddleware)
    app.add_middleware(shared_sign_in.SharedSessionMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)

    app.state.routers = _include_routers(app, problems)

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    def split_page(request: Request) -> HTMLResponse:
        """The owner's phone and the operations console side by side."""
        return _page("index.html", "Ria Renewals", request)

    @app.api_route("/phone", methods=["GET", "HEAD"], include_in_schema=False)
    def phone_page(request: Request) -> HTMLResponse:
        return _page("phone.html", "Owner's phone (simulated channel)", request)

    @app.api_route("/console", methods=["GET", "HEAD"], include_in_schema=False)
    def console_page(request: Request) -> HTMLResponse:
        return _page("console.html", "Operations console", request)

    @app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
    def no_icon() -> Response:
        """The demo has no icon (no brand artwork). An empty answer keeps the browser console clean."""
        return Response(status_code=204, headers={"Cache-Control": "public, max-age=86400"})

    if WEB_DIR.is_dir():
        app.mount("/", StaticFiles(directory=WEB_DIR), name="web")
    return app


def __getattr__(name: str) -> Any:
    """``app.main.app`` is built the first time it is asked for (for tools that expect it)."""
    if name == "app":
        instance = create_app()
        globals()["app"] = instance
        return instance
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
