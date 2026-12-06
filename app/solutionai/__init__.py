"""SolutionAI hand-off for mid-term endorsements (RR-168).

Renewals creates Section II endorsement cases here when an owner accepts a
WhatsApp add-on campaign. The demo uses the in-process mock; set
``RENEWALS_SOLUTIONAI_BASE_URL`` for a real SolutionAI intake URL. The contract
is documented in ``docs/contracts/solutionai-section-ii.md``.
"""

from __future__ import annotations

from app.solutionai.client import (
    ENDORSEMENT_TYPE_SECTION_II,
    SectionIIEndorsementRequest,
    SectionIIEndorsementResult,
    create_section_ii_endorsement,
    deliver_section_ii,
    existing_section_ii,
    list_inbox,
    persist_section_ii,
    uses_http,
    whatsapp_in_mock_mode,
)

__all__ = [
    "ENDORSEMENT_TYPE_SECTION_II",
    "SectionIIEndorsementRequest",
    "SectionIIEndorsementResult",
    "create_section_ii_endorsement",
    "deliver_section_ii",
    "existing_section_ii",
    "list_inbox",
    "persist_section_ii",
    "uses_http",
    "whatsapp_in_mock_mode",
]
