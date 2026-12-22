"""The reference-visible control changes only the two consumer lines of each D5.9 task."""

import copy
import json
from dataclasses import replace

import numpy as np
import pytest

from pixelgym.grounding.v5 import reference_visible as variant
from pixelgym.grounding.v5.contracts import WorkflowFamily, content_digest
from pixelgym.grounding.v5.memory_focus_backend import FocusMemoryBackend
from pixelgym.grounding.v5.memory_generator import CONSUMERS, generate_memory_task
from scripts import admit_v5_reference_visible as admission


@pytest.fixture(scope="module")
def stored():
    return json.loads(admission.OUTPUT.read_text())


def test_every_task_differs_from_d59_only_in_its_two_reference_lines():
    ids = set()
    for seed in variant.SEEDS:
        variant.check_single_change(seed)
        task = variant.generate_reference_visible_task(seed)
        assert task == variant.generate_reference_visible_task(seed)
        deferred = generate_memory_task(seed)
        for source, consumer, name in CONSUMERS:
            (line,) = task.stages[consumer].facts
            assert line in task.stages[source].facts
            assert line.startswith(f"{name.capitalize()} reference: ")
            assert "no longer visible" in deferred.stages[consumer].facts[0]
        assert task.canonical_dict()["generator_version"] == variant.GENERATOR_VERSION
        assert task.generated_record()["generator_version"] == variant.GENERATOR_VERSION
        ids |= {task.task_id, deferred.task_id}
    assert len(ids) == 2 * len(variant.SEEDS)


def test_the_d59_tasks_are_unchanged():
    frozen = json.loads(
        (admission.ROOT / "artifacts/grounding-v5-d59-freeze/task-manifest.json").read_text()
    )
    assert [r["seed_record"]["seed"] for r in frozen["records"]] == list(variant.SEEDS)
    for record in frozen["records"]:
        task = generate_memory_task(record["seed_record"]["seed"])
        assert content_digest(task.canonical_dict()) == record["task_digest"]


@pytest.mark.parametrize("seed", [5000, 5200, 5999, 6192, True, 6000.0])
def test_only_the_d59_seeds_have_a_variant(seed):
    with pytest.raises(ValueError, match="only for the 192"):
        variant.generate_reference_visible_task(seed)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        (lambda s: {"facts": ("Request reference: X99.",)}, "does not show its answer"),
        (lambda s: {"instruction": s.instruction + " "}, "changed beyond its reference line"),
        (lambda s: {"controls": s.controls[::-1]}, "changed beyond its reference line"),
    ],
)
def test_a_second_change_is_detected(monkeypatch, changes, message):
    task = variant.generate_reference_visible_task(6000)
    stages = list(task.stages)
    stages[5] = replace(stages[5], **changes(stages[5]))
    monkeypatch.setattr(
        variant, "generate_reference_visible_task", lambda seed: replace(task, stages=tuple(stages))
    )
    with pytest.raises(ValueError, match=message):
        variant.check_single_change(6000)


def test_a_changed_title_is_detected(monkeypatch):
    task = variant.generate_reference_visible_task(6000)
    changed = replace(task, title=task.title + ".")
    monkeypatch.setattr(variant, "generate_reference_visible_task", lambda seed: changed)
    with pytest.raises(ValueError, match="changed beyond the reference lines"):
        variant.check_single_change(6000)


def test_the_default_sample_has_one_task_per_family():
    families = [generate_memory_task(seed).family for seed in admission.SAMPLE]
    assert len(families) == len(set(families)) == len(WorkflowFamily)


@pytest.mark.parametrize("seed", admission.SAMPLE)
def test_screens_differ_only_on_the_reference_line_of_consumer_stages(seed, stored):
    record = next(task for task in stored["tasks"] if task["seed"] == seed)
    current = variant.compare_frames(seed)
    compared = record["compared_with_deferred"]
    for key in ("frames_compared", "frames_differing", "stages_differing"):
        assert current[key] == compared[key]
    if stored["renderer"] == admission.renderer():
        assert current == compared
    assert compared["stages_differing"] == [5, 7]
    assert len(compared["differing_pixels_per_frame"]) == compared["frames_differing"]
    assert min(compared["differing_pixels_per_frame"]) > 0 < compared["max_channel_delta"]


