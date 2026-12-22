#!/usr/bin/env python3
"""Behaviour cloning version 3: version 2 trained until validation accuracy stops improving.

The design is ``docs/bc-v3-proposal.md``. The model, observation, loss, optimizer, splits, seeds,
baselines, and checkpoint selection are imported from ``scripts/run_bc_experiment_v2.py``. Only the
step budget and the stopping rule differ: each run trains from scratch and stops after
``patience_evaluations`` validation evaluations without improvement, or at ``max_steps``.

    .venv/bin/python scripts/run_bc_experiment_v3.py gates
    .venv/bin/python scripts/run_bc_experiment_v3.py train --split standard --training-seed 0
    .venv/bin/python scripts/run_bc_experiment_v3.py assemble

``train`` stores its weights before evaluating them. If the evaluation fails, the same command
finishes the run from those weights without training again.

``gates`` must pass before ``train`` scores a test frame. Its lookup-table gate reads the test
demonstrations, as in version 2. ``train`` runs one configuration in its own process and refuses to
overwrite a stored run. ``assemble`` combines the gates and all four runs into ``results.json`` and
refuses a mixture of source revisions.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tarfile
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pixelgym.actions import ActionType
from scripts import diagnose_bc_v2 as diagnosis
from scripts import probe_bc_v2 as probe
from scripts import run_bc_experiment_v2 as bc

SCHEMA_VERSION = "pixelgym-bc-experiment-v3"
OUTPUT_DIR = Path("artifacts/bc-experiment-v3")
CACHE_DIR = Path(".cache/bc-experiment-v3")
V2_RESULTS = REPO_ROOT / "artifacts/bc-experiment-v2/results.json"


@dataclass(frozen=True)
class Config:
    demo_count: int = 256
    training_seeds: tuple[int, ...] = (0, 1)
    max_steps: int = 60_000
    patience_evaluations: int = 6
    gate_copy_steps: int = 1500
    gate_copy_min_accuracy: float = 0.99


CONFIG = Config()


class ExperimentError(RuntimeError):
    pass


def run_name(split: str, training_seed: int) -> str:
    return f"{split}-n{CONFIG.demo_count}-seed{training_seed}-converged"


def source_state() -> dict[str, Any]:
    return {
        "git_revision": bc._git("rev-parse", "HEAD"),
        "worktree_clean": bc._git("status", "--porcelain", "--untracked-files=no") == "",
    }


def write_new(path: Path, value: Any, *, compact: bool = False) -> None:
    """Write JSON once. A stored result is never overwritten."""
    path.parent.mkdir(parents=True, exist_ok=True)
    options: dict[str, Any] = {"separators": (",", ":")} if compact else {"indent": 2}
    text = json.dumps(value, sort_keys=not compact, **options) + "\n"
    with path.open("x", encoding="utf-8") as file:
        file.write(text)


# -- Data identity -----------------------------------------------------------------------------


def demos_digest(demos: bc.Demos) -> str:
    """SHA-256 over every demonstration array: name, type, shape, and bytes."""
    digest = hashlib.sha256()
    for name, value in sorted(demos.__dict__.items()):
        digest.update(f"{name}|{value.dtype.str}|{value.shape}|".encode())
        digest.update(np.ascontiguousarray(value).data)
    return digest.hexdigest()


# Runs inside the exported version 2 source tree, so it can use only what that revision had.
_V2_DIGESTS = """
import hashlib, json, sys
import numpy as np
sys.path.insert(0, sys.argv[1])
import pixelgym
from scripts import run_bc_experiment_v2 as bc
assert pixelgym.__file__.startswith(sys.argv[1]), pixelgym.__file__
assert bc.__file__.startswith(sys.argv[1]), bc.__file__
out = {}
for split in bc.SPLITS:
    for part, seeds in bc.split_seeds(split).items():
        demos = bc.generate_demos(seeds, processes=int(sys.argv[2]))
        digest = hashlib.sha256()
        for name, value in sorted(demos.__dict__.items()):
            digest.update(f"{name}|{value.dtype.str}|{value.shape}|".encode())
            digest.update(np.ascontiguousarray(value).data)
        out[f"{split}-{part}"] = digest.hexdigest()
