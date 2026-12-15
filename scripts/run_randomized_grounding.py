"""Rehearse the complete schedule offline or execute one separately approved phase."""

from __future__ import annotations

import argparse
import json
import sqlite3
import time
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from pixelgym.grounding import randomized_routes as routes
from pixelgym.serialization import canonical_json_bytes
from scripts import prepare_randomized_grounding as prep

PRIVATE = prep.ROOT / ".cache" / prep.VERSION
PACIFIC = ZoneInfo("America/Los_Angeles")
type Send = Callable[[str, str, bytes], routes.Reply]


def next_restart(now: datetime) -> datetime:
    local = now.astimezone(PACIFIC)
    due = local.replace(hour=3, minute=5, second=0, microsecond=0, fold=0)
    if due <= local:
        due += timedelta(days=1)
    return due.astimezone(UTC)


def utc_now() -> datetime:
    return datetime.now(UTC)


def wait_until(due: datetime) -> None:
    print(f"Paused until {due.astimezone(PACIFIC).isoformat()}", flush=True)
    while (seconds := (due - utc_now()).total_seconds()) > 0:
        time.sleep(min(seconds, 60))


def ticket(exp: prep.Experiment, phase: str, pilot_digest: str | None) -> dict[str, Any]:
    return {
        "owner": None,
        "approved_utc": None,
        "approved": False,
        "max_overage_disabled": False,
        "plan_sha256": exp.identity,
        "phase": phase,
        "pilot_receipt_sha256": pilot_digest,
        "total_usd_cap": str(routes.CAP),
        "allocation": exp.plan["phases"][phase],
        "max_quota_rejections_to_retry": None,
    }


def authorize(approval: dict[str, Any], expected: dict[str, Any]) -> None:
    for key in ("owner", "approved_utc"):
        if not isinstance(approval.get(key), str) or not approval[key].strip():
            raise ValueError("missing owner or timestamp")
    stamp = datetime.fromisoformat(approval["approved_utc"])
    if stamp.utcoffset() != timedelta(0) or stamp > utc_now():
        raise ValueError("need a valid UTC approval time")
    retries = approval.get("max_quota_rejections_to_retry")
    if type(retries) is not int or retries < 1:
        raise ValueError("explicit quota retry allowance required")
    approved = dict(
        expected,
        owner=approval["owner"],
        approved_utc=approval["approved_utc"],
        approved=True,
        max_overage_disabled=True,
        max_quota_rejections_to_retry=retries,
    )
    if canonical_json_bytes(approval) != canonical_json_bytes(approved):
        raise ValueError("wrong or missing phase approval, plan, cap or overage confirmation")


