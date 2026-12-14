#!/usr/bin/env python3
"""Score a no-image instruction lookup on the frozen v1 grounding dataset.

Reads ``artifacts/grounding-dataset.jsonl``, ``artifacts/grounding-overlays.jsonl`` and
``artifacts/grounding-results.json`` and writes ``artifacts/grounding-lookup-baseline-v1.json``
plus a Markdown rendering of it. The frozen report and its inputs are not modified, and no model
is called.

The baseline never opens a screenshot. For each held-out task seed it memorizes, from every
other task seed, the answer that was correct for each instruction text: the centre of the target
box for the raw condition and the target's mark ID for the marks condition. On the held-out seed
it answers from the instruction alone. Its answer is written as the response text a model would
return and goes through the frozen v1 parser and scorer, so it is held to the same rules: an
instruction it has no answer for is an invalid output, stays in the denominator, and scores as
incorrect.

This is a post-hoc description of the dataset, not a re-scoring of the model run.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    # Run as a file, sys.path[0] is `scripts/`; the package import below needs the repo root.
    sys.path.insert(0, str(REPO_ROOT))

from pixelgym.grounding.evaluation import (
    PARSER_VERSION_V1,
    PROMPT_VERSION,
    Condition,
    parse_prediction,
    prompt_for,
    score_point,
)

SCHEMA_VERSION = "pixelgym-grounding-lookup-baseline-v1"
DATASET_PATH = "artifacts/grounding-dataset.jsonl"
OVERLAYS_PATH = "artifacts/grounding-overlays.jsonl"
RESULTS_PATH = "artifacts/grounding-results.json"
PROTOCOL_PATH = "artifacts/grounding-protocol.md"
# The protocol's statement that a request carried one image and no earlier conversation.
PROTOCOL_REQUEST_STATEMENT = (
    "Codex runs are non-interactive, ephemeral, read-only, and receive exactly one image."
)
JSON_OUTPUT = "artifacts/grounding-lookup-baseline-v1.json"
MD_OUTPUT = "artifacts/grounding-lookup-baseline-v1.md"
CONDITIONS: tuple[Condition, ...] = ("raw", "marks")

# A memorized answer: a mark ID, or the integer (x, y) centre of a target box.
type Answer = int | tuple[int, int]


class LookupBaselineError(ValueError):
    """Raised when the frozen inputs do not have the expected structure."""


def recall(memorized: Counter[Answer]) -> Answer | None:
    """The one answer the baseline gives for an instruction, from the answers it memorized.

    ``memorized`` counts each distinct correct answer seen for this instruction on the other
    task seeds. ``None`` means the baseline abstains, which scores as an incorrect, invalid
    output.

    When the other seeds disagree, the baseline gives the answer it saw most often. Abstaining
    instead would lower the baseline's score and make the dataset look harder to game than it
    is. This is a simple rule, not a proven optimum: for points, a click inside the overlap of
    two memorized boxes can beat the centre of the most frequent one. Equally frequent answers
    are broken by taking the smallest, so the result does not depend on row order.
    """

    if not memorized:
        return None  # the instruction never appeared on another seed
    highest = max(memorized.values())
    return min(answer for answer, count in memorized.items() if count == highest)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def load_examples(root: Path) -> list[dict[str, Any]]:
    """Dataset rows joined with their marks and the stored model outcome, cross-checked."""

    dataset = _read_jsonl(root / DATASET_PATH)
    overlay_rows = _read_jsonl(root / OVERLAYS_PATH)
    result_rows = json.loads((root / RESULTS_PATH).read_text(encoding="utf-8"))["per_example"]
    overlays = {row["example_id"]: row for row in overlay_rows}
    model = {row["example_id"]: row for row in result_rows}
    ids = [row["example_id"] for row in dataset]
    for name, rows, unique in (
        ("dataset", dataset, set(ids)),
        ("overlays", overlay_rows, overlays),
        ("results", result_rows, model),
    ):
        if len(unique) != len(rows):
            raise LookupBaselineError(f"{name} contain duplicate example IDs")
    if set(ids) != set(overlays) or set(ids) != set(model):
        raise LookupBaselineError("dataset, overlays and results cover different examples")
    examples = []
    for row in dataset:
        example_id = row["example_id"]
        overlay, stored = overlays[example_id], model[example_id]
        bbox = row.get("bbox")
        if not (isinstance(bbox, list) and len(bbox) == 4):
            raise LookupBaselineError(f"{example_id} lacks a four-value bbox")
        if stored.get("bbox") != bbox or stored.get("target_id") != row["target_id"]:
            raise LookupBaselineError(f"dataset and results disagree about {example_id}")
        size = (row["screen_width"], row["screen_height"])
        if (overlay.get("screen_width"), overlay.get("screen_height")) != size:
            raise LookupBaselineError(f"dataset and overlay screen sizes differ for {example_id}")
        _check_target_mark(example_id, row["target_id"], bbox, overlay)
        examples.append(
            {
                "example_id": example_id,
                "instruction": row["target"],
                "target_id": row["target_id"],
                "task_seed": row["task_seed"],
                "screen_state": row["screen_state"],
                "bbox": bbox,
                "screen_width": row["screen_width"],
                "screen_height": row["screen_height"],
                "marks": overlay["marks"],
                "target_mark_id": overlay["target_mark_id"],
                "model_raw_correct": stored["raw"]["correct"] is True,
                "model_marks_correct": stored["marks"]["correct"] is True,
            }
        )
    return examples


def _check_target_mark(
    example_id: str, target_id: str, bbox: list[int], overlay: dict[str, Any]
) -> None:
    """The overlay's target mark, when it has one, must be the dataset's target control."""

    target_mark_id = overlay["target_mark_id"]
    if target_mark_id is None:
        return  # the target was not among the proposed marks
    named = [mark for mark in overlay["marks"] if mark["mark_id"] == target_mark_id]
    if len(named) != 1:
        raise LookupBaselineError(f"{example_id} target mark {target_mark_id} is not one mark")
    if named[0].get("semantic_id") != target_id or named[0].get("bbox") != bbox:
        raise LookupBaselineError(f"{example_id} target mark is not the dataset's target control")


def correct_answer(example: dict[str, Any], condition: Condition) -> Answer | None:
    """What a policy fitted to this example would memorize as the answer for its instruction."""

    if condition == "marks":
        mark_id: int | None = example["target_mark_id"]
        return mark_id  # None when the target was not among the proposed marks
    x0, y0, x1, y1 = example["bbox"]
    return ((x0 + x1) // 2, (y0 + y1) // 2)


def response_text(answer: Answer | None) -> str | None:
    """The answer as the JSON text the frozen v1 parser expects from a model."""

    if answer is None:
        return None
    if isinstance(answer, int):
        return json.dumps({"mark_id": answer}, separators=(",", ":"))
    x, y = answer
    return json.dumps({"x": x, "y": y}, separators=(",", ":"))


def _memory(
    training: list[dict[str, Any]], instruction: str, condition: Condition
) -> Counter[Answer]:
    answers = (
        correct_answer(row, condition) for row in training if row["instruction"] == instruction
    )
    return Counter(answer for answer in answers if answer is not None)


def check_model_requests(root: Path, examples: list[dict[str, Any]]) -> dict[str, Any]:
    """Read the two sources behind the record's statement about what a model request carried.

    The protocol must still state that a request was ephemeral with exactly one image. The v1
    prompt for every example and condition, with the instruction text removed, must contain
    no number except the screen size: no coordinate or mark ID of this or any other example.
    This reads the protocol and the prompt template. It does not read the provider's stored
    records of the run.
    """

    protocol = (root / PROTOCOL_PATH).read_text(encoding="utf-8")
    if PROTOCOL_REQUEST_STATEMENT not in protocol:
        raise LookupBaselineError(
            f"{PROTOCOL_PATH} no longer states that a request receives exactly one image"
        )
    numbers: set[str] = set()
    prompts = 0
    for example in examples:
        screen = {str(example["screen_width"]), str(example["screen_height"])}
        for condition in CONDITIONS:
            prompt = prompt_for(
                {
                    "target": example["instruction"],
                    "screen_width": example["screen_width"],
                    "screen_height": example["screen_height"],
                },
                condition,
                prompt_version=PROMPT_VERSION,
            )
            if prompt.count(example["instruction"]) != 1:
                raise LookupBaselineError(
                    f"{example['example_id']} prompt does not carry its instruction once"
                )
            found = set(re.findall(r"\d+", prompt.replace(example["instruction"], "")))
            if not found <= screen:
                raise LookupBaselineError(
                    f"{example['example_id']} {condition} prompt carries numbers besides the "
                    f"screen size: {sorted(found - screen)}"
                )
            numbers |= found
            prompts += 1
    return {
        "protocol": PROTOCOL_PATH,
        "protocol_statement": PROTOCOL_REQUEST_STATEMENT,
        "prompt_version": PROMPT_VERSION,
        "prompts_checked": prompts,
        "numbers_in_prompts_outside_the_instruction": sorted(numbers, key=int),
        "provider_records_read": False,
    }


def interpretation(
    dataset: dict[str, Any], lookup: dict[str, Any], *, requests_checked: bool
) -> str:
    """The closing paragraphs, with each sentence about the data chosen by the computed values.

    The paragraph about the model's requests is written only when ``check_model_requests`` read
    the protocol and the prompt template for this record.
    """

    n = dataset["example_count"]
    boxes = dataset["max_distinct_target_boxes_per_instruction"]
    mark_ids = dataset["max_distinct_target_mark_ids_per_instruction"]
    states = dataset["max_screen_states_per_instruction"]
    not_proposed = dataset["target_not_proposed_count"]
    raw, marks = lookup["raw"]["correct_count"], lookup["marks"]["correct_count"]
    if boxes == 1 and mark_ids == 1 and not_proposed == 0:
        text = (
            "In this dataset each instruction has one target box and one mark ID on every task "
            "seed it appears on. "
        )
    else:
        text = (
            f"In this dataset an instruction has up to {boxes} distinct target boxes and "
            f"{mark_ids} distinct mark IDs across task seeds"
            + (
                f", and the target is missing from the proposed marks on {not_proposed} examples"
                if not_proposed
                else ""
            )
            + ". "
        )
    text += (
        "An answer memorized from the other seeds was correct on the held-out seed, without "
        f"the screenshot, for {raw}/{n} raw and {marks}/{n} marks examples. "
    )
    if states == 1 and dataset["min_task_seeds_per_instruction"] >= 2:
        text += (
            "Each instruction appears in one screen state (the target and screen-state aliasing "
            "the protocol discloses), so a held-out example shares its instruction and its "
            "screen state with the examples the lookup was fitted on. This record does not test "
            "a lookup across screen states. "
        )
    elif states == 1:
        text += (
            "Each instruction appears in one screen state, and at least one instruction appears "
            "on a single task seed, so its held-out example has no fitted example with the same "
            "instruction. This record does not test a lookup across screen states. "
        )
    else:
        text += f"An instruction appears in up to {states} screen states. "
    text = text.rstrip() + "\n\n"
    if requests_checked:
        text += (
            "The model run was a different situation. Per the protocol "
            "(`artifacts/grounding-protocol.md`), each request was ephemeral and received "
            "exactly one image, and the v1 prompt template adds only the instruction, the "
            "screen size and the response format, so within a request the model had no other "
            "example to look an answer up in. This record reads the protocol and the prompt "
            "template; it did not re-check the stored provider records. The model's stored "
            "scores are unchanged. "
        )
    if raw == n and marks == n:
        text += (
            "The baseline shows a limit of the dataset: a score on it cannot separate a policy "
            "that reads the screen from one fitted to these instructions. "
        )
    else:
        text += "A policy fitted to these instructions scores that much without the screen. "
    return text + "This was computed after the model run, on the same examples."


def _distinct(examples: list[dict[str, Any]], key: str) -> list[Any]:
    return sorted({json.dumps(example[key]) for example in examples})


def analyze(
    examples: list[dict[str, Any]], model_requests: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Score the lookup on ``examples``. ``model_requests`` is ``check_model_requests``'s result."""

    n = len(examples)
    seeds = sorted({example["task_seed"] for example in examples})
    per_example = []
    totals = {
        condition: {"correct": 0, "abstained": 0, "conflicting_memory": 0}
        for condition in CONDITIONS
    }
    for example in examples:
        training = [row for row in examples if row["task_seed"] != example["task_seed"]]
        row: dict[str, Any] = {
            "example_id": example["example_id"],
            "task_seed": example["task_seed"],
            "screen_state": example["screen_state"],
            "instruction": example["instruction"],
        }
        for condition in CONDITIONS:
            memorized = _memory(training, example["instruction"], condition)
            response = response_text(recall(memorized))
            parsed = parse_prediction(
                response,
                condition=condition,
                width=example["screen_width"],
                height=example["screen_height"],
                marks=example["marks"],
                parser_version=PARSER_VERSION_V1,
            )
            correct, _distance = score_point(
                parsed.point,
                example["bbox"],
                width=example["screen_width"],
                height=example["screen_height"],
            )
            totals[condition]["correct"] += int(correct)
            totals[condition]["abstained"] += int(response is None)
            totals[condition]["conflicting_memory"] += int(len(memorized) > 1)
            row[condition] = {
                "response": response,
                "parse_status": parsed.status,
                "correct": correct,
            }
        per_example.append(row)

    instructions = []
    for instruction in sorted({example["instruction"] for example in examples}):
        rows = [example for example in examples if example["instruction"] == instruction]
        instructions.append(
            {
                "instruction": instruction,
                "target_id": sorted({row["target_id"] for row in rows}),
                "example_count": len(rows),
                "task_seed_count": len({row["task_seed"] for row in rows}),
                "screen_states": sorted({row["screen_state"] for row in rows}),
                "distinct_target_boxes": [json.loads(box) for box in _distinct(rows, "bbox")],
                "distinct_target_mark_ids": sorted(
                    {row["target_mark_id"] for row in rows if row["target_mark_id"] is not None}
                ),
            }
        )
    boxes = [len(item["distinct_target_boxes"]) for item in instructions]
    mark_ids = [len(item["distinct_target_mark_ids"]) for item in instructions]

    def block(condition: Condition) -> dict[str, Any]:
        total = totals[condition]
        return {
            "correct_count": total["correct"],
            "example_count": n,
            "accuracy": total["correct"] / n,
            "abstained_count": total["abstained"],
            "conflicting_memory_count": total["conflicting_memory"],
        }

    dataset = {
        "example_count": n,
        "task_seed_count": len(seeds),
        "instruction_count": len(instructions),
        "max_distinct_target_boxes_per_instruction": max(boxes),
        "max_distinct_target_mark_ids_per_instruction": max(mark_ids),
        "max_screen_states_per_instruction": max(
            len(item["screen_states"]) for item in instructions
        ),
        "min_task_seeds_per_instruction": min(item["task_seed_count"] for item in instructions),
        "target_not_proposed_count": sum(example["target_mark_id"] is None for example in examples),
        "instructions": instructions,
    }
    lookup: dict[str, Any] = {condition: block(condition) for condition in CONDITIONS}
    return {
        "schema_version": SCHEMA_VERSION,
        "inputs": [DATASET_PATH, OVERLAYS_PATH, RESULTS_PATH]
        + ([PROTOCOL_PATH] if model_requests is not None else []),
        "parser_version": PARSER_VERSION_V1,
        "policy": {
            "sees": "the instruction text only; no screenshot, marked or unmarked",
            "held_out_unit": "task seed",
            "memory": (
                "for each held-out task seed, the correct answer for each instruction text on "
                "every other task seed"
            ),
            "raw_answer": "integer centre of the memorized target box",
            "marks_answer": "memorized target mark ID",
            "several_memorized_answers": (
                "gives the most frequent one; equally frequent answers are broken by taking "
                "the smallest"
            ),
            "no_memorized_answer": (
                "abstains; scored as an invalid output, incorrect, kept in the denominator"
            ),
        },
        "dataset": dataset,
        "leave_one_task_seed_out": lookup,
        "model_run_for_reference": {
            "source": RESULTS_PATH,
            "raw_correct_count": sum(example["model_raw_correct"] for example in examples),
            "marks_correct_count": sum(example["model_marks_correct"] for example in examples),
            "example_count": n,
        },
        "per_example": per_example,
        "model_request_check": model_requests,
        "interpretation_note": interpretation(
            dataset, lookup, requests_checked=model_requests is not None
        ),
    }


