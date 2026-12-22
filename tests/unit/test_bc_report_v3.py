"""The v3 report states only what the stored v3, v2 and diagnosis files hold."""

import copy
import json

import pytest

from scripts import generate_bc_report_v3 as report


@pytest.fixture(scope="module")
def v2():
    return json.loads(report.V2_RESULTS.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def diagnosis():
    return json.loads(report.V2_DIAGNOSIS.read_text(encoding="utf-8"))


@pytest.fixture
def results(v2, diagnosis):
    """A v3 record shaped like the runner's, filled with version 2's stored values."""
    runs = []
    for run in copy.deepcopy(v2["runs"]):
        if run["demo_episodes"] != 256:
            continue
        old = diagnosis["runs"][run["name"]]
        runs.append(
            {
                **run,
                "name": run["name"].replace("steps6000", "converged"),
                "stop_reason": "no_validation_improvement",
                "keys": old["keys"],
                "first_wrong_action": old["first_wrong_action"],
                "recorded_at": f"2026-12-2{len(runs) + 2}T00:00:00+00:00",
                "total_seconds": 3600.0,
            }
        )
    digests = {f"{split}-{part}": "a" for split in v2["data"] for part in ("train", "test")}
    return {
        "schema_version": report.SCHEMA_VERSION,
        "git_revision": "f" * 40,
        "runs": runs,
        "gates": {
            "recorded_at": "2026-12-21T00:00:00+00:00",
            "total_seconds": 3600.0,
            "host": v2["host"],
            "config": {"v3": {"patience_evaluations": 6, "max_steps": 60_000}},
            "baselines": v2["baselines"],
            "v2_gates": v2["gates"],
            "copy": {
                "key_frames": 105,
                "steps": 1500,
                "train_key_accuracy": 1.0,
                "min_accuracy": 0.99,
                "passed": True,
            },
            "data_identity": {
                "v2_revision": v2["git_revision"],
                "seeds_equal": True,
                "v2_demo_sha256": digests,
                "v3_demo_sha256": dict(digests),
                "passed": True,
            },
        },
    }


def test_report_reads_every_section_from_the_stored_values(results, v2, diagnosis):
    run = results["runs"][0]
    run["closed_loop"] = dict(run["closed_loop"], successes=7)
    run["keys"] = copy.deepcopy(run["keys"])
    run["keys"]["by_baseline_guess"]["correct_key_is_not_baseline_guess"]["policy_correct"] = 475
    results["runs"][1]["stop_reason"] = "max_steps"
    text = report.render(results, v2, diagnosis)
    assert run["name"] == "standard-n256-seed0-converged"
    assert "| v2, training seed 0 | 99.5% | 83.8% | 56.0% | 57.7% | 0/50 | 0.96/7 |" in text
    assert "| v3, training seed 0 | 99.5% | 83.8% | 56.0% | 57.7% | 7/50 | 0.96/7 |" in text
    assert "| v2, training seed 0 | 148/950 (15.6%) | 2695/4125 (65.3%) |" in text
    assert "| v3, training seed 0 | 475/950 (50.0%) | 2695/4125 (65.3%) |" in text
    assert "| v2, training seed 0 | 59/89 (66.3%) | 37/89 (41.6%) | 29/335 (8.7%) |" in text
    assert "48 of 48 accuracies are exactly equal" in text
    assert "| 6000 | 59.3% / 59.3% |" in text
    assert "1 of 4 runs reached the step limit" in text
    assert "4/4 parts have the same SHA-256" in text
    assert "Total time 5.0 h." in text
    assert (
        "| `standard-n256-seed0-converged` | 50/50 | key 50 | company_name 50 | 2 (1–11) |" in text
    )


def test_a_run_with_no_wrong_action_and_a_short_curve_renders(results, v2, diagnosis):
    run = results["runs"][0]
    run["first_wrong_action"] = {
        **run["first_wrong_action"],
        "with_wrong_action": 0,
        "by_kind": {},
        "by_field_for_keys": {},
        "step_min": None,
        "step_median": None,
        "step_max": None,
    }
    run["validation_curve"] = run["validation_curve"][:7]
    text = report.render(results, v2, diagnosis)
    assert "| `standard-n256-seed0-converged` | 0/50 | — | — | — |" in text
    assert "| 6000 | 59.3% / — |" in text
    assert "43 of 48 accuracies are exactly equal" in text


def test_stored_report_matches_the_stored_results(v2, diagnosis):
    folder = report.REPO_ROOT / report.DEFAULT_INPUT.parent
    stored = json.loads((folder / "results.json").read_text(encoding="utf-8"))
    assert (folder / "REPORT.md").read_text(encoding="utf-8") == report.render(
        stored, v2, diagnosis
    )
    predictions = folder / "predictions"
    for run in stored["runs"]:
        assert run == json.loads(
            (folder / "runs" / f"{run['name']}.json").read_text(encoding="utf-8")
        )
        frames = json.loads((predictions / f"{run['name']}.json").read_text(encoding="utf-8"))[
            "key"
        ]
        assert len(frames) == run["teacher_forced"]["frames"]
    sums = (folder / "private-copy-SHA256SUMS").read_text(encoding="utf-8").splitlines()
    recorded = {line.split("  ")[1]: line.split("  ")[0] for line in sums}
    for run in stored["runs"]:
        assert recorded[f"weights/{run['name']}.pt"] == run["weights"]["sha256"]


def test_another_schema_is_rejected(results, v2, diagnosis):
    with pytest.raises(ValueError, match="expected pixelgym-bc-experiment-v3"):
        report.render({**results, "schema_version": "pixelgym-bc-experiment-v2"}, v2, diagnosis)
