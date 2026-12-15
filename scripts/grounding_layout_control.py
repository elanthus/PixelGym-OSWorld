"""Offline layout control. Run with python -m scripts.grounding_layout_control."""

from __future__ import annotations

import json
import random
from collections import Counter
from dataclasses import replace
from itertools import combinations
from pathlib import Path
from typing import Any

from PIL import Image

from pixelgym.grounding.evaluation import PARSER_VERSION_V1, parse_prediction, score_point
from pixelgym.grounding.overlays import render_shuffled_overlay
from pixelgym.grounding.schema import TARGET_SPECS, validate_bbox
from pixelgym.tasks.vendor_form import generator, render, ui
from pixelgym.tasks.vendor_form.ui import Layout, Rect, WidgetId
from scripts import generate_grounding_lookup_baseline as lookup

VERSION = "pixelgym-grounding-layout-control-v1"
OUTPUT = Path(__file__).resolve().parents[1] / "artifacts/grounding-layout-control-v1.json"
# Extra vertical space per row, and disjoint vendor seeds for leave-one-family-out scoring.
FAMILIES = {
    "compact": (0, range(100, 105)),
    "regular": (12, range(105, 110)),
    "spacious": (24, range(110, 115)),
}
STATES = ("initial", "partially_completed")
WIDTH, HEIGHT = ui.DESIGN_WIDTH, ui.DESIGN_HEIGHT


def make_layout(family: str, seed: int) -> Layout:
    """Move the actual hit regions, labels and captions together on a fresh offline layout."""
    spacing, _ = FAMILIES[family]
    layout = Layout(WIDTH, HEIGHT, payment_option_count=3)
    rng = random.Random(f"{VERSION}/layout/{seed}")
    offset = 38 * (seed % 2)

    def moved(rect: Rect, row: int) -> Rect:
        return replace(rect, y=rect.y + offset + row * spacing)

    fields = list(ui.LABELED_CONTROLS)
    rng.shuffle(fields)
    slots = [layout.labels[field].y for field in ui.LABELED_CONTROLS]
    for row, field in enumerate(fields):
        label = layout.labels[field]
        delta = slots[row] - label.y
        layout.labels[field] = moved(replace(label, y=label.y + delta), row)
        control = layout.controls[field]
        layout.controls[field] = moved(replace(control, y=control.y + delta), row)

    payment = WidgetId.PAYMENT_TERMS
    layout.labels[payment] = moved(layout.labels[payment], 5)
    options = [moved(rect, 5) for rect in layout.payment_options]
    rng.shuffle(options)
    layout.payment_options = tuple(options)
    for row, widget in enumerate((payment, WidgetId.EXPEDITED_ONBOARDING, WidgetId.SUBMIT), 5):
        layout.controls[widget] = moved(layout.controls[widget], row)
    # The full checkbox caption needs more space in the in-process font.
    checkbox = WidgetId.EXPEDITED_ONBOARDING
    layout.controls[checkbox] = replace(layout.controls[checkbox], width=206)
    layout.status = moved(layout.status, 7)
    return layout


def candidates_for(layout: Layout, payments: list[str]) -> list[dict[str, Any]]:
    """Enumerate the form's controls before any instruction is selected."""
    candidates: list[dict[str, Any]] = []

    def add(name: str, label: str, kind: str, rect: Rect) -> None:
        box = [rect.x, rect.y, rect.right, rect.bottom]
        candidates.append(
            {
                "semantic_id": name,
                "visible_label": label,
                "element_type": kind,
                "bbox": box,
                "css_bbox": box,
            }
        )

    kinds = {WidgetId.COUNTRY: "select", WidgetId.EXPEDITED_ONBOARDING: "checkbox"}
    for widget, rect in layout.controls.items():
        if widget is WidgetId.PAYMENT_TERMS:
            for label, option in zip(payments, layout.payment_options, strict=True):
                add("payment_terms_" + label.lower().replace(" ", "_"), label, "radio", option)
        elif widget is WidgetId.SUBMIT:
            add(widget.value, "Submit", "button", rect)
        else:
            add(widget.value, render._LABELS[widget.value], kinds.get(widget, "text_input"), rect)
    return candidates


def screen(
    family: str, seed: int, state: str
) -> tuple[Image.Image, Image.Image, list[dict[str, Any]]]:
    """Build an entire shared screen and its host-only mark map, without a target."""
    if state not in STATES:
        raise ValueError(f"unknown screen state {state!r}")
    layout = make_layout(family, seed)
    task = generator.generate_task(seed)
    options = task["options"]
    form = ui.FormState(
        layout=layout, country_options=options["country"], payment_options=options["payment_terms"]
    )
    if state == "partially_completed":
        for field in (WidgetId.COMPANY_NAME, WidgetId.CONTACT_EMAIL):
            form.text[field] = task["fields"][field.value]
    raw = Image.fromarray(render.render(task, form, layout))
    mark_seed = random.Random(f"{VERSION}/marks/{seed}/{state}").getrandbits(128)
    marked, marks = render_shuffled_overlay(
        raw, candidates_for(layout, options["payment_terms"]), seed=mark_seed
    )
    return raw, marked, marks


