"""D5.9 tasks whose two deferred references stay visible, so no memory is needed to finish.

The control in ``docs/v5-stateless-control-proposal.md``. A task here is the frozen D5.9 task for
the same seed with one change: on each of the two consumer stages, the line saying that the
reference is no longer visible is replaced by the line that first showed it. The D5.9 generator is
imported and unchanged.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import numpy as np

from pixelgym.env import PixelGuiEnv
from pixelgym.grounding.v5.contracts import Stage, content_digest
from pixelgym.grounding.v5.memory_focus_backend import FocusMemoryBackend
from pixelgym.grounding.v5.memory_generator import CONSUMERS, MemoryTask, generate_memory_task
from pixelgym.grounding.v5.policies import golden_actions

GENERATOR_VERSION = "pixelgym-agent-v5-generator-reference-visible-v1"
TASK_SCHEMA_VERSION = "pixelgym-agent-v5-task-reference-visible-v1"
SEEDS = tuple(range(6000, 6192))
# Where the renderer draws a stage's first fact, inside the card: left, top, right, bottom.
REFERENCE_LINE_BOX = (104, 286, 970, 312)


def _reference_line(source: Stage, name: str) -> str:
    """The one line of the source stage that shows the reference, reused word for word."""
    prefix = f"{name.capitalize()} reference: "
    (line,) = [fact for fact in source.facts if fact.startswith(prefix)]
    return line


def generate_reference_visible_task(seed: int) -> MemoryTask:
    if type(seed) is not int or seed not in SEEDS:
        raise ValueError("reference-visible tasks exist only for the 192 D5.9 seeds")
    deferred = generate_memory_task(seed)
    stages = list(deferred.stages)
    for source, consumer, name in CONSUMERS:
        if stages[consumer].facts != (f"The source {name} reference is no longer visible.",):
            raise ValueError("the D5.9 consumer stage changed")
        stages[consumer] = replace(stages[consumer], facts=(_reference_line(stages[source], name),))
    semantic_stages = []
    for stage in stages:
        value = stage.privileged_dict()
        value["controls"] = sorted(value["controls"], key=lambda c: c["control_id"])
        semantic_stages.append(value)
    task = replace(
        deferred,
        stages=tuple(stages),
        semantic_digest=content_digest(
            {"logical_id": deferred.seed_record.logical_id, "stages": semantic_stages}
        ),
        task_id="",
        memory_generator_version=GENERATOR_VERSION,
        memory_task_schema_version=TASK_SCHEMA_VERSION,
    )
    return replace(task, task_id="v5r-" + content_digest(task.canonical_dict())[7:31])


class ReferenceVisibleBackend(FocusMemoryBackend):
    """The backend of the D5.9 campaigns, serving the reference-visible tasks."""

    backend_identity = "pixelgym-v5-reference-visible-fake-backend-v1"

    def __init__(self) -> None:
        super().__init__()
        self.task_factory = generate_reference_visible_task


def read_choice(stage: Stage) -> str | None:
    """Pick a consumer's control from its own screen, or ``None`` if the screen does not say.

    Uses only what the stage shows. This is what a stateless policy needs in order to succeed.
    """
    shown = [fact.split(" reference: ")[1].rstrip(".") for fact in stage.facts if ": " in fact]
    matches = [c.control_id for c in stage.controls if c.label in {f"Match row {s}" for s in shown}]
    return matches[0] if len(matches) == 1 else None


def compare_frames(seed: int) -> dict[str, Any]:
    """Replay the golden actions on both variants and report where their screens differ."""
    backends: tuple[FocusMemoryBackend, FocusMemoryBackend]
    backends = (FocusMemoryBackend(), ReferenceVisibleBackend())
    limit = generate_reference_visible_task(seed).max_episode_steps
    envs = [PixelGuiEnv(backend, max_episode_steps=limit) for backend in backends]
    frames = [env.reset(seed=seed)[0] for env in envs]
    plans = [golden_actions(backend.task, backend) for backend in backends]
    if plans[0] != plans[1]:
        raise ValueError(f"seed {seed}: the golden actions differ")
    boxes: list[tuple[int, int, int, int]] = []
    pixels: list[int] = []
    max_delta = 0
    differing: set[int] = set()
    rewards: list[float] = []
    for step in range(len(plans[0]) + 1):
        index = backends[0].stage_index
        if index != backends[1].stage_index:
            raise ValueError(f"seed {seed}: the variants reached different stages")
        delta = np.abs(frames[0].astype(np.int16) - frames[1].astype(np.int16))
        ys, xs = np.nonzero(delta.any(axis=2))
        if ys.size:
            pixels.append(int(ys.size))
            max_delta = max(max_delta, int(delta.max()))
            differing.add(index)
            boxes.append((int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1))
        if step < len(plans[0]):
            results = [env.step(plans[0][step]) for env in envs]
            frames = [result[0] for result in results]
            if results[0][1:4] != results[1][1:4]:
                raise ValueError(f"seed {seed}: reward or episode status differs")
            rewards.append(results[0][1])
    for env in envs:
        env.close()
    if sum(rewards) != 1.0 or rewards[-1] != 1.0:
        raise ValueError(f"seed {seed}: the golden replay did not earn its one reward")
    if differing != {consumer for _source, consumer, _name in CONSUMERS}:
        raise ValueError(f"seed {seed}: the variants differ on stages {sorted(differing)}")
    box = [f(b[i] for b in boxes) for i, f in enumerate((min, min, max, max))]
    left, top, right, bottom = REFERENCE_LINE_BOX
    if box[0] < left or box[1] < top or box[2] > right or box[3] > bottom:
        raise ValueError(f"seed {seed}: pixels outside the reference line differ: {box}")
    return {
        "frames_compared": len(rewards) + 1,
        "frames_differing": len(boxes),
        "stages_differing": sorted(differing),
        "differing_pixels_per_frame": pixels,
        "max_channel_delta": max_delta,
        "differing_pixels_bbox": box,
    }


def check_single_change(seed: int) -> None:
    """Every field but the two consumer lines and the version identity must equal D5.9."""
    deferred, visible = generate_memory_task(seed), generate_reference_visible_task(seed)
    consumers = {consumer for _source, consumer, _name in CONSUMERS}
    for index, (before, after) in enumerate(zip(deferred.stages, visible.stages, strict=True)):
        expected = replace(before, facts=after.facts) if index in consumers else before
        if after != expected:
            raise ValueError(f"seed {seed}: stage {index} changed beyond its reference line")
        if index in consumers and (
            read_choice(after) != after.target_control_id or read_choice(before) is not None
        ):
            raise ValueError(f"seed {seed}: stage {index} does not show its answer")
    restored = replace(
        visible,
        stages=deferred.stages,
        semantic_digest=deferred.semantic_digest,
        task_id=deferred.task_id,
        memory_generator_version=deferred.memory_generator_version,
        memory_task_schema_version=deferred.memory_task_schema_version,
    )
    if restored != deferred:
        raise ValueError(f"seed {seed}: a task field changed beyond the reference lines")