print(json.dumps(out))
"""


def v2_demo_digests(revision: str, *, processes: int) -> dict[str, str]:
    """Regenerate the version 2 demonstrations from the source that produced them."""
    tree = (CACHE_DIR / f"v2-source-{revision[:12]}").resolve()
    if not tree.is_dir():
        partial = tree.with_name(tree.name + ".partial")
        partial.mkdir(parents=True, exist_ok=True)
        archive = partial.with_suffix(".tar")
        subprocess.run(
            ["git", "archive", "-o", str(archive), revision, "pixelgym", "scripts", "tests"],
            check=True,
            cwd=REPO_ROOT,
            env=bc._git_env(),
        )
        with tarfile.open(archive) as tar:
            tar.extractall(partial, filter="data")
        archive.unlink()
        partial.rename(tree)
    completed = subprocess.run(
        [sys.executable, "-c", _V2_DIGESTS, str(tree), str(processes)],
        check=True,
        capture_output=True,
        text=True,
        cwd=tree,
        env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"},
    )
    digests: dict[str, str] = json.loads(completed.stdout.splitlines()[-1])
    return digests


def data_identity(ours: dict[str, str], *, processes: int) -> dict[str, Any]:
    """The v3 demonstrations and seeds must be exactly the ones version 2 trained on.

    The proposal compared producer fingerprints. Those cover whole source files, and two changed
    after version 2 ran, so this compares the generated arrays instead.
    """
    stored = json.loads(V2_RESULTS.read_text(encoding="utf-8"))
    seeds_equal = all(
        list(bc.split_seeds(split)[part]) == stored["data"][split][f"{part}_seeds"]
        for split in bc.SPLITS
        for part in ("train", "validation", "test")
    )
    theirs = v2_demo_digests(stored["git_revision"], processes=processes)
    return {
        "v2_revision": stored["git_revision"],
        "seeds_equal": seeds_equal,
        "v2_demo_sha256": theirs,
        "v3_demo_sha256": ours,
        "v2_producer_fingerprint": bc.producer_fingerprint(
            (CACHE_DIR / f"v2-source-{stored['git_revision'][:12]}").resolve()
        ),
        "v3_producer_fingerprint": bc.producer_fingerprint(),
        "passed": seeds_equal and theirs == ours,
    }


# -- Training ----------------------------------------------------------------------------------


def evaluations_since_best(accuracies: Sequence[float]) -> int:
    """Evaluations after the first one that reached the best accuracy. A tie is no improvement."""
    return len(accuracies) - 1 - max(range(len(accuracies)), key=lambda i: (accuracies[i], -i))


def train_model(
    torch: Any,
    train: bc.Demos,
    validation: bc.Demos,
    targets: list[Any],
    *,
    training_seed: int,
    max_steps: int,
    patience: int,
    batch_size: int = bc.CONFIG.batch_size,
    eval_every: int = bc.CONFIG.eval_every,
) -> tuple[Any, dict[str, Any]]:
    """``bc.train_model`` with early stopping. A test holds the shared steps equal to it."""
    config = bc.CONFIG
    torch.manual_seed(training_seed)
    rng = np.random.default_rng(training_seed)
    target_device = bc.device(torch)
    model = bc.build_model(torch, config).to(target_device)
    optimizer = torch.optim.AdamW(
        model.parameters(), lr=config.learning_rate, weight_decay=config.weight_decay
    )
    masks = bc.click_label_masks(train, targets)
    label = masks / np.maximum(masks.sum(axis=1, keepdims=True), 1)
    types_all = torch.from_numpy(train.action_type).to(target_device)
    keys_all = torch.from_numpy(train.key).to(target_device)
    labels_all = torch.from_numpy(label.astype(np.float32)).to(target_device)
    cross_entropy = torch.nn.CrossEntropyLoss()
    curve: list[dict[str, Any]] = []
    best_state: dict[str, Any] = {}
    stop_reason = "max_steps"
    started = time.perf_counter()
    for step in range(1, max_steps + 1):
        index = rng.integers(0, len(train), size=min(batch_size, len(train)))
        idx = torch.from_numpy(index).to(target_device)
        type_logits, click_logits, key_logits = model(
            bc._batch(torch, train.frames[index], target_device)
        )
        types = types_all[idx]
        loss = cross_entropy(type_logits, types)
        is_click = types == int(ActionType.CLICK)
        if is_click.any():
            log_probs = torch.log_softmax(click_logits[is_click], dim=1)
            loss = loss - (labels_all[idx][is_click] * log_probs).sum(dim=1).mean()
        is_key = types == int(ActionType.KEY)
        if is_key.any():
            loss = loss + cross_entropy(key_logits[is_key], keys_all[idx][is_key])
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        optimizer.step()
        if step % eval_every and step != max_steps:
            continue
        metrics = bc.step_metrics(
            validation, *bc.predict(torch, model, validation.frames, target_device), targets
        )
        elapsed = time.perf_counter() - started
        curve.append({"step": step, "loss": float(loss.item()), "seconds": elapsed, **metrics})
        print(f"step {step} validation {metrics['step_accuracy']:.4f} {elapsed:.0f}s", flush=True)
        since_best = evaluations_since_best([row["step_accuracy"] for row in curve])
        if since_best == 0:
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
        if since_best >= patience:
            stop_reason = "no_validation_improvement"
            break
    model.load_state_dict(best_state)
    best = max(curve, key=lambda row: (row["step_accuracy"], -row["step"]))
    return model, {
        "train_seconds": time.perf_counter() - started,
        "steps": curve[-1]["step"],
        "stop_reason": stop_reason,
        "final_loss": curve[-1]["loss"],
        "best_validation_step": best["step"],
        "best_validation_step_accuracy": best["step_accuracy"],
        "validation_curve": curve,
        "parameters": int(sum(p.numel() for p in model.parameters())),
        "device": str(target_device),
    }


# -- Commands ----------------------------------------------------------------------------------


def load_split(split: str, processes: int) -> dict[str, bc.Demos]:
    return {
        part: bc.cached_demos(f"{split}-{part}", seeds, processes=processes)
        for part, seeds in bc.split_seeds(split).items()
    }


def check_demos(split: str, demos: dict[str, bc.Demos], digests: dict[str, str]) -> None:
    """The cache is keyed by producer and seeds, so check that its bytes are the gated ones."""
    for part, value in demos.items():
        if demos_digest(value) != digests[f"{split}-{part}"]:
            raise ExperimentError(f"{split} {part} demonstrations differ from the gated ones")


def host(torch: Any) -> dict[str, Any]:
    return {
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "numpy": np.__version__,
        "torch": torch.__version__,
        "device": str(bc.device(torch)),
    }


def copy_gate(torch: Any, pool: bc.Demos) -> dict[str, Any]:
    """From scratch, the key loss alone must fit one training episode's key frames."""
    demo = bc.subset(pool, [bc.CONFIG.gate_single_demo_seed])
    is_key = demo.action_type == ActionType.KEY
    dev = bc.device(torch)
    torch.manual_seed(0)
    model = bc.build_model(torch).to(dev)
    curve = probe._overfit(
        torch,
        dev,
        model,
        bc._batch(torch, demo.frames[is_key], dev),
        torch.from_numpy(demo.key[is_key]).to(dev),
        model.parameters(),
        CONFIG.gate_copy_steps,
    )
    return {
        "key_frames": int(is_key.sum()),
        "steps": CONFIG.gate_copy_steps,
        "train_key_accuracy": curve[-1]["train_key_accuracy"],
        "min_accuracy": CONFIG.gate_copy_min_accuracy,
        "curve": curve,
        "passed": curve[-1]["train_key_accuracy"] >= CONFIG.gate_copy_min_accuracy,
    }


