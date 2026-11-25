"""``python -m app`` starts the demo on the configured host and port.

Defaults: 127.0.0.1 and port 4300. On Cloud Run the PORT variable is honoured.
"""

from __future__ import annotations

import logging
import sys

import uvicorn

from app.config import ConfigError, check_startable


def main() -> int:
    """Start the server. Returns a non-zero exit code when the settings forbid a start."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        settings = check_startable()
        from app.main import create_app

        app = create_app(warm_assistant=True)
    except ConfigError as error:
        print(str(error), file=sys.stderr)
        return 2

    host = settings.bind_host
    print(f"Ria Renewals demo: http://{host}:{settings.port}  (assistant: {settings.assistant_mode})", flush=True)
    uvicorn.run(
        app,
        host=host,
        port=settings.port,
        log_level="info",
        server_header=False,
        access_log=False,  # request paths can carry signed link tokens; keep them out of the logs
        proxy_headers=not settings.is_loopback,
        forwarded_allow_ips="*" if not settings.is_loopback else None,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
