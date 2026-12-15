"""Summarize a completed randomized grounding phase without printing response text."""

from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from decimal import Decimal
from typing import Any

import numpy as np

from pixelgym.grounding.randomized_routes import MODELS
from scripts import grounding_layout_control as control
from scripts import prepare_randomized_grounding as prep
from scripts import run_randomized_grounding as run

CONTRASTS = (("marked_xy", "raw_xy"), ("mark_id", "marked_xy"), ("mark_id", "raw_xy"))


def paired_interval(differences: list[int], requests: list[prep.Request]) -> list[float]:
    """Resample whole vendor seeds within family, keeping both states and all targets together."""
    rng = np.random.default_rng(20261214)
    samples = np.zeros(10000)
    for family, (_, seeds) in control.FAMILIES.items():
        means = []
        for seed in seeds:
            cluster = [
                d
                for d, r in zip(differences, requests, strict=True)
                if r.screen["family"] == family and r.screen["seed"] == seed
            ]
            if len(cluster) != 20:
                raise ValueError("incomplete seed cluster")
            means.append(np.mean(cluster))
        samples += rng.choice(means, size=(10000, len(seeds))).mean(axis=1)
    bounds = np.percentile(samples * (100 / len(control.FAMILIES)), [2.5, 97.5])
    return [round(float(value), 3) for value in bounds]


def report(exp: prep.Experiment, db: sqlite3.Connection, phase: str) -> dict[str, Any]:
    rows = run.history(db, exp.identity)
    end = prep.PILOT if phase == "pilot" else prep.TOTAL
    attempts = [row for row in rows if row[2] < end]
    results = [json.loads(row[5]) for row in attempts if row[3] == "done"]
    if len(results) != end:
        raise ValueError("incomplete phase: no partial scores")
    for req, record in zip(exp.requests[:end], results, strict=True):
        if (record["case"], record["model"], record["condition"]) != (
            req.case,
            req.model,
            req.condition,
        ):
            raise ValueError("prediction does not match scheduled request")
    models = {}
    cases = exp.requests[:end:6]
    for model in MODELS:
        scores = {}
        counts = {}
        for condition in prep.CONDITIONS:
            subset = [r for r in results if r["condition"] == condition and r["model"] == model]
            scores[condition] = [int(r["correct"]) for r in subset]
            counts[condition] = {
                "correct": sum(scores[condition]),
                "total": len(subset),
                "invalid": sum(r["status"] == "invalid" for r in subset),
                "single_fence": sum(r["envelope"] == "single_fence" for r in subset),
            }
        paired = {}
        for a, b in CONTRASTS:
            diffs = [x - y for x, y in zip(scores[a], scores[b], strict=True)]
            paired[f"{a}_minus_{b}"] = {
                "percentage_points": round(100 * sum(diffs) / len(diffs), 3),
                "wins": diffs.count(1),
                "losses": diffs.count(-1),
                "seed_clustered_95_percent_interval": (
                    paired_interval(diffs, cases) if phase == "full" else None
                ),
            }
        models[model] = {
            "scores": counts,
            "paired": paired,
            "selection_given_coverage": counts["mark_id"],
        }
    return {
        "phase": phase,
        "plan_sha256": exp.identity,
        "attempt_status": dict(Counter(row[3] for row in attempts)),
        "charged_usd": str(sum(Decimal(r["charged_usd"]) for r in results)),
        "proposal_coverage": {"covered": len(cases), "total": len(cases)},
        "models": models,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("pilot", "full"), required=True)
    args = parser.parse_args()
    path = run.PRIVATE / "attempts.sqlite"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        print(json.dumps(report(prep.verify(), db, args.phase), indent=2))