def command_gates(output_dir: Path, processes: int) -> None:
    # Checked first, so a repeated command cannot fail after an hour of work. A stored refusal also
    # stops it: trying failed gates again needs another output directory, which keeps both records.
    for path in (output_dir / "gates.json", output_dir / "gates-refused.json"):
        if path.exists():
            raise ExperimentError(f"{path} is already stored")
    source = source_state()
    if not source["worktree_clean"]:
        raise ExperimentError("tracked files are modified")
    torch = bc._torch()
    started = time.perf_counter()
    targets = bc.cell_targets(bc.layout())
    digests: dict[str, str] = {}
    tests: dict[str, tuple[bc.Demos, tuple[int, ...]]] = {}
    data: dict[str, Any] = {}
    standard_pool: bc.Demos | None = None
    for split in bc.SPLITS:
        demos = load_split(split, processes)
        seeds = bc.split_seeds(split)
        digests |= {f"{split}-{part}": demos_digest(value) for part, value in demos.items()}
        tests[split] = (demos["test"], seeds["test"])
        data[split] = {
            **{f"{part}_seeds": list(value) for part, value in seeds.items()},
            **{f"{part}_frames": len(value) for part, value in demos.items()},
            "name_overlap": bc.name_overlap(split),
        }
        if split == "standard":
            # Every version 2 gate and the copy gate use only the first frames of this pool.
            standard_pool = bc.subset(demos["train"], seeds["train"][:8])
        del demos
    assert standard_pool is not None
    identity = data_identity(digests, processes=processes)
    print(f"data identity passed: {identity['passed']}", flush=True)
    copied = copy_gate(torch, standard_pool)
    print(f"copy gate passed: {copied['passed']}", flush=True)
    gates = bc.run_gates(torch, standard_pool, tests, targets)
    print(f"v2 gates passed: {gates['all_passed']}", flush=True)
    passed = bool(identity["passed"] and copied["passed"] and gates["all_passed"])
    # Baselines score test frames, so a refused experiment has none.
    split_baselines: dict[str, Any] = {}
    for split in bc.SPLITS if passed else ():
        demos = load_split(split, processes)
        check_demos(split, demos, digests)
        split_baselines[split] = bc.baselines(
            demos["train"], demos["test"], bc.split_seeds(split)["test"], targets
        )
        del demos
    record = {
        "schema_version": SCHEMA_VERSION,
        **source,
        "recorded_at": datetime.now(UTC).isoformat(),
        "command": " ".join(["scripts/run_bc_experiment_v3.py", *sys.argv[1:]]),
        "host": host(torch),
        "config": {"v2": asdict(bc.CONFIG), "v3": asdict(CONFIG)},
        "data": data,
        "held_out_names": sorted(bc.held_out_names()),
        "data_identity": identity,
        "copy": copied,
        "v2_gates": gates,
        "baselines": split_baselines,
        "all_passed": passed,
        "total_seconds": time.perf_counter() - started,
    }
    write_new(output_dir / ("gates.json" if passed else "gates-refused.json"), record)
    if not passed:
        raise ExperimentError("a sanity gate failed; training does not start")


