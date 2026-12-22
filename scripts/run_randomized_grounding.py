"""Rehearse the complete schedule offline or execute one separately approved phase."""

from __future__ import annotations

import argparse
import fcntl
import json
import sqlite3
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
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
        "max_lost_calls": None,
    }


def utc_stamp(value: Any) -> datetime:
    stamp = datetime.fromisoformat(value) if isinstance(value, str) else None
    if stamp is None or stamp.utcoffset() != timedelta(0):
        raise ValueError("need a valid UTC time")
    return stamp


def authorize(approval: dict[str, Any], expected: dict[str, Any]) -> None:
    for key in ("owner", "approved_utc"):
        if not isinstance(approval.get(key), str) or not approval[key].strip():
            raise ValueError("missing owner or timestamp")
    if utc_stamp(approval["approved_utc"]) > utc_now():
        raise ValueError("need a valid UTC approval time")
    retries = approval.get("max_quota_rejections_to_retry")
    if type(retries) is not int or retries < 1:
        raise ValueError("explicit quota retry allowance required")
    lost = approval.get("max_lost_calls")
    if type(lost) is not int or not 0 <= lost < expected["allocation"]["calls"]:
        raise ValueError("explicit lost call allowance required")
    approved = dict(
        expected,
        owner=approval["owner"],
        approved_utc=approval["approved_utc"],
        approved=True,
        max_overage_disabled=True,
        max_quota_rejections_to_retry=retries,
        max_lost_calls=lost,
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
    connection.execute(
        """CREATE TABLE IF NOT EXISTS resolutions (
            attempt INTEGER PRIMARY KEY REFERENCES attempts(id), pending_sha256 TEXT NOT NULL,
            decided TEXT NOT NULL, basis TEXT NOT NULL, decision TEXT
        )"""
    )


def pending_digest(db: sqlite3.Connection, attempt: int) -> str:
    row = db.execute("SELECT * FROM attempts WHERE id=?", (attempt,)).fetchone()
    return prep.digest(canonical_json_bytes(list(row)))


def storable(text: str) -> tuple[str, str]:
    """Return text the journal can encode, and how it was encoded.

    A JSON reply can carry an unpaired surrogate, which UTF-8 cannot represent. Such a response is
    kept as an ASCII JSON string, so it is still scored and nothing is lost.
    """
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return json.dumps(text), "json_ascii"
    return text, "utf-8"


def resolve_lost(
    db: sqlite3.Connection, attempt: int, decided: datetime, decision: dict[str, Any] | None = None
) -> None:
    """Add a resolution beside the pending row. The caller owns the transaction."""
    db.execute(
        "INSERT INTO resolutions VALUES(?,?,?,?,?)",
        (
            attempt,
            pending_digest(db, attempt),
            decided.isoformat(),
            "owner" if decision else "allowance",
            canonical_json_bytes(decision).decode() if decision else None,
        ),
    )


def history(db: sqlite3.Connection, identity: str, end: int = prep.TOTAL) -> list[tuple[Any, ...]]:
    """Return verified attempts. A pending attempt with a matching resolution reads as lost.

    ``end`` leaves out requests from that position on, so a finished phase can be read while a
    later request is unresolved.
    """
    resolved = {row[0]: row[1:] for row in db.execute("SELECT * FROM resolutions")}
    rows = []
    position = 0
    for attempt, plan, approval, idx, status, due, record, failure in db.execute(
        "SELECT id,plan,approval,idx,status,due,record,failure FROM attempts ORDER BY id"
    ).fetchall():
        resolution = resolved.pop(attempt, None)
        if end <= idx < prep.TOTAL:
            continue
        if resolution is not None:
            digest, decided, basis, _ = resolution
            if status != "pending" or digest != pending_digest(db, attempt):
                raise ValueError("resolution does not match its attempt: stop for reconciliation")
            status = "lost"
            if basis == "allowance":
                wait = timedelta(seconds=prep.LOST_WAIT_SECONDS)
                due = (datetime.fromisoformat(decided) + wait).isoformat()
        if (
            plan != identity
            or idx != position
            or idx >= prep.TOTAL
            or status not in {"quota", "network", "done", "lost"}
        ):
            raise ValueError("plan mismatch or unresolved attempt: stop for reconciliation")
        rows.append((plan, approval, idx, status, due, record, failure, resolution))
        position += status in {"done", "lost"}
    if resolved:
        raise ValueError("resolution without an attempt: stop for reconciliation")
    return rows


def within_allowance(
    exp: prep.Experiment,
    rows: list[tuple[Any, ...]],
    start: int,
    approval: dict[str, Any],
    model: str,
    category: str,
) -> bool:
    """Decide whether one more lost call may pass without an individual owner decision."""
    if not routes.losable(category):
        return False
    lost = sum(row[3] == "lost" and row[2] >= start for row in rows)
    streak = 0
    for row in reversed(rows):
        if row[3] in {"done", "lost"} and exp.requests[row[2]].model == model:
            if row[3] == "done":
                break
            streak += 1
    return lost < approval["max_lost_calls"] and streak + 1 < prep.LOST_IN_A_ROW


def decision_template(exp: prep.Experiment, db: sqlite3.Connection, phase: str) -> dict[str, Any]:
    """Describe the single unresolved attempt for the owner. Lost is the only outcome."""
    pending = db.execute(
        "SELECT id,plan,idx,started,failure FROM attempts "
        "WHERE status='pending' AND id NOT IN (SELECT attempt FROM resolutions)"
    ).fetchall()
    if len(pending) != 1:
        raise ValueError("expected exactly one unresolved attempt")
    ((attempt, plan, idx, started, failure),) = pending
    if plan != exp.identity or phase != ("pilot" if idx < prep.PILOT else "full"):
        raise ValueError("unresolved attempt belongs to another plan or phase")
    req = exp.requests[idx]
    return {
        "owner": None,
        "decided_utc": None,
        "outcome": None,
        "attempt": attempt,
        "pending_sha256": pending_digest(db, attempt),
        "plan_sha256": plan,
        "phase": phase,
        "case": req.case,
        "condition": req.condition,
        "model": req.model,
        "failure": failure,
        "started_utc": started,
    }


def check_owner_wait(template: dict[str, Any], moment: datetime) -> None:
    ready = datetime.fromisoformat(template["started_utc"]) + timedelta(
        seconds=prep.OWNER_WAIT_SECONDS
    )
    if moment < ready:
        raise ValueError(f"the call may still be in flight: wait until {ready.isoformat()}")


def apply_decision(
    exp: prep.Experiment,
    db: sqlite3.Connection,
    phase: str,
    decision: dict[str, Any],
    *,
    now: Callable[[], datetime] = utc_now,
) -> None:
    template = decision_template(exp, db, phase)
    decided = utc_stamp(decision.get("decided_utc"))
    if decided > now():
        raise ValueError("need a valid UTC time")
    check_owner_wait(template, decided)
    owner = decision.get("owner")
    if not isinstance(owner, str) or not owner.strip():
        raise ValueError("missing owner")
    signed = dict(template, owner=owner, decided_utc=decision["decided_utc"], outcome="lost")
    if canonical_json_bytes(decision) != canonical_json_bytes(signed):
        raise ValueError("decision does not match the unresolved attempt")
    with db:
        resolve_lost(db, template["attempt"], decided, decision)


def lost_file(template: dict[str, Any]) -> str:
    return f"lost-{template['attempt']}.json"


def apply_saved_decision(
    exp: prep.Experiment, db: sqlite3.Connection, phase: str, directory: Path
) -> None:
    """Apply a saved owner decision, if the journal is waiting for one."""
    try:
        template = decision_template(exp, db, phase)
    except ValueError:
        return  # run_phase validates the journal and reports the reason
    path = directory / lost_file(template)
    if path.is_file():
        apply_decision(exp, db, phase, json.loads(path.read_bytes()))


@contextmanager
def exclusive(directory: Path) -> Iterator[None]:
    """Allow one runner or resolution at a time. The lock ends with the process."""
    with (directory / "runner.lock").open("w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("another runner is active") from None
        yield


def pilot_receipt(rows: list[tuple[Any, ...]]) -> str | None:
    pilot = [row for row in rows if row[2] < prep.PILOT]
    if sum(row[3] in {"done", "lost"} for row in pilot) != prep.PILOT:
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
    position = sum(row[3] in {"done", "lost"} for row in rows)
    spent = sum(
        (Decimal(json.loads(r[5])["charged_usd"]) for r in rows if r[3] == "done"), Decimal(0)
    )
    # A lost GPT call may have been charged. Hold its reservation for the rest of the run.
    held = routes.RESERVE * sum(
        row[3] == "lost" and exp.requests[row[2]].model == routes.GPT for row in rows
    )
    rejections = sum(row[3] == "quota" for row in current)
    failures = sum(row[2] == position and row[3] == "network" for row in current)
    due = datetime.fromisoformat(rows[-1][4]) if rows and rows[-1][4] else None
    send = None
    count = len(rows)
    backoff = exp.plan["pre_send_backoff_seconds"]
    while position < end:
        req_index = position
        req = exp.requests[req_index]
        if rejections > approval["max_quota_rejections_to_retry"] or failures > len(backoff):
            raise ValueError("retry allowance exhausted")
        if due and now() < due:
            wait(due)
            if now() < due:
                raise ValueError("restart time not reached")
        reserve = routes.RESERVE if req.model == routes.GPT else Decimal(0)
        if spent + held + reserve > routes.CAP:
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
            raw_response, encoding = storable(reply.text)
            record = canonical_json_bytes(
                {
                    "case": req.case,
                    "condition": req.condition,
                    "model": req.model,
                    "resolved_model": reply.resolved_model,
                    "usage": reply.usage,
                    "raw_response": raw_response,
                    "raw_response_encoding": encoding,
                    "truncated": reply.truncated,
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
            allowed = within_allowance(exp, rows, start, approval, req.model, category)
            # One transaction: a crash leaves either an unlabelled pending row or both writes.
            with db:
                db.execute("UPDATE attempts SET failure=? WHERE id=?", (category, count))
                if allowed:
                    resolve_lost(db, count, now())
            if not allowed:
                raise RuntimeError(
                    f"unconfirmed attempt {count} ({category}): reconcile before resuming"
                ) from None
            rows = history(db, identity)
            due = datetime.fromisoformat(rows[-1][4])
            held += reserve
            position += 1
            failures = 0
            continue
        with db:
            db.execute(
                "UPDATE attempts SET status=?,due=?,record=? WHERE id=?",
                (status, due.isoformat() if due else None, record, count),
            )
        rows.append((identity, approval_hash, req_index, status, None, record, None, None))
    return {
        "phase": phase,
        "completed_total": position,
        "attempts_total": count,
        "lost_total": sum(row[3] == "lost" for row in rows),
        "charged_usd": str(spent),
        "held_usd": str(held),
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
                max_lost_calls=0,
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
        "action",
        choices=("rehearse", "ticket", "execute", "resolve"),
        default="rehearse",
        nargs="?",
    )
    parser.add_argument("--phase", choices=("pilot", "full"))
    args = parser.parse_args()
    # A ticket authorizes sending, so it needs the frozen source as much as sending does.
    # Resolving a lost call sends nothing and must stay possible after the source changes.
    live = args.action in {"ticket", "execute"}
    exp = prep.verify_live() if live else prep.verify()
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
    if args.action == "resolve":
        if not ledger.exists():
            parser.error("no journal")
        with exclusive(PRIVATE), closing(sqlite3.connect(ledger)) as db:
            template = decision_template(exp, db, args.phase)
            check_owner_wait(template, utc_now())
        print(json.dumps(template, indent=2))
        print(f"Owner decision file: {PRIVATE / lost_file(template)}", file=sys.stderr)
        return
    path = PRIVATE / f"{args.phase}-approval.json"
    if not path.is_file():
        parser.error("no approval for this phase")
    approval = json.loads(path.read_bytes())
    with exclusive(PRIVATE), closing(sqlite3.connect(ledger)) as db:
        journal(db)
        apply_saved_decision(exp, db, args.phase, PRIVATE)
        result = run_phase(exp, db, args.phase, approval, lambda: routes.LiveRoutes(PRIVATE))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
