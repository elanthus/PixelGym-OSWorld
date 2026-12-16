"""Check the recorded randomized grounding results, or write them once from the private journal."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import statistics
from collections import Counter
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from typing import Any

from pixelgym.grounding.randomized_routes import MODELS
from pixelgym.serialization import canonical_json_bytes
from scripts import prepare_randomized_grounding as prep
from scripts import report_randomized_grounding as reporting
from scripts import run_randomized_grounding as run

RESULTS = prep.DIRECTORY / "results.json"
RUN_REVISION = "700ad6b892aff6cd114faf7c8631ad2cab066859"
BACKUP_PREFIX = "grounding-randomized-v4/full-20261215"
MISSES = ("wrong", "invalid", "lost")


def exceptions(exp: prep.Experiment, db: sqlite3.Connection) -> dict[str, Any]:
    """List every case that was not correct, and every cut-off one. The rest were correct."""
    found: dict[str, Any] = {
        model: {
            condition: {kind: [] for kind in (*MISSES, "cut_off")} for condition in prep.CONDITIONS
        }
        for model in MODELS
    }
    for _, _, index, status, _, record, _, _ in run.history(db, exp.identity):
        if status not in {"done", "lost"}:
            continue
        request = exp.requests[index]
        lists = found[request.model][request.condition]
        result = json.loads(record) if status == "done" else reporting.lost(request)
        if not result["correct"]:
            kind = "wrong" if result["status"] == "parsed" else result["status"]
            lists[kind].append(request.case)
        if result["truncated"]:
            lists["cut_off"].append(request.case)
    return found


def recompute(exp: prep.Experiment, listed: dict[str, Any]) -> dict[str, Any]:
    """Rebuild every published count and paired difference from the listed cases alone."""
    requests = exp.requests[: prep.TOTAL : 6]
    cases = [request.case for request in requests]
    models = {}
    for model in MODELS:
        records = {}
        counts = {}
        for condition in prep.CONDITIONS:
            lists = listed[model][condition]
            missed = [case for kind in MISSES for case in lists[kind]]
            cut_off = lists["cut_off"]
            if any(len(part) != len(set(part)) for part in (missed, cut_off)):
                raise ValueError("repeated case")
            if not set(missed + cut_off) <= set(cases):
                raise ValueError("unknown case")
            # A cut-off response may be correct, wrong or invalid. A lost call has no response.
            if set(cut_off) & set(lists["lost"]):
                raise ValueError("a lost call cannot be cut off")
            records[condition] = [
                {
                    "correct": case not in missed,
                    "status": "lost" if case in lists["lost"] else "done",
                }
                for case in cases
            ]
            counts[condition] = {
                "correct": len(cases) - len(missed),
                "total": len(cases),
                **{kind: len(lists[kind]) for kind in (*MISSES, "cut_off")},
            }
        paired = {}
        for a, b in reporting.CONTRASTS:
            differences = [
                int(x["correct"]) - int(y["correct"])
                for x, y in zip(records[a], records[b], strict=True)
            ]
            paired[f"{a}_minus_{b}"] = {
                "percentage_points": round(100 * sum(differences) / len(differences), 3),
                "wins": differences.count(1),
                "losses": differences.count(-1),
                "seed_clustered_95_percent_interval": reporting.paired_interval(
                    differences, requests
                ),
                "range_over_lost_calls": reporting.lost_range(records[a], records[b]),
            }
        wrong = listed[model]["mark_id"]["wrong"]
        marked = listed[model]["marked_xy"]
        missed = {case for kind in MISSES for case in marked[kind]}
        models[model] = {
            "scores": counts,
            "paired": paired,
            "exploratory_wrong_mark_ids": {
                "valid_but_wrong": len(wrong),
                "same_case_correct_in_marked_xy": sum(case not in missed for case in wrong),
            },
        }
    return models


def operations(db: sqlite3.Connection) -> dict[str, Any]:
    records = [
        json.loads(row[0])
        for row in db.execute("SELECT record FROM attempts WHERE record IS NOT NULL ORDER BY id")
    ]
    return {
        model: {
            "responses": len(mine),
            "resolved_models": dict(Counter(r["resolved_model"] for r in mine)),
            "charged_usd": str(sum(Decimal(r["charged_usd"]) for r in mine)),
            "subscription_equivalent_usd": str(
                sum(Decimal(r["subscription_equivalent_usd"] or "0") for r in mine)
            ),
            "median_elapsed_ms": round(statistics.median(r["elapsed_ms"] for r in mine)),
        }
        for model in MODELS
        if (mine := [r for r in records if r["model"] == model])
    }


def private_file(name: str) -> dict[str, Any]:
    data = (run.PRIVATE / name).read_bytes()
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def approved_limits(exp: prep.Experiment, db: sqlite3.Connection, phase: str) -> dict[str, Any]:
    """Copy one phase's approved limits, only if its attempts are bound to the same approval."""
    approval = json.loads((run.PRIVATE / f"{phase}-approval.json").read_text())
    bound = {
        row[1]
        for row in run.history(db, exp.identity)
        if ("pilot" if row[2] < prep.PILOT else "full") == phase
    }
    if bound != {prep.digest(canonical_json_bytes(approval))}:
        raise ValueError("approval file does not match the journal")
    keys = ("approved_utc", "allocation", "max_lost_calls", "max_quota_rejections_to_retry")
    return {key: approval[key] for key in keys}