def passed_gates(output_dir: Path, source: dict[str, Any]) -> dict[str, Any]:
    path = output_dir / "gates.json"
    if not path.is_file():
        raise ExperimentError("run the gates first")
    gates: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if not gates["all_passed"]:
        raise ExperimentError("the stored gates did not pass")
    if not (source["worktree_clean"] and gates["worktree_clean"]):
        raise ExperimentError("tracked files are modified")
    if source["git_revision"] != gates["git_revision"]:
        raise ExperimentError("the gates ran at another source revision")
    return gates


def command_train(output_dir: Path, split: str, training_seed: int, processes: int) -> None:
    torch = bc._torch()
    source = source_state()
    gates = passed_gates(output_dir, source)
    name = run_name(split, training_seed)
    record_path = output_dir / "runs" / f"{name}.json"
    predictions = output_dir / "predictions" / f"{name}.json"
    weights = CACHE_DIR / "weights" / source["git_revision"][:12] / f"{name}.pt"
    checkpoint = weights.with_suffix(".json")
    # Checked before training, so a leftover file cannot fail the run after hours of work.
    for path in (record_path, predictions):
        if path.exists():
            raise ExperimentError(f"{path} is already stored")
    resumed = checkpoint.exists()
    if weights.exists() and not resumed:
        raise ExperimentError(f"{weights} is already stored")
    started = time.perf_counter()
    targets = bc.cell_targets(bc.layout())
    seeds = bc.split_seeds(split)
    demos = load_split(split, processes)
    check_demos(split, demos, gates["data_identity"]["v3_demo_sha256"])
    dev = bc.device(torch)
    if resumed:
        # Training finished but its evaluation did not. Only the same experiment may pick it up.
        stored = json.loads(checkpoint.read_text(encoding="utf-8"))
        if stored["output_dir"] != str(output_dir.resolve()):
            raise ExperimentError(f"{weights} belongs to {stored['output_dir']}")
        if hashlib.sha256(weights.read_bytes()).hexdigest() != stored["weights"]["sha256"]:
            raise ExperimentError(f"{weights} differs from its recorded SHA-256")
        print(f"finishing {name} from its stored weights", flush=True)
        model = bc.build_model(torch).to(dev)
        model.load_state_dict(torch.load(weights, map_location=dev, weights_only=True))
    else:
        print(f"training {name} frames={len(demos['train'])}", flush=True)
        model, training = train_model(
            torch,
            demos["train"],
            demos["validation"],
            targets,
            training_seed=training_seed,
            max_steps=CONFIG.max_steps,
            patience=CONFIG.patience_evaluations,
        )
        weights.parent.mkdir(parents=True, exist_ok=True)
        with weights.open("xb") as file:
            torch.save({k: v.detach().cpu() for k, v in model.state_dict().items()}, file)
        weight_bytes = weights.read_bytes()
        stored = {
            "output_dir": str(output_dir.resolve()),
            "training": training,
            "weights": {
                "path": weights.as_posix(),
                "bytes": len(weight_bytes),
                "sha256": hashlib.sha256(weight_bytes).hexdigest(),
            },
        }
        write_new(checkpoint, stored)
    test = demos["test"]
    predicted = bc.predict(torch, model, test.frames, dev)
    context = diagnosis.key_context(demos["train"], test, targets)
    first_wrong = diagnosis.first_wrong_actions(torch, model, dev, test, targets)
    record = {
        "schema_version": SCHEMA_VERSION,
        **source,
        "name": name,
        "split": split,
        "demo_episodes": CONFIG.demo_count,
        "demo_frames": len(demos["train"]),
        "training_seed": training_seed,
        "host": host(torch),
        **stored["training"],
        "weights": stored["weights"],
        "evaluated_from_stored_weights": resumed,
        "predictions": predictions.name,
        "teacher_forced": bc.step_metrics(test, *predicted, targets),
        "keys": diagnosis.key_breakdown(test, context, predicted[2]),
        "closed_loop": bc.closed_loop(bc.model_policy(torch, model, dev), seeds["test"]),
        "first_wrong_action": diagnosis.summarize_first_wrong(first_wrong),
        "first_wrong_action_per_episode": first_wrong,
        "recorded_at": datetime.now(UTC).isoformat(),
        "total_seconds": time.perf_counter() - started,
    }
    # Written only once everything has been computed, so a failed evaluation can be repeated.
    write_new(
        predictions,
        {
            "run": name,
            "action_type": predicted[0].tolist(),
            "cell": predicted[1].tolist(),
            "key": predicted[2].tolist(),
        },
        compact=True,
    )
    write_new(record_path, record)
    loop = record["closed_loop"]
    print(f"stored {name}: success {loop['successes']}/{loop['episodes']}", flush=True)


