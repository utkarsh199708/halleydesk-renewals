"""The grievance contact line and the Bima Bharosa (IRDAI) link (RR-75). Pure: no database, no sending.

The officer's details come from the environment (``RENEWALS_GRIEVANCE_OFFICER_NAME``, ``_EMAIL``,
``_PHONE``). The defaults are synthetic placeholders and must be replaced before a real launch.
The reminder texts in ``app/channel/templates.py`` do not carry this line yet: see the RR-75 report.
"""

from __future__ import annotations

import os

BIMA_BHAROSA_URL = "https://bimabharosa.irdai.gov.in/"
RESPONSE_DAYS = 14

_DEFAULTS = {
    "name": "Meera Kulkarni (placeholder grievance officer)",
    "email": "grievance.officer@example.com",
    "phone": "+910000000199",
}


def officer() -> dict[str, str]:
    """The grievance officer's name, email and phone, from the environment or the placeholders."""
    return {key: (os.environ.get(f"RENEWALS_GRIEVANCE_OFFICER_{key.upper()}") or default).strip()
            for key, default in _DEFAULTS.items()}


def grievance_line() -> str:
    """One fixed line naming the grievance officer and the Bima Bharosa link."""
    who = officer()
    return (
        f"For a complaint, write to our grievance officer {who['name']} at {who['email']} or {who['phone']}. "
        f"You can also reach IRDAI through Bima Bharosa: {BIMA_BHAROSA_URL}"
    )


def complaint_received_line(*, reminders_stopped: bool = True) -> str:
    """The one fixed reply when an owner's message is a complaint."""
    who = officer()
    line = (
        f"We are sorry about this. Your complaint is with our grievance officer {who['name']}, "
        f"who will reply within {RESPONSE_DAYS} days. Contact: {who['email']} or {who['phone']}. "
        f"You can also use IRDAI Bima Bharosa: {BIMA_BHAROSA_URL}"
    )
    return f"{line} Reminders to you are stopped." if reminders_stopped else line
