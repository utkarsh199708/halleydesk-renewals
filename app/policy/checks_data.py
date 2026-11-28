"""RR-73: the constants and the wording of the pre-issue checks. Synthetic; no real insurer rule is encoded here.

Every threshold below is a FAKE placeholder, to confirm with the insurer before any real customer (PRD open
question 12). The links point at local stubs: no insurer system is called. The owner text never asks for an ID
number or a document: identity is checked on the insurer's own page, never in this chat.
"""

from __future__ import annotations

# --------------------------------------------------------------------------
# Thresholds (config constants)
# --------------------------------------------------------------------------

BREAK_IN_THRESHOLD_DAYS = 2  # FAKE placeholder, to confirm with the insurer: days after expiry before a self-inspection
PUC_MIN_DAYS_VALID = 0  # FAKE placeholder, to confirm with the insurer: days the PUC must still run from today (0 = through today)
NCB_CHECK_MAX_AGE_DAYS = 30  # FAKE placeholder, to confirm with the insurer: how old an NCB verification result may be

# --------------------------------------------------------------------------
# Stub links (local only; overridden by the environment variables named in app.policy.checks)
# --------------------------------------------------------------------------

DEFAULT_KYC_LINK_BASE = "http://127.0.0.1:4650/stub/insurer-kyc"
DEFAULT_INSPECTION_LINK_BASE = "http://127.0.0.1:4650/stub/self-inspection"

# --------------------------------------------------------------------------
# Values read from the synthetic ``preissue`` block of a record (a proposed v2.0 extension)
# --------------------------------------------------------------------------

KYC_VERIFIED = ("verified",)
KYC_FAILED = ("failed", "rejected")
KYC_METHODS = ("ckyc", "insurer_link")
NCB_DECLARED_NO_CLAIM = "no_claim"
NCB_DECLARED_CLAIM = "claim_made"
NCB_MATCH = "match"
NCB_MISMATCH = "mismatch"
INSPECTION_APPROVED = "approved"
INSPECTION_REJECTED = ("rejected", "failed")
NO_PUC_FUELS = ("electric",)  # synthetic rule: an electric car carries no pollution certificate

# --------------------------------------------------------------------------
# Reasons for the console (plain words; never a field name, a code or an ID number)
# --------------------------------------------------------------------------

REASONS = {
    "kyc_not_needed": "KYC: no switch of insurer, nothing more to check.",
    "kyc_verified": "KYC: verified with {insurer}.",
    "kyc_failed": "KYC: {insurer} could not verify the owner. A person must look at it.",
    "kyc_missing": "KYC: switching to {insurer}, whose own KYC is not done yet. Insurer KYC link sent.",
    "ncb_not_carried": "No-claim bonus: none applied to this renewal (a claim, a long gap or third-party cover).",
    "ncb_verified": "No-claim bonus: declaration and verification agree at {percent}%.",
    "ncb_declared_claim": "No-claim bonus: the owner declared a claim the record does not show.",
    "ncb_mismatch": "No-claim bonus: the verification does not match the {percent}% on record.",
    "ncb_missing": "No-claim bonus: the declaration or the verification is missing or out of date.",
    "puc_not_needed": "Pollution certificate: not needed for an electric car.",
    "puc_valid": "Pollution certificate: valid until {until}.",
    "puc_expired": "Pollution certificate: ran out on {until}.",
    "puc_missing": "Pollution certificate: no valid date on record.",
    "break_in_none": "Break-in: the policy is running or lapsed {days} days, within the threshold.",
    "break_in_approved": "Break-in: lapsed {days} days; the self-inspection is approved.",
    "break_in_rejected": "Break-in: lapsed {days} days; the self-inspection did not pass.",
    "break_in_needed": "Break-in: lapsed {days} days; self-inspection link sent, no payment link before it.",
    "cleared": "{name}: cleared by a person.",
}

CHECK_NAMES = {"break_in": "Break-in", "kyc": "KYC", "ncb": "No-claim bonus", "puc": "Pollution certificate"}

HANDOFF_PREFIX = "Pre-issue check"

# --------------------------------------------------------------------------
# What the owner is told (English and Hinglish). Each ends by saying a person will help;
# the standard handoff line with the team's hours is added after it by the code.
# --------------------------------------------------------------------------

OWNER_TEXT = {
    "kyc_link": {
        "en": (
            "Because you are moving to {insurer}, they need their own quick KYC check before the payment link. "
            "Please complete it on {insurer}'s page below (a simulated page in this demo). "
            "Please do not send ID numbers or documents in this chat."
        ),
        "hinglish": (
            "Aap {insurer} par shift ho rahe hain, isliye payment link se pehle unka apna chhota KYC check zaroori hai. "
            "Neeche diye {insurer} ke page par ise poora kar lijiye (is demo mein yeh simulated page hai). "
            "Is chat mein ID number ya documents mat bhejiye."
        ),
    },
    "kyc": {
        "en": "Before the payment link, {insurer} needs to finish its identity check (KYC).",
        "hinglish": "Payment link se pehle {insurer} ko apna identity check (KYC) poora karna hai.",
    },
    "ncb": {
        "en": "Before the payment link, the no-claim bonus on your renewal needs to be confirmed with the insurer.",
        "hinglish": "Payment link se pehle aapke renewal ka no-claim bonus insurer se confirm hona zaroori hai.",
    },
    "puc": {
        "en": "Before the payment link, the insurer needs a valid pollution certificate (PUC) for {registration}.",
        "hinglish": "Payment link se pehle insurer ko {registration} ka valid pollution certificate (PUC) chahiye.",
    },
    "inspection_link": {
        "en": (
            "Because the policy lapsed {days} days ago, the insurer needs a short self-inspection of the car before any "
            "payment link. Please use the insurer's self-inspection page below (a simulated page in this demo)."
        ),
        "hinglish": (
            "Policy {days} din pehle lapse ho gayi thi, isliye kisi bhi payment link se pehle insurer ko car ka chhota "
            "self-inspection chahiye. Neeche diye insurer ke self-inspection page ka use kijiye (is demo mein yeh "
            "simulated page hai)."
        ),
    },
    "break_in": {
        "en": "Because the policy lapsed {days} days ago, the insurer needs to look at the car's inspection first.",
        "hinglish": "Policy {days} din pehle lapse ho gayi thi, isliye insurer ko pehle car ka inspection dekhna hai.",
    },
    "after": {
        "en": "The payment link will be sent once they have cleared this.",
        "hinglish": "Unke clear karne ke baad hi payment link bheja jayega.",
    },
}

LINK_TITLES = {
    "kyc": {"en": "Open insurer KYC", "hinglish": "Insurer KYC kholein"},
    "inspection": {"en": "Open self-inspection", "hinglish": "Self-inspection"},
}
