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


def _run_record(split: str, training_seed: int, **changes: Any) -> dict[str, Any]:
    return {
        **CLEAN,
        "schema_version": v3.SCHEMA_VERSION,
        "name": v3.run_name(split, training_seed),
        "split": split,
        "training_seed": training_seed,
        "demo_episodes": v3.CONFIG.demo_count,
        **changes,
    }


def test_assemble_needs_every_run_from_one_clean_revision(tmp_path: Path) -> None:
    _store(tmp_path)
    grid = [(s, t) for s in bc.SPLITS for t in v3.CONFIG.training_seeds]
    names = [v3.run_name(*cell) for cell in grid]
    for cell, name in zip(grid[:-1], names[:-1], strict=True):
        v3.write_new(tmp_path / "runs" / f"{name}.json", _run_record(*cell))
    with pytest.raises(v3.ExperimentError, match="missing run"):
        v3.assemble(tmp_path)
    last = tmp_path / "runs" / f"{names[-1]}.json"
    v3.write_new(last, _run_record(*grid[-1]))
    assert [r["name"] for r in v3.assemble(tmp_path)["runs"]] == names
    changes: tuple[dict[str, Any], ...] = (
        {"git_revision": "b" * 40},
        {"worktree_clean": False},
        {"demo_episodes": 64},
        _run_record(*grid[-2]),  # another run's record under this run's file name
    )
    for change in changes:
        last.write_text(json.dumps({**_run_record(*grid[-1]), **change}), encoding="utf-8")
        with pytest.raises(v3.ExperimentError):
            v3.assemble(tmp_path)


def test_training_refuses_leftover_outputs_and_ungated_demonstrations(
    demo: bc.Demos, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parts = {"train": demo, "validation": demo, "test": demo}
    digests = {f"standard-{part}": v3.demos_digest(value) for part, value in parts.items()}
    v3.check_demos("standard", parts, digests)
    _store(tmp_path, data_identity={"v3_demo_sha256": {**digests, "standard-train": "0" * 64}})
    monkeypatch.setattr(bc, "_torch", lambda: None)
    monkeypatch.setattr(v3, "source_state", lambda: CLEAN)
    monkeypatch.setattr(v3, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(v3, "load_split", lambda split, processes: parts)
    monkeypatch.setattr(v3, "train_model", lambda *a, **k: pytest.fail("trained"))
    with pytest.raises(v3.ExperimentError, match="train demonstrations differ"):
        v3.command_train(tmp_path, "standard", 0, 1)
    name = v3.run_name("standard", 0)
    for path in (
        tmp_path / "cache/weights" / ("a" * 12) / f"{name}.pt",
        tmp_path / "predictions" / f"{name}.json",
        tmp_path / "runs" / f"{name}.json",
    ):
        path.parent.mkdir(parents=True)
        path.touch()
        with pytest.raises(v3.ExperimentError, match="already stored"):
            v3.command_train(tmp_path, "standard", 0, 1)
        path.unlink()


def test_a_failed_evaluation_is_finished_from_the_stored_weights(
    demo: bc.Demos, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("torch")
    parts = {"train": demo, "validation": demo, "test": demo}
    digests = {f"standard-{part}": v3.demos_digest(value) for part, value in parts.items()}
    first, other = tmp_path / "first", tmp_path / "other"
    for folder in (first, other):
        _store(folder, data_identity={"v3_demo_sha256": digests})
    monkeypatch.setattr(v3, "source_state", lambda: CLEAN)
    monkeypatch.setattr(v3, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(v3, "CONFIG", replace(v3.CONFIG, max_steps=1))
    monkeypatch.setattr(v3, "load_split", lambda split, processes: parts)

    def crash(*args: Any) -> None:
        raise RuntimeError("evaluation crashed")

    monkeypatch.setattr(bc, "closed_loop", crash)
    with pytest.raises(RuntimeError, match="evaluation crashed"):
        v3.command_train(first, "standard", 0, 1)
    name = v3.run_name("standard", 0)
    assert not (first / "runs").exists() and not (first / "predictions").exists()
    (weights,) = (tmp_path / "cache").rglob("*.pt")
    saved = weights.read_bytes()

    monkeypatch.setattr(v3, "train_model", lambda *a, **k: pytest.fail("trained again"))
    monkeypatch.setattr(bc, "closed_loop", lambda *args: {"successes": 0, "episodes": 50})
    with pytest.raises(v3.ExperimentError, match="belongs to"):
        v3.command_train(other, "standard", 0, 1)
    weights.write_bytes(saved + b"x")
    with pytest.raises(v3.ExperimentError, match="differs from its recorded SHA-256"):
        v3.command_train(first, "standard", 0, 1)
    weights.write_bytes(saved)
    v3.command_train(first, "standard", 0, 1)
    record = json.loads((first / "runs" / f"{name}.json").read_text())
    assert record["evaluated_from_stored_weights"] is True
    assert record["steps"] == 1 and record["stop_reason"] == "max_steps"
    assert record["teacher_forced"]["frames"] == len(demo)
    predictions = json.loads((first / "predictions" / f"{name}.json").read_text())
    assert len(predictions["key"]) == len(demo)
    assert weights.read_bytes() == saved
    with pytest.raises(v3.ExperimentError, match="already stored"):
        v3.command_train(first, "standard", 0, 1)


def test_gates_refuse_modified_source_before_any_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(v3, "source_state", lambda: {**CLEAN, "worktree_clean": False})
    monkeypatch.setattr(bc, "_torch", lambda: pytest.fail("work started"))
    with pytest.raises(v3.ExperimentError, match="tracked files are modified"):
        v3.command_gates(tmp_path, 1)


def test_refused_gates_store_no_baseline_scores(
    demo: bc.Demos, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parts = {"train": demo, "validation": demo, "test": demo}
    monkeypatch.setattr(bc, "_torch", lambda: None)
    monkeypatch.setattr(v3, "source_state", lambda: CLEAN)
    monkeypatch.setattr(v3, "host", lambda torch: {})
    monkeypatch.setattr(v3, "load_split", lambda split, processes: parts)
    monkeypatch.setattr(v3, "data_identity", lambda digests, processes: {"passed": False})
    monkeypatch.setattr(v3, "copy_gate", lambda torch, pool: {"passed": True})
    monkeypatch.setattr(bc, "run_gates", lambda *args: {"all_passed": True})
    monkeypatch.setattr(bc, "baselines", lambda *args: pytest.fail("scored test frames"))
    with pytest.raises(v3.ExperimentError, match="gate failed"):
        v3.command_gates(tmp_path, 1)
    assert not (tmp_path / "gates.json").exists()
    assert json.loads((tmp_path / "gates-refused.json").read_text())["baselines"] == {}


@pytest.mark.parametrize("name", ["gates.json", "gates-refused.json"])
def test_stored_gates_stop_a_repeated_command_before_any_work(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / name).write_text("{}")
    monkeypatch.setattr(bc, "_torch", lambda: pytest.fail("work started"))
    with pytest.raises(v3.ExperimentError, match="already stored"):
        v3.command_gates(tmp_path, 1)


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
