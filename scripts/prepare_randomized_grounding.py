"""Freeze or verify the randomized grounding inputs without constructing a live provider."""

from __future__ import annotations

import argparse
import hashlib
import io
import itertools
import json
import random
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from pixelgym.grounding import evaluation as ev
from pixelgym.grounding import randomized_routes as routes
from pixelgym.grounding.schema import TARGET_SPECS, TargetSpec
from pixelgym.serialization import canonical_json_bytes
from scripts import grounding_layout_control as control

ROOT = Path(__file__).resolve().parents[1]
VERSION = "grounding-randomized-v1"
DIRECTORY = ROOT / "artifacts" / VERSION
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
        parsed = ev.parse_prediction(
            text,
            condition=kind,
            parser_version=parser,
            marks=self.screen["marks"],
            width=SIZE[0],
            height=SIZE[1],
        )
        correct, distance = ev.score_point(parsed.point, self.bbox, width=SIZE[0], height=SIZE[1])
        return {
            "status": parsed.status,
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


def _images(screens: list[dict[str, Any]], directory: Path, render: bool) -> dict[str, bytes]:
    images = {}
    for row in screens:
        seed, state = row["seed"], row["state"]
        if render:
            raw, marked, marks = control.screen(row["family"], seed, state)
            if [{k: m[k] for k in ("mark_id", "semantic_id", "bbox")} for m in marks] != row[
                "marks"
            ]:
                raise ValueError("rendered controls differ from the frozen control")
        for kind in ("raw", "marks"):
            name = f"{seed}-{state}-{kind}.png"
            if render:
                buf = io.BytesIO()
                (raw if kind == "raw" else marked).save(buf, format="PNG")
                images[name] = buf.getvalue()
            else:
                images[name] = (directory / "frames" / name).read_bytes()
            with Image.open(io.BytesIO(images[name])) as frame:
                if frame.format != "PNG" or frame.mode != "RGB" or frame.size != SIZE:
                    raise ValueError("unexpected frame")
                frame.verify()
    if len(set(images.values())) != 60:
        raise ValueError("expected 60 distinct input frames")
    return images


def _schedule(screens: list[dict[str, Any]]) -> list[Request]:
    rng = random.Random(VERSION)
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


def build(directory: Path = DIRECTORY, *, render: bool = False) -> Experiment:
    screens = _inventory()
    images = _images(screens, directory, render)
    requests = _schedule(screens)
    schedule = [
        [r.case, r.model, r.condition, r.image, digest(r.prompt.encode())] for r in requests
    ]
    if len({(r.case, r.model, r.condition) for r in requests}) != TOTAL:
        raise ValueError("duplicate request")
    plan = {
        "version": VERSION,
        "status": "prepared_only",
        "approval": {"pilot": None, "full": None},
        "source_sha256": {name: digest((ROOT / name).read_bytes()) for name in SOURCES},
        "layout_control_sha256": digest(control.OUTPUT.read_bytes()),
        "images_sha256": {k: digest(v) for k, v in images.items()},
        "request_order_sha256": digest(canonical_json_bytes(schedule)),
        "conditions": CONDITIONS,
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
        "maximum_reserved_usd": str(routes.RESERVE * (TOTAL // 2)),
        "quota_retry": "same unfinished Claude request at next 03:05 America/Los_Angeles",
        "pre_send_backoff_seconds": list(routes.BACKOFF),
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
    experiment = build(directory, render=True)
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "frames").mkdir()
    for name, data in experiment.images.items():
        (directory / "frames" / name).write_bytes(data)
    (directory / "plan.json").write_text(
        json.dumps(experiment.plan, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )


def verify(directory: Path = DIRECTORY) -> Experiment:
    experiment = build(directory)
    stored = json.loads((directory / "plan.json").read_bytes())
    if canonical_json_bytes(stored) != canonical_json_bytes(experiment.plan):
        raise ValueError("plan drift: verify code, control, prompts, images and call allocation")
    return experiment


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
