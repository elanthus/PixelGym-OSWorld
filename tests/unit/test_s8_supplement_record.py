"""The S8 supplement record is derived from stored inputs and records outcomes as observed."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from pixelgym.grounding.v5.contracts import content_digest
from pixelgym.platform.s7_qualification import seal as seal_qualification
from pixelgym.platform.s8_rehearsal import seal as seal_state
from scripts import build_s8_supplement_record as generator
from scripts.build_s8_supplement_record import S7_RUN, S8_RUN, Inputs, MissingInput

PUBLIC = Path(__file__).resolve().parents[2] / "artifacts/evidence-s8-supplement-20261123"
REVISION = "6" * 40
S7_SENDS = {"qualification": 3}
S8_SENDS = {"B": 2, "qualification": 3, "smoke": 3}
PROFILE = b"(version 1)\n(deny default)\n"
PROFILE_DIGEST = "sha256:" + hashlib.sha256(PROFILE).hexdigest()
EXHAUSTED = "the deployment attempt cap for this exact version is already exhausted"


def _write(path: Path, value: Any) -> Any:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, bytes):
        path.write_bytes(value)
    elif isinstance(value, str):
        path.write_text(value)
    else:
        path.write_text(json.dumps(value, sort_keys=True))
    return value


def _ledger(path: Path, counts: dict[str, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE sends (phase TEXT, request_key TEXT)")
        for phase, count in counts.items():
            db.executemany(
                "INSERT INTO sends VALUES (?, ?)", [(phase, f"{phase}-{i}") for i in range(count)]
            )
        db.commit()


def _refusal(message: str = EXHAUSTED) -> dict[str, Any]:
    return {
        "selected_candidate_is_b": True,
        "refusal": {"error_class": "StatefulLoadError", "message": message},
        "audit": {"event_type": "deployment.rollback_failed", "candidate_id": "candidate-b"},
        "pointer_preserved": True,
        "b_attempts_before": 2,
        "b_attempts_after": 2,
        "smoke_sends_consumed_by_refusal": 1,
    }


def _lifecycle(state: Path, refusal: dict[str, Any], sends: dict[str, int]) -> dict[str, Any]:
    return _write(
        state / "lifecycle.json",
        {
            "scenario": generator.SCENARIO,
            "fake_sends": sends,
            "milestone_verdict": None,
            "caller_kinds": ["loopback-listener:127.0.0.1:1"],
            "actor_verification_source": "legacy_unverified",
            "os_sandbox_required": True,
            "worker_proofs": [
                {
                    "event": "deploy B",
                    "deployment_id": "deployment-b",
                    "mechanism": "fixture",
                    "os_sandbox_applied": True,
                    "profile_retained": True,
                    "profile_sha256": PROFILE_DIGEST,
                }
            ],
            "version_attempts": {"A": 0, "B": 2},
            "elapsed_seconds": 2.0,
            "steps": [
                {
                    "step": 3,
                    "name": "approve_and_deploy_a",
                    "elapsed_seconds": 1.0,
                    "fake_sends_after": sends,
                    "observations": {
                        "rollback_target_before_request": {
                            "candidate_id": "candidate-b",
                            "is_b": True,
                        }
                    },
                },
                {
                    "step": 4,
                    "name": "rollback_selects_exhausted_b",
                    "elapsed_seconds": 1.0,
                    "fake_sends_after": sends,
                    "observations": {"rollback_toward_exhausted_B": refusal},
                },
            ],
            "activation_performed": True,
            "publication_performed": False,
            "real_provider_requests": 0,
        },
    )


def _write_s8_outputs(inputs: Inputs, lifecycle: dict[str, Any], sends: dict[str, int]) -> None:
    state, logs = inputs.s8_run / "state", inputs.s8_run / "review/command-logs"
    verification = json.loads((state / "verification.json").read_text())
    output = {
        "fake_sends": sends,
        "lifecycle_sha256": content_digest(lifecycle),
        "milestone_verdict": None,
        "qualification_seal_verified": True,
        "verification_sha256": content_digest(verification),
    }
    _write(logs / "run.stdout.json", output)
    _write(logs / "verify-command.log", f"command: tool verify\n{json.dumps(output)}\nexit=0\n")


DRILL_STEPS = {
    "local": [
        ("control-original-s8-blocked", "nonzero", 1),
        ("restore-s8", "zero", 0),
        ("s8-recovery-verify", "zero", 0),
        ("negative-absent-qualification", "nonzero", 1),
    ],
    "b2": [
        ("download-s8", "zero", 0),
        ("control-local-archives-blocked", "nonzero", 1),
        ("restore-s8", "zero", 0),
        ("s8-recovery-verify", "zero", 0),
        ("negative-absent-qualification", "nonzero", 1),
    ],
}


def _write_drill(inputs: Inputs, public: Path) -> None:
    """A drill whose restored digests match the current fixture state, plus its public copies."""
    q, state = inputs.s7_run / "qualification", inputs.s8_run / "state"
    s7_output = {
        "verification_sha256": content_digest(json.loads((q / "verification.json").read_text())),
        "seal_sha256": content_digest(json.loads((q / "seal.json").read_text())),
    }
    s8_output = {
        "verification_sha256": content_digest(
            json.loads((state / "verification.json").read_text())
        ),
        "lifecycle_sha256": content_digest(json.loads((state / "lifecycle.json").read_text())),
    }
    drill = inputs.drill
    for side, steps in DRILL_STEPS.items():
        root, logs = drill / f"drill-{side}", drill / f"drill-{side}/logs"
        rows = [
            {"name": n, "expected_exit": e, "exit_status": x, "sandboxed": not n.startswith("d")}
            for n, e, x in steps
        ]
        _write(logs / "steps.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
        _write(logs / "s7-bundle-verify.stdout", s7_output)
        _write(logs / "s8-recovery-verify.stdout", s8_output)
        _write(logs / "s8-report.stdout", b"# S8 report\n")
        _write(root / "s8/run/review/REPORT.md", b"# S8 report\n")
        _write(root / "s8/run/review/command-logs/verify.stdout.json", s8_output)
        _write(root / "sandbox-profile.sb", "(version 1)\n")
        _write(logs / "checkout-revision.txt", REVISION + "\n")
        for name in (
            "negative-absent-qualification",
            "negative-different-qualification",
            "observe-plain-verify-without-qualification",
        ):
            _write(logs / f"{name}.stderr", f"Traceback\nValueError: {name}\n")
    for key in ("s7", "s8"):
        for i in range(4):
            _write(drill / f"drill-b2/download/{key}/files/f{i}", b"x" * 25)
        _write(drill / f"drill-b2/download/{key}/manifest.json", b'{"files": []}')
    for tool in ("verify_s7_bundle.py", "drill.sh", "setup.sh"):
        _write(drill / "tools" / tool, f"# {tool}\n")
    _write(drill / "upload/tools/backup.sh", "# backup.sh as run\n")
    _write(drill / "upload/PLAN.md", "# plan\n")
    _write(drill / "upload-2/b2-logs/copy.log", "exit=0\n")
    _write(drill / "upload-2/backup.post-run-redaction-fix.sh", "# fixed\n")
    uploaded = [f for f in sorted((drill / "upload").rglob("*")) if f.is_file()]
    b2 = drill / "b2-logs"
    _write(b2 / "copy.log", "started_utc: t1\ncommand: rclone copy u bb:<bucket>/p\nexit=0\n")
    _write(b2 / "check.log", "started_utc: t2\ncommand: rclone check\nexit=0\n")
    _write(b2 / "check.stderr", f"0 differences found\n{len(uploaded)} matching files\n")
    _write(
        b2 / "object-lock.stdout",
        {
            "bucket": "a-private-bucket-name",
            "bucket_type": "allPrivate",
            "object_lock_enabled": True,
            "default_retention": {"mode": None, "period": None},
            "file_count": len(uploaded),
            "bytes": sum(f.stat().st_size for f in uploaded),
            "files": [
                {"name": f"p/{f.name}", "size": f.stat().st_size, "retention_mode": None}
                for f in uploaded
            ],
            "model_calls": 0,
            "mutations": 0,
        },
    )
    _write(b2 / "bucket-size.stdout", {"count": 23, "bytes": 2_999_999_999_000})
    _write(
        drill / "upload-2.console.log",
        "copy exit=0\n0 differences found\n2 matching files\ncheck exit=0\n"
        "bucket total 25 3000000000000 est USD/month at 6.95/TB: 20.85\n",
    )
    copies = {
        "local-steps.jsonl": drill / "drill-local/logs/steps.jsonl",
        "b2-steps.jsonl": drill / "drill-b2/logs/steps.jsonl",
        "verify_s7_bundle.py.txt": drill / "tools/verify_s7_bundle.py",
    }
    for name, source in copies.items():
        _write(public / generator.DRILL / name, source.read_bytes())
    _write_rerun(inputs, public, s7_output, s8_output)


ENV = "/usr/bin/env -i PATH=/usr/bin:/bin LANG=C.UTF-8 "
RERUN_STEPS = [
    ("download-s8", "zero", 0, "download.sh s8"),
    ("control-environment-seen-by-steps", "zero", 0, ENV + "/usr/bin/env"),
    ("control-network-blocked", "nonzero", 1, ENV + "python -c connect"),
    ("control-20261205-b2-restore-blocked", "nonzero", 1, ENV + "/bin/ls earlier"),
    ("restore-s8", "zero", 0, ENV + "python -c restore"),
    ("s8-recovery-verify", "zero", 0, ENV + "python -m scripts.s8_rehearsal verify"),
]
RERUN_PROFILE = (
    "(version 1)\n(allow default)\n(deny network*)\n"
    '(deny file-read* file-write* (subpath "/state/recovery/20261205"))\n'
)


def _write_rerun(
    inputs: Inputs, public: Path, s7_output: dict[str, Any], s8_output: dict[str, Any]
) -> None:
    """The 2026-12-12 rerun: one Backblaze side with the same outputs as the earlier drill."""
    rerun = inputs.rerun
    root, logs = rerun / "drill-b2", rerun / "drill-b2/logs"
    rows = [
        {
            "name": n,
            "expected_exit": e,
            "exit_status": x,
            "sandboxed": c.startswith(ENV),
            "command": c,
        }
        for n, e, x, c in RERUN_STEPS
    ]
    _write(logs / "steps.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
    _write(logs / "s7-bundle-verify.stdout", s7_output)
    _write(logs / "s8-recovery-verify.stdout", s8_output)
    _write(logs / "s8-report.stdout", b"# S8 report\n")
    _write(root / "s8/run/review/REPORT.md", b"# S8 report\n")
    _write(root / "s8/run/review/command-logs/verify.stdout.json", s8_output)
    _write(root / "sandbox-profile.sb", RERUN_PROFILE)
    _write(logs / "checkout-revision.txt", REVISION + "\n")
    _write(logs / "control-environment-seen-by-steps.stdout", "PATH=/usr/bin:/bin\nLANG=C.UTF-8\n")
    _write(logs / "control-network-blocked.stderr", "Traceback\nPermissionError: not permitted\n")
    for name in (
        "negative-absent-qualification",
        "negative-different-qualification",
        "observe-plain-verify-without-qualification",
    ):
        _write(logs / f"{name}.stderr", f"Traceback\nValueError: {name}\n")
    for key in ("s7", "s8"):
        for i in range(4):
            _write(root / f"download/{key}/files/f{i}", b"x" * 25)
        _write(root / f"download/{key}/manifest.json", b'{"files": []}')
    _write(rerun / "tools/verify_s7_bundle.py", "# verify_s7_bundle.py\n")
    for tool in ("drill.sh", "setup.sh", "b2-download.sh"):
        _write(rerun / "tools" / tool, f"# rerun {tool}\n")
    _write(rerun / "upload/tools/backup.sh", "# rerun backup.sh as run\n")
    _write(rerun / "upload-2/b2-logs/copy.log", "exit=0\n")
    uploaded = [f for f in sorted((rerun / "upload").rglob("*")) if f.is_file()]
    b2 = rerun / "b2-logs"
    _write(b2 / "copy.log", "started_utc: t1\ncommand: rclone copy u bb:<bucket>/p\nexit=0\n")
    _write(b2 / "check.log", "started_utc: t2\ncommand: rclone check\nexit=0\n")
    _write(b2 / "check.stderr", f"0 differences found\n{len(uploaded)} matching files\n")
    _write(
        b2 / "object-lock.stdout",
        {
            "bucket": "<bucket>",
            "bucket_type": "allPrivate",
            "object_lock_enabled": True,
            "default_retention": {"mode": None, "period": None},
            "file_count": len(uploaded),
            "bytes": sum(f.stat().st_size for f in uploaded),
            "files": [
                {"name": f"p/{f.name}", "size": f.stat().st_size, "retention_mode": None}
                for f in uploaded
            ],
            "model_calls": 0,
            "mutations": 0,
        },
    )
    _write(b2 / "bucket-size.stdout", {"count": 26, "bytes": 3_999_999_999_000})
    _write(
        rerun / "upload-2.console.log",
        "copy exit=0\n0 differences found\n1 matching files\ncheck exit=0\n"
        '{"count":27,"bytes":4000000000000,"sizeless":0,"fs":"bb:<bucket>"}\n',
    )
    _write(public / generator.RERUN / "b2-steps.jsonl", (logs / "steps.jsonl").read_bytes())


def build_tree(root: Path) -> tuple[Inputs, Path]:
    """A small synthetic copy of every private input the generator reads, plus a public folder."""
    inputs = Inputs(
        s7_run=root / "runs/s7",
        s8_run=root / "runs/s8",
        receipts=root / "receipts",
        archives=root / "archives",
        b2_logs=root / "runs/s8/review/b2-logs",
        drill=root / "recovery",
        rerun=root / "rerun",
    )
    public = root / "public"
    q, s7_logs = inputs.s7_run / "qualification", inputs.s7_run / "review/command-logs"
    _write(q / "source-binding.json", {"revision": REVISION, "files": {}})
    lock = _write(q / "runtime-lock.json", {"python": "3.12.0", "distributions": {"a": {}}})
    policy = {"campaign_cap": 9, "phase_caps": {"A": 2, "B": 2, "qualification": 3, "smoke": 3}}
    _write(q / "gate-policy.json", policy)
    plan = _write(
        q / "plan.json",
        {
            "run_id": S7_RUN,
            "qualification_approval": "Owner approved in chat a fixture qualification.",
            "gate_policy_sha256": content_digest(policy).removeprefix("sha256:"),
            "runtime_lock_sha256": content_digest(lock),
            "cumulative_accounting": {
                "records": [{"qualification_sends": 4}],
                "previous_qualification_sends": 4,
                "qualification_allowance": 7,
                "campaign_allowance": 13,
            },
        },
    )
    verification = _write(q / "verification.json", {"cumulative_qualification_sends": 7})
    _ledger(q / "send-budget.sqlite", S7_SENDS)
    packages = {}
    for role in ("A", "B"):
        package = _write(q / f"packages/{role}/package.json", {"policy_id": f"sha256:{role}"})
        report = _write(q / f"packages/{role}/gate-report.json", {"overall_passed": True})
        packages[role] = {
            "package_sha256": content_digest(package),
            "gate_report_sha256": content_digest(report),
        }
    seal = seal_qualification(q)
    s7_output = {
        "activation_performed": False,
        "fake_sends": S7_SENDS,
        "packages": packages,
        "publication_performed": False,
        "real_provider_requests": 0,
        "report_sha256": "sha256:" + "r" * 64,
        "verification_sha256": content_digest(verification),
    }
    _write(s7_logs / "qualify.stdout.json", s7_output)
    _write(
        s7_logs / "prepare-command.log",
        f"command: tool prepare --run {Path.home()}/private/run\nsource_head: {REVISION}\n"
        '{"fake_sends": 0}\nexit=0\n',
    )
    _write(s7_logs / "qualify-command.log", "command: tool qualify\nexit=0\n")
    _write(s7_logs / "qualify.stderr.log", "")
    verify_line = json.dumps({k: s7_output[k] for k in ("report_sha256", "verification_sha256")})
    _write(s7_logs / "verify-command.log", f"command: tool verify\n{verify_line}\nexit=0\n")
    _write(s7_logs / "report-command.log", "command: tool report\nexit=0\n")
    _write(inputs.s7_run / "review/REPORT.md", b"# S7 report\n")

    state, s8_logs = inputs.s8_run / "state", inputs.s8_run / "review/command-logs"
    approval = _write(
        state / "approval.json",
        {"activation_approved": True, "publication_approved": False, "approved_on": "a-date"},
    )
    _write(
        state / "plan.json",
        {
            "scenario": generator.SCENARIO,
            "expected_sends": {"A": 0, "B": 2, "smoke": 3},
            "evidence_label": "fixture-label",
            "source_revision": REVISION,
            "approval_sha256": content_digest(approval),
            "qualification_plan_sha256": content_digest(plan),
            "qualification_seal_sha256": content_digest(seal),
        },
    )
    _write(state / f"worker-profiles/{PROFILE_DIGEST.removeprefix('sha256:')}.sb", PROFILE)
    lifecycle = _lifecycle(state, _refusal(), S8_SENDS)
    _write(state / "verification.json", {"campaign_total": 8})
    _write(
        state / "acceptance-checks.json",
        {"checks": [{"name": "replay", "exit_status": 0, "elapsed_seconds": 0.1}]},
    )
    _ledger(state / "send-budget.sqlite", S8_SENDS)
    seal_state(state)
    _write_s8_outputs(inputs, lifecycle, S8_SENDS)
    _write(s8_logs / "prepare-command.log", "command: tool prepare\nexit=0\n")
    _write(s8_logs / "prepare.stderr.log", "")
    _write(s8_logs / "run-command.log", "command: tool run\nexit=0\n")
    _write(s8_logs / "report-command.log", "command: tool report\nexit=0\n")
    _write(inputs.s8_run / "review/REPORT.md", b"# S8 report\n")

    manifest = b'{"files": []}'
    files = []
    for run in (S7_RUN, S8_RUN):
        _write(
            inputs.receipts / f"{run}-local.json",
            {
                "bytes": 100,
                "file_count": 4,
                "manifest_digest": content_digest(json.loads(manifest)),
            },
        )
        _write(inputs.archives / run / "manifest.json", manifest)
        files += [{"name": f"{run}/f{i}", "size": 25, "retention_mode": None} for i in range(4)]
        files.append(
            {"name": f"{run}/manifest.json", "size": len(manifest), "retention_mode": None}
        )
        logs = inputs.b2_logs
        _write(logs / f"{run}-copy.log", "started_utc: t0\ncommand: rclone copy x\nexit=0\n")
        _write(logs / f"{run}-check.stderr.log", "0 differences found\n5 matching files\n")
        _write(logs / f"{run}-check.exit", f"{run} check exit=0\n")
    _write(
        inputs.b2_logs / "object-lock.json",
        {
            "bucket": "a-private-bucket-name",
            "bucket_type": "allPrivate",
            "object_lock_enabled": True,
            "default_retention": {"mode": None, "period": None},
            "file_count": len(files),
            "bytes": sum(f["size"] for f in files),
            "files": files,
            "model_calls": 0,
            "mutations": 0,
        },
    )
    _write(inputs.b2_logs / "bucket-size.json", {"count": 20, "bytes": 2_000_000_000_000})
    _write(
        public / "operator-statements.json",
        {
            "schema_version": generator.STATEMENTS_SCHEMA,
            "owner_decisions": [{"id": 1, "decision": "x", "recorded_as": "chat"}],
            "operator_observations": {
                "backblaze_storage": {"storage_rate_usd_per_tb_month": 6.95},
                "backblaze_storage_20261205": {"storage_rate_usd_per_tb_month": 6.95},
                "backblaze_storage_20261212": {"storage_rate_usd_per_tb_month": 6.95},
            },
        },
    )
    _write_drill(inputs, public)
    return inputs, public


def _build(inputs: Inputs, public: Path) -> dict[str, Any]:
    return generator.build(inputs, public / "operator-statements.json")


def _argv(inputs: Inputs, public: Path, *extra: str) -> list[str]:
    argv = ["--statements", str(public / "operator-statements.json")]
    argv += ["--output", str(public / "record.json"), *extra]
    for name in Inputs.__dataclass_fields__:
        argv += [f"--{name.replace('_', '-')}", str(getattr(inputs, name))]
    return argv


def test_counts_digests_and_rollback_observations_are_derived(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)

    record = _build(inputs, public)
    derived = record["derived"]

    assert record["schema_version"] == generator.SCHEMA and record["milestone_verdict"] is None
    qualified, supplement = derived["qualification"], derived["supplement"]
    assert qualified["run_id"] == S7_RUN and supplement["run_id"] == S8_RUN
    assert qualified["ledger_sends"] == S7_SENDS and supplement["ledger_sends"] == S8_SENDS
    assert qualified["qualification_approval"].startswith("Owner approved in chat")
    assert supplement["scenario"] == generator.SCENARIO
    assert supplement["campaign_total"] == 8 and supplement["approval"]["actor"] == "withheld"
    assert supplement["rollback_target_before_request"] == {
        "candidate_id": "candidate-b",
        "is_b": True,
    }
    assert supplement["rollback_toward_exhausted_B"]["refusal"]["message"] == EXHAUSTED
    assert supplement["worker_proofs"][0]["stored_profile_matches_digest"] is True
    prefixes = derived["retention"]["backblaze_prefixes"]
    assert prefixes[S7_RUN]["count_reconciliation"]["observed_equals_expected"] is True
    assert prefixes[S8_RUN]["matching_files"] == 5 and prefixes[S8_RUN]["check_exit_status"] == 0
    assert derived["retention"]["object_lock_observation"]["observed_equals_both_prefixes"] is True
    assert derived["storage_estimate"]["estimated_monthly_charge_usd"] == 13.9
    rendered = generator.encode(record)
    assert "a-private-bucket-name" not in rendered and str(Path.home()) not in rendered


def test_a_refusal_with_another_cause_is_recorded_not_refused(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)
    state = inputs.s8_run / "state"
    other = {**_refusal("worker failed to start"), "selected_candidate_is_b": False}
    _write_s8_outputs(inputs, _lifecycle(state, other, S8_SENDS), S8_SENDS)
    seal_state(state)
    _write_drill(inputs, public)

    supplement = _build(inputs, public)["derived"]["supplement"]

    assert (
        supplement["rollback_toward_exhausted_B"]["refusal"]["message"] == "worker failed to start"
    )
    assert supplement["rollback_toward_exhausted_B"]["selected_candidate_is_b"] is False


def test_send_counts_that_differ_from_the_plan_are_recorded_not_refused(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)
    state = inputs.s8_run / "state"
    sends = {"B": 2, "qualification": 3, "smoke": 4}
    (state / "send-budget.sqlite").unlink()
    _ledger(state / "send-budget.sqlite", sends)
    _write_s8_outputs(inputs, _lifecycle(state, _refusal(), sends), sends)
    seal_state(state)
    _write_drill(inputs, public)

    supplement = _build(inputs, public)["derived"]["supplement"]

    assert supplement["ledger_sends"] == sends
    assert supplement["plan_expected_sends"] == {"A": 0, "B": 2, "smoke": 3}


def test_an_incomplete_upload_is_recorded_as_not_reconciling(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)
    observed = json.loads((inputs.b2_logs / "object-lock.json").read_text())
    observed["files"] = [f for f in observed["files"] if f["name"] != f"{S8_RUN}/f0"]
    _write(inputs.b2_logs / "object-lock.json", observed)

    retention = _build(inputs, public)["derived"]["retention"]

    assert (
        retention["backblaze_prefixes"][S8_RUN]["count_reconciliation"]["observed_equals_expected"]
        is False
    )
    assert (
        retention["backblaze_prefixes"][S7_RUN]["count_reconciliation"]["observed_equals_expected"]
        is True
    )


def test_a_profile_altered_after_sealing_is_refused(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)
    profile = inputs.s8_run / f"state/worker-profiles/{PROFILE_DIGEST.removeprefix('sha256:')}.sb"
    profile.write_bytes(b"(version 1)\n(allow default)\n")

    with pytest.raises(ValueError, match="S8 state differs from its seal"):
        _build(inputs, public)


def test_a_sealed_profile_that_differs_from_its_proof_is_recorded_as_not_matching(
    tmp_path: Path,
) -> None:
    inputs, public = build_tree(tmp_path)
    state = inputs.s8_run / "state"
    profile = state / f"worker-profiles/{PROFILE_DIGEST.removeprefix('sha256:')}.sb"
    profile.write_bytes(b"(version 1)\n(allow default)\n")
    seal_state(state)

    proofs = _build(inputs, public)["derived"]["supplement"]["worker_proofs"]

    assert proofs[0]["stored_profile_matches_digest"] is False


def test_an_archive_manifest_that_differs_from_its_receipt_is_refused(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)
    # Same length as the fixture manifest, so only the digest binding can catch it.
    _write(inputs.archives / S8_RUN / "manifest.json", b'{"fileZ": []}')

    with pytest.raises(ValueError, match=f"archive manifest for {S8_RUN} differs"):
        _build(inputs, public)


def test_the_restore_drill_and_its_copies_are_derived(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)

    derived = _build(inputs, public)["derived"]
    drill = derived["recovery_drill_20261205"]

    assert drill["code_revision"] == REVISION and drill["code_revision_equals_run_revision"]
    assert drill["local"]["step_count"] == 4 and drill["b2"]["step_count"] == 5
    assert drill["b2"]["expected_zero_all_zero"] and drill["b2"]["expected_nonzero_all_nonzero"]
    assert drill["verifier_outputs_identical_across_drills"] is True
    assert drill["local"]["s8_verifier_output_equals_archived_verify_stdout"] is True
    assert drill["b2"]["downloaded"] == {
        S7_RUN: {"files": 5, "bytes": 113},
        S8_RUN: {"files": 5, "bytes": 113},
    }
    assert drill["b2"]["downloaded_equals_observed_on_upload"] is True
    copy = drill["backblaze_copy_of_drill_logs"]
    first, followup = copy["first_upload"], copy["followup_upload_of_backblaze_logs"]
    assert first["check"] == {"check_exit_status": 0, "differences": 0, "matching_files": 2}
    assert first["observed_equals_local"] is True
    assert first["bucket_total_bytes_with_versions_after"] == 2_999_999_999_000
    assert followup["matching_files"] == 2 and followup["matching_equals_local"] is True
    assert followup["object_lock_observed"] is False
    assert copy["bucket_total_objects_with_versions"] == 25
    assert copy["bucket_total_bytes_with_versions"] == 3_000_000_000_000
    assert copy["estimated_monthly_charge_usd"] == 20.85
    assert set(derived["checked_in_copies"]) == {
        f"{generator.DRILL}/local-steps.jsonl",
        f"{generator.DRILL}/b2-steps.jsonl",
        f"{generator.DRILL}/verify_s7_bundle.py.txt",
        f"{generator.RERUN}/b2-steps.jsonl",
    }


def test_the_clean_environment_rerun_is_derived(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)

    rerun = _build(inputs, public)["derived"]["recovery_rerun_20261212"]

    assert rerun["code_revision"] == REVISION and rerun["code_revision_equals_run_revision"]
    assert rerun["s7_verifier_equals_20261205_verifier"] is True
    b2, isolation = rerun["b2"], rerun["isolation"]
    assert b2["step_count"] == 6 and b2["sandboxed_steps"] == 5
    assert b2["expected_zero_all_zero"] and b2["expected_nonzero_all_nonzero"]
    assert b2["s8_verifier_output_equals_archived_verify_stdout"] is True
    assert b2["downloaded_equals_observed_on_upload"] is True
    assert isolation == {
        "environment_control_lines_equal_to_passed_assignments": [
            "LANG=C.UTF-8",
            "PATH=/usr/bin:/bin",
        ],
        "environment_control_other_lines_withheld": 0,
        "sandboxed_step_commands_starting_with_env_i": 5,
        "sandboxed_steps": 5,
        "unsandboxed_steps": ["download-s8"],
        "profile_is_allow_default": True,
        "profile_denies_network": True,
        "profile_denies_20261205_drill_folder": True,
        "network_control_stderr_last_line": "PermissionError: not permitted",
    }
    assert set(rerun["outputs_equal_20261205_b2_drill"].values()) == {True}
    copy = rerun["backblaze_copy_of_drill_logs"]
    assert copy["prefix"] == generator.RERUN_PREFIX
    assert copy["first_upload"]["observed_equals_local"] is True
    assert copy["first_upload"]["bucket_total_bytes_with_versions_after"] == 3_999_999_999_000
    assert copy["followup_upload_of_backblaze_logs"]["matching_equals_local"] is True
    assert copy["bucket_total_objects_with_versions"] == 27
    assert copy["estimated_monthly_charge_usd"] == 27.8


def test_a_rerun_that_leaked_environment_or_allowed_network_is_recorded_not_refused(
    tmp_path: Path,
) -> None:
    inputs, public = build_tree(tmp_path)
    side = inputs.rerun / "drill-b2"
    _write(
        side / "logs/control-environment-seen-by-steps.stdout",
        "A_KEY=credential-value\nsecond-line-of-value\nthird-line=tail\n"
        "LANG=fourth-line\nPATH=secret-token\nLANG=C.UTF-8\n",
    )
    _write(side / "logs/control-network-blocked.stderr", "")
    _write(side / "sandbox-profile.sb", "(version 1)\n(allow default)\n")
    steps = side / "logs/steps.jsonl"
    rows = [json.loads(line) for line in steps.read_text().splitlines()]
    rows[2]["exit_status"] = 0  # control-network-blocked connected
    rows[4]["command"] = "python -c restore"  # a sandboxed step without env -i
    steps.write_text("".join(json.dumps(r) + "\n" for r in rows))
    _write(public / generator.RERUN / "b2-steps.jsonl", steps.read_bytes())

    record = _build(inputs, public)
    rerun = record["derived"]["recovery_rerun_20261212"]

    assert rerun["isolation"]["environment_control_lines_equal_to_passed_assignments"] == [
        "LANG=C.UTF-8"
    ]
    assert rerun["isolation"]["environment_control_other_lines_withheld"] == 5
    rendered = generator.encode(record)
    for leaked in (
        "A_KEY",
        "credential-value",
        "second-line",
        "third-line",
        "tail",
        "fourth",
        "secret-token",
    ):
        assert leaked not in rendered
    assert rerun["isolation"]["network_control_stderr_last_line"] is None
    assert rerun["isolation"]["profile_denies_network"] is False
    assert rerun["isolation"]["profile_denies_20261205_drill_folder"] is False
    assert rerun["isolation"]["sandboxed_step_commands_starting_with_env_i"] == 4
    assert rerun["b2"]["expected_nonzero_all_nonzero"] is False


def test_a_rerun_output_that_differs_from_the_earlier_drill_is_recorded(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)
    _write(inputs.rerun / "drill-b2/logs/s8-report.stdout", b"# another report\n")

    equal = _build(inputs, public)["derived"]["recovery_rerun_20261212"][
        "outputs_equal_20261205_b2_drill"
    ]

    assert equal["s8-report_sha256_equal"] is False
    assert equal["s8-recovery-verify_sha256_equal"] is True


def test_a_rerun_whose_restored_digest_differs_is_refused(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)
    path = inputs.rerun / "drill-b2/logs/s8-recovery-verify.stdout"
    _write(path, {**json.loads(path.read_text()), "lifecycle_sha256": "sha256:" + "0" * 64})

    with pytest.raises(ValueError, match="drill S8 lifecycle digest"):
        _build(inputs, public)


def test_a_checked_in_rerun_copy_that_differs_from_its_source_is_refused(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)
    copy = public / generator.RERUN / "b2-steps.jsonl"
    copy.write_text(copy.read_text() + "\n")

    with pytest.raises(ValueError, match=f"{generator.RERUN}/b2-steps.jsonl differs"):
        _build(inputs, public)


def test_a_drill_step_with_an_unexpected_exit_is_recorded_not_refused(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)
    steps = inputs.drill / "drill-b2/logs/steps.jsonl"
    rows = [json.loads(line) for line in steps.read_text().splitlines()]
    rows[1]["exit_status"] = 0  # control-local-archives-blocked was readable
    steps.write_text("".join(json.dumps(r) + "\n" for r in rows))
    _write(public / generator.DRILL / "b2-steps.jsonl", steps.read_bytes())

    b2 = _build(inputs, public)["derived"]["recovery_drill_20261205"]["b2"]

    assert b2["expected_nonzero_all_nonzero"] is False
    assert b2["exit_statuses"]["control-local-archives-blocked"] == 0


@pytest.mark.parametrize(
    ("output", "key", "message"),
    [
        ("s8-recovery-verify.stdout", "verification_sha256", "drill S8 verification digest"),
        ("s8-recovery-verify.stdout", "lifecycle_sha256", "drill S8 lifecycle digest"),
        ("s7-bundle-verify.stdout", "verification_sha256", "drill S7 verification digest"),
        ("s7-bundle-verify.stdout", "seal_sha256", "drill S7 seal differs"),
    ],
)
def test_a_drill_whose_restored_digest_differs_is_refused(
    tmp_path: Path, output: str, key: str, message: str
) -> None:
    inputs, public = build_tree(tmp_path)
    path = inputs.drill / "drill-b2/logs" / output
    _write(path, {**json.loads(path.read_text()), key: "sha256:" + "0" * 64})

    with pytest.raises(ValueError, match=message):
        _build(inputs, public)


def test_a_download_that_differs_from_the_upload_observation_is_recorded(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)
    (inputs.drill / "drill-b2/download/s8/files/f0").unlink()

    b2 = _build(inputs, public)["derived"]["recovery_drill_20261205"]["b2"]

    assert b2["downloaded"][S8_RUN] == {"files": 4, "bytes": 88}
    assert b2["downloaded_equals_observed_on_upload"] is False


def test_a_missing_drill_input_raises_before_a_drill_disagreement(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)
    _write(inputs.drill / "drill-b2/logs/checkout-revision.txt", "7" * 40 + "\n")
    (inputs.drill / "tools/setup.sh").unlink()

    with pytest.raises(MissingInput, match="setup.sh"):
        _build(inputs, public)


def test_drills_from_different_revisions_are_refused(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)
    _write(inputs.drill / "drill-b2/logs/checkout-revision.txt", "7" * 40 + "\n")

    with pytest.raises(ValueError, match="different code revisions"):
        _build(inputs, public)


def test_a_checked_in_drill_copy_that_differs_from_its_source_is_refused(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)
    copy = public / generator.DRILL / "b2-steps.jsonl"
    copy.write_text(copy.read_text() + "\n")

    with pytest.raises(ValueError, match="b2-steps.jsonl differs from its private source"):
        _build(inputs, public)


def test_a_plan_for_another_scenario_is_refused(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)
    plan_path = inputs.s8_run / "state/plan.json"
    _write(plan_path, {**json.loads(plan_path.read_text()), "scenario": None})
    seal_state(inputs.s8_run / "state")

    with pytest.raises(ValueError, match="rollback-for-exhaustion scenario"):
        _build(inputs, public)


def test_a_lifecycle_digest_that_differs_from_the_run_output_is_refused(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)
    run_output = inputs.s8_run / "review/command-logs/run.stdout.json"
    _write(
        run_output, {**json.loads(run_output.read_text()), "lifecycle_sha256": "sha256:" + "0" * 64}
    )

    with pytest.raises(ValueError, match="lifecycle digest differs"):
        _build(inputs, public)


@pytest.mark.parametrize(
    "relative",
    [
        "runs/s8/review/b2-logs/bucket-size.json",
        f"runs/s8/review/b2-logs/{S7_RUN}-check.exit",
        f"receipts/{S8_RUN}-local.json",
        "runs/s7/review/command-logs/qualify.stdout.json",
        "recovery/drill-b2/logs/s8-recovery-verify.stdout",
        "recovery/b2-logs/check.stderr",
        "recovery/upload-2.console.log",
        "recovery/upload/tools/backup.sh",
        f"public/{generator.DRILL}/local-steps.jsonl",
        "rerun/drill-b2/logs/control-environment-seen-by-steps.stdout",
        "rerun/tools/b2-download.sh",
        "rerun/upload-2.console.log",
        f"public/{generator.RERUN}/b2-steps.jsonl",
    ],
)
def test_a_missing_private_input_fails_instead_of_emitting_a_placeholder(
    tmp_path: Path, relative: str
) -> None:
    inputs, public = build_tree(tmp_path)
    (tmp_path / relative).unlink()

    with pytest.raises(MissingInput):
        _build(inputs, public)


def test_an_unexpected_operator_statements_schema_is_refused(tmp_path: Path) -> None:
    inputs, public = build_tree(tmp_path)
    _write(public / "operator-statements.json", {"schema_version": "other"})

    with pytest.raises(ValueError, match="operator-statements schema"):
        _build(inputs, public)


def test_check_passes_on_a_fresh_record_and_fails_after_one_edit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    inputs, public = build_tree(tmp_path)
    assert generator.main(_argv(inputs, public)) == 0
    assert generator.main(_argv(inputs, public, "--check")) == 0

    stored = json.loads((public / "record.json").read_text())
    stored["derived"]["supplement"]["campaign_total"] = 9
    (public / "record.json").write_text(json.dumps(stored, indent=2, sort_keys=True) + "\n")

    assert generator.main(_argv(inputs, public, "--check")) == 1
    assert "/derived/supplement/campaign_total" in capsys.readouterr().err


def test_checked_in_record_and_statements_have_the_expected_shape() -> None:
    record = json.loads((PUBLIC / "record.json").read_text())
    statements_bytes = (PUBLIC / "operator-statements.json").read_bytes()

    assert record["schema_version"] == generator.SCHEMA and record["milestone_verdict"] is None
    assert record["operator_statements"] == json.loads(statements_bytes)
    assert record["generated_by"]["operator_statements_sha256"] == (
        hashlib.sha256(statements_bytes).hexdigest()
    )
    assert record["derived"]["supplement"]["scenario"] == generator.SCENARIO
    assert record["derived"]["supplement"]["approval"]["actor"] == "withheld"


def test_checked_in_files_hold_no_local_user_path_or_name() -> None:
    files = sorted(path for path in PUBLIC.rglob("*") if path.is_file())
    assert any(path.parent.name == generator.DRILL for path in files)
    for path in files:
        assert not generator.exposes_local_user(path.read_text(encoding="utf-8")), path.name