def render_markdown(result: dict[str, Any]) -> str:
    """Render the Markdown supplement using only values present in ``result``."""

    dataset, policy = result["dataset"], result["policy"]
    lookup, model = result["leave_one_task_seed_out"], result["model_run_for_reference"]
    n = dataset["example_count"]
    lines = [
        "# Grounding v1 no-image lookup baseline",
        "",
        (
            "Generated by `scripts/generate_grounding_lookup_baseline.py` from "
            + ", ".join(f"`{path}`" for path in result["inputs"])
            + ". Structured source: `artifacts/grounding-lookup-baseline-v1.json`. This "
            "supplements, and does not replace, the frozen `artifacts/grounding-report.md`. "
            "No model was called."
        ),
        "",
        "## Baseline",
        "",
    ]
    lines += [f"- `{name}`: {text}." for name, text in policy.items()]
    lines += [
        (
            f"- `scoring`: frozen parser `{result['parser_version']}` and the frozen "
            "point-in-box rule, unchanged."
        ),
        "",
        "## Result",
        "",
        "| Policy | Sees the screenshot | Raw coordinates | Numbered marks |",
        "|---|---|---:|---:|",
        (
            f"| Instruction lookup, leave one task seed out | no | "
            f"{lookup['raw']['correct_count']}/{n} | {lookup['marks']['correct_count']}/{n} |"
        ),
        (
            f"| Stored model run (`{model['source']}`) | yes | "
            f"{model['raw_correct_count']}/{n} | {model['marks_correct_count']}/{n} |"
        ),
        "",
        (
            f"The lookup abstained on {lookup['raw']['abstained_count']} raw and "
            f"{lookup['marks']['abstained_count']} marks examples. Its memory held more than one "
            f"answer for the instruction on {lookup['raw']['conflicting_memory_count']} raw and "
            f"{lookup['marks']['conflicting_memory_count']} marks examples."
        ),
        "",
        "## Why the lookup works here",
        "",
        (
            f"The {n} examples use {dataset['instruction_count']} instruction texts across "
            f"{dataset['task_seed_count']} task seeds. No instruction has more than "
            f"{dataset['max_distinct_target_boxes_per_instruction']} distinct target box or "
            f"{dataset['max_distinct_target_mark_ids_per_instruction']} distinct target mark ID, "
            f"and none appears in more than {dataset['max_screen_states_per_instruction']} "
            f"screen state. The target was missing from the proposed marks on "
            f"{dataset['target_not_proposed_count']} examples."
        ),
        "",
        "| Instruction | Examples | Task seeds | Screen states | Target boxes | Mark IDs |",
        "|---|---:|---:|---|---|---|",
    ]
    for item in dataset["instructions"]:
        boxes = ", ".join(f"`{box}`" for box in item["distinct_target_boxes"])
        marks = ", ".join(str(mark) for mark in item["distinct_target_mark_ids"])
        lines.append(
            f"| {item['instruction']} | {item['example_count']} | {item['task_seed_count']} | "
            f"{', '.join(item['screen_states'])} | {boxes} | {marks} |"
        )
    lines += ["", "## Interpretation", "", result["interpretation_note"], ""]
    return "\n".join(lines)


def serialize(result: dict[str, Any]) -> str:
    return json.dumps(result, indent=2, sort_keys=True) + "\n"


def build(root: Path) -> dict[str, Any]:
    """The record for the frozen inputs under ``root``."""

    examples = load_examples(root)
    return analyze(examples, check_model_requests(root, examples))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--repository-root", type=Path, default=REPO_ROOT)
    parser.add_argument("--output-dir", type=Path, default=None, help="default: <root>/artifacts")
    args = parser.parse_args(argv)
    root = args.repository_root
    result = build(root)
    out = args.output_dir or root / "artifacts"
    out.mkdir(parents=True, exist_ok=True)
    (out / Path(JSON_OUTPUT).name).write_text(serialize(result), encoding="utf-8")
    (out / Path(MD_OUTPUT).name).write_text(render_markdown(result), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
