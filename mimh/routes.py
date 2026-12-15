"""The graph: every way a run can end has one place to go.

A run's end status picks its ledger outcome and the next move. An end the
table doesn't know is a bug, not a quiet "Failed": it raises, and the caller
records it as an unhandled route so it can't slip through as approval.
"""
from __future__ import annotations

# status -> (ledger outcome, next move)
ROUTES = {
    "ticket_review":   ("Partial", "check the local ticket decision and review any draft separately"),
    "verified":        ("Success", "deliver: evidence attached"),
    "verified_weak":   ("Partial", "re-check: verify only proved a file exists, not that the work is right"),
    "done_unverified": ("Partial", "review: no verify command, so a person checks the work"),
    "waiting_on_manager":  ("Blocked", "approvals batch: the manager picks an option, then the run resumes"),
    "verify_failed":   ("Failed",  "patch: the check kept failing; read the last verify output"),
    "out_of_turns":    ("Failed",  "handoff: out of turns; resume with a narrower task or more turns"),
    "over_budget":     ("Partial", "handoff: out of budget; resume with a bigger budget or a smaller task"),
    "duplicate":       ("No-op",   "nothing: same task already ran or is parked; see the earlier run"),
}


def route(status: str) -> tuple[str, str]:
    try:
        return ROUTES[status]
    except KeyError:
        raise ValueError(f"Unhandled run end: {status}") from None


def outcome_for(status: str, evidence: str = "") -> tuple[str, str]:
    """Outcome and next move. Success needs evidence. Unknown ends become Failed, named as unhandled."""
    try:
        outcome, nxt = route(status)
    except ValueError as e:
        return "Failed", f"fix the harness: {e}"
    if outcome == "Success" and not evidence.strip():
        return "Partial", "review: marked done with no evidence attached"
    return outcome, nxt
