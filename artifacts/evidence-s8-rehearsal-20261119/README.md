# S8 serving rehearsal: evidence record

The S8 scripted serving rehearsal was executed once on 2026-11-20 (UTC) from revision
`578202a798459368eaf17c16cd6c1b1a0f756af5`. This folder records the digests, counts, commands,
and exit statuses of that run and of the S7 qualification it consumed. The owner recorded
[S8 PASS](../s8-serving-gate/human-gate.json) on 2026-12-14 against `ebaa22d5` for this
rehearsal and the rollback supplement.

Use the [record at the graded revision](https://github.com/elanthus/PixelGym-OSWorld/blob/ebaa22d5847d8137cf7328ec84f7f6b1365130a6/artifacts/evidence-s8-rehearsal-20261119/record.json)
to check the SHA-256 in the decision. The later fix for finding 6 changed the operator note
and its digest in the current record. The derived observations are unchanged.

[`record.json`](record.json) is the structured record.
[`scripts/build_s8_evidence_record.py`](../../scripts/build_s8_evidence_record.py) generates it.
Its `derived` block is computed from the private stored evidence and the retained command logs.
Its `operator_statements` block is copied from
[`operator-statements.json`](operator-statements.json), which holds what cannot be derived: owner
decisions, review findings, limits, values seen only on a terminal, and fields that were never
captured. The qualification and rehearsal content (reports, packages, gate observations,
lifecycle observations) stays private and is not in this repository.

## What ran

| Run | Command | Exit status | Fake sends |
| --- | --- | ---: | --- |
| `s7-20261119-main` | `scripts.s7_serving prepare` | 0 | 0 |
| `s7-20261119-main` | `scripts.s7_serving qualify` | 0 | qualification 77 |
| `s7-20261119-main` | `scripts.s7_serving verify` | 0 | none |
| `s8-20261119-main` | `scripts.s8_rehearsal prepare` | 0 | 0 |
| `s8-20261119-main` | `scripts.s8_rehearsal run --listener-port 8765` | 0 | A 2, B 24, smoke 6 |
| `s8-20261119-main` | `scripts.s8_rehearsal verify` | 0 | none |

The rehearsal ledger holds 109 sends of the 111 campaign cap: qualification 77, A 2, B 24,
smoke 6. Real-provider requests and spending are 0 as declared constants of the fixture-only
boundary; they are not independent network or billing measurements. The caller reached `/api/v2`
through a listener on `127.0.0.1`. No `failure.json` was written.

The qualification declares five predecessors with 304 prior sends (0, 73, 77, 77, 77), a
cumulative qualification allowance of 381, and a campaign ceiling of 415.

## Why a fresh qualification

The 2026-10-27 qualification (`s7-20261027-s8driver`, revision `580df9dc`) bound Python 3.12.15
and 447 installed distributions. By 2026-11-19 the host had Python 3.12.16 and 450 distributions,
so that qualification's runtime lock no longer verified. The owner approved a fresh qualification
at current `main` on 2026-11-19 and then signed the approval document for its exact packages.

## Copies

- Local archives exist for `s7-20261027-s8driver`, `s7-20261119-main`, and `s8-20261119-main`;
  `record.json` holds each manifest digest.
- `s7-20261119-main` and `s8-20261119-main` were copied to the owner's private Backblaze B2 bucket
  with `rclone copy --checksum --immutable`. `rclone check --one-way` reported 0 differences
  for both (7,981 and 148 files), and `scripts/observe_b2_object_lock.py` listed the same counts.
  Each Backblaze count is one more than the local receipt's (7,980 and 147) because the receipt
  counts the archived member files and the uploaded directory also holds the archive's
  `manifest.json`. The byte totals differ by exactly that file's size (1,920,623 and 31,192
  bytes); `record.json` holds the reconciliation.
- Both runs were later restored from the local archive and from Backblaze and re-verified; see
  finding 1 below. The proposal's 2026-11-20 amendment names Backblaze as the recovery copy.
