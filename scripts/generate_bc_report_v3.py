#!/usr/bin/env python3
"""Render the behaviour-cloning v3 report from stored results, without re-running anything.

Reads the v3 ``results.json`` written by ``scripts/run_bc_experiment_v3.py assemble``, and the
stored v2 results and diagnosis for the comparison. Writes ``REPORT.md`` beside the v3 file. Every
number comes from those files, and the text states no conclusion that is not computed from them.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import generate_bc_report_v2 as v2_report

SCHEMA_VERSION = "pixelgym-bc-experiment-v3"
DEFAULT_INPUT = Path("artifacts/bc-experiment-v3/results.json")
V2_RESULTS = REPO_ROOT / "artifacts/bc-experiment-v2/results.json"
V2_DIAGNOSIS = REPO_ROOT / "artifacts/bc-diagnosis-v1/diagnosis.json"
_pct, _yes = v2_report._pct, v2_report._yes
KEY_FIELDS = ("company_name", "contact_email", "contact_phone", "tax_id", "country")


def v2_name(run: dict[str, Any]) -> str:
    return f"{run['split']}-n{run['demo_episodes']}-seed{run['training_seed']}-steps6000"


def _agreement(row: dict[str, Any]) -> str:
    correct, frames = row["policy_correct"], row["frames"]
    return f"{correct}/{frames} ({_pct(correct / frames)})"


def _card_only(row: dict[str, Any]) -> str:
    """Keys the policy gets right among those the card-blind guess gets wrong."""
    return _agreement(
        {
            "policy_correct": row["policy_only"],
            "frames": row["frames"] - row["baseline_correct"],
        }
    )


def _gates(gates: dict[str, Any]) -> list[str]:
    identity, copied, v2 = gates["data_identity"], gates["copy"], gates["v2_gates"]
    overfit, single = v2["overfit_30_click_frames"], v2["single_demo_closed_loop"]
    matching = sum(
        identity["v2_demo_sha256"][name] == value
        for name, value in identity["v3_demo_sha256"].items()
    )
    lines = [
        "## Sanity gates",
        "",
        "| Gate | Result | Passed |",
        "| --- | --- | --- |",
        (
            f"| Demonstrations regenerated from the v2 revision `{identity['v2_revision'][:7]}` | "
            f"{matching}/{len(identity['v3_demo_sha256'])} parts have the same SHA-256; seed lists "
            f"equal: {_yes(identity['seeds_equal'])} | {_yes(identity['passed'])} |"
        ),
        (
            f"| Key loss alone fits one episode's {copied['key_frames']} key frames "
            f"({copied['steps']} steps) | {_pct(copied['train_key_accuracy'])} key accuracy; "
            f"at least {_pct(copied['min_accuracy'])} needed | {_yes(copied['passed'])} |"
        ),
        (
            f"| Overfit {overfit['frames']} training click frames | "
            f"{overfit['click_targets_correct']}/{overfit['frames']} correct; at least "
            f"{overfit['min_correct']} needed | {_yes(overfit['passed'])} |"
        ),
        (
            f"| One demonstration, replayed closed-loop on its own seed | success: "
            f"{_yes(single['closed_loop']['success'])} | {_yes(single['passed'])} |"
        ),
    ]
    for split, lookup in v2["lookup_table_test_seeds"].items():
        lines.append(
            f"| Lookup table on the `{split}` test seeds | "
            f"{lookup['successes']}/{lookup['episodes']} episodes; "
            f"{lookup['conflicting_frames']} conflicting frames | {_yes(lookup['passed'])} |"
        )
    return [*lines, ""]


def _training(runs: list[dict[str, Any]]) -> list[str]:
    reasons = {
        "no_validation_improvement": "no improvement for the full patience",
        "max_steps": "step limit",
    }
    lines = [
        "## Training",
        "",
        (
            "| Run | Steps | Why it stopped | Selected step | Validation step accuracy | Time | "
            "Weights SHA-256 |"
        ),
        "| --- | ---: | --- | ---: | ---: | ---: | --- |",
    ]
    for run in runs:
        lines.append(
            f"| `{run['name']}` | {run['steps']} | {reasons[run['stop_reason']]} | "
            f"{run['best_validation_step']} | {_pct(run['best_validation_step_accuracy'])} | "
            f"{run['train_seconds'] / 3600:.1f} h | `{run['weights']['sha256'][:16]}…` |"
        )
    return [*lines, ""]


def _comparison(
    runs: list[dict[str, Any]],
    v2_runs: dict[str, Any],
    diagnosis: dict[str, Any],
    baselines: dict[str, Any],
) -> list[str]:
    lines = ["## Test results against version 2", ""]
    lines.append(
        "Accuracy is on the oracle's own test frames. Successes and fields are from 50 closed-loop "
        "test episodes per run. Every run uses 256 demonstrations. The card-blind baseline uses "
        "privileged form state and never the request card."
    )
    for split in dict.fromkeys(run["split"] for run in runs):
        lines += [
            "",
            f"### Split `{split}`",
            "",
            "| Policy | "
            + " | ".join(label for _, label in v2_report.METRICS)
            + " | Successes | Fields |",
            "| --- | " + "---: | " * (len(v2_report.METRICS) + 2),
        ]
        chosen = [run for run in runs if run["split"] == split]
        for run in chosen:
            seed = run["training_seed"]
            old = v2_runs[v2_name(run)]
            lines.append(v2_report._metric_row(f"v2, training seed {seed}", old).rstrip())
            lines.append(v2_report._metric_row(f"v3, training seed {seed}", run))
        for name in v2_report.BASELINES:
            label = f"Baseline: {name.replace('_', ' ')}"
            lines.append(v2_report._metric_row(label, baselines[split][name]))
        lines += [
            "",
            (
                "Key frames split by whether the correct key is the card-blind guess. The guess is "
                "one simple rule, so a key it misses can sometimes be worked out without the card. "
                "For example, the e-mail address follows from the company name:"
            ),
            "",
            "| Policy | Correct key is not the guess | Correct key is the guess |",
            "| --- | ---: | ---: |",
        ]
        for run in chosen:
            for version, record in (("v2", diagnosis[v2_name(run)]), ("v3", run)):
                groups = record["keys"]["by_baseline_guess"]
                lines.append(
                    f"| {version}, training seed {run['training_seed']} | "
                    f"{_agreement(groups['correct_key_is_not_baseline_guess'])} | "
                    f"{_agreement(groups['correct_key_is_baseline_guess'])} |"
                )
        lines += [
            "",
            (
                "The keys whose correct value is not the guess, by field. Phone and tax-ID "
                "characters are random after a fixed prefix, so only the card shows them:"
            ),
            "",
            "| Policy | " + " | ".join(f"`{field}`" for field in KEY_FIELDS) + " |",
            "| --- | " + "---: | " * len(KEY_FIELDS),
        ]
        for run in chosen:
            for version, record in (("v2", diagnosis[v2_name(run)]), ("v3", run)):
                fields = record["keys"]["by_field"]
                lines.append(
                    f"| {version}, training seed {run['training_seed']} | "
                    + " | ".join(_card_only(fields[field]) for field in KEY_FIELDS)
                    + " |"
                )
    return [*lines, ""]


def _first_wrong(runs: list[dict[str, Any]]) -> list[str]:
    lines = [
        "## First wrong action",
        "",
        "Compared with the oracle, over each run's closed-loop test episodes. Steps count from 0.",
        "",
        "| Run | Episodes with a wrong action | Kind | Field, for keys | Median step (range) |",
        "| --- | ---: | --- | --- | ---: |",
    ]
    for run in runs:
        row = run["first_wrong_action"]
        kinds, fields = (
            ", ".join(f"{name} {count}" for name, count in sorted(row[key].items())) or "—"
            for key in ("by_kind", "by_field_for_keys")
        )
        steps = (
            f"{row['step_median']} ({row['step_min']}–{row['step_max']})"
            if row["with_wrong_action"]
            else "—"
        )
        lines.append(
            f"| `{run['name']}` | {row['with_wrong_action']}/{row['episodes']} | {kinds} | "
            f"{fields} | {steps} |"
        )
    return [*lines, ""]


def _curves(runs: list[dict[str, Any]], v2_runs: dict[str, Any]) -> list[str]:
    old = [
        {row["step"]: row["step_accuracy"] for row in v2_runs[v2_name(run)]["validation_curve"]}
        for run in runs
    ]
    new = [{row["step"]: row["step_accuracy"] for row in run["validation_curve"]} for run in runs]
    equal = sum(
        b.get(step) == value for a, b in zip(old, new, strict=True) for step, value in a.items()
    )
    lines = [
        "## Validation curves over version 2's steps",
        "",
        (
            "Validation step accuracy as v2 / v3. The two train identically up to the point where "
            "v2 stopped, but this hardware is not guaranteed to reproduce training bit for bit. "
            f"This check is reported, not gated. {equal} of {sum(map(len, old))} accuracies are "
            "exactly equal."
        ),
        "",
        "| Step | " + " | ".join(f"`{run['name']}`" for run in runs) + " |",
        "| ---: | " + "---: | " * len(runs),
    ]
    for step in old[0]:
        cells = [f"{_pct(a[step])} / {_pct(b.get(step))}" for a, b in zip(old, new, strict=True)]
        lines.append(f"| {step} | " + " | ".join(cells) + " |")
    return [*lines, ""]


def render(results: dict[str, Any], v2: dict[str, Any], diagnosis: dict[str, Any]) -> str:
    if results.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"expected {SCHEMA_VERSION}, got {results.get('schema_version')!r}")
    runs, gates = results["runs"], results["gates"]
    v2_runs = {run["name"]: run for run in v2["runs"]}
    config, host = gates["config"]["v3"], gates["host"]
    capped = sum(run["stop_reason"] == "max_steps" for run in runs)
    seconds = gates["total_seconds"] + sum(run["total_seconds"] for run in runs)
    lines = [
        "# Behaviour cloning v3: train until validation accuracy stops improving",
        "",
        (
            f"Generated from stored results `results.json`, recorded at revision "
            f"`{results['git_revision']}` between `{gates['recorded_at']}` and "
            f"`{max(run['recorded_at'] for run in runs)}` by `scripts/run_bc_experiment_v3.py`. "
            "The design is in [the proposal](../../docs/bc-v3-proposal.md)."
        ),
        "",
        (
            "The only change from version 2 is how long each run trains. Version 2 stopped at "
            f"6,000 steps. Version 3 stops after {config['patience_evaluations']} "
            f"validation evaluations without improvement, or at {config['max_steps']:,} steps."
        ),
        "",
        (
            f"Host: {host['system']} {host['release']} ({host['machine']}); Python "
            f"{host['python']}, NumPy {host['numpy']}, torch {host['torch']}; "
            f"device `{host['device']}`. Total time {seconds / 3600:.1f} h."
        ),
        "",
        *_gates(gates),
        *_training(runs),
        *_comparison(runs, v2_runs, diagnosis["runs"], gates["baselines"]),
        *_first_wrong(runs),
        *_curves(runs, v2_runs),
        "## Limits",
        "",
        (
            "- This is a comparison with version 2, not a fresh confirmation. The same test seeds "
            "were scored in version 2 and informed the decision to train longer."
        ),
        (
            f"- {capped} of {len(runs)} runs reached the step limit. A run that stopped early met "
            "the stopping rule, which does not show that more training could never help."
        ),
        (
            f"- Each split has {len({run['training_seed'] for run in runs})} training seeds, on "
            "one host."
        ),
        (
            "- Validation decides when to stop and which step to keep. In the `name_holdout` split "
            "it holds no held-out names, so it does not measure accuracy on new names. In the "
            "`standard` split every test name also occurs in training."
        ),
        (
            "- The policy sees one grayscale frame per step, has no memory, and is trained only on "
            "the oracle's own states."
        ),
        (
            "- Weights are not checked in; [the evidence note](README.md) describes the private "
            "copy. Per-frame test predictions are under `predictions/`, in "
            "the order of version 2's `test-frames-<split>.json`."
        ),
    ]
    return "\n".join(line.rstrip() for line in lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    results, v2, diagnosis = (
        json.loads(path.read_text(encoding="utf-8"))
        for path in (args.input, V2_RESULTS, V2_DIAGNOSIS)
    )
    output = args.output or args.input.with_name("REPORT.md")
    output.write_text(render(results, v2, diagnosis), encoding="utf-8")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
