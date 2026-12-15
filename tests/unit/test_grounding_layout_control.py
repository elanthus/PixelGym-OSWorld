"""The randomized form must rule out a perfect fixed response for every instruction."""

import inspect
import json
from itertools import combinations

import pytest
from PIL import ImageChops

from pixelgym.grounding.overlays import render_shuffled_overlay
from pixelgym.tasks.vendor_form import generator, ui
from scripts import grounding_layout_control as control


def stored():
    return json.loads(control.OUTPUT.read_text(encoding="utf-8"))


def test_full_record_regenerates_and_every_fold_rules_out_a_perfect_lookup():
    result = control.analyze(control.observations())
    assert control.serialize(result) == control.OUTPUT.read_text(encoding="utf-8")
    assert result["examples"] == result["proposal_covered"] == 300
    assert len({s["seed"] for s in result["screens"]}) == 15
    for fold in result["held_out"].values():
        assert len(fold["by_instruction"]) == 10
        for scores in fold["by_instruction"].values():
            for condition in ("raw", "marks"):
                score = scores[condition]
                assert score["invalid"] == 0
                assert 0 <= score["correct"] <= score["best_fixed_correct"] < fold["screens"]


def test_off_centre_intersection_and_touching_edges():
    # Neither box centre hits both. The last rectangle only touches the second.
    assert control.max_fixed_hits([[0, 0, 8, 5], [7, 4, 20, 10], [20, 4, 22, 10]]) == 2
    assert control.max_fixed_hits([[0, 0, 8, 5], [8, 0, 10, 5]]) == 1


def test_held_out_answers_cannot_change_fitted_responses():
    record = stored()
    for screen in record["screens"]:
        if screen["family"] == "regular":
            for mark in screen["marks"]:
                mark["mark_id"] = 11 - mark["mark_id"]
                mark["bbox"][0] -= 1
                mark["bbox"][2] -= 1
    changed = control.analyze(record["screens"])
    for instruction, scores in record["held_out"]["regular"]["by_instruction"].items():
        after = changed["held_out"]["regular"]["by_instruction"][instruction]
        for condition in ("raw", "marks"):
            assert after[condition]["response"] == scores[condition]["response"]
    assert changed["summary"] != record["summary"]


def test_complete_grid_and_proposals_are_required():
    screens = stored()["screens"]
    with pytest.raises(ValueError, match="screen"):
        control.analyze(screens[1:] + [screens[1]])
    marks = screens[0]["marks"]
    with pytest.raises(ValueError, match="inventory"):
        control.validate_inventory(marks[:-1])
    with pytest.raises(ValueError, match="numbering"):
        control.validate_inventory([*marks[:-1], {**marks[-1], "mark_id": marks[0]["mark_id"]}])
    with pytest.raises(ValueError, match="overlapping"):
        control.validate_inventory([*marks[:-1], {**marks[-1], "bbox": marks[0]["bbox"]}])


def test_shuffled_numbers_are_independent_of_input_order_and_geometry():
    assert list(inspect.signature(render_shuffled_overlay).parameters) == [
        "raw_image",
        "candidates",
        "seed",
    ]
    assert list(inspect.signature(control.screen).parameters) == ["family", "seed", "state"]
    payments = generator.generate_task(100)["options"]["payment_terms"]
    image, _, _ = control.screen("compact", 100, "initial")
    inputs = control.candidates_for(control.make_layout("compact", 100), payments)
    moved = control.candidates_for(control.make_layout("regular", 106), payments)
    a, marks = render_shuffled_overlay(image, inputs, seed=4)
    b, reordered = render_shuffled_overlay(image, inputs[::-1], seed=4)
    assert a.tobytes() == b.tobytes() and reordered == marks

    def order(candidates, seed):
        return [m["semantic_id"] for m in render_shuffled_overlay(image, candidates, seed=seed)[1]]

    assert order(inputs, 4) == order(moved, 4) != order(inputs, 5)


@pytest.mark.parametrize("family", control.FAMILIES)
def test_both_states_render_and_all_mark_centres_hit_the_named_control(family):
    for seed in control.FAMILIES[family][1]:
        layout = control.make_layout(family, seed)
        assert layout.status.bottom <= control.HEIGHT
        raw, marked, marks = control.screen(family, seed, "initial")
        again, annotated, repeated = control.screen(family, seed, "initial")
        partial, _, other = control.screen(family, seed, "partially_completed")
        assert raw.tobytes() == again.tobytes() and marked.tobytes() == annotated.tobytes()
        assert marks == repeated
        assert ImageChops.difference(raw, partial).getbbox()
        assert [m["semantic_id"] for m in marks] != [m["semantic_id"] for m in other]
        for widget, label in layout.labels.items():
            assert label.bottom + 4 == layout.controls[widget].y
        for mark in marks:
            x, y, right, bottom = mark["bbox"]
            widget, index = layout.hit_test((x + right) // 2, (y + bottom) // 2)
            name = widget.value
            if widget is ui.WidgetId.PAYMENT_TERMS:
                name = ("payment_terms_net_15", "payment_terms_net_30", "payment_terms_net_45")[
                    index
                ]
            assert name == mark["semantic_id"]
            assert (
                raw.crop(mark["badge_bbox"]).tobytes() != marked.crop(mark["badge_bbox"]).tobytes()
            )
        boxes = [m[key] for m in marks for key in ("bbox", "badge_bbox")]
        for a, b in combinations(boxes, 2):
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]
