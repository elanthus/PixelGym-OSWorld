# Evidence store

This directory is append-only since `a07069d4dfefe2ff05c1cb6d865053e8682925c3`; earlier
withdrawals are listed in the [evidence index](../docs/evidence-index.md#withdrawn-and-historical-work).
The one exception is the PNGs moved to [release assets](#release-hosted-evidence-images), each
still bound by a checked-in manifest.
Recorded SHA-256 digests and provenance files bind file paths. The canonical evidence for public claims is the set of files
linked by the [root README](../README.md). Everything else is a historical revision, a superseded
capture, a calibration campaign, or a release record, retained on purpose. Use the
[evidence index](../docs/evidence-index.md) for context and public-verification limits.

## Canonical evidence cited by the README

| Claim area | File | What it is |
|---|---|---|
| Environment validation | [day-2-rev-2026-09-06-issues-95-101/raw/real-reset.json](day-2-rev-2026-09-06-issues-95-101/raw/real-reset.json) | Real OSWorld reset evidence |
| Environment validation | [day-2-rev-2026-09-06-issues-95-101/validation-report.json](day-2-rev-2026-09-06-issues-95-101/validation-report.json) | Revision environment record |
| Environment validation | [day-2-rev-2026-09-06-issues-95-101/raw/reward-hacking.json](day-2-rev-2026-09-06-issues-95-101/raw/reward-hacking.json) | Reward-hacking audit |
| Environment validation | [day-2/raw/real-reset.json](day-2/raw/real-reset.json) | Historical reset evidence |
| Environment validation | [validation-report.json](validation-report.json) | Superseded 1920x1080 validation run (with its [generated report](validation-report.md)); the current record is the [revision report](day-2-rev-2026-09-06-issues-95-101/validation-report.md) |
| Environment validation | [day-2-rev-2026-09-06-issues-95-101/raw/renderer-screenshot-differences.json](day-2-rev-2026-09-06-issues-95-101/raw/renderer-screenshot-differences.json) | Visual differences |
| Grounding v1 experiment | [grounding-protocol.md](grounding-protocol.md) | Protocol and leakage controls |
| Grounding v1 experiment | [grounding-report-v2.md](grounding-report-v2.md) | Current report (v2): both intervals, data-derived prose |
| Grounding v1 experiment | [grounding-report-provenance-v2.json](grounding-report-provenance-v2.json) | Report v2 input digests and generator |
| Grounding v1 experiment | [grounding-report.md](grounding-report.md) | Frozen original report (v1) |
| Grounding v1 experiment | [grounding-results.json](grounding-results.json) | Structured results |
| Grounding v1 experiment | [grounding-report-provenance-v1.json](grounding-report-provenance-v1.json) | Recorded provider, prompt, data, and collection window |
| Grounding v1 experiment | [grounding-clustered-analysis-v2.md](grounding-clustered-analysis-v2.md) | Target-clustered supplement, v2: v1's numbers with the allocation stated in full ([v1](grounding-clustered-analysis-v1.md) unchanged) |
| Grounding v1 experiment | [grounding-ambiguity-split-v1.md](grounding-ambiguity-split-v1.md) | Post-hoc split of raw misses that land on the request card |
| Grounding v1 experiment | [grounding-lookup-baseline-v1.md](grounding-lookup-baseline-v1.md) | Post-hoc no-image baseline: a lookup by instruction text, leaving one task seed out |
| Layout control | [grounding-layout-control-v1.json](grounding-layout-control-v1.json) | [Offline design](../docs/grounding-layout-control.md), per-screen controls and lookup scores on held-out layout families |
| Randomized grounding | [grounding-randomized-v4/results.json](grounding-randomized-v4/results.json) | Scores and case lists for three answer methods on randomized layouts, without responses; [method and limits](../docs/randomized-grounding.md) |
| Agent rollouts (v5) | [grounding-v5-stateless-chance-ceiling-v1.md](grounding-v5-stateless-chance-ceiling-v1.md) | Chance level of the stateless arm against the three campaigns |
| Environment validation | [osworld-guest-check-2026-11-12/README.md](osworld-guest-check-2026-11-12/README.md) | OSWorld guest check on merged `main` (`d4e711e`), three attempts kept: golden reward timing and seven fake-versus-guest sequences |
| Environment validation | [osworld-guest-check-2026-11-11/README.md](osworld-guest-check-2026-11-11/README.md) | Earlier guest check at `627e09b`, before the guest page changed: golden reward timing and seven fake-versus-guest sequences |
| Throughput | [throughput/REPORT.md](throughput/REPORT.md) | Fake-backend throughput and renderer byte identity |
| Learning | [bc-experiment/REPORT.md](bc-experiment/REPORT.md) | Behaviour-cloning experiment |
| Learning | [bc-experiment-v3/REPORT.md](bc-experiment-v3/REPORT.md) | Behaviour cloning trained until validation accuracy stops improving, against version 2; [evidence note](bc-experiment-v3/README.md) |
| Grounding v2 design (not run) | [grounding-v2-protocol.md](grounding-v2-protocol.md) | Crossed allocation protocol |
| Grounding v2 design (not run) | [grounding-v2-manifest.json](grounding-v2-manifest.json) | Crossed allocation manifest |
| Platform | [platform/architecture.md](platform/architecture.md) | Platform architecture |
| Platform | [platform/seed-policy-fanout-evidence-v1.json](platform/seed-policy-fanout-evidence-v1.json) | Synthetic orchestration fixtures |
| Owner gate records | [day-1/human-gate.json](day-1/human-gate.json) | Owner-recorded D1.8 decision |
| Owner gate records | [day-2-rev-2026-09-06-issues-95-101/raw/human-gate.json](day-2-rev-2026-09-06-issues-95-101/raw/human-gate.json) | Owner-recorded D2.11 decision |
| Owner gate records | [day-3/raw/human-gate.json](day-3/raw/human-gate.json) | Owner-recorded D3.11 decision |
| Owner gate records | [platform/human-gate.json](platform/human-gate.json) | Owner-recorded D4.12 decision |
| Owner gate records | [s8-serving-gate/human-gate.json](s8-serving-gate/human-gate.json) | Owner recorded S8 PASS on 2026-12-14 at `ebaa22d5` for the scripted serving rehearsal and rollback supplement |
| Demo media | [day-3/review/real-osworld-episode.gif](day-3/review/real-osworld-episode.gif) | Real OSWorld episode |
| Demo media | [grounding/figures/raw-vs-marks-accuracy.png](grounding/figures/raw-vs-marks-accuracy.png) | Raw-coordinate versus set-of-marks accuracy |

## Experiments not cited by the README

| Claim area | File | What it is |
|---|---|---|
| Randomized grounding | [Version 4 plan](grounding-randomized-v4/plan.json), [version 3 plan](grounding-randomized-v3/plan.json), [version 2 plan](grounding-randomized-v2/plan.json), [version 1 plan and frames](grounding-randomized-v1/plan.json) | [Protocol](../docs/randomized-grounding.md) and 60 raw and marked PNGs for three conditions. The version 1 and 3 pilots stopped incomplete and the version 2 pilot completed. Version 4 completed all 1,800 requests with one lost call. The README cites its results, listed above. |
| Agent rollouts (v5) | [grounding-v5-reference-visible-v1/admission.json](grounding-v5-reference-visible-v1/admission.json) | No-call admission of the control in which a stateless policy can succeed; [design](../docs/v5-stateless-control-proposal.md) |

## Historical revisions

- [day-1/](day-1/) — retained historical record.
- [day-1-revision-2-layout-equivalence/](day-1-revision-2-layout-equivalence/) — retained historical record.
- [day-1-revision-3-layout-equivalence/](day-1-revision-3-layout-equivalence/) — retained historical record.
- [day-2/](day-2/) — retained historical record.
- [day-2-rev-2026-09-04-issues-95-101/](day-2-rev-2026-09-04-issues-95-101/) — retained historical record.
- [day-2-rev-2026-09-06-issues-95-101/](day-2-rev-2026-09-06-issues-95-101/) — retained historical record.
- [day-3/](day-3/) — retained historical record.

## Grounding calibration campaigns

These are calibration and pilot records, not headline results, and none carries a milestone gate.
Counts are top-level entries before this map was added; status phrases are copied from the
[evidence index](../docs/evidence-index.md) or the linked historical report.

| Prefix | Top-level entries | Design record | Status |
|---|---|---|---|
| `grounding-v3*` | 48 | [Historical v3 report](grounding-v3-haiku-gemini-report.md) | Historical, non-canonical evidence. |
| `grounding-v4-pilot*` | 9 | — | frozen evidence |
| `grounding-v4b*` | 20 | — | frozen evidence |
| `grounding-v4c*` | 26 | — | frozen evidence |
| `grounding-v5*` | 70 | [v5 benchmark design](../docs/v5-benchmark-design.md) | These runs do not constitute a completed confirmatory benchmark or a v5 gate. |

The D5.9 Haiku freeze successor's
[owner exception](grounding-v5-d59-haiku-freeze/owner-exception.json) and
[execution plan](grounding-v5-d59-haiku-freeze/execution-plan.json) record the narrow
OS-sandbox exception and proposed limits. They do not authorize a model call: execution is
disabled and the approved attempt and wire-request caps are zero.

The [D5.9 pre-registration record](grounding-v5-d59-freeze/analysis-plan.md) keeps the
frozen analysis plan and stop rules beside the D5.9 evidence.

**Naming conventions**

- `-pre-review`: the original v4b Luna pilot collection, kept after review found an inconsistent amount in two captured triage scenarios; the canonical files are the corrected rerun (commit `1da5d6e`).
- `-errata`: correct interpretation of immutable evidence without rewriting approved plans or run summaries; see the [calibration errata](grounding-v5-d56-gemini-qwen-v3-calibration-evidence-errata.json).
- `-vN` suffixes: retained; see the file header.
- `SUPERSEDED-SOURCES`: records changed layout sources while retaining the frozen earlier capture; see the [source notice](grounding-capture.SUPERSEDED-SOURCES.md).
- `luna` / `terra`: model codenames in [codex_cli_policy.py](../pixelgym/grounding/v5/codex_cli_policy.py), not hosts.

## Release-hosted evidence images

The PNGs in the ten sets below are not in the tree. They are assets of the `evidence-images-v1`
GitHub release, one `<set>-images.tar.gz` archive per set. Each set keeps a checked-in
`images.manifest.json` that lists every PNG's relative path, byte size, and SHA-256, so digests
recorded in capture and results files still bind to a manifest entry without the images. All
JSON, JSONL, and Markdown files in these directories stay in the tree. The PNGs also remain in
repository history before their removal.

| Set | PNG files | Bytes |
|---|---|---|
| `day-2/` | 130 | 16,902,874 |
| `grounding-v3a/` | 62 | 3,925,290 |
| `grounding-v3b/` | 62 | 4,178,743 |
| `grounding-v3c/` | 62 | 4,811,038 |
| `grounding-v4-pilot/` | 32 | 3,727,864 |
| `grounding-v4b-pilot/` | 200 | 12,139,156 |
| `grounding-v4c-pilot/` | 772 | 54,471,808 |
| `grounding-v5-d56-twinb-audit/` | 43 | 1,595,885 |
| `grounding-v5-development-sample/` | 20 | 1,633,075 |
| `platform/` | 25 | 3,601,988 |
| **Total** | **1,408** | **106,987,721** |

To restore them, run from the repository root:

```bash
.venv/bin/python scripts/fetch_evidence_images.py            # all sets
.venv/bin/python scripts/fetch_evidence_images.py --set grounding-v4c-pilot
```

The script downloads with `gh release download`, checks every archive member against the
manifest before writing anything, and refuses to overwrite an existing file whose bytes differ.
Any mismatch exits non-zero. `--dir <path>` reads archives already downloaded to `<path>`
instead. `.venv/bin/python scripts/package_evidence_images.py verify` checks fetched PNGs against
the manifests.

The canonical v1 set in [grounding/](grounding/), the
[day-2-rev-2026-09-06-issues-95-101/](day-2-rev-2026-09-06-issues-95-101/) reset evidence, the
`grounding-v2/` contact sheets, and the demo GIF stay in the tree.

## Release and process records

- [public-release/](public-release/) — release-review records; [latest inventory and privacy refresh](public-release/release-review-2026-09-12.md).
- [public-release-inventory.json](public-release-inventory.json) — revision-bound tracked-file, link, licensing, redaction, and reachable-history inventory.
- [agent-assisted-workflow-history.json](agent-assisted-workflow-history.json) — agent-assisted workflow history.

## How to verify

Run `.venv/bin/python scripts/verify_grounding_report.py` from the repository root to recompute the
headline and verify stored hashes without changing tracked files.

`.venv/bin/python scripts/verify_immutable_artifacts.py` is the entry point for verifying pinned
candidate artifacts without parsing, scoring, or calling a provider; it requires `--database` and
storage configuration (`--local-root` or `PIXELGYM_IMMUTABLE_BUCKET`), with invocation details
available through `--help`.
