# S8 rollback-for-exhaustion supplement: evidence record

The supplemental scenario `rollback-exhaustion-supplement-v1` was executed once on 2026-11-23
(UTC) from revision `15e5da7c96e0c96905a2c4af822cee9795a9aa70`, over a fresh S7 qualification
made for it at the same revision. This folder records the digests, counts, commands, and exit
statuses of both runs, their Backblaze copies, a restore drill of both on 2026-12-05 (local
time; 2026-12-06 UTC), and a rerun of that drill's Backblaze half on 2026-12-12 (UTC) in an
emptied environment. The owner recorded [S8 PASS](../s8-serving-gate/human-gate.json) on
2026-12-14 against `ebaa22d5` for the scripted rehearsal and this supplement.

[`record.json`](record.json) is the structured record.
[`scripts/build_s8_supplement_record.py`](../../scripts/build_s8_supplement_record.py) generates
it from the private stored evidence, and `--check` regenerates it and compares. Its
`operator_statements` block is copied from [`operator-statements.json`](operator-statements.json),
which holds the owner decisions, how the approval document was filled, the storage rate, and the
limits. The run contents (reports, packages, lifecycle observations, worker profiles) stay
private.

## Why the supplement exists

Finding 2 of the [S8 rehearsal record](../evidence-s8-rehearsal-20261119/README.md#review-findings)
says the rehearsal's refused rollback toward exhausted B was stopped by the rollback lineage rule
(`candidate_id: null`), so it did not show the exhaustion check. On 2026-11-22 the owner chose
this narrow scenario to close it; [the design](../../docs/s8-rehearsal.md#rollback-for-exhaustion-supplement)
lists its five steps.

## What ran

| Run | Command | Exit status | Fake sends |
| --- | --- | ---: | --- |
| `s7-20261123-supplement` | `scripts.s7_serving prepare` | 0 | 0 |
| `s7-20261123-supplement` | `scripts.s7_serving qualify` | 0 | qualification 77 |
| `s7-20261123-supplement` | `scripts.s7_serving verify` | 0 | none |
| `s7-20261123-supplement` | `scripts.s7_serving report` | 0 | none |
| `s8-20261123-supplement` | `scripts.s8_rehearsal prepare --scenario rollback-exhaustion-supplement-v1` | 0 | 0 |
| `s8-20261123-supplement` | `scripts.s8_rehearsal run --listener-port 8765` | 0 | B 24, smoke 3 |
| `s8-20261123-supplement` | `scripts.s8_rehearsal verify --qualification <the S7 qualification>` | 0 | none |
| `s8-20261123-supplement` | `scripts.s8_rehearsal report` | 0 | none |

The supplement ledger holds 104 sends of the 111 campaign cap: qualification 77, B 24, smoke 3,
A 0. The plan's expected sends were B 24, smoke 3, A 0. The caller reached `/api/v2` through a
listener on `127.0.0.1`. The driver's stored-verification replay exited 0, the S7 seal verified,
and no `failure.json` was written. Real-provider requests and spending are 0 as declared
constants of the fixture-only boundary.

The qualification declares six predecessors with 381 prior sends (0, 73, 77, 77, 77, 77), a
cumulative qualification allowance of 458, and a campaign ceiling of 492. That count covers
qualification sends only; the 2026-11-20 rehearsal's 32 sends are in its own ledger copy.

## The rollback observations

As recorded in the sealed lifecycle, copied into `record.json` under
`derived.supplement`:

- After A was explicitly deployed (generation 2), the eligible rollback target was B's candidate
  (`rollback_target_before_request.is_b: true`), before any rollback request.
- The rollback request selected B (`selected_candidate_is_b: true`) and was refused with
  `StatefulLoadError`: "the deployment attempt cap for this exact version is already exhausted".
- The audit event was `deployment.rollback_failed` at stage `preactivation`, naming B's candidate.
- A's deployment stayed active (`pointer_preserved: true`); B's attempts were 24 before and after;
  the refused preparation consumed one smoke send (2 to 3).
- Both workers (deploy B, deploy A) report `darwin_sandbox_exec` with the OS sandbox applied, and
  each retained profile matches its recorded digest.

## Approval

The S8 approval document names the scenario, so the full rehearsal's approval cannot stand in for
it. On the owner's instruction the agent filled its `actor` and `approved_on` fields from the
generated draft; the owner then approved the filled document as written. `record.json` withholds
the actor and records the approval digest. The owner decisions are in
`operator_statements.owner_decisions`.

## Copies

- Local archives exist for both runs; `record.json` holds each receipt and manifest digest.
- Both were copied to the owner's private Backblaze B2 bucket with
  `rclone copy --checksum --immutable`. `rclone check --one-way` reported 0 differences for both
  (15,970 and 135 matching files), and `scripts/observe_b2_object_lock.py` listed the same counts.
  Each count is the archive's member files plus its `manifest.json`; the byte totals reconcile
  exactly. Object Lock is enabled on the bucket, and no retention mode is set on these files.
- The bucket held 30,791,909,040 bytes including versions after the upload. At $6.95 per TB per
  month, read from Backblaze's pricing page on 2026-11-23, that is about $0.21 per month.

## Recovery drill, 2026-12-05

On the owner's approval both runs were restored from the local archives and, separately, from the
Backblaze copies, then verified, between 06:17 and 06:29 UTC on 2026-12-06 (the evening of
2026-12-05 local time, which names the drill), in the shape of the
[2026-11-22 drill](../evidence-s8-rehearsal-20261119/README.md#recovery-drill-2026-11-22) of the
full rehearsal. `record.json` holds it under `derived.recovery_drill_20261205`.

- **Isolation.** Each step except the two downloads ran under `sandbox-exec` with the working
  checkout, the original run directories, earlier restores, the evidence backup, and the
  2026-11-22 drill folder denied for reading and writing. The Backblaze drill also denied the local
  archives. Listing the original S8 state, the original S7 qualification, the working checkout,
  and (Backblaze drill) the local S8 archive each exited nonzero.
- **Code.** The S8 verifier ran from a separate clone at the run revision `15e5da7c` with a
  separate virtualenv. The S7 verifier ran with `env -i` and `python -I -B` and imported
  `pixelgym` and `scripts` only from the restored bundle's own source snapshot
  ([`verify_s7_bundle.py.txt`](recovery-drill-20261205/verify_s7_bundle.py.txt); one optional
  argument added since 2026-11-22, naming the archived qualify output).
- **Results.** [`local-steps.jsonl`](recovery-drill-20261205/local-steps.jsonl) holds 11 steps
  and [`b2-steps.jsonl`](recovery-drill-20261205/b2-steps.jsonl) holds 14. Every step expected to
  exit 0 did so, and every step expected to exit nonzero did so. The Backblaze download held
  15,970 and 135 files (3,122,608,078 bytes), equal to the counts and bytes observed when the
  copies were made on 2026-11-23. The restored S7 and S8 verification digests,
  the S8 lifecycle digest, and the S7 seal digest equal the runs'. The S8 verifier's output is
  byte-identical to the archived `verify.stdout.json`, the re-rendered S8 and S7 reports equal the
  archived ones, and the two drills' verifier outputs are byte-identical (equal stdout SHA-256 in
  the step files).
- **Negative controls.** An absent qualification directory and the 2026-11-19 qualification
  (sealed and valid, but not the one the supplement plan binds) each exited nonzero with the
  expected error. Plain `verify` without `--qualification` exited nonzero with a permission error
  on the original path.
- **Raw output.** Each step's stdout and stderr are retained privately with their SHA-256 in the
  step files. They, the drill tools, the sandbox profiles and the plan were copied to the
  Backblaze prefix `s8-supplement-recovery-drill-20261205` (69 files, `rclone check` 0
  differences; the Object Lock listing matches the local file count and bytes and shows no
  retention mode on them), followed by the upload's own logs (13 files, 0 differences; no Object
  Lock listing was taken of these). After both uploads the bucket held 30,791,993,230 bytes in
  24,820 objects including versions, about $0.21 per month at $6.95 per TB per month, read from
  Backblaze's pricing page on 2026-12-05.

Limits of the drill: it ran on the same host as the runs. The Backblaze downloads ran outside the
sandbox and read credentials from the working checkout's `.env`; the later sandboxed steps of that
drill inherited the remaining `.env` variables, including one key-like variable (the S7 verifier
ran under `env -i`). The clone and the virtualenv packages were copied from the working checkout
before any sandboxed step. The sandbox profile is allow-default with a deny list, and the
Backblaze drill's profile did not deny the local drill's restored copies. The output was written
under the operator's state directory, not in a git-ignored folder in the repository, because the
drill denies the whole working checkout.
The owner's decision cites this drill for the local archive and the
[December 12 rerun](#clean-environment-rerun-2026-12-12) for Backblaze.

## Clean-environment rerun, 2026-12-12

An outside review of a draft S8 gate record noted two of the limits above: the Backblaze drill's
sandboxed steps inherited a key-like variable with network available, and they could read the
local drill's restored copies. On the owner's approval the Backblaze drill was repeated between
23:43 and 23:49 UTC on 2026-12-12 with a fresh download. No campaign sends were made.
`record.json` holds the rerun under `derived.recovery_rerun_20261212`, and
[`b2-steps.jsonl`](recovery-drill-20261212/b2-steps.jsonl) holds its 18 steps.

What differs from the 2026-12-05 Backblaze drill:

- **Environment.** The drill script was started with `env -i`, which passed `HOME` and `PATH`;
  the shell then set `PWD`, `OLDPWD`, `SHLVL`, `LOGNAME` and `_` itself. The script stops if a
  Backblaze, rclone or key-like variable is present. Each of the 16 sandboxed steps ran
  under `env -i PATH=/usr/bin:/bin LANG=C.UTF-8`. The control step that prints its environment
  printed two lines, each equal to one of those two assignments, and no other line. `env` output
  does not mark where a variable ends, so the record counts lines and does not claim variable
  boundaries.
- **Credentials.** They were read from the working checkout's `.env` only inside a separate
  download script, run for the two downloads outside the sandbox.
- **Network.** The sandbox profile denies all network access. The control step's outbound
  connection exited nonzero with `PermissionError: [Errno 1] Operation not permitted`.
- **Other restored copies.** The profile also denies the whole 2026-12-05 drill folder. Listing
  that drill's local and Backblaze restored S8 runs each exited nonzero.

Results:

- Every step expected to exit 0 did so, and every step expected to exit nonzero did so. The plain
  `verify` observation exited 1 with a permission error on the original path.
- The download held 15,970 and 135 files (3,122,608,078 bytes), equal to the counts and bytes
  observed when the copies were made on 2026-11-23.
- The restored S7 and S8 verification digests, the S8 lifecycle digest, and the S7 seal digest
  equal the runs'. The S8 verifier's output is byte-identical to the archived
  `verify.stdout.json`, and the re-rendered S8 report equals the archived one.
- The S7 verifier output, the S8 verifier output and the S8 report are byte-identical to the
  2026-12-05 Backblaze drill's (`outputs_equal_20261205_b2_drill`).
- The two negative controls exited nonzero with the same errors as on 2026-12-05.
- The drill logs, tools, sandbox profile and preflight outputs were copied to the Backblaze
  prefix `s8-supplement-recovery-drill-20261212` (55 files, `rclone check` 0 differences; the
  Object Lock listing matches the local file count and bytes and shows no retention mode on
  them), followed by the upload's own logs (13 files, 0 differences; no Object Lock listing was
  taken of these). After both uploads the bucket held 30,792,051,802 bytes in 24,888 objects
  including versions, about $0.21 per month at $6.95 per TB per month, read from Backblaze's
  pricing page on 2026-12-12.

Limits of the rerun:

- It ran on the same host as the runs, and the sandbox profile is still allow-default with a deny
  list.
- The downloads ran outside the sandbox.
- The S8 verifier ran under `env -i` but not `python -I`, because it imports `pixelgym` from the
  clone's working directory. Credentials stored elsewhere under the home directory stayed readable
  to the sandboxed steps; network was denied.
- The virtualenv packages were copied from the 2026-12-05 drill's virtualenv before any sandboxed
  step.
- Before the drill, the agent ran the S8 verifier, the S8 report and the S7 verifier once under
  the new environment against the 2026-12-05 local restore, to learn whether the network denial
  would break them. Those outputs are kept in the Backblaze prefix and are not in the record.
- The local-archive drill was not repeated.
- The output was written under the operator's state directory, as on 2026-12-05.

The [S8 decision](../s8-serving-gate/human-gate.json) uses this rerun as the authoritative
Backblaze recovery evidence for the supplement.

## Limits

`operator_statements.limits` lists them. In short: the restore drill and its rerun ran on the
same host with the limits above; the runs ran on one host from the working checkout; no Object Lock retention is
applied; worker enforcement is the launcher's report, with profile bytes kept privately; and the
audit actor is a string, not an authenticated identity.