def journal(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE TABLE IF NOT EXISTS attempts (
            id INTEGER PRIMARY KEY, plan TEXT NOT NULL, approval TEXT NOT NULL,
            idx INTEGER NOT NULL, started TEXT NOT NULL, status TEXT NOT NULL,
            due TEXT, record TEXT, failure TEXT
        )"""
    )


def history(db: sqlite3.Connection, identity: str) -> list[tuple[Any, ...]]:
    rows = db.execute(
        "SELECT plan,approval,idx,status,due,record FROM attempts ORDER BY id"
    ).fetchall()
    position = 0
    for plan, _, idx, status, _, _ in rows:
        if plan != identity or idx != position or status not in {"quota", "network", "done"}:
            raise ValueError("plan mismatch or unresolved attempt: stop for reconciliation")
        position += status == "done"
    return rows


def pilot_receipt(rows: list[tuple[Any, ...]]) -> str | None:
    pilot = [row for row in rows if row[2] < prep.PILOT]
    if sum(row[3] == "done" for row in pilot) != prep.PILOT:
        return None
    return prep.digest(canonical_json_bytes(pilot))


def run_phase(
    exp: prep.Experiment,
    db: sqlite3.Connection,
    phase: str,
    approval: dict[str, Any],
    connect: Callable[[], Send],
    *,
    now: Callable[[], datetime] = utc_now,
    wait: Callable[[datetime], None] = wait_until,
) -> dict[str, Any]:
    identity = exp.identity
    rows = history(db, identity)
    receipt = pilot_receipt(rows)
    if phase == "full" and receipt is None:
        raise ValueError("full phase requires the completed pilot receipt")
    start, end = (0, prep.PILOT) if phase == "pilot" else (prep.PILOT, prep.TOTAL)
    expected = ticket(exp, phase, receipt if phase == "full" else None)
    authorize(approval, expected)
    approval_hash = prep.digest(canonical_json_bytes(approval))
    current = [row for row in rows if start <= row[2] < end]
    if any(row[1] != approval_hash for row in current):
        raise ValueError("cannot change an active phase approval")
    position = sum(row[3] == "done" for row in rows)
    spent = sum(
        (Decimal(json.loads(r[5])["charged_usd"]) for r in rows if r[3] == "done"), Decimal(0)
    )
    rejections = sum(row[3] == "quota" for row in current)
    failures = sum(row[2] == position and row[3] == "network" for row in current)
    due = datetime.fromisoformat(rows[-1][4]) if rows and rows[-1][4] else None
    send = None
    count = len(rows)
    backoff = exp.plan["pre_send_backoff_seconds"]
    while position < end:
        req = exp.requests[position]
        if rejections > approval["max_quota_rejections_to_retry"] or failures > len(backoff):
            raise ValueError("retry allowance exhausted")
        if due and now() < due:
            wait(due)
            if now() < due:
                raise ValueError("restart time not reached")
        reserve = routes.RESERVE if req.model == routes.GPT else Decimal(0)
        if spent + reserve > routes.CAP:
            raise ValueError("insufficient remaining budget")
        if send is None:
            send = connect()
        started = now()
        # Commit the reservation before sending. Competing or stale processes cannot take
        # the same attempt number. An interrupted or uncertain send blocks all later work.
        count += 1
        with db:
            db.execute(
                "INSERT INTO attempts VALUES(?,?,?,?,?,'pending',NULL,NULL,NULL)",
                (count, identity, approval_hash, position, started.isoformat()),
            )
        due = None
        record = None
        try:
            reply = send(req.model, req.prompt, exp.images[req.image])
            if (
                not reply.cost.is_finite()
                or not 0 <= reply.cost <= reserve
                or reply.resolved_model
                not in {req.model, routes.GPT + "-20260317" if reserve else req.model}
            ):
                raise routes.Unverified("unverified_cost_or_model")
            scored = req.score(reply.text)
            record = canonical_json_bytes(
                {
                    "case": req.case,
                    "condition": req.condition,
                    "model": req.model,
                    "resolved_model": reply.resolved_model,
                    "usage": reply.usage,
                    "raw_response": reply.text,
                    "charged_usd": str(reply.cost),
                    "subscription_equivalent_usd": str(reply.informational_usd)
                    if reply.informational_usd is not None
                    else None,
                    "started_utc": started.isoformat(),
                    "elapsed_ms": (now() - started).total_seconds() * 1000,
                    **scored,
                }
            ).decode()
            spent += reply.cost
            status = "done"
            position += 1
            failures = 0
        except routes.QuotaRejected:
            if req.model != routes.HAIKU:
                raise ValueError("unexpected quota response") from None
            status = "quota"
            rejections += 1
            due = next_restart(now())
            send = None  # verify subscription and key limits again after the pause
        except routes.BeforeSend:
            status = "network"
            failures += 1
            if failures <= len(backoff):
                due = now() + timedelta(seconds=backoff[failures - 1])
        except Exception as exc:  # noqa: BLE001 -- redact all unexpected transport diagnostics
            # Leave the durable pending reservation in place. Keep only a fixed category: no
            # exception text from a provider (potentially containing private data) belongs in
            # the journal or terminal output.
            category = routes.failure_category(exc)
            with db:
                db.execute("UPDATE attempts SET failure=? WHERE id=?", (category, count))
            raise RuntimeError(
                f"unconfirmed attempt {count} ({category}): reconcile before resuming"
            ) from None
        with db:
            db.execute(
                "UPDATE attempts SET status=?,due=?,record=? WHERE id=?",
                (status, due.isoformat() if due else None, record, count),
            )
    return {
        "phase": phase,
        "completed_total": position,
        "attempts_total": count,
        "charged_usd": str(spent),
        "pilot_receipt_sha256": pilot_receipt(history(db, identity)),
    }


def rehearse(exp: prep.Experiment) -> dict[str, Any]:
    """Exercise the schedule and parser with deliberately invalid fixture text, never a provider."""
    seen: Counter[str] = Counter()

    def fixture(model: str, prompt: str, png: bytes) -> routes.Reply:
        routes.payload(model, prompt, png)
        seen[model] += 1
        return routes.Reply("offline fixture", {}, Decimal(0), model)

    with closing(sqlite3.connect(":memory:")) as db:
        journal(db)
        receipt = None
        for phase in ("pilot", "full"):
            fake = dict(
                ticket(exp, phase, receipt),
                owner="offline fixture",
                approved=True,
                max_overage_disabled=True,
                approved_utc="2000-01-01T00:00:00Z",
                max_quota_rejections_to_retry=1,
            )
            result = run_phase(exp, db, phase, fake, lambda: fixture)
            receipt = result["pilot_receipt_sha256"]
        retained = sum(json.loads(r[5])["status"] == "invalid" for r in history(db, exp.identity))
        if retained != prep.TOTAL or seen != {m: 900 for m in routes.MODELS}:
            raise ValueError("incomplete rehearsal")
    return {**prep.summary(exp), "offline_fixture_records": retained, "live_approval": False}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("rehearse", "ticket", "execute"), default="rehearse", nargs="?"
    )
    parser.add_argument("--phase", choices=("pilot", "full"))
    args = parser.parse_args()
    exp = prep.verify()
    if args.action == "rehearse":
        print(json.dumps(rehearse(exp), indent=2))
        return
    if not args.phase:
        parser.error("select exactly one phase")
    ledger = PRIVATE / "attempts.sqlite"
    if args.phase == "full" and not ledger.exists():
        parser.error("pilot ledger required")
    if args.action == "ticket":
        receipt = None
        if args.phase == "full":
            with closing(sqlite3.connect(ledger)) as db:
                receipt = pilot_receipt(history(db, exp.identity))
            if not receipt:
                parser.error("pilot incomplete")
        print(json.dumps(ticket(exp, args.phase, receipt), indent=2))
        return
    path = PRIVATE / f"{args.phase}-approval.json"
    if not path.is_file():
        parser.error("no approval for this phase")
    approval = json.loads(path.read_bytes())
    with closing(sqlite3.connect(ledger)) as db:
        journal(db)
        result = run_phase(exp, db, args.phase, approval, lambda: routes.LiveRoutes(PRIVATE))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