def build(exp: prep.Experiment, db: sqlite3.Connection) -> dict[str, Any]:
    report = reporting.report(exp, db, "full")
    phases = {}
    for phase in ("pilot", "full"):
        if RUN_REVISION not in (run.PRIVATE / f"{phase}-run-output.txt").read_text().split():
            raise ValueError("run output does not name the recorded revision")
        phases[phase] = approved_limits(exp, db, phase)
    listed = exceptions(exp, db)
    results = {
        "version": prep.VERSION,
        "plan_sha256": exp.identity,
        "run_revision": RUN_REVISION,
        "phases": phases,
        "first_request_utc": db.execute("SELECT min(started) FROM attempts").fetchone()[0],
        "last_request_utc": db.execute("SELECT max(started) FROM attempts").fetchone()[0],
        "charged_usd": report["charged_usd"],
        "held_usd": report["held_usd"],
        "lost_by_failure": report["lost_by_failure"],
        "proposal_coverage": report["proposal_coverage"],
        "operations": operations(db),
        "models": recompute(exp, listed),
        "not_correct_or_cut_off_cases": listed,
        "private_evidence": {
            "contains": "raw responses, kept out of Git",
            "backup_prefix": BACKUP_PREFIX,
            "files": {
                name: private_file(name)
                for name in ("attempts.sqlite", "full-report.json", "pilot-report.json")
            },
        },
    }
    for model, stored in report["models"].items():
        mine = results["models"][model]
        for condition, counts in stored["scores"].items():
            ours = mine["scores"][condition]
            same = all(ours[key] == counts[key] for key in ("correct", "total", "invalid", "lost"))
            if not same or ours["cut_off"] != counts["truncated"]:
                raise ValueError("recomputed scores differ from the stored report")
        for name, pair in stored["paired"].items():
            if any(pair[key] != value for key, value in mine["paired"][name].items()):
                raise ValueError("recomputed differences differ from the stored report")
    return results


def verify(path: Path = RESULTS) -> dict[str, Any]:
    """Check the recorded results against the plan and their own case lists. No journal needed."""
    exp = prep.verify()
    results: dict[str, Any] = json.loads(path.read_text())
    if results["plan_sha256"] != exp.identity:
        raise ValueError("results belong to another plan")
    if results["proposal_coverage"] != {
        "covered": exp.plan["proposal_coverage"],
        "total": exp.plan["examples"],
    }:
        raise ValueError("recorded proposal coverage differs from the plan")
    if results["models"] != recompute(exp, results["not_correct_or_cut_off_cases"]):
        raise ValueError("recorded numbers do not follow from the listed cases")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="read the journal and write once")
    if parser.parse_args().write:
        journal = run.PRIVATE / "attempts.sqlite"
        with closing(sqlite3.connect(journal.as_uri() + "?mode=ro", uri=True)) as connection:
            text = json.dumps(build(prep.verify(), connection), indent=2) + "\n"
        with RESULTS.open("x") as file:
            file.write(text)
    print(json.dumps(verify()["models"], indent=2))
