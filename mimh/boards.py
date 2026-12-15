"""Recompute management views from the same records used for the ledger and CLI.

All amounts are exact decimals. A projected, pledged or billed amount is never a receipt.
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import date
from decimal import Decimal

from .desks import tour_board
from .forms import REVIEW_KEYS
from .records import Book, rounded

ZERO = Decimal(0)
FORECAST_DAYS = 30
COUNT_STALE_DAYS = 7
GOAL_STALE_DAYS = 7
DECISION_STAGES = {"lead", "offered", "negotiating"}
SIGNED = {"contracted", "complete"}


def days_left(iso, today):
    return (date.fromisoformat(iso) - today).days if iso else None


def receivables(book: Book, today: date):
    reversed_ids = {r["receipt"] for r in book.all("reversal")}
    receipts = defaultdict(list)
    for r in book.all("receipt"):
        if r["id"] not in reversed_ids:
            receipts[r["invoice"]].append(r)
    rows = []
    for entry in book.all("invoice"):
        payments = sorted(receipts[entry["id"]], key=lambda x: x["date"])
        gross = Decimal(entry["amount"])
        legacy_paid = entry["stage"] == "collected"
        paid = gross if legacy_paid else sum((Decimal(r["amount"]) for r in payments), ZERO)
        remaining = gross - paid if entry["stage"] != "void" else ZERO
        stage = "collected" if paid == gross else entry["stage"]
        days = days_left(entry["due"], today)
        late = max(0, -(days or 0)) if remaining else 0
        rate = Decimal(entry["rate"]) if entry["rate"] else None
        commission = None
        if rate is not None:
            basis = max(ZERO, paid - Decimal(entry["excluded"] or "0"))
            commission = rounded(basis * rate / 100, entry["currency"])
        rows.append({**entry, "stage": stage, "gross": gross, "paid": paid, "remaining": remaining,
                     "payments": payments, "days": days, "late": late, "commission": commission,
                     "net": paid - commission if commission is not None else None})
    return sorted(rows, key=lambda r: (not r["remaining"], r["due"] or "9999", r["id"]))


def cashflow(book: Book, today: date, invoices=None):
    """Only dated, undisputed, billed balances enter the future window. No cross-currency sums."""
    rows = receivables(book, today) if invoices is None else invoices
    keys = ("open", "late", "disputed", "received", "commission", "unrated", "net_after_commission",
            "committed", "spent", "due_in", "due_out", "past_due_out", "planned", "net_due", "undated")
    out = defaultdict(lambda: dict.fromkeys(keys, ZERO))
    for r in rows:
        if r["stage"] == "void":
            continue
        c = out[r["currency"]]
        c["open"] += r["remaining"]
        c["received"] += r["paid"]
        if r["commission"] is not None:
            c["commission"] += r["commission"]
            c["net_after_commission"] += r["net"]
        else:
            c["unrated"] += r["paid"]
        if r["late"]:
            c["late"] += r["remaining"]
        if r["stage"] == "disputed":
            c["disputed"] += r["remaining"]
        if r["days"] is None:
            c["undated"] += r["remaining"]
        elif r["stage"] == "invoiced" and 0 <= r["days"] < FORECAST_DAYS:
            c["due_in"] += r["remaining"]
    for x in book.all("expense"):
        if x["stage"] == "void":
            continue
        amt = Decimal(x["amount"])
        c = out[x["currency"]]
        if x["stage"] == "committed":
            c["committed"] += amt
            days = days_left(x["due"], today)
            if days is not None and 0 <= days < FORECAST_DAYS:
                c["due_out"] += amt
            elif days is not None and days < 0:
                c["past_due_out"] += amt
        elif x["stage"] == "paid":
            c["spent"] += amt
        else:
            c["planned"] += amt
    for c in out.values():
        c["net_due"] = c["due_in"] - c["due_out"]
    return dict(sorted(out.items()))


def _scope(d, exclusive):
    start, end = d["start"], d["end"]
    if exclusive:
        start, end = d["exclusive_start"] or start, d["exclusive_end"] or end
    elif end:
        # Paid media and usage keep a campaign live after its last post. A blank end
        # stays open-ended, so it is never narrowed to a usage date.
        end = max([end, *(d.get(k) or "" for k in ("usage_end", "paid_until"))])
    return start, end


def _restricted_window(restriction, campaign):
    """Compare one agreement's category hold to the other campaign's actual dates.

    Endpoints are inclusive. Missing evidence warrants review, never invented dates.
    """
    if restriction["exclusive"] != "yes":
        return None
    start, end = _scope(restriction, True)
    other_start, other_end = _scope(campaign, False)
    if (end and other_start and end < other_start) or (other_end and start and other_end < start):
        return None
    return {"restricted_by": restriction["partner"],
            "start": max(start, other_start) if start and other_start else "",
            "end": min(end, other_end) if end and other_end else ""}


def deal_risks(rows):
    risks = defaultdict(list)
    for i, a in enumerate(rows):
        if a["stage"] in {"cancelled", "passed"} or not a["category"]:
            continue
        for b in rows[i+1:]:
            if b["stage"] in {"cancelled", "passed"} or b["category"].casefold() != a["category"].casefold():
                continue
            windows = [w for w in (_restricted_window(a, b), _restricted_window(b, a)) if w]
            if not windows:
                continue
            x, y = set(a["territory"].split(",")), set(b["territory"].split(","))
            if not ({"", "WORLD"} & (x | y)) and x.isdisjoint(y):
                continue
            shared = "" if "" in (x | y) else ",".join(sorted(
                y if "WORLD" in x else x if "WORLD" in y else (x & y)))
            for d, other in ((a, b), (b, a)):
                risks[d["id"]].append({"id": other["id"], "name": other["name"],
                                      "partner": other["partner"], "stage": other["stage"],
                                      "territory": shared, "windows": windows})
    return risks


def deal_board(book: Book, today: date, invoices=None):
    deals = book.all("deal")
    risks = deal_risks(deals)
    invoices = receivables(book, today) if invoices is None else invoices
    bills, jobs = defaultdict(list), defaultdict(list)
    for x in invoices:
        if x["deal"] and x["stage"] != "void":
            bills[x["deal"]].append(x)
    for x in book.all("delivery"):
        jobs[x["deal"]].append(x)
    reviewed = {(x["deal"], x["milestone"], x["deadline"]) for x in book.all("review")}
    result = []
    for d in deals:
        rid = d["id"]
        gaps = []
        if d["stage"] not in {"passed", "cancelled"}:
            if d["ai"] == "requested":
                gaps.append("Review voice, likeness or AI permission before use")
            if d["interest"]:
                gaps.append("Disclose the second role and check independent review")
            if d["kind"] in ("brand", "sync", "licensing", "appearance"):
                if d["ai"] == "unknown":
                    gaps.append("Confirm AI and likeness terms")
                if d["exclusive"] == "unknown":
                    gaps.append("Confirm exclusivity")
                if not d["usage"] or not d["usage_end"]:
                    gaps.append("Check scope and duration of usage")
                if not d["territory"]:
                    gaps.append("Confirm territories")
                if not d["start"] or not d["end"]:
                    gaps.append("Check campaign dates")
                if d["kind"] == "brand" and not d["category"]:
                    gaps.append("Set a category to compare other deals")
            if d["exclusive"] == "yes" and not (d["category"] and all(_scope(d, True))):
                gaps.append("Check exclusivity category and dates")
        reminders = []
        if d["stage"] in SIGNED:
            for key in REVIEW_KEYS:
                if key == "exclusive_end" and d["exclusive"] != "yes":
                    continue
                due = d[key] or (d["end"] if key == "exclusive_end" else "")
                if due and (rid, key, due) not in reviewed:
                    reminders.append({"key": key, "due": due, "days": days_left(due, today)})
        signed_fee = Decimal(d["fee"]) if d["stage"] in SIGNED and d["fee"] else None
        billed = sum((x["gross"] for x in bills[rid]), ZERO)
        received = sum((x["paid"] for x in bills[rid]), ZERO)
        result.append({**d, "conflicts": risks[rid], "gaps": gaps, "reminders": reminders,
                       "deliveries": sorted(jobs[rid], key=lambda r: r["due"]),
                       "billed": billed, "received": received, "balance": billed - received,
                       "unbilled": signed_fee - billed if signed_fee is not None else None})
    return sorted(result, key=lambda d: (d["stage"] in {"passed", "cancelled", "complete"},
                                         not d["conflicts"], d["due"] or "9999", d["id"]))


def show_payout(plan, sold):
    """Either max(guarantee, door share) or guarantee + door share. No assumed fee structure."""
    door = max(ZERO, Decimal(plan["ticket"]) * sold - Decimal(plan["house"]))
    share = rounded(door * Decimal(plan["share"]) / 100, plan["currency"])
    minimum = Decimal(plan["guarantee"])
    return minimum + share if plan["formula"] == "plus" else max(minimum, share)


def break_even(plan):
    """First whole ticket count covering costs, including currency rounding. None if impossible."""
    costs = Decimal(plan["costs"])
    if show_payout(plan, 0) >= costs:
        return 0
    if not Decimal(plan["ticket"]) or not Decimal(plan["share"]):
        return None
    more = costs - (Decimal(plan["guarantee"]) if plan["formula"] == "plus" else ZERO)
    upper = math.ceil((more * 100 / Decimal(plan["share"]) + Decimal(plan["house"])) / Decimal(plan["ticket"])) + 1
    lo = 1
    while lo < upper:
        mid = (lo + upper) // 2
        if show_payout(plan, mid) >= costs:
            upper = mid
        else:
            lo = mid + 1
    return lo


def tour_plans(book: Book, today: date):
    result = []
    plans = {p["show"]: p for p in book.all("plan")}
    for show in tour_board(book.act, today, book=book):
        plan = plans.get(show["id"])
        cap = show["cap"]
        # Analyst scenarios retain the last report until resolved. Manager-facing
        # views suspend forecasts while the two relevant dates are disputed.
        counts = show["daily_counts"]
        sold = counts[-1]["sold"] if counts else None
        left = days_left(show["date"], today)
        target = int(plan["target"]) if plan and plan["target"] else cap
        age = -days_left(counts[-1]["date"], today) if counts else None
        delta = pace = needed = projected = None
        if len(counts) > 1:
            a, b = counts[-2:]
            span = (date.fromisoformat(b["date"]) - date.fromisoformat(a["date"])).days
            delta = b["sold"] - a["sold"]
            pace = delta / span
        if left > 0 and sold is not None and target:
            needed = max(0, target - sold) / left
        if left > 0 and pace is not None and age <= COUNT_STALE_DAYS and delta >= 0:
            projected = round(sold + pace * (age + left))
            if cap:
                projected = min(cap, projected)
        x = {**show, "plan": plan, "sold": sold, "target": target, "age": age, "days": left,
             "count_date": counts[-1]["date"] if counts else None,
             "count_source": counts[-1].get("source") if counts else "",
             "pct": sold / cap if cap and sold is not None else None,
             "pace": pace, "needed": needed, "projected": projected, "delta": delta,
             "at_risk": projected is not None and target is not None and projected < target}
        if plan:
            costs = Decimal(plan["costs"])
            x["break_even"] = be = break_even(plan)
            x["unreachable"] = be is None or (cap is not None and be > cap)
            x["margins"] = {k: show_payout(plan, v) - costs if v is not None else None
                            for k, v in (("current", sold), ("target", target), ("capacity", cap), ("pace", projected))}
            x["actual"] = Decimal(plan["settled"]) - costs if plan["settled"] else None
        result.append(x)
    return result


def goal_board(book: Book, today: date):
    readings = defaultdict(list)
    for r in book.all("reading"):
        if r["date"] <= today.isoformat():
            readings[r["goal"]].append(r)
    result = []
    for g in book.all("goal"):
        series = sorted(readings[g["id"]], key=lambda r: r["date"])
        latest = series[-1] if series else {}
        total = int(latest["total"]) if latest else None
        start, end = date.fromisoformat(g["start"]), date.fromisoformat(g["due"])
        gained = total - int(g["baseline"]) if total is not None else None
        required = int(g["target"]) - int(g["baseline"])
        progress = gained / required if gained is not None else None
        spent = Decimal(latest["spent"]) if latest.get("spent") else None
        budget = Decimal(g["budget"]) if g["budget"] else None
        unit = rounded(spent / gained, g["currency"]) if spent is not None and gained and gained > 0 else None
        expected = min(1, max(0, ((today - start).days + 1) / ((end - start).days + 1)))
        status = g["stage"]
        if status == "active":
            if today < start:
                status = "upcoming"
            elif not latest:
                status = "needs data"
            elif progress >= 1:
                status = "target reached"
            elif today > end:
                status = "review result"
            elif -days_left(latest["date"], today) > GOAL_STALE_DAYS:
                status = "refresh"
            elif progress < expected:
                status = "behind"
            else:
                status = "on pace"
        result.append({**g, "status": status, "total": total, "gained": gained, "progress": progress,
                       "expected": expected, "latest": latest, "series": series, "spent": spent,
                       "unit_cost": unit, "over": spent is not None and budget is not None and spent > budget,
                       "budget_left": budget - spent if budget is not None and spent is not None else None})
    return sorted(result, key=lambda r: (r["stage"] != "active", r["due"]))
