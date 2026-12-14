"""Tests for the no-image instruction-lookup baseline on the frozen v1 grounding dataset."""

from __future__ import annotations

import json
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from scripts import generate_grounding_lookup_baseline as baseline

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def result() -> dict[str, Any]:
    return baseline.build(ROOT)


def _example(example_id: str, *, seed: int, instruction: str, bbox: list[int]) -> dict[str, Any]:
    """One synthetic example whose only mark is its own target."""

    return {
        "example_id": example_id,
        "instruction": instruction,
        "target_id": "target",
        "task_seed": seed,
        "screen_state": "initial",
        "bbox": bbox,
        "screen_width": 1024,
        "screen_height": 768,
        "marks": [{"mark_id": seed + 1, "bbox": bbox}],
        "target_mark_id": seed + 1,
        "model_raw_correct": False,
        "model_marks_correct": False,
    }


def test_lookup_scores_every_frozen_example_without_a_screenshot(result: dict[str, Any]) -> None:
    for condition in baseline.CONDITIONS:
        block = result["leave_one_task_seed_out"][condition]
        assert (block["correct_count"], block["example_count"]) == (100, 100)
        assert block["abstained_count"] == 0
        assert block["conflicting_memory_count"] == 0
    assert all(
        row[condition]["parse_status"] == "parsed"
        for row in result["per_example"]
        for condition in baseline.CONDITIONS
    )


def test_each_frozen_instruction_has_one_box_and_one_mark_id(result: dict[str, Any]) -> None:
    dataset = result["dataset"]
    assert dataset["instruction_count"] == 10 and dataset["task_seed_count"] == 20
    assert dataset["max_distinct_target_boxes_per_instruction"] == 1
    assert dataset["max_distinct_target_mark_ids_per_instruction"] == 1
    assert all(item["task_seed_count"] == 10 for item in dataset["instructions"])


def test_model_reference_counts_match_the_frozen_results(result: dict[str, Any]) -> None:
    frozen = json.loads((ROOT / baseline.RESULTS_PATH).read_text(encoding="utf-8"))
    reference = result["model_run_for_reference"]
    assert reference["raw_correct_count"] == frozen["conditions"]["raw"]["correct_count"] == 56
    assert reference["marks_correct_count"] == frozen["conditions"]["marks"]["correct_count"]


def test_recall_abstains_without_a_memorized_answer_and_returns_a_single_one() -> None:
    assert baseline.recall(Counter()) is None
    assert baseline.recall(Counter({(768, 94): 9})) == (768, 94)
    assert baseline.recall(Counter({3: 9})) == 3


def test_recall_gives_the_most_frequent_of_several_memorized_answers() -> None:
    assert baseline.recall(Counter({(10, 10): 2, (500, 400): 7})) == (500, 400)
    assert baseline.recall(Counter({4: 1, 9: 5, 2: 3})) == 9


def test_recall_breaks_a_tie_by_the_smallest_answer_whatever_the_row_order() -> None:
    assert baseline.recall(Counter({7: 2, 3: 2, 9: 1})) == 3
    assert baseline.recall(Counter({3: 2, 7: 2, 9: 1})) == 3
    assert baseline.recall(Counter({(500, 400): 2, (10, 90): 2})) == (10, 90)
    assert baseline.recall(Counter({(10, 90): 2, (10, 20): 2})) == (10, 20)


def test_a_conflicting_memory_answers_the_majority_box_and_is_counted() -> None:
    # Three seeds share a box and the fourth moves it. Each of the three still recalls the
    # shared box (2 against 1) and is right; the fourth recalls it too (3 against 0) and misses.
    shared, moved = [10, 10, 50, 30], [500, 400, 540, 420]
    examples = [
        _example(str(seed), seed=seed, instruction="Click the field", bbox=shared)
        for seed in range(3)
    ] + [_example("3", seed=3, instruction="Click the field", bbox=moved)]
    raw = baseline.analyze(examples)["leave_one_task_seed_out"]["raw"]
    assert (raw["correct_count"], raw["example_count"]) == (3, 4)
    assert raw["conflicting_memory_count"] == 3
    assert raw["abstained_count"] == 0


