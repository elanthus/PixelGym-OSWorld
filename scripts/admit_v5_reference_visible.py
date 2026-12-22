"""Admit the reference-visible v5 tasks without model calls, or check the stored evidence.

    .venv/bin/python -m scripts.admit_v5_reference_visible --write
    .venv/bin/python -m scripts.admit_v5_reference_visible

Writing runs the D5.9 admission rules on all 192 tasks, compares every golden screen with the
deferred version, and refuses to overwrite. Checking rebuilds every task and repeats the full
admission for one task per workflow family, or for every task with ``--all``.

Font libraries draw the same text with slightly different pixels, so the stored pixel counts and
frame digests are compared only where the renderer matches the recorded one. Every other value is
compared everywhere, and so are the rules on where the two screens may differ.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import platform
from pathlib import Path
from typing import Any

import PIL
from PIL import features

from pixelgym.grounding.v5 import reference_visible as variant
from pixelgym.grounding.v5.admission import validate_task_admission
from pixelgym.grounding.v5.contracts import content_digest, sha256_bytes
from pixelgym.grounding.v5.memory_generator import generate_memory_task

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "artifacts/grounding-v5-reference-visible-v1/admission.json"
SCHEMA_VERSION = "pixelgym-agent-v5-reference-visible-admission-v1"
# One task per workflow family. The first 96 seeds hold 16 per family, in blocks.
SAMPLE = (6000, 6016, 6032, 6048, 6064, 6080)
SOURCES = (
    "pixelgym/grounding/v5/reference_visible.py",
    "pixelgym/grounding/v5/memory_generator.py",
    "pixelgym/grounding/v5/memory_backend.py",
    "pixelgym/grounding/v5/memory_focus_backend.py",
    "pixelgym/grounding/v5/backend.py",
    "pixelgym/grounding/v5/admission.py",
    "pixelgym/grounding/v5/policies.py",
    "scripts/admit_v5_reference_visible.py",
)


def renderer() -> dict[str, Any]:
    """What decides the exact pixels of a frame."""
    return {
        "system": platform.system(),
        "machine": platform.machine(),
        "pillow": PIL.__version__,
        "freetype": features.version("freetype2"),
        "raqm": features.check("raqm"),
    }


def without_pixels(record: dict[str, Any]) -> dict[str, Any]:
    """The record without the values that depend on the renderer."""
    pixels = {"differing_pixels_per_frame", "max_channel_delta", "differing_pixels_bbox"}
    golden, compared = record["golden"], record["compared_with_deferred"]
    return {
        **record,
        "golden": {k: v for k, v in golden.items() if k != "screenshot_chain_digest"},
        "compared_with_deferred": {k: v for k, v in compared.items() if k not in pixels},
    }


def identity(seed: int) -> dict[str, Any]:
    variant.check_single_change(seed)
    task = variant.generate_reference_visible_task(seed)
    return {
        "seed": seed,
        "family": task.family.value,
        "task_id": task.task_id,
        "task_digest": content_digest(task.canonical_dict()),
        "deferred_task_id": generate_memory_task(seed).task_id,
        "max_episode_steps": task.max_episode_steps,
    }


def admit(seed: int) -> dict[str, Any]:
    task = variant.generate_reference_visible_task(seed)
    record = validate_task_admission(task, backend_factory=variant.ReferenceVisibleBackend)
    return {
        **identity(seed),
        "golden": record["golden"],
        "recovery": record["recovery"],
        "mutations": record["mutations"],
        "random_floor_reward_sum": record["random_floor_reward_sum"],
        "compared_with_deferred": variant.compare_frames(seed),
    }


def run(seeds: tuple[int, ...], processes: int) -> list[dict[str, Any]]:
    if processes == 1:
        return [admit(seed) for seed in seeds]
    with multiprocessing.get_context("spawn").Pool(processes) as pool:
        return pool.map(admit, seeds, chunksize=4)


def build(processes: int) -> dict[str, Any]:
    tasks = run(variant.SEEDS, processes)
    return {
        "schema_version": SCHEMA_VERSION,
        "generator_version": variant.GENERATOR_VERSION,
        "backend_identity": variant.ReferenceVisibleBackend.backend_identity,
        "source_sha256": {name: sha256_bytes((ROOT / name).read_bytes()) for name in SOURCES},
        "renderer": renderer(),
        "provider_calls_made": 0,
        "task_count": len(tasks),
        "step_limit_sum": sum(task["max_episode_steps"] for task in tasks),
        "tasks": tasks,
        "tasks_digest": content_digest(tasks),
    }


def verify(seeds: tuple[int, ...] = SAMPLE, processes: int = 1, path: Path = OUTPUT) -> bool:
    """Compare stored tasks with the current code, and return whether exact pixels were compared.

    Source hashes are provenance, not a check.
    """
    stored = json.loads(path.read_text(encoding="utf-8"))
    tasks = stored["tasks"]
    if [task["seed"] for task in tasks] != list(variant.SEEDS):
        raise ValueError("the stored evidence does not cover the 192 seeds in order")
    if (
        stored["schema_version"] != SCHEMA_VERSION
        or stored["generator_version"] != variant.GENERATOR_VERSION
        or stored["backend_identity"] != variant.ReferenceVisibleBackend.backend_identity
        or stored["provider_calls_made"] != 0
        or stored["task_count"] != len(tasks)
        or stored["step_limit_sum"] != sum(task["max_episode_steps"] for task in tasks)
        or stored["tasks_digest"] != content_digest(tasks)
    ):
        raise ValueError("the stored summary does not follow from the stored tasks")
    by_seed = {task["seed"]: task for task in tasks}
    for seed in variant.SEEDS:
        current = identity(seed)
        if any(by_seed[seed][key] != value for key, value in current.items()):
            raise ValueError(f"seed {seed}: the task differs from the stored one")
    same_renderer = bool(stored["renderer"] == renderer())
    for record in run(seeds, processes):
        expected = by_seed[record["seed"]]
        if not same_renderer:
            record, expected = without_pixels(record), without_pixels(expected)
        if record != expected:
            raise ValueError(f"seed {record['seed']}: admission differs from the stored evidence")
    return same_renderer


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="write the evidence once")
    parser.add_argument("--all", action="store_true", help="repeat admission for all 192 tasks")
    parser.add_argument("--processes", type=int, default=4)
    args = parser.parse_args()
    if args.write:
        text = json.dumps(build(args.processes), indent=1, sort_keys=True) + "\n"
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        with OUTPUT.open("x", encoding="utf-8") as file:
            file.write(text)
    exact = verify(variant.SEEDS if args.all else SAMPLE, args.processes)
    print(f"stored evidence verified; exact pixels compared: {'yes' if exact else 'no'}")
    stored = json.loads(OUTPUT.read_text(encoding="utf-8"))
    print(json.dumps({k: v for k, v in stored.items() if k != "tasks"}, indent=2))


if __name__ == "__main__":
    main()