def observations() -> list[dict[str, Any]]:
    screens = []
    for family, (_, seeds) in FAMILIES.items():
        for seed in seeds:
            for state in STATES:
                _, _, marks = screen(family, seed, state)
                screens.append(
                    {
                        "family": family,
                        "seed": seed,
                        "state": state,
                        "marks": [
                            {key: m[key] for key in ("semantic_id", "bbox", "mark_id")}
                            for m in marks
                        ],
                    }
                )
    return screens


def max_fixed_hits(boxes: list[list[int]]) -> int:
    """Exact maximum depth of half-open rectangles, including off-centre intersections."""
    # Any shared point can move left/up to the largest lower bounds of its containing boxes.
    return max(
        sum(left <= x < right and top <= y < bottom for left, top, right, bottom in boxes)
        for x in {box[0] for box in boxes}
        for y in {box[1] for box in boxes}
    )


def validate_inventory(marks: list[dict[str, Any]]) -> None:
    # Complete, disjoint proposals make selecting a correct ID equivalent to hitting the target.
    if sorted(m["semantic_id"] for m in marks) != sorted(s.semantic_id for s in TARGET_SPECS):
        raise ValueError("incomplete or duplicate control inventory")
    ids = [m["mark_id"] for m in marks]
    if any(type(i) is not int for i in ids) or sorted(ids) != list(range(1, len(marks) + 1)):
        raise ValueError("invalid mark numbering")
    boxes = [m["bbox"] for m in marks]
    for box in boxes:
        validate_bbox(box, width=WIDTH, height=HEIGHT)
    for a, b in combinations(boxes, 2):
        if max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3]):
            raise ValueError("overlapping controls")


def target(screen: dict[str, Any], semantic_id: str) -> dict[str, Any]:
    (mark,) = (m for m in screen["marks"] if m["semantic_id"] == semantic_id)
    return {"bbox": mark["bbox"], "target_mark_id": mark["mark_id"]}


def analyze(screens: list[dict[str, Any]]) -> dict[str, Any]:
    """Score from host records only. Fit one constant response per instruction and fold."""
    expected = {
        (family, seed, state)
        for family, (_, seeds) in FAMILIES.items()
        for seed in seeds
        for state in STATES
    }
    if (
        len(screens) != len(expected)
        or {(s["family"], s["seed"], s["state"]) for s in screens} != expected
    ):
        raise ValueError("missing, duplicated or misassigned screen")
    for s in screens:
        validate_inventory(s["marks"])
    if len({s.instruction for s in TARGET_SPECS}) != len(TARGET_SPECS):
        raise ValueError("each instruction must name a unique control")
    folds: dict[str, dict[str, Any]] = {}
    for family in FAMILIES:
        train = [s for s in screens if s["family"] != family]
        test = [s for s in screens if s["family"] == family]
        by_instruction = {}
        for spec in TARGET_SPECS:
            training = [target(s, spec.semantic_id) for s in train]
            held_out = [target(s, spec.semantic_id) for s in test]
            result = {}
            for condition in lookup.CONDITIONS:
                answers = (lookup.correct_answer(t, condition) for t in training)
                memory = Counter(answer for answer in answers if answer is not None)
                response = lookup.response_text(lookup.recall(memory))
                hits = invalid = 0
                for s, truth in zip(test, held_out, strict=True):
                    parsed = parse_prediction(
                        response,
                        condition=condition,
                        width=WIDTH,
                        height=HEIGHT,
                        marks=s["marks"],
                        parser_version=PARSER_VERSION_V1,
                    )
                    correct, _ = score_point(
                        parsed.point, truth["bbox"], width=WIDTH, height=HEIGHT
                    )
                    hits += int(correct)
                    invalid += int(parsed.status != "parsed")
                best = (
                    max_fixed_hits([t["bbox"] for t in held_out])
                    if condition == "raw"
                    else max(Counter(t["target_mark_id"] for t in held_out).values())
                )
                result[condition] = {
                    "response": response,
                    "correct": hits,
                    "invalid": invalid,
                    "best_fixed_correct": best,
                }
            by_instruction[spec.instruction] = result
        folds[family] = {"screens": len(test), "by_instruction": by_instruction}

    total = len(screens) * len(TARGET_SPECS)
    return {
        "version": VERSION,
        "parser": PARSER_VERSION_V1,
        "examples": total,
        "proposal_covered": sum(len(s["marks"]) for s in screens),
        "summary": {
            condition: {
                key: sum(
                    row[condition][key]
                    for fold in folds.values()
                    for row in fold["by_instruction"].values()
                )
                for key in ("correct", "invalid", "best_fixed_correct")
            }
            for condition in lookup.CONDITIONS
        },
        "held_out": folds,
        "screens": screens,
    }


def serialize(record: dict[str, Any]) -> str:
    return json.dumps(record, sort_keys=True, indent=2) + "\n"


if __name__ == "__main__":
    record = analyze(observations())
    OUTPUT.write_text(serialize(record), encoding="utf-8")
    print(record["examples"], record["summary"])