@pytest.mark.parametrize("same_renderer", [True, False])
def test_stored_pixels_are_compared_only_for_the_recorded_renderer(
    stored, tmp_path, monkeypatch, same_renderer
):
    value = copy.deepcopy(stored)
    value["renderer"] = admission.renderer()
    if not same_renderer:
        value["renderer"]["freetype"] = "0.0"
    changed = dict(value["tasks"][0], golden=dict(value["tasks"][0]["golden"]))
    monkeypatch.setattr(admission, "run", lambda seeds, processes: [changed])
    changed["golden"]["screenshot_chain_digest"] = "sha256:other"
    path = tmp_path / "admission.json"
    path.write_text(json.dumps(value))
    if same_renderer:
        with pytest.raises(ValueError, match="admission differs"):
            admission.verify(path=path)
    else:
        assert admission.verify(path=path) is False
    changed["golden"]["reward_sum"] = 0.0
    with pytest.raises(ValueError, match="admission differs"):
        admission.verify(path=path)


def test_a_pixel_outside_the_reference_line_is_detected(monkeypatch):
    draw = FocusMemoryBackend._render

    def render(self):
        frame = draw(self)
        if self.stage_index == 5:
            frame[700, 200] = 0
        return frame

    monkeypatch.setattr(variant.ReferenceVisibleBackend, "_render", render)
    with pytest.raises(ValueError, match="pixels outside the reference line"):
        variant.compare_frames(6000)


def test_a_wrong_choice_gets_no_feedback_and_no_reward():
    good, bad = variant.ReferenceVisibleBackend(), variant.ReferenceVisibleBackend()
    for backend in (good, bad):
        backend.reset(6000)
        while backend.stage_index < 5:
            stage = backend.task.stages[backend.stage_index]
            if stage.required_text:
                backend.click(*backend.control_center("text_input"))
                for key in stage.required_text:
                    backend.key(key)
            backend.click(*backend.control_center(stage.target_control_id))
    stage = good.task.stages[5]
    wrong = next(c for c in stage.controls if c.control_id != stage.target_control_id)
    good.click(*good.control_center(stage.target_control_id))
    bad.click(*bad.control_center(wrong.control_id))
    assert np.array_equal(good.screenshot(), bad.screenshot())
    while bad.stage_index < len(bad.task.stages) and not bad.irreversible_failure:
        target = bad.task.stages[bad.stage_index].target_control_id
        bad.click(*bad.control_center(target))
        if bad.task.stages[7].recovery_stage and bad.stage_index == 7:
            bad.click(*bad.control_center("repair_implicated"))
    assert bad.irreversible_failure
    (submission,) = bad.read_submissions()
    assert submission.values["workflow_result"] == "wrong-unmatched_deferred_reference"


def test_a_checkpoint_restores_the_visible_variant():
    backend = variant.ReferenceVisibleBackend()
    backend.reset(6001)
    target = backend.task.stages[0].target_control_id
    backend.click(*backend.control_center(target))
    restored = variant.ReferenceVisibleBackend()
    restored.restore(backend.checkpoint())
    assert restored.task == backend.task
    assert np.array_equal(restored.screenshot(), backend.screenshot())


def test_stored_admission_covers_every_task_and_matches_the_code(stored):
    admission.verify(seeds=(6000,))
    assert stored["provider_calls_made"] == 0
    for task in stored["tasks"]:
        assert task["golden"]["reward_sum"] == task["recovery"]["reward_sum"] == 1.0
        assert task["random_floor_reward_sum"] == 0.0
        assert len(task["mutations"]) == 6


@pytest.mark.parametrize(
    "edit",
    [
        lambda v: v["tasks"].pop(),
        lambda v: v["tasks"][3].update(task_id="v5r-other"),
        lambda v: v["tasks"][0]["golden"].update(reward_sum=0.0),
        lambda v: v.update(provider_calls_made=1),
        lambda v: v.update(step_limit_sum=1),
    ],
)
def test_edited_evidence_is_rejected(stored, tmp_path, edit):
    value = copy.deepcopy(stored)
    edit(value)
    value["tasks_digest"] = content_digest(value["tasks"])
    path = tmp_path / "admission.json"
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="stored"):
        admission.verify(seeds=(6000,), path=path)
