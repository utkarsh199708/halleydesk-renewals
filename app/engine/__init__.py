"""The conversation engine (PRD 11.1 and 11.4): the hub between the channel, the quotes,
the assistant, payments, policy issue and the platform adapter.

Importing the package registers the tap handlers: the main journey in ``handlers``, then the
other paths in ``handlers_more`` when that file exists. A fault in ``handlers_more`` is logged
and does not stop the main journey.
"""

from __future__ import annotations

import importlib
import importlib.util
import logging

from app.engine import handlers  # noqa: F401  (registers the taps of the main journey)

_MORE = "app.engine.handlers_more"

if importlib.util.find_spec(_MORE) is not None:
    try:
        importlib.import_module(_MORE)
    except Exception:
        logging.getLogger("renewals.engine").exception(
            "The extra tap handlers in app/engine/handlers_more.py could not be loaded. The main journey still works."
        )
