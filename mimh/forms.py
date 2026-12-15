"""One field catalogue for the command line, offline forms and ledger validation."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Field:
    label: str
    kind: str = "text"
    required: bool = False
    default: str = ""
    options: tuple = ()
    hint: str = ""


def choice(label, values, default="", *, required=False, hint=""):
    return Field(label, "choice", required, default, tuple(values.split()), hint)


OWNER = Field("Owner", required=True, hint="Who will follow through?")
DUE = Field("Due date", "date")
DATE = Field("Date", "date", True)
CURRENCY = Field("Currency", "currency", True, "USD", hint="Three-letter currency code")
AMOUNT = Field("Amount", "money", True)
DEAL = Field("Linked deal", "ref:deal")
PARTNER = Field("Counterparty", required=True)
EVIDENCE = Field("Source or proof", required=True, hint="Document, receipt reference or dated note. Keep bank details out.")
NOTE = Field("Notes", "textarea")
KINDS = {
    "deal": "Deal", "delivery": "Deliverable", "invoice": "Receivable", "receipt": "Receipt",
    "reversal": "Reverse a receipt", "expense": "Expense", "right": "Rights check",
    "plan": "Show budget", "goal": "Campaign goal", "reading": "Campaign result", "task": "Task",
    "review": "Deadline review", "confirmation": "Confirmed ticket count",
}
REVIEW_KEYS = ("notice", "usage_end", "paid_until", "exclusive_end")
SCHEMAS = {
    "deal": {
        "name": Field("Deal name", required=True),
        "partner": PARTNER,
        "kind": choice("Type", "brand sync live licensing distribution publishing appearance other", "brand"),
        "stage": choice("Stage", "lead offered negotiating contracted complete passed cancelled", "lead"),
        "owner": OWNER, "next": Field("Next step"), "due": Field("Next decision", "date"),
        "fee": Field("Gross fee", "money", hint="Leave blank if unknown. This does not create an invoice."),
        "currency": CURRENCY,
        "category": Field("Category", hint="Reuse the same category for competing deals, such as footwear."),
        "territory": Field("Territories", "markets", hint="Use WORLD or comma-separated country codes, such as US,CA."),
        "start": Field("Campaign starts", "date"), "end": Field("Campaign ends", "date"),
        "exclusive": choice("Exclusivity", "unknown yes no", "unknown"),
        "exclusive_start": Field("Exclusive from", "date", hint="Defaults to the campaign start."),
        "exclusive_end": Field("Exclusive through", "date", hint="Defaults to the campaign end."),
        "usage": Field("Channels and usage", hint="Scope, ownership and allowed placements"),
        "usage_end": Field("Usage ends", "date"),
        "paid_until": Field("Paid media ends", "date"),
        "notice": Field("Option or notice deadline", "date"),
        "ai": choice("Voice, likeness or AI use", "unknown excluded requested consent-recorded", "unknown"),
        "consent": Field("Specific consent reference"),
        "interest": Field("Manager interest or second role", hint="Record any potential conflict for independent review."),
        "notes": NOTE,
    },
    "delivery": {
        "deal": Field("Deal", "ref:deal", True),
        "name": Field("Deliverable", required=True, hint="Include the platform, format and count."),
        "owner": OWNER, "due": Field("Due date", "date", True),
        "stage": choice("Stage", "planned review approved delivered cancelled", "planned"),
        "sponsored": choice("Sponsored content", "unknown yes no", "unknown"),
        "disclosure": Field("Disclosure review", hint="Where and how viewers see or hear the disclosure"),
        "notes": NOTE,
    },
    "invoice": {
        "entry": Field("Invoice or entry", required=True),
        "counterparty": PARTNER, "amount": AMOUNT, "currency": CURRENCY, "owner": OWNER,
        "due": DUE, "deal": DEAL, "reference": Field("Invoice number"),
        "stage": choice("Stage", "fronted invoiced disputed void", "invoiced"),
        "rate": Field("Management commission %", "percent",
                      hint="Only enter an agreed rate. Applies to receipts less the excluded amount."),
        "excluded": Field("Excluded amount", "money", hint="Reimbursements or non-commissionable amounts, deducted first"),
        "notes": NOTE,
    },
    "receipt": {
        "invoice": Field("Receivable", "ref:invoice", True), "amount": AMOUNT, "date": DATE,
        "reference": Field("Payment reference", required=True, hint="Unique for this invoice. No account numbers."),
    },
    "reversal": {
        "receipt": Field("Receipt to reverse", "ref:receipt", True), "date": DATE,
        "reason": Field("Reason for correction", required=True),
    },
    "expense": {
        "name": Field("Expense", required=True), "partner": PARTNER, "owner": OWNER,
        "amount": AMOUNT, "currency": CURRENCY, "due": DUE, "deal": DEAL,
        "stage": choice("Stage", "planned committed paid void", "planned"),
        "paid": Field("Payment date", "date"), "reference": Field("Payment reference"),
        "notes": NOTE,
    },
    "right": {
        "name": Field("Recording or work", required=True),
        "isrc": Field("Recording ISRC", "isrc", True),
        "iswc": Field("Work ISWC", "iswc"),
        "check": choice("Check", "splits master publishing sample pro mlc soundexchange other", required=True),
        "stage": choice("Result", "review requested issue verified not-applicable", "review"),
        "owner": OWNER, "due": Field("Follow-up or recheck", "date"),
        "scope": Field("Territory or use", hint="Describe what the evidence actually covers."),
        "notes": NOTE,
    },
    "plan": {
        "show": Field("Show", "show", True), "owner": OWNER, "currency": CURRENCY,
        "ticket": Field("Net ticket price", "money", True, hint="Per paid ticket after tax and fees"),
        "target": Field("Sales target", "count", hint="Defaults to capacity"),
        "formula": choice("Payout formula", "higher-of plus", "higher-of", hint="Guarantee versus door share, or guarantee plus door share"),
        "guarantee": Field("Guarantee", "money", True, "0"),
        "share": Field("Artist door share %", "percent", True, "100"),
        "house": Field("Deductions before split", "money", True, "0"),
        "costs": Field("Artist costs", "money", True, "0", hint="Total travel, crew, production and promotion"),
        "settled": Field("Actual artist settlement", "money", hint="Amount on the settlement sheet, before artist costs"),
        "notes": NOTE,
    },
    "goal": {
        "name": Field("Campaign", required=True), "owner": OWNER,
        "metric": Field("Outcome", required=True, hint="For example, opted-in fans or paid tickets"),
        "channel": Field("Channel or audience"), "start": Field("Start", "date", True),
        "due": Field("Target date", "date", True), "baseline": Field("Starting count", "count", True, "0"),
        "target": Field("Target count", "count", True), "budget": Field("Budget", "money"),
        "currency": CURRENCY, "hypothesis": Field("What will you test?", "textarea", True),
        "stage": choice("Stage", "active paused closed", "active"),
        "learning": Field("Result and next move", "textarea"),
    },
    "reading": {
        "goal": Field("Campaign", "ref:goal", True), "date": DATE,
        "total": Field("Observed count", "count", True, hint="Cumulative count including the starting baseline"),
        "spent": Field("Spend to date", "money", hint="Cumulative in campaign currency. Leave blank if unknown."),
        "notes": NOTE,
    },
    "task": {
        "name": Field("Action", required=True), "owner": OWNER, "due": DUE,
        "priority": choice("Priority", "normal high", "normal"),
        "stage": choice("Stage", "open waiting done cancelled", "open"),
        "notes": NOTE,
    },
    "confirmation": {
        "show": Field("Show", "show", True),
        "date": Field("Report date", "date", True),
        "sold": Field("Verified tickets sold", "count", True),
        "basis": Field("Reports checked", "digest", True),
    },
    "review": {
        "deal": Field("Deal", "ref:deal", True),
        "milestone": choice("Deadline", " ".join(REVIEW_KEYS), required=True),
        "date": DATE, "decision": Field("Decision or confirmed action", "textarea", True),
    },
}

from .workflows import extend

extend(KINDS, SCHEMAS, Field, choice)
for schema in SCHEMAS.values():
    schema["evidence"] = EVIDENCE
