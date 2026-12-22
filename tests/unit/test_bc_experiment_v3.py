"""Fast tests for behaviour cloning v3: the stopping rule, its equality with v2, and refusals."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from scripts import run_bc_experiment_v2 as bc
from scripts import run_bc_experiment_v3 as v3

CLEAN = {"git_revision": "a" * 40, "worktree_clean": True}


@pytest.fixture(scope="module")
def demo() -> bc.Demos:
    return bc.generate_demos([3], processes=1)


@pytest.fixture(scope="module")
def targets() -> list[Any]:
    return bc.cell_targets(bc.layout())


@pytest.mark.parametrize(
    ("accuracies", "since"),
    [([0.1], 0), ([0.1, 0.2], 0), ([0.2, 0.1], 1), ([0.2, 0.2, 0.2], 2), ([0.3, 0.1, 0.4], 0)],
)
def test_a_tie_does_not_count_as_an_improvement(accuracies: list[float], since: int) -> None:
    assert v3.evaluations_since_best(accuracies) == since


def _tiny(torch: Any, demo: bc.Demos, targets: list[Any], **options: Any) -> Any:
    small = bc.Demos(**{name: value[:12] for name, value in demo.__dict__.items()})
    return v3.train_model(
        torch, small, small, targets, training_seed=1, batch_size=4, eval_every=1, **options
    )


def test_shared_steps_match_v2_training_exactly(
    demo: bc.Demos, targets: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    torch = pytest.importorskip("torch")
    monkeypatch.setattr(bc, "device", lambda torch: torch.device("cpu"))
    small = bc.Demos(**{name: value[:12] for name, value in demo.__dict__.items()})
    ours, training = _tiny(torch, demo, targets, max_steps=3, patience=99)
    theirs, stored = bc.train_model(
        torch, small, small, targets, training_seed=1, steps=3, batch_size=4, eval_every=1
    )
    assert all(
        torch.equal(a, b)
        for a, b in zip(ours.state_dict().values(), theirs.state_dict().values(), strict=True)
    )
    for mine, other in zip(training["validation_curve"], stored["validation_curve"], strict=True):
        assert {k: v for k, v in mine.items() if k != "seconds"} == other
    assert training["best_validation_step"] == stored["best_validation_step"]
    assert training["stop_reason"] == "max_steps"


def test_training_stops_after_patience_and_restores_the_best_checkpoint(
    demo: bc.Demos, targets: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    torch = pytest.importorskip("torch")
    monkeypatch.setattr(bc, "device", lambda torch: torch.device("cpu"))
    best, _ = _tiny(torch, demo, targets, max_steps=2, patience=99)
    scores = iter([0.1, 0.5, 0.4, 0.5, 0.3])
    monkeypatch.setattr(bc, "step_metrics", lambda *args: {"step_accuracy": next(scores)})
    model, training = _tiny(torch, demo, targets, max_steps=50, patience=3)
    assert (training["steps"], training["best_validation_step"]) == (5, 2)
    assert training["stop_reason"] == "no_validation_improvement"
    monkeypatch.undo()
    monkeypatch.setattr(bc, "device", lambda torch: torch.device("cpu"))
    scores = iter([0.1, 0.5])
    monkeypatch.setattr(bc, "step_metrics", lambda *args: {"step_accuracy": next(scores)})
    best, _ = _tiny(torch, demo, targets, max_steps=2, patience=99)
    assert all(
        torch.equal(a, b)
        for a, b in zip(model.state_dict().values(), best.state_dict().values(), strict=True)
    )


def test_demo_digest_sees_one_changed_pixel(demo: bc.Demos) -> None:
    frames = demo.frames.copy()
    frames[0, 0, 0] ^= 1
    changed = replace(demo, frames=frames)
    assert v3.demos_digest(demo) == v3.demos_digest(replace(demo, frames=demo.frames.copy()))
    assert v3.demos_digest(changed) != v3.demos_digest(demo)


def _store(folder: Path, **changes: Any) -> None:
    v3.write_new(folder / "gates.json", {**CLEAN, "all_passed": True, **changes})


@pytest.mark.parametrize(
    ("gates", "source"),
    [
        ({"all_passed": False}, CLEAN),
        ({"git_revision": "b" * 40}, CLEAN),
        ({"worktree_clean": False}, CLEAN),
        ({}, {**CLEAN, "worktree_clean": False}),
    ],
)
def test_training_refuses_unusable_gates(
    tmp_path: Path, gates: dict[str, Any], source: dict[str, Any]
) -> None:
    with pytest.raises(v3.ExperimentError, match="run the gates first"):
        v3.passed_gates(tmp_path, CLEAN)
    _store(tmp_path, **gates)
    with pytest.raises(v3.ExperimentError):
        v3.passed_gates(tmp_path, source)


def test_assemble_needs_every_run_from_one_clean_revision(tmp_path: Path) -> None:
    _store(tmp_path)
    names = [v3.run_name(s, t) for s in bc.SPLITS for t in v3.CONFIG.training_seeds]
    for name in names[:-1]:
        v3.write_new(tmp_path / "runs" / f"{name}.json", {**CLEAN, "name": name})
    with pytest.raises(v3.ExperimentError, match="missing run"):
        v3.assemble(tmp_path)
    last = tmp_path / "runs" / f"{names[-1]}.json"
    v3.write_new(last, {**CLEAN, "name": names[-1]})
    assert [r["name"] for r in v3.assemble(tmp_path)["runs"]] == names
    for change in ({"git_revision": "b" * 40}, {"worktree_clean": False}):
        last.write_text(json.dumps({**CLEAN, "name": names[-1], **change}), encoding="utf-8")
        with pytest.raises(v3.ExperimentError):
            v3.assemble(tmp_path)


def test_a_stored_result_is_never_overwritten(tmp_path: Path) -> None:
    v3.write_new(tmp_path / "x.json", {"a": 1})
    with pytest.raises(FileExistsError):
        v3.write_new(tmp_path / "x.json", {"a": 2})
    assert json.loads((tmp_path / "x.json").read_text()) == {"a": 1}


def test_only_the_step_budget_and_stopping_rule_are_new() -> None:
    assert v3.CONFIG.demo_count == max(bc.CONFIG.demo_counts)
    assert v3.CONFIG.training_seeds == bc.CONFIG.training_seeds
    assert v3.CONFIG.max_steps == 60_000 and v3.CONFIG.patience_evaluations == 6
    assert np.isclose(v3.CONFIG.gate_copy_min_accuracy, 0.99)