def test_the_held_out_seed_is_not_in_the_memory() -> None:
    # Two seeds, one instruction, a different box and mark ID on each. A lookup that could see
    # the held-out seed would be right twice; one that cannot is wrong twice.
    examples = [
        _example("a", seed=0, instruction="Click the field", bbox=[10, 10, 50, 30]),
        _example("b", seed=1, instruction="Click the field", bbox=[500, 400, 540, 420]),
    ]
    result = baseline.analyze(examples)
    assert result["leave_one_task_seed_out"]["raw"]["correct_count"] == 0
    assert result["leave_one_task_seed_out"]["marks"]["correct_count"] == 0
    # The memorized point is a valid click that misses; the memorized mark ID does not exist on
    # the held-out screen, which the frozen parser reports as an invalid output.
    assert result["per_example"][0]["raw"]["response"] == '{"x":520,"y":410}'
    assert result["per_example"][0]["raw"]["parse_status"] == "parsed"
    assert result["per_example"][0]["marks"]["response"] == '{"mark_id":2}'
    assert result["per_example"][0]["marks"]["parse_status"] == "invalid"


def test_an_instruction_seen_on_one_seed_only_is_an_incorrect_abstention() -> None:
    examples = [
        _example("a", seed=0, instruction="Click the field", bbox=[10, 10, 50, 30]),
        _example("b", seed=1, instruction="Click the other field", bbox=[10, 10, 50, 30]),
    ]
    result = baseline.analyze(examples)
    for condition in baseline.CONDITIONS:
        block = result["leave_one_task_seed_out"][condition]
        assert (block["correct_count"], block["abstained_count"]) == (0, 2)
        assert block["example_count"] == 2  # abstentions stay in the denominator
    assert result["per_example"][0]["raw"] == {
        "response": None,
        "parse_status": "invalid",
        "correct": False,
    }


def test_a_tied_memory_answers_the_smaller_box_centre() -> None:
    # The held-out seed's memory holds each box once. The tie goes to the smaller centre, which
    # is the box the held-out seed itself uses, so the answer is right.
    near, far = [10, 10, 50, 30], [500, 400, 540, 420]
    examples = [
        _example("0", seed=0, instruction="Click the field", bbox=near),
        _example("1", seed=1, instruction="Click the field", bbox=far),
        _example("2", seed=2, instruction="Click the field", bbox=near),
    ]
    held_out = baseline.analyze(examples)["per_example"][2]
    assert held_out["raw"] == {
        "response": '{"x":30,"y":20}',
        "parse_status": "parsed",
        "correct": True,
    }


def test_a_target_that_was_not_proposed_is_not_memorized_as_a_mark_id() -> None:
    examples = [
        _example(str(seed), seed=seed, instruction="Click the field", bbox=[10, 10, 50, 30])
        for seed in range(3)
    ]
    for example in examples:  # one shared screen, so a memorized mark ID exists on every seed
        example["marks"] = [{"mark_id": 1, "bbox": [10, 10, 50, 30]}]
        example["target_mark_id"] = 1
    examples[0]["target_mark_id"] = None
    result = baseline.analyze(examples)
    dataset = result["dataset"]
    assert dataset["target_not_proposed_count"] == 1
    assert dataset["instructions"][0]["distinct_target_mark_ids"] == [1]
    assert dataset["max_distinct_target_mark_ids_per_instruction"] == 1
    # Seeds 1 and 2 still recall mark 1 from each other; nothing was learned from seed 0.
    assert result["leave_one_task_seed_out"]["marks"]["conflicting_memory_count"] == 0
    assert result["leave_one_task_seed_out"]["marks"]["abstained_count"] == 0
    # One distinct mark ID is not "one mark ID on every task seed" when a seed has none.
    note = result["interpretation_note"]
    assert "one mark ID on every task seed" not in note
    assert "the target is missing from the proposed marks on 1 examples" in note


def test_interpretation_does_not_claim_a_shared_instruction_for_a_single_seed() -> None:
    examples = [
        _example("a", seed=0, instruction="Click the field", bbox=[10, 10, 50, 30]),
        _example("b", seed=1, instruction="Click the other field", bbox=[10, 10, 50, 30]),
    ]
    result = baseline.analyze(examples)
    assert result["dataset"]["min_task_seeds_per_instruction"] == 1
    note = result["interpretation_note"]
    assert "shares its instruction" not in note
    assert "has no fitted example with the same instruction" in note