- The bucket held 27,669,229,089 bytes including versions after the upload. At $6.95 per TB per
  month, read from Backblaze's pricing page on 2026-11-19, that is about $0.19 per month.

## Review findings

An owner-side review of this evidence raised the points below. Each was checked against the
code and the stored evidence. The sealed rehearsal state is unchanged.

1. **The recovery check did not follow the proposal as first written.** The
   [S7 proposal](../../docs/s7-serving-demo-proposal.md) required one local-archive restore and one
   fresh-cache private LFS restore. No private LFS copy was made. On 2026-11-20 the owner amended
   the proposal to make a Backblaze B2 restore the recovery copy
   ([amendment](../../docs/s7-serving-demo-proposal.md#amendment-2026-11-20-backblaze-b2-replaces-the-private-lfs-copy)).
   The amendment was written after the restores below had run.
   [`recovery-check-steps.jsonl`](recovery-check-steps.jsonl) records them: on 2026-11-20 both
   runs were restored from the local archive and from Backblaze into new directories, verified,
   and their reports re-rendered. All 14 steps exited 0, the verify digests equal the originals,
   and each re-rendered report has the same SHA-256 as the original. Three limits apply: the
   verifier ran from the working checkout, not in an isolated interpreter against the bundled
   source; each restored S8 state still reads the original qualification directory; and the
   restores ran on the same host. The [November 22 drill](#recovery-drill-2026-11-22) supplies
   the recovery evidence for this rehearsal.
2. **The `rollback_to_exhausted_B` observation does not show exhaustion.** It was refused with
   `TransitionError: there is no eligible known-good deployment to roll back to` and
   `candidate_id: null`. That is the rollback lineage rule, which would refuse the same way if B
   had capacity left. Exhaustion is shown only by `redeploy_exhausted_B` (`StatefulLoadError`,
   smoke sends 5 to 6). On 2026-11-22 the owner chose to close this with a narrow supplemental
   scenario: exhaust B, explicitly deploy A so that B stays an eligible rollback target, then
   request rollback. That scenario was executed once on 2026-11-23 (UTC) from revision `15e5da7c`
   and is recorded in the [supplement record](../evidence-s8-supplement-20261123/README.md). The
   owner cited the supplement as evidence of refusal due to exhaustion.
3. **No live episode from an old deployment was refused.** Both `409 deployment_changed` probes
   used episodes that had already ended. The live case rests on unit tests only. On 2026-11-22
   the owner accepted those regressions as coverage. This is an explicit exception to integrated
   evidence for that case.
4. **The driver's acceptance record holds one command**, the stored-verification replay. The
   regression-backed rows had no raw command at the rehearsal revision.
   [`acceptance-regression-steps.jsonl`](acceptance-regression-steps.jsonl) now records three
   commands run at `578202a7` after the rehearsal: the serving-stack unit tests (130 passed), the
   S7 and S8 unit tests (133 passed), and the opt-in Darwin sandbox tests (4 passed, 2 skipped;
   the skipped two need the Claude CLI). These are regression runs, not graded checks.
5. **Sandbox enforcement is the launcher's own report.** The five worker proofs give a mechanism
   and five different profile digests. No profile text is retained in the S8 state, so the digests
   cannot be checked against content. The owner asked for the driver to retain profile bytes
   before the next worker launch; that does not change this run.
6. **Step 6 of the driver compares B's attempt count with a literal 24** instead of the plan's
   cap. That is the code the rehearsal ran. The driver was changed afterwards to compare with the
   plan's cap for B, which is 24 in this run's sealed plan; the executed run is not changed.

## Recovery drill, 2026-11-22

A second owner-side review found that the frozen S8 verifier reads the S7 qualification from the
original path recorded in the sealed plan. An absent directory left
`qualification_seal_verified: null` with exit status 0, and a different, internally valid
qualification printed `false` with exit status 0. The 2026-11-20 restores therefore did not show
that the restored copies stand on their own. The review also found that `run` exited 0 when its
acceptance command had failed.

`scripts.s8_rehearsal verify` now takes `--qualification` and raises when that directory is
absent or its seal differs from the digest in the S8 plan. `run` exits nonzero when an acceptance
command failed. Both restores were then repeated with no campaign sends:

- **Isolation.** Each step ran under `sandbox-exec` with the working checkout, the original run
  directories, the earlier restores, and the evidence backup denied for reading and writing. The
  Backblaze drill also denied the local archives. Listing the original S8 state, the original S7
  qualification, and the working checkout each exited nonzero inside the sandbox.
- **Code.** The S8 verifier ran from a separate clone at `aa12bfa9` with a separate virtualenv.
  The S7 verifier ran with `env -i` and `python -I -B` and imported `pixelgym` and `scripts` only
  from the restored bundle's own source snapshot, after checking it against
  `source-binding.json` ([`verify_s7_bundle.py.txt`](recovery-drill-20261122/verify_s7_bundle.py.txt)).
- **Results.** [`local-steps.jsonl`](recovery-drill-20261122/local-steps.jsonl) holds 11 steps and
  [`b2-steps.jsonl`](recovery-drill-20261122/b2-steps.jsonl) holds 13. Every step expected to exit
  0 did so, and every step expected to exit nonzero did so. The verification, lifecycle, and seal
  digests equal the original run's, and the two drills' verifier outputs are byte-identical. The
  re-rendered S8 report and the archived one share SHA-256
  `d3a1d99b28cea8fd30214599e526a927efcab63ec8bc2804b40e8f06cfaaa2b1`; the S7 report's is
  `f911d7647db483ed940f43d79cd5ebdeb7f4b3ef176eb3e8f84d553d9d2ba83f`.
- **Negative controls.** An absent qualification directory and the nested 2026-10-27 predecessor
  qualification (sealed and valid, but not the one the plan binds) each exited nonzero. Plain
  `verify` without `--qualification` also exited nonzero, with a permission error on the original
  path.
- **Raw output.** Each step's stdout and stderr are retained privately with their SHA-256 in the
  step files, and copied to the Backblaze prefix `s8-recovery-drill-20261122` (60 files,
  `rclone check` 0 differences).

Limits of the drill: it ran on the same host. The Backblaze downloads ran outside the sandbox and
read credentials from the working checkout. The clone and the virtualenv packages were copied
from the working checkout before the sandboxed steps. The sandbox profile is allow-default with a
deny list. The S8 verifier is the amended command, not the one frozen at the rehearsal revision.
In `b2-steps.jsonl`, the drill script's bucket-name redaction also replaced part of the checkout
path in the `control-working-checkout-blocked` command; the command that ran is the one recorded
for the same control in `local-steps.jsonl`. Both files are byte copies of the private logs and
are left as written.

## Limits

- `record.json` is generated, not typed. With the private inputs present,
  `python -m scripts.build_s8_evidence_record --check` rebuilds it and exits nonzero when it
  differs from the checked-in file. A reviewer without the private inputs cannot recompute the
  `derived` block. That reviewer can read the operator statements, check that the step files
  beside the record match the digests it lists, and run the generator's unit test, which uses a
  synthetic input tree.
- The operator statements rest on what the operator typed. They include values seen only on a
  terminal, such as the bucket totals and the exit statuses of the S8 upload. The file lists each
  field that was never captured.
- The audit actor is a string recorded as `legacy_unverified`, not an authenticated identity. The
  approval digest is the only authority. The actor string is withheld from this public record.
- `approved_on` in the approval document reads `11.19.26`.
- The owner's approval of the fresh qualification, and of ceilings 381 and 415, is recorded as
  given in chat. Three qualifications followed the original bound; the 2026-10-27 one (77 sends)
  was never used.
- The run state lives outside the repository because the driver refuses an in-checkout path, while
  `AGENTS.md` section 7 asks for a git-ignored path inside it.
- No Object Lock retention is set on the uploaded files, and no private LFS copy was made.
- `s7-20261027-s8driver` has a local archive only; a copy is nested inside the
  `s7-20261119-main` archive as a predecessor.
- The results measure serving controls with a scripted policy. They do not measure a model,
  availability, or storage-enforced retention.