def assemble(output_dir: Path) -> dict[str, Any]:
    gates = json.loads((output_dir / "gates.json").read_text(encoding="utf-8"))
    runs = []
    for split in bc.SPLITS:
        for training_seed in CONFIG.training_seeds:
            name = run_name(split, training_seed)
            path = output_dir / "runs" / f"{name}.json"
            if not path.is_file():
                raise ExperimentError(f"missing run {name}")
            record = json.loads(path.read_text(encoding="utf-8"))
            expected = {
                "schema_version": SCHEMA_VERSION,
                "name": name,
                "split": split,
                "training_seed": training_seed,
                "demo_episodes": CONFIG.demo_count,
            }
            if any(record.get(key) != value for key, value in expected.items()):
                raise ExperimentError(f"{path} does not hold the run {name}")
            runs.append(record)
    if not gates["all_passed"]:
        raise ExperimentError("the stored gates did not pass")
    if {r["git_revision"] for r in runs} != {gates["git_revision"]}:
        raise ExperimentError("the runs and gates come from different source revisions")
    if not all(r["worktree_clean"] for r in (gates, *runs)):
        raise ExperimentError("a stored record came from modified source")
    return {
        "schema_version": SCHEMA_VERSION,
        "git_revision": gates["git_revision"],
        "gates": gates,
        "runs": runs,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    parser.add_argument("--processes", type=int, default=4)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("gates")
    train = commands.add_parser("train")
    train.add_argument("--split", choices=bc.SPLITS, required=True)
    train.add_argument("--training-seed", type=int, choices=CONFIG.training_seeds, required=True)
    commands.add_parser("assemble")
    args = parser.parse_args(argv)
    if args.command == "gates":
        command_gates(args.output_dir, args.processes)
    elif args.command == "train":
        command_train(args.output_dir, args.split, args.training_seed, args.processes)
    else:
        write_new(args.output_dir / "results.json", assemble(args.output_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