def test_the_model_request_paragraph_needs_the_request_check(result: dict[str, Any]) -> None:
    examples = baseline.load_examples(ROOT)
    unchecked = baseline.analyze(examples)
    assert unchecked["model_request_check"] is None
    assert baseline.PROTOCOL_PATH not in unchecked["inputs"]
    assert "The model run was a different situation" not in unchecked["interpretation_note"]
    assert baseline.PROTOCOL_PATH in result["inputs"]
    assert "This record reads the protocol and the prompt template" in result["interpretation_note"]


def test_model_request_check_reads_the_protocol_and_every_v1_prompt(
    result: dict[str, Any],
) -> None:
    check = result["model_request_check"]
    assert check["prompts_checked"] == 200
    assert check["numbers_in_prompts_outside_the_instruction"] == ["768", "1024"]
    assert check["prompt_version"] == "pixelgym-grounding-prompt-v1"
    assert check["provider_records_read"] is False
    protocol = (ROOT / baseline.PROTOCOL_PATH).read_text(encoding="utf-8")
    assert check["protocol_statement"] in protocol


def test_model_request_check_rejects_a_protocol_without_the_one_image_statement(
    tmp_path: Path,
) -> None:
    protocol = tmp_path / baseline.PROTOCOL_PATH
    protocol.parent.mkdir(parents=True)
    protocol.write_text("- Codex runs are non-interactive and may receive several images.\n")
    with pytest.raises(baseline.LookupBaselineError, match="exactly one image"):
        baseline.check_model_requests(tmp_path, baseline.load_examples(ROOT))


def test_model_request_check_rejects_a_prompt_that_carries_an_example_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = baseline.prompt_for

    def with_example(example: dict[str, Any], condition: Any, **kwargs: Any) -> str:
        return real(example, condition, **kwargs) + " For example, the Tax ID field is at 768, 280."

    monkeypatch.setattr(baseline, "prompt_for", with_example)
    with pytest.raises(baseline.LookupBaselineError, match=r"besides the screen size: \['280'\]"):
        baseline.check_model_requests(ROOT, baseline.load_examples(ROOT))


def test_interpretation_on_the_frozen_data_states_the_computed_values(
    result: dict[str, Any],
) -> None:
    note = result["interpretation_note"]
    assert "each instruction has one target box and one mark ID" in note
    assert "for 100/100 raw and 100/100 marks examples" in note
    assert "Each instruction appears in one screen state" in note
    assert "cannot separate a policy that reads the screen" in note


def test_interpretation_does_not_claim_fixed_answers_when_the_data_has_none() -> None:
    shared, moved = [10, 10, 50, 30], [500, 400, 540, 420]
    examples = [
        _example(str(seed), seed=seed, instruction="Click the field", bbox=shared)
        for seed in range(3)
    ] + [_example("3", seed=3, instruction="Click the field", bbox=moved)]
    examples[1]["screen_state"] = "validation_error"
    note = baseline.analyze(examples)["interpretation_note"]
    assert "up to 2 distinct target boxes and 4 distinct mark IDs" in note
    assert "for 3/4 raw and 0/4 marks examples" in note
    assert "An instruction appears in up to 2 screen states." in note
    assert "one target box" not in note
    assert "cannot separate" not in note
    assert "does not test a lookup across screen states" not in note


def test_committed_artifacts_match_regeneration(tmp_path: Path) -> None:
    assert baseline.main(["--repository-root", str(ROOT), "--output-dir", str(tmp_path)]) == 0
    for output in (baseline.JSON_OUTPUT, baseline.MD_OUTPUT):
        name = Path(output).name
        assert (tmp_path / name).read_text(encoding="utf-8") == (ROOT / output).read_text(
            encoding="utf-8"
        )


def test_markdown_numbers_come_from_json(result: dict[str, Any]) -> None:
    text = baseline.render_markdown(result)
    assert "| Instruction lookup, leave one task seed out | no | 100/100 | 100/100 |" in text
    assert (
        "| Stored model run (`artifacts/grounding-results.json`) | yes | 56/100 | 100/100 |" in text
    )
    changed = json.loads(json.dumps(result))
    changed["leave_one_task_seed_out"]["raw"]["correct_count"] = 7
    assert "| no | 7/100 | 100/100 |" in baseline.render_markdown(changed)


