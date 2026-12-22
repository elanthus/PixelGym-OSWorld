"""Freeze or verify the randomized grounding inputs without constructing a live provider."""

from __future__ import annotations

import argparse
import hashlib
import io
import itertools
import json
import random
import re
import subprocess
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from PIL import Image

from pixelgym.grounding import evaluation as ev
from pixelgym.grounding import randomized_routes as routes
from pixelgym.grounding.schema import TARGET_SPECS, TargetSpec
from pixelgym.serialization import canonical_json_bytes
from scripts import grounding_layout_control as control

ROOT = Path(__file__).resolve().parents[1]
VERSION = "grounding-randomized-v4"
DIRECTORY = ROOT / "artifacts" / VERSION
# Every version sends the same requests in the same order. Version 2 changed scoring and failure
# logging. Version 3 added lost-call recovery. Version 4 scores cut-off Haiku responses. Frames
# and the schedule seed come from version 1.
PRIOR_VERSION = "grounding-randomized-v1"
PRIOR = ROOT / "artifacts" / PRIOR_VERSION
FRAMES = PRIOR / "frames"
# The revision whose files have the hashes in the frozen plan. The run itself used 700ad6b8. This
# later commit on main holds the same bytes and stays reachable after the branch is deleted.
SOURCE_REVISION = "88fc1c9404527378a005f1b84344a45a9c978196"
# Counts from the private journals of earlier pilots. Their responses never enter these results.
SUPERSEDES: tuple[dict[str, Any], ...] = (
    {
        "version": PRIOR_VERSION,
        "reason": "fenced Haiku responses were invalid and failures had no recorded category",
        "plan_sha256": "f3af6077bc9dccdab22eba763f524240b08f39d7a7008001a6cfafa869f4d4d0",
        "source_revision": "2df306bc5a7b72eb9f3490457bac57a4ac995a11",
        "pilot_status": "stopped at an unresolved attempt",
        "completed_calls": 65,
        "unresolved_calls": 1,
        "unsent_calls": 6,
        "haiku_responses": {"total": 33, "single_fence": 33, "invalid": 33},
        "charged_usd": "0.031803",
        "unresolved_reserve_usd": "0.01",
        "journal_sha256": "5c450bbdc593b5fa386996cbcaab945955db58e6b2eb09790951dd6688d534c9",
        "private_backup_prefix": "grounding-randomized-v1/pilot-stopped-20261215",
    },
    {
        "version": "grounding-randomized-v2",
        "reason": "an unresolved call in the full run could not be recorded and passed",
        "plan_sha256": "ef429744e70a06ff51b5c5554b04f1bd57333147e62c67971af05a327008ab5e",
        "source_revision": "5d5d128f9a9758a1cb62c31f0b4aee779e47f038",
        "pilot_status": "complete",
        "completed_calls": 72,
        "unresolved_calls": 0,
        "unsent_calls": 0,
        "charged_usd": "0.036207",
        "unresolved_reserve_usd": "0",
        "journal_sha256": "d2f14b12bdd27cf19ee0bcf678cf005dae92628409bfd48b1e73d8fb07be0890",
        "private_backup_prefix": "grounding-randomized-v2/pilot-20261215",
    },
    {
        "version": "grounding-randomized-v3",
        "reason": "a Haiku response that reached the output limit stopped the run",
        "plan_sha256": "9fccc133799f12434922ae9c59a27c18afecefffde78cb68b9bde7c25262b27d",
        "source_revision": "abb121ed7029c8b735adcfa4f7696da6f285ee99",
        "pilot_status": "stopped at an unresolved attempt",
        "completed_calls": 61,
        "unresolved_calls": 1,
        "unsent_calls": 10,
        "charged_usd": "0.0292695",
        "unresolved_reserve_usd": "0",
        "journal_sha256": "63edf979a39085dc98ee659458a7cb127fe8f3941cb4dbc6ab2eb174d3e4b008",
        "private_backup_prefix": "grounding-randomized-v3/pilot-stopped-at-62-20261215",
    },
)
# Rules for recording an unresolved call as lost. A lost call is never sent again.
LOST_IN_A_ROW = 3
LOST_WAIT_SECONDS = 30
OWNER_WAIT_SECONDS = 300
ENVELOPE_VERSION = "pixelgym-grounding-single-fence-envelope-v1"
FENCE = re.compile(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```", re.DOTALL)
SOURCES = (
    "scripts/prepare_randomized_grounding.py",
    "scripts/run_randomized_grounding.py",
    "scripts/report_randomized_grounding.py",
    "scripts/generate_grounding_lookup_baseline.py",
    "scripts/grounding_layout_control.py",
    "pixelgym/grounding/evaluation.py",
    "pixelgym/grounding/schema.py",
    "pixelgym/grounding/randomized_routes.py",
    "pixelgym/grounding/v5/claude_code_policy.py",
    "pixelgym/serialization.py",
)
# One frozen raw condition serves both contrasts.
CONDITIONS: dict[str, tuple[ev.Condition, str, str]] = {
    "raw_xy": ("raw", ev.PROMPT_VERSION, ev.PARSER_VERSION_V1),
    "marked_xy": ("marks", ev.PROMPT_VERSION_V2, ev.PARSER_VERSION_V2),
    "mark_id": ("marks", ev.PROMPT_VERSION, ev.PARSER_VERSION_V1),
}
PILOT = 72
TOTAL = 1800
SIZE = (control.WIDTH, control.HEIGHT)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def unwrap(text: str) -> tuple[str, str]:
    """Remove one code fence that surrounds the whole response. Anything else passes unchanged.

    The frozen parsers still decide validity. Prose outside the fence, a second fence, or
    another language tag is left in place, so those responses stay invalid.
    """
    match = FENCE.fullmatch(text.strip())
    if match is None or text.count("```") != 2:
        return "none", text
    return "single_fence", match[1]


@dataclass(frozen=True)
class Request:
    model: str
    condition: str
    case: str
    prompt: str
    image: str
    screen: dict[str, Any]
    bbox: list[int]

    def score(self, text: str) -> dict[str, Any]:
        kind, _, parser = CONDITIONS[self.condition]
        envelope, answer = unwrap(text)
        parsed = ev.parse_prediction(
            answer,
            condition=kind,
            parser_version=parser,
            marks=self.screen["marks"],
            width=SIZE[0],
            height=SIZE[1],
        )
        correct, distance = ev.score_point(parsed.point, self.bbox, width=SIZE[0], height=SIZE[1])
        return {
            "status": parsed.status,
            "envelope": envelope,
            "point": parsed.point,
            "mark_id": parsed.mark_id,
            "correct": correct,
            "distance": distance,
        }


@dataclass(frozen=True)
class Experiment:
    plan: dict[str, Any]
    requests: list[Request]
    images: dict[str, bytes]

    @property
    def identity(self) -> str:
        return digest(canonical_json_bytes(self.plan))


def _inventory() -> list[dict[str, Any]]:
    stored = json.loads(control.OUTPUT.read_bytes())
    if canonical_json_bytes(control.analyze(stored["screens"])) != canonical_json_bytes(stored):
        raise ValueError("layout control failed verification")
    screens: list[dict[str, Any]] = stored["screens"]
    return screens


def _images(screens: list[dict[str, Any]], frames: Path) -> dict[str, bytes]:
    images = {}
    for row in screens:
        seed, state = row["seed"], row["state"]
        for kind in ("raw", "marks"):
            name = f"{seed}-{state}-{kind}.png"
            images[name] = (frames / name).read_bytes()
            with Image.open(io.BytesIO(images[name])) as frame:
                if frame.format != "PNG" or frame.mode != "RGB" or frame.size != SIZE:
                    raise ValueError("unexpected frame")
                frame.verify()
    if len(set(images.values())) != 60:
        raise ValueError("expected 60 distinct input frames")
    return images


def _schedule(screens: list[dict[str, Any]]) -> list[Request]:
    rng = random.Random(PRIOR_VERSION)
    pilot: list[tuple[dict[str, Any], TargetSpec]] = []
    rest: list[tuple[dict[str, Any], TargetSpec]] = []
    # Two distinct seeds in each family × state cell, covering all ten targets.
    for family_index, (family, (_, seeds)) in enumerate(control.FAMILIES.items()):
        for state_index, state in enumerate(control.STATES):
            for row in screens:
                if row["family"] != family or row["state"] != state:
                    continue
                for i, spec in enumerate(TARGET_SPECS):
                    slot = seeds.index(row["seed"]) - 2 * state_index
                    selected = (
                        slot in (0, 1) and i == (4 * family_index + 2 * state_index + slot) % 10
                    )
                    (pilot if selected else rest).append((row, spec))
    requests = []
    for part in (pilot, rest):
        rng.shuffle(part)
        for index, (row, spec) in enumerate(part):
            # A block of six consecutive cases balances each model/condition in each position.
            if index % 6 == 0:
                order = list(itertools.product(routes.MODELS, CONDITIONS))
                rng.shuffle(order)
            case = f"{row['seed']}-{row['state']}-{spec.semantic_id}"
            box = control.target(row, spec.semantic_id)["bbox"]
            example = {
                "target": spec.instruction,
                "screen_width": SIZE[0],
                "screen_height": SIZE[1],
            }
            for model, condition in order:
                kind, version, _ = CONDITIONS[condition]
                prompt = ev.prompt_for(example, kind, prompt_version=version)
                image = f"{row['seed']}-{row['state']}-{kind}.png"
                requests.append(Request(model, condition, case, prompt, image, row, box))
            order = order[1:] + order[:1]
    if len(pilot) * 6 != PILOT or len(requests) != TOTAL:
        raise ValueError("unexpected phase allocation")
    return requests


def build(frames: Path = FRAMES) -> Experiment:
    screens = _inventory()
    images = _images(screens, frames)
    requests = _schedule(screens)
    schedule = [
        [r.case, r.model, r.condition, r.image, digest(r.prompt.encode())] for r in requests
    ]
    if len({(r.case, r.model, r.condition) for r in requests}) != TOTAL:
        raise ValueError("duplicate request")
    maximum = routes.RESERVE * (TOTAL // 2)
    prior = sum(
        (Decimal(p["charged_usd"]) + Decimal(p["unresolved_reserve_usd"]) for p in SUPERSEDES),
        Decimal(0),
    )
    if prior + maximum > routes.CAP:
        raise ValueError("prior spending leaves too little of the cumulative cap")
    plan = {
        "version": VERSION,
        "supersedes": SUPERSEDES,
        "status": "prepared_only",
        "approval": {"pilot": None, "full": None},
        "source_sha256": {name: digest((ROOT / name).read_bytes()) for name in SOURCES},
        "layout_control_sha256": digest(control.OUTPUT.read_bytes()),
        "images_sha256": {k: digest(v) for k, v in images.items()},
        "request_order_sha256": digest(canonical_json_bytes(schedule)),
        "conditions": CONDITIONS,
        "envelope": {"version": ENVELOPE_VERSION, "pattern": FENCE.pattern},
        "models": {
            routes.GPT: {
                "route": "OpenRouter",
                "provider": routes.ROUTING,
                "reasoning": "low",
                "max_tokens": 512,
                "identity": "routing alias",
            },
            routes.HAIKU: {
                "route": "Claude Max subscription only",
                "version": routes.CLI_VERSION,
                "command": routes.COMMAND,
                "max_output_tokens": 512,
                "overage": False,
            },
        },
        "total_usd_cap": str(routes.CAP),
        "openrouter_reserve_usd": str(routes.RESERVE),
        "maximum_reserved_usd": str(maximum),
        "quota_retry": "same unfinished Claude request at next 03:05 America/Los_Angeles",
        "pre_send_backoff_seconds": list(routes.BACKOFF),
        "cut_off_responses": {
            "score": "first response only, for both models",
            "claude_continuation_prefix": routes.CONTINUE,
        },
        "lost_calls": {
            "allowance_categories": routes.LOSABLE.pattern,
            "same_model_in_a_row_stops": LOST_IN_A_ROW,
            "wait_after_seconds": LOST_WAIT_SECONDS,
            "owner_decision_wait_seconds": OWNER_WAIT_SECONDS,
            "score": "not correct, kept in the denominator, reported separately",
            "budget": "reservation held for the rest of the run",
        },
        "pilot_cases": [r.case for r in requests[:PILOT:6]],
        "phases": {
            name: {"calls": len(part), "by_model": dict(Counter(r.model for r in part))}
            for name, part in (("pilot", requests[:PILOT]), ("full", requests[PILOT:]))
        },
        "examples": len(requests) // 6,
        "proposal_coverage": sum(len(s["marks"]) for s in screens),
    }
    return Experiment(plan, requests, images)


def freeze(directory: Path = DIRECTORY) -> None:
    experiment = build()
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "plan.json").write_text(
        json.dumps(experiment.plan, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )


def verify(directory: Path = DIRECTORY, frames: Path = FRAMES) -> Experiment:
    """Check that the current code still builds the frozen requests, and return the frozen plan.

    Source files may have changed since the freeze. Every other field of the plan must match,
    including the prompts, images, request order, parsers and limits. The result can be read,
    reported and rehearsed. Sending requests needs ``verify_live``.
    """
    experiment = build(frames)
    stored = json.loads((directory / "plan.json").read_bytes())
    current = dict(experiment.plan, source_sha256=stored.get("source_sha256"))
    if canonical_json_bytes(stored) != canonical_json_bytes(current):
        raise ValueError("plan drift: verify code, control, prompts, images and call allocation")
    if set(stored["source_sha256"]) != set(SOURCES):
        raise ValueError("plan drift: the frozen source list differs")
    return Experiment(stored, experiment.requests, experiment.images)


def verify_live(directory: Path = DIRECTORY, frames: Path = FRAMES) -> Experiment:
    """Verify the plan for sending requests: the source files must be the frozen ones too."""
    experiment = verify(directory, frames)
    for name, frozen in experiment.plan["source_sha256"].items():
        if digest((ROOT / name).read_bytes()) != frozen:
            raise ValueError(f"source drift: {name} changed since the freeze, so freeze a new plan")
    return experiment


def verify_source_revision(plan: dict[str, Any], revision: str = SOURCE_REVISION) -> None:
    """Check the frozen source hashes against the files recorded in Git at ``revision``."""
    for name, frozen in plan["source_sha256"].items():
        data = subprocess.run(
            ["git", "show", f"{revision}:{name}"], cwd=ROOT, capture_output=True, check=True
        ).stdout
        if digest(data) != frozen:
            raise ValueError(f"{name} at {revision} differs from the frozen plan")


def summary(experiment: Experiment) -> dict[str, Any]:
    return {
        "plan_sha256": experiment.identity,
        "models": list(routes.MODELS),
        "conditions": list(CONDITIONS),
        "frames": len(experiment.images),
        "examples": experiment.plan["examples"],
        "phases": experiment.plan["phases"],
        "total_usd_cap": str(routes.CAP),
        "model_calls_performed": 0,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--freeze", action="store_true", help="create a new freeze, never overwrite"
    )
    if parser.parse_args().freeze:
        freeze()
    print(json.dumps(summary(verify()), indent=2))