def _copy_inputs(tmp_path: Path) -> Path:
    for relative in (baseline.DATASET_PATH, baseline.OVERLAYS_PATH, baseline.RESULTS_PATH):
        destination = tmp_path / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, destination)
    return tmp_path


def _rewrite_first_dataset_row(root: Path, change: Any) -> None:
    _rewrite_jsonl(root, baseline.DATASET_PATH, change)


def _rewrite_jsonl(root: Path, relative: str, change: Any) -> None:
    path = root / relative
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    change(rows)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def test_rejects_a_dataset_that_covers_other_examples_than_the_overlays(tmp_path: Path) -> None:
    root = _copy_inputs(tmp_path)
    _rewrite_first_dataset_row(root, lambda rows: rows.pop(0))
    with pytest.raises(baseline.LookupBaselineError, match="different examples"):
        baseline.load_examples(root)


def test_rejects_a_duplicate_example(tmp_path: Path) -> None:
    root = _copy_inputs(tmp_path)
    _rewrite_first_dataset_row(root, lambda rows: rows.append(rows[0]))
    with pytest.raises(baseline.LookupBaselineError, match="duplicate"):
        baseline.load_examples(root)


def test_rejects_a_missing_bbox(tmp_path: Path) -> None:
    root = _copy_inputs(tmp_path)
    _rewrite_first_dataset_row(root, lambda rows: rows[0].pop("bbox"))
    with pytest.raises(baseline.LookupBaselineError, match="bbox"):
        baseline.load_examples(root)


def test_rejects_a_dataset_box_that_differs_from_the_scored_one(tmp_path: Path) -> None:
    root = _copy_inputs(tmp_path)
    _rewrite_first_dataset_row(root, lambda rows: rows[0].update(bbox=[0, 0, 5, 5]))
    with pytest.raises(baseline.LookupBaselineError, match="disagree"):
        baseline.load_examples(root)


def test_rejects_a_duplicate_overlay_row(tmp_path: Path) -> None:
    root = _copy_inputs(tmp_path)
    _rewrite_jsonl(root, baseline.OVERLAYS_PATH, lambda rows: rows.append(rows[0]))
    with pytest.raises(baseline.LookupBaselineError, match="overlays contain duplicate"):
        baseline.load_examples(root)


def test_rejects_a_duplicate_result_row(tmp_path: Path) -> None:
    root = _copy_inputs(tmp_path)
    path = root / baseline.RESULTS_PATH
    results = json.loads(path.read_text(encoding="utf-8"))
    results["per_example"].append(results["per_example"][0])
    path.write_text(json.dumps(results), encoding="utf-8")
    with pytest.raises(baseline.LookupBaselineError, match="results contain duplicate"):
        baseline.load_examples(root)


def test_rejects_an_overlay_with_another_screen_size(tmp_path: Path) -> None:
    root = _copy_inputs(tmp_path)
    _rewrite_jsonl(root, baseline.OVERLAYS_PATH, lambda rows: rows[0].update(screen_width=800))
    with pytest.raises(baseline.LookupBaselineError, match="screen sizes differ"):
        baseline.load_examples(root)


def test_rejects_a_target_mark_that_names_another_control(tmp_path: Path) -> None:
    root = _copy_inputs(tmp_path)
    # Mark 2 exists on the screen but is the contact-email field, not this example's target.
    _rewrite_jsonl(root, baseline.OVERLAYS_PATH, lambda rows: rows[0].update(target_mark_id=2))
    with pytest.raises(baseline.LookupBaselineError, match="not the dataset's target control"):
        baseline.load_examples(root)


def test_rejects_a_target_mark_that_is_not_on_the_screen(tmp_path: Path) -> None:
    root = _copy_inputs(tmp_path)
    _rewrite_jsonl(root, baseline.OVERLAYS_PATH, lambda rows: rows[0].update(target_mark_id=99))
    with pytest.raises(baseline.LookupBaselineError, match="is not one mark"):
        baseline.load_examples(root)


def test_accepts_an_overlay_whose_target_was_not_proposed(tmp_path: Path) -> None:
    root = _copy_inputs(tmp_path)
    _rewrite_jsonl(root, baseline.OVERLAYS_PATH, lambda rows: rows[0].update(target_mark_id=None))
    assert baseline.load_examples(root)[0]["target_mark_id"] is None
