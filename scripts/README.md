# Scripts

Every script in this directory, what it does, and what it needs. Run scripts from the repository
root as modules or files with the project virtual environment active.

**Needs** says whether a script requires OSWorld, a browser, Docker, or a paid provider. "Paid
provider" covers both metered API calls and subscription model CLIs; those scripts only spend
after an explicit, digest-bound owner approval, and most have a no-call planning or verification
mode. "None" means the script reads and writes local files only (a few also run `git` or `gh`, as
noted).

**Frozen reproduction entry point** is "yes" when the script regenerates or verifies checked-in
evidence from stored inputs without new model calls. See [docs/reproduction.md](../docs/reproduction.md)
and [docs/evidence-index.md](../docs/evidence-index.md) for the evidence each one covers.

## Environment and validation

| Script | Purpose | Inputs | Outputs | Needs | Frozen reproduction entry point |
| --- | --- | --- | --- | --- | --- |
| `demo_fake_backend.py` | Run `PixelGuiEnv` on the fake backend and print an incomplete-form reward trace | `--seed` | stdout; optional `--screenshot` PNG | none | no |
| `golden_trajectory.py` | Generate, verify, and report the frozen golden trajectory | `--seed`, `--fixture` | golden trajectory fixture and report | none | yes |
| `validate_vendor_form_browser_boundary.py` | Run and store vendor-form browser-boundary evidence | `--seed` | `--output` JSON | browser | no |
| `prepare_osworld_docker.py` | Prepare the pinned local Docker host for OSWorld-V2 | `--cache-dir` | local Docker host setup | OSWorld, Docker | no |
| `smoke_osworld_reset.py` | Capture one real `PixelGuiEnv` reset through the local OSWorld Docker host | `--guest-image` | reset screenshot and evidence JSON under `artifacts/day-2/` | OSWorld, Docker | no |
| `osworld_space_smoke.py` | Run a bounded action/observation and empty-submit smoke on real OSWorld | `--guest-image` | `--output` JSON | OSWorld, Docker | no |
| `osworld_golden_trajectory.py` | Generate, check, or record the seed-7 golden trajectory on OSWorld | `--seed`, `--fixture`, `--guest-image` | `artifacts/day-2/real-golden` | OSWorld, Docker, browser | no |
| `validate_day2.py` | Run environment and OSWorld validators and store structured evidence | `--golden`, `--preparation`, `--guest-image` | `artifacts/day-2/raw`, `artifacts/validation-report.json` | OSWorld, Docker | no |
| `generate_validation_report.py` | Render Markdown from stored validation JSON without rerunning checks | `artifacts/validation-report.json` | `artifacts/validation-report.md` | none | yes |
| `measure_fake_throughput.py` | Measure fake-backend steps/s, reset latency, and vectorized throughput for both renderers, and check frame byte identity | `--steps`, `--repeats`, `--resets`, `--vector-envs` | `artifacts/throughput/fake-throughput.json` | none (runs `git`) | no |
| `generate_throughput_report.py` | Render Markdown from stored throughput JSON without re-measuring | `artifacts/throughput/fake-throughput.json` | `artifacts/throughput/REPORT.md` | none | yes |
| `run_browser_differential_evidence.py` | Record seeded fake-versus-Chromium differential runs and the acknowledgement-barrier controls as structured evidence | `--output`, `--hypothesis-seeds`, `--examples`, `--max-actions` | `--output` JSON (`artifacts/browser-differential-v1/evidence.json`) | browser (runs `git`) | no |
| `generate_browser_differential_report.py` | Render Markdown from stored differential evidence without rerunning it | `--input`, `--output` | `artifacts/browser-differential-v1/REPORT.md` | none | yes |
| `osworld_guest_check.py` | One guest check of the current bundle: reset acknowledgement counts and pointer-park output, golden replay, fake-versus-guest cases, oracle frame/action pairs; records each provider close | `OUTPUT`, `--guest-image`, `--budget-minutes` | `OUTPUT/results.json` | OSWorld, Docker, browser (runs `git`) | no |
| `run_chromium_reset_determinism.py` | Reset the real page in local Playwright Chromium for 8+ seeds × 5+ resets; store every frame's SHA-256, semantic digests, and raw differences of differing pairs | `--output`, `--frames-dir`, `--seeds`, `--resets` | `--output` JSON; optional reset-0 PNGs | browser (runs `git`) | no |
| `generate_chromium_reset_determinism_report.py` | Generate the Chromium reset-determinism report from stored per-host evidence, with cross-host hash and raw pixel comparison | evidence JSON files, `--output` | `--output` Markdown (`artifacts/chromium-reset-determinism-v1/REPORT.md`) | none | no |
| `osworld_reset_determinism.py` | Guest counterpart of the Chromium recorder: seeds × resets through `OSWorldBackend` within a time budget, with integration metadata and the provider close recorded | `OUTPUT`, `--guest-image`, `--seeds`, `--resets`, `--budget-minutes` | `OUTPUT/results.json`, differing-frame PNGs | OSWorld, Docker, browser (runs `git`) | no |
| `generate_osworld_reset_determinism_report.py` | Generate the guest reset-determinism report from stored run folders only: per-seed hash counts, raw differences, integration metadata, provider close, and a check that each saved PNG decodes to its recorded hash | run folders, `--output` | `--output` Markdown (`artifacts/osworld-reset-determinism-2026-11-15-report.md`) | none | no |
| `run_bc_experiment.py` | Train behaviour-cloning policies from scripted-oracle demonstrations on the fake backend and evaluate them teacher-forced and closed-loop | `--demo-counts`, `--training-seeds`, `--steps`, `--processes` | `artifacts/bc-experiment/results.json` (cache in `.cache/bc-experiment/`) | `train` extra (`torch`); runs `git` | no |
| `generate_bc_report.py` | Render the BC report and learning curve from stored results without re-running | `artifacts/bc-experiment/results.json` | `artifacts/bc-experiment/REPORT.md`, `artifacts/bc-experiment/curve.svg` | none | yes |
| `generate_bc_report_v2.py` | Render a BC v2 report from its stored results without re-running; the Limits section is computed from the results or states the stored design | `--input` (a v2 `results.json`) | `REPORT.md` beside the input | none (imports the task generator) | yes |
| `generate_bc_report_v3.py` | Render the BC v3 report from its stored results, beside version 2's stored results and diagnosis, without re-running | `--input` (a v3 `results.json`), `--output` | `REPORT.md` beside the input | none (imports the v2 report generator) | yes |
| `run_bc_experiment_v2.py` | Behaviour cloning v2: sanity gates, baselines, a standard and a name-holdout split, and a pixel-only policy whose click head has global context; phases `gates`, `small`, `grid` | phase, `--output-dir`, `--processes` | `artifacts/bc-experiment-v2/` (`results.json`, per-frame test predictions; weights and demo cache in `.cache/bc-experiment-v2/`) | `train` extra (`torch`); runs `git` | no |
| `run_bc_experiment_v3.py` | Behaviour cloning v3: the v2 design at 256 demonstrations, trained until validation accuracy stops improving; one process per run | `gates`, `train --split --training-seed`, `assemble`; `--output-dir`, `--processes` | `artifacts/bc-experiment-v3/` (gates, one record and one prediction file per run, `results.json`; weights in `.cache/bc-experiment-v3/`, demo cache in `.cache/bc-experiment-v2/`) | torch (`train` extra) (runs `git`) | no |
| `diagnose_bc_v2.py` | Diagnose the BC v2 null result from stored predictions and digest-verified stored weights (no training): key accuracy by field, position and card-blind agreement; click errors by widget; first wrong action per closed-loop episode | `--weights-dir`, `--processes`, `--output` | `artifacts/bc-diagnosis-v1/diagnosis.json` | torch (`train` extra) (runs `git`) | no |
| `probe_bc_v2.py` | Three BC v2 probes, each storing its configuration: request-card legibility at policy and full resolution, convergence continuation of one run, and key-copy capacity on one episode | subcommand `legibility`, `convergence`, or `copy`; `--weights-dir` | `artifacts/bc-diagnosis-v1/probes/<probe>.json` | torch (`train` extra) (runs `git`) | no |
| `generate_bc_diagnosis_report.py` | Generate the BC v2 diagnosis report from the stored diagnosis and probe JSON without re-running | `--repository-root` | `artifacts/bc-diagnosis-v1/REPORT.md` | none | no |
| `retain_v5_evidence.py` | Capture stopped evidence outside Git, verify a backup, restore, and check cleanup preconditions | `capture`, `verify`, `restore`, `check-cleanup`; explicit source/archive/backup paths and expected digest | private archive directories and cleanup receipt; never deletes source | none | no |
| `validate_evidence_retention.py` | Run seven fixed scripted cases and verify both restored copies using retained source; render reports from stored observations | `run --store --backup-store --run-id --public-output`; `verify` or `report --run` | private run, archives, receipt, and safe public projection | none (runs local Python and `git`) | no |
| `verify_retention_bundle.py` | Verify public projection/receipt/source bindings and reproduce Markdown without private journals or replay | `--bundle` | stdout JSON; never changes files | none | yes |
| `render_s7_retention_record.py` | Render an S7 retention record's `REPORT.md` from its `recovery.json`, or check that a checked-in report equals that rendering; fails closed on any internal disagreement | `--record recovery.json [--check REPORT.md]` | stdout Markdown or a match confirmation; never changes files | none | yes |
| `build_s8_evidence_record.py` | Build the S8 rehearsal evidence record from the private sealed S7 and S8 evidence, archive receipts, and retained logs plus the checked-in operator statements, or check that the checked-in record equals that build; raises on a missing private input or on evidence that disagrees with itself | private evidence roots (defaults under the operator's state directory), `operator-statements.json`, `[--check]` | `artifacts/evidence-s8-rehearsal-20261119/record.json`, or a match confirmation with `--check` | the private S7/S8 evidence; no network | no |
| `build_s8_supplement_record.py` | Build the S8 rollback-for-exhaustion supplement evidence record from the private sealed S7 qualification and S8 supplement state, archive receipts, command logs, and Backblaze logs plus the checked-in operator statements, or check that the checked-in record equals that build; raises on a missing private input or on stored digests that disagree, and records outcomes (the refusal, send counts, Backblaze reconciliation, drill step exits) as observed; adds the 2026-12-05 restore drill and its 2026-12-12 Backblaze rerun, and refuses checked-in drill copies that differ from their private sources | private evidence roots (defaults under the operator's state directory), `operator-statements.json`, `[--check]` | `artifacts/evidence-s8-supplement-20261123/record.json`, or a match confirmation with `--check` | the private S7/S8 supplement evidence; no network | no |
| `backup_evidence_lfs.py` | Back up to a private GitHub LFS repository and verify a fresh download and restore; render a report from stored receipts | `backup --archive` or `restore --commit`; repository, expected digest, recent $0 budget observation, new destination and receipt; optional fixed scripted verifier; offline `report --receipt --bundle` | private remote archive, restored files, receipt, or stdout Markdown | authenticated `gh`, Git, Git LFS for transfers; report needs none | no |

## Grounding v1 and v2

| Script | Purpose | Inputs | Outputs | Needs | Frozen reproduction entry point |
| --- | --- | --- | --- | --- | --- |
| `capture_grounding_dataset.py` | Capture and validate the frozen grounding benchmark | task app | grounding dataset | browser | no |
| `build_grounding_benchmark_v2.py` | Build the balanced v2 benchmark from the checked-in v1 capture assets | v1 capture assets | v2 benchmark files | none | yes |
| `run_grounding_evaluation.py` | Run or plan the frozen grounding evaluation with an explicit call cap | `--provider`, `--pilot`/`--full`, `--max-new-calls` | predictions JSONL at `--output`; `--plan-only` makes no calls | paid provider | no |
| `generate_grounding_report.py` | Recreate grounding statistics, figures, gallery, and report without model calls | predictions, error review, results | `artifacts/grounding-report.md` and figures | none | yes |
| `verify_grounding_report.py` | Verify the canonical grounding report from frozen evidence without writing files | frozen grounding evidence | exit status | none | yes |
| `generate_grounding_report_v2.py` | Write the grounding report v2 and its provenance from frozen evidence without model calls | `--repository-root`, `--output-dir` | report v2 and provenance files | none | yes |
| `verify_grounding_report_v2.py` | Verify the grounding report v2 and its provenance regenerate byte-identically, without writing files | `--repository-root` | exit status | none | yes |
| `generate_grounding_clustered_analysis.py` | Generate the target-clustered supplement to the frozen v1 analysis | frozen results and predictions | `artifacts/grounding-clustered-analysis-v1.{json,md}` | none | yes |
| `generate_grounding_clustered_analysis_v2.py` | Generate v2 of the clustered supplement: v1's numbers recomputed, with the allocation read from the dataset and stated in full | frozen results, predictions, and dataset | `artifacts/grounding-clustered-analysis-v2.{json,md}` | none | yes |
| `generate_grounding_ambiguity_split.py` | Split the frozen v1 raw-coordinate misses by whether they land on the read-only request card in the target's row, with strict and forgiving deltas | frozen results, predictions, and error-review decisions | `artifacts/grounding-ambiguity-split-v1.{json,md}` | none | yes |
| `generate_grounding_lookup_baseline.py` | Score a no-image lookup by instruction text on the frozen v1 dataset, leaving one task seed out, through the frozen parser and scorer | frozen dataset, overlays, results, and protocol | `artifacts/grounding-lookup-baseline-v1.{json,md}` | none | yes |
| `grounding_layout_control.py` | Run the [offline layout control](../docs/grounding-layout-control.md) with `python -m scripts.grounding_layout_control` | in-process form, seeded layouts and shuffled marks | `artifacts/grounding-layout-control-v1.json` | none | no |
| `prepare_randomized_grounding.py` | Verify the [three-condition freeze](../docs/randomized-grounding.md) or create its plan once with `--freeze` | layout control, version 1 frames and pinned policy sources | `artifacts/grounding-randomized-v4/plan.json` | none | yes |
| `run_randomized_grounding.py` | Rehearse offline by default, print a blank phase ticket or lost-call decision, or run one approved phase | verified plan and frames, phase approval for execution | offline summary or private SQLite journal | paid provider only with `execute` | no |
| `report_randomized_grounding.py` | Summarize a completed pilot or full run with per-condition counts and paired differences | verified experiment and private journal | response-free JSON on stdout | none | no |
| `record_randomized_grounding_results.py` | Recompute the [recorded results](../docs/randomized-grounding.md#results) from their case lists, or write the file once from the private journal with `--write` | verified experiment and results file, or private journal with `--write` | `artifacts/grounding-randomized-v4/results.json` with `--write` | none | yes |
| `generate_v5_stateless_chance_ceiling.py` | Compare the v5 stateless arm's successes in the three D5.9 campaigns with the chance level of its two deferred three-way choices | frozen D5.9 task manifest and campaign reports | `artifacts/grounding-v5-stateless-chance-ceiling-v1.{json,md}` | none | yes |
| `generate_v5_stateless_chance_ceiling_v2.py` | Repeat the v1 chance-level supplement unchanged and add the best fixed label-order rule pair, selected in-sample | frozen D5.9 task manifest and campaign reports | `artifacts/grounding-v5-stateless-chance-ceiling-v2.{json,md}` | none | yes |
| `admit_v5_reference_visible.py` | Check the [reference-visible v5 control](../docs/v5-stateless-control-proposal.md) against its stored admission record, or write the record once with `--write`; run as `python -m scripts.admit_v5_reference_visible` | frozen D5.9 seeds, in-process backend | `artifacts/grounding-v5-reference-visible-v1/admission.json` | none | yes |
| `generate_v5_retry_sensitivity.py` | Post hoc: count retried attempts per campaign, phase, arm and failure class, and give each arm as recorded and with retried episodes counted as failures | three D5.9 campaign reports and their execution plans | `artifacts/grounding-v5-retry-sensitivity-v1.{json,md}` | none | yes |
| `verify_v5_retry_sensitivity.py` | Verify the retry-sensitivity supplement regenerates byte for byte, without writing files | `--repository-root` | exit status | none | yes |
| `measure_grounding_maintenance.py` | Compare grounding maintenance surfaces and built-wheel contents at two revisions | `--before-revision`, `--after-revision` | stdout JSON | none (runs `git`) | no |

## Release evidence

| Script | Purpose | Inputs | Outputs | Needs | Frozen reproduction entry point |
| --- | --- | --- | --- | --- | --- |
| `release_observations.py` | Library: collect raw grounding-release observations with no verdict | checked-in release evidence | used by `collect_release_observations.py` | none | no |
| `collect_release_observations.py` | Print raw grounding-release evidence without declaring a verdict | checked-in release evidence | stdout or `--output` JSON | none | no |
| `run_clean_install_check.py` | Capture raw clean-install command evidence without issuing a verdict | repository checkout | `artifacts/day-3/release/clean-install.json` | none | no |
| `inventory_public_release.py` | Inventory public-release links, redaction risks, and restricted evidence surfaces | `--root`, `--mode` | stdout JSON | none | no |
| `generate_workflow_history_evidence.py` | Generate bounded Git and GitHub workflow-history evidence | `--repository`, `--end-ref` | `artifacts/agent-assisted-workflow-history.json` | none (runs `git` and `gh`) | no |
| `package_evidence_images.py` | Package release-hosted evidence PNGs into deterministic archives | `artifacts/*/images.manifest.json` and PNGs | archives and `SHA256SUMS` in `dist/` | none | no |
| `fetch_evidence_images.py` | Restore release-hosted evidence PNGs and verify them against the manifests | `--tag`, `--repo`, `--set` | PNGs under `artifacts/` | none (downloads a GitHub release) | yes |

## Platform (Milestone 4)

| Script | Purpose | Inputs | Outputs | Needs | Frozen reproduction entry point |
| --- | --- | --- | --- | --- | --- |
| `platform_compose.py` | Run the local platform stack with derived, build-bound source provenance | repository checkout | running local stack | Docker | no |
| `platform_migrate.py` | Run the control-plane migration exactly once before serving | `--database` | migrated database | none | no |
| `s7_serving.py` | Freeze and qualify the approved capped scripted packages; verify retained evidence or render stored reports; exposes no activation or publication command | `prepare --run --run-id --approval [--source] (--no-predecessors or --expected-predecessor-sends N --predecessor-archive PATH=sha256:DIGEST ...)`, `qualify --run [--source]`, `verify --run`, `report --run` | private plans, journals, package/gate digests, verification JSON, or stdout report | local Git; qualification requires Darwin OS sandbox; no network or model | no |
| `s8_rehearsal.py` | Prepare, run, verify, and report the owner-approved S8 scripted serving rehearsal over a sealed S7 qualification; consumes an owner approval document, fake sends only, no publication command | `prepare --qualification --state --approval [--source]`, `run --state [--source] [--listener-port N]`, `verify --state [--qualification]`, `report --state` | private state directory (ledger backup, control ledger, journals, caller ledgers, lifecycle, verification, acceptance checks) or stdout report | local Git; run requires the Darwin OS sandbox; loopback listener only when requested (that mode permits internet sockets for `127.0.0.1`/`::1` only); no network or model | no |
| `platform_demo.py` | Prepare the two demo candidates plus a no-cost rollback seed | `--database`, `--fixture` | control-plane records | none | no |
| `capture_platform_api.py` | Append a redacted lifecycle API exchange to the platform transcript | `--base-url`, `--candidate-id`, `--image`, `--target` | `artifacts/platform/demo-api-transcript.jsonl` | none (needs the running local stack) | no |
| `capture_d412_metaflow_resume.py` | Capture structured Metaflow resume ledgers from the real local runtime | `--repository-root` | resume ledgers | none (runs local Metaflow) | no |
| `record_gate_command.py` | Record one platform-gate command as redacted raw evidence without judging it | command, `--cwd`, `--redact-path` | `--output` JSON | none | no |
| `export_platform_evidence.py` | Export reviewer-safe lifecycle evidence from stored control-plane records | `--database` | `--output` directory under `artifacts/platform` | none | no |
| `verify_immutable_artifacts.py` | Verify pinned candidate artifacts without parsing, scoring, or calling a provider | `--database`, `--local-root` | `--output` JSON | none | no |
| `generate_d412_evidence_report.py` | Index stored platform-gate observations without rerunning or judging them | `--evidence-dir` | `artifacts/platform/EVIDENCE_REVIEW.md` | none | yes |

## Grounding v5: planning, calibration, and smoke runs

| Script | Purpose | Inputs | Outputs | Needs | Frozen reproduction entry point |
| --- | --- | --- | --- | --- | --- |
| `run_grounding_v5_calibration.py` | Validate or execute one versioned manifest-driven grounding plan | `--plan`, `--approved-plan-sha256` | run directory from the plan; `--validate-only` makes no calls | paid provider | no |
| `run_grounding_v5_provider_smoke.py` | Plan or execute one approved development-only smoke request | `--plan`, `--approved-plan-sha256`, `--maximum-spend-usd` | `--output`; `--plan-only` makes no calls | paid provider | no |
| `run_grounding_v5_calibration_pilot.py` | Plan or execute the approved bounded calibration pilot | `--plan`, `--approved-plan-sha256` | `--output`; `--plan-only` makes no calls | paid provider | no |
| `run_grounding_v5_expanded_calibration.py` | Plan or execute the approved full-episode calibration expansion | `--plan`, `--approved-plan-sha256` | `--output`; `--plan-only` makes no calls | paid provider | no |
| `run_grounding_v5_panel_smoke.py` | Plan or execute the exact four-call D5.6 panel integration smoke | `--plan`, `--approved-plan-sha256` | `--output`; `--plan-only` makes no calls | paid provider | no |
| `record_grounding_v5_d56_retained_development_runs.py` | Record digest-only entries for retained D5.6 development runs | D5.6 plan and run summaries | `artifacts/grounding-v5-d56-retained-development-runs.json` | none | yes |
| `publish_grounding_v5_d56_completed_calibrations.py` | Publish completed D5.6 calibrations from committed, response-free evidence | committed D5.6 evidence | `artifacts/grounding-v5-d56-*`; `--verify` checks them | none | yes |
| `publish_grounding_v5_calibration_supplement.py` | Reproduce response-free calibration results without journals or provider calls | committed calibration evidence | `artifacts/grounding-v5-calibration-supplement/` | none | yes |

## Grounding v5: D5.8 design and calibration

| Script | Purpose | Inputs | Outputs | Needs | Frozen reproduction entry point |
| --- | --- | --- | --- | --- | --- |
| `prepare_grounding_v5_memory.py` | Generate response-free development admission and the non-executable D5.8 pilot plan | task generator, price snapshot | `artifacts/grounding-v5-d58-design/memory-repair`; `--verify` checks it | none | yes |
| `run_grounding_v5_memory_pilot.py` | Prepare, execute once, or report the approved twenty-call D5.8 memory pilot | pilot plan, `--approved-plan-digest` | `artifacts/grounding-v5-d58-calibration-pilot` | paid provider | no |
| `run_grounding_v5_memory_calibration.py` | Admit, freeze, execute, and report the approved full D5.8 matched calibration | pilot evidence, `--approved-plan-digest` | D5.8 full-calibration directory | paid provider | no |
| `verify_grounding_v5_full_calibration.py` | Verify the D5.8 full calibration with checks that stay active under `python -O` | `artifacts/grounding-v5-d58-full-calibration`, optional `--journal` | exit status | none | yes |
| `run_grounding_v5_gemini38_calibration.py` | Freeze and execute the owner-approved Gemini 3.8 comparison | `--approved-plan-digest` | `artifacts/grounding-v5-d58-gemini38-calibration` | paid provider | no |
| `verify_d58_gemini38_calibration.py` | Verify the closed Gemini 3.8 calibration evidence against its analysis and manifest | calibration directory, optional `--journal` | exit status; `--record` writes the analysis once | none | yes |
| `run_grounding_v5_focus_diagnostic.py` | Prepare and execute the approved twenty-call focus/timeout repair diagnostic | `--approved-plan-digest` | `artifacts/grounding-v5-d58-focus-diagnostic` | paid provider | no |
| `run_grounding_v5_focus_calibration.py` | Freeze and execute the approved focus-repaired calibration | `--approved-plan-digest` | `artifacts/grounding-v5-d58-focus-calibration` | paid provider | no |
| `run_grounding_v5_focus_continuation.py` | Continue untouched focus-calibration assignments under the approved budget | `--approved-plan-digest` | `artifacts/grounding-v5-d58-focus-continuation` | paid provider | no |
| `run_grounding_v5_reliable_diagnostic.py` | Source-bound reliability diagnostic under a capped send count and budget | `--approved-plan-digest` | `artifacts/grounding-v5-d58-reliable-diagnostic` | paid provider | no |
| `run_grounding_v5_reliable_continuation.py` | Run the untouched assignments with the repaired transport under the shared ceiling | `--approved-plan-digest` | `artifacts/grounding-v5-d58-reliable-continuation` | paid provider | no |
| `verify_d58_reliable_continuation.py` | Audit the repaired-transport continuation and its exact file manifest | continuation directory, optional `--journal` | exit status | none | yes |
| `run_grounding_v5_reliable_extension.py` | Continue untouched assignments within the approved total budget | `--approved-plan-digest` | `artifacts/grounding-v5-d58-reliable-extension` | paid provider | no |
| `run_grounding_v5_owner_budget_continuation.py` | Continue untouched assignments with the owner-approved zero unresolved holds | `--approved-plan-digest` | `artifacts/grounding-v5-d58-owner-budget-continuation` | paid provider | no |
| `verify_d58_owner_budget_continuation.py` | Audit the owner budget adjustment, its reconciliation, and the continued calibration | owner-budget evidence, optional `--journal` | exit status | none | yes |
| `verify_d58_at_revision.py` | Run a closed D5.8 verifier at its recorded source revision in a temporary tree | evidence directory name, optional `--journal` | verifier result JSON | none (runs `git archive`) | yes |
| `run_grounding_v5_cli_memory.py` | Prepare and run the PR196 CLI calibration, one model per process | `--model`, `--approval-file` | `--output` run directory | paid provider | no |
| `publish_pr196_calibration.py` | Audit restricted PR196 journals and publish response-free calibration evidence | restricted journals (`--export`) | `artifacts/grounding-v5-pr196-calibration`; `--verify` checks it | none | yes |
| `publish_haiku_cli_replication.py` | Publish and verify the response-free Haiku CLI calibration evidence | restricted journals (`--export`) | `artifacts/grounding-v5-haiku-cli-replication`; `--verify` checks it | none | yes |
| `prepare_grounding_v5_review_corrections.py` | Publish response-free corrections without replacing frozen calibration bundles | frozen calibration bundles | `artifacts/grounding-v5-d58-review-corrections`; `--verify` checks it | none | yes |
| `prepare_grounding_v5_power_report.py` | Render corrected prospective prose from frozen structured evidence | `artifacts/grounding-v5-d58-final-design/power.json` | review-corrections report; `--verify` checks it | none | yes |
| `prepare_grounding_v5_d58_haiku_successor.py` | Build the response-free Haiku successor to the D5.8 power calculation | D5.8 design evidence | `artifacts/grounding-v5-d58-haiku-successor`; `--verify` checks it | none | yes |

## Grounding v5: D5.9 confirmatory run

| Script | Purpose | Inputs | Outputs | Needs | Frozen reproduction entry point |
| --- | --- | --- | --- | --- | --- |
| `prepare_grounding_v5_d59_freeze.py` | Build or verify the response-free D5.9 freeze artifacts | `--source-revision` | `artifacts/grounding-v5-d59-freeze`; `--verify` checks it | none | yes |
| `prepare_grounding_v5_d59_haiku_selection.py` | Build or verify the response-free D5.9 Haiku owner-selection record | Haiku successor analysis | `artifacts/grounding-v5-d59-haiku-selection`; `--verify` checks it | none | yes |
| `prepare_grounding_v5_d59_haiku_freeze.py` | Build or verify the response-free D5.9 Haiku freeze successor | `--source-revision` | `artifacts/grounding-v5-d59-haiku-freeze`; `--verify` checks it | none | yes |
| `run_grounding_v5_d59_haiku.py` | Prepare or execute the exactly approved Haiku D5.9 confirmatory campaign | freeze artifacts, owner approval | `--output` run directory | paid provider | no |
| `prepare_grounding_v5_d59_haiku_retry_successor.py` | Audit the stopped D5.9 run and build its no-call API-retry successor | `--source-revision`, `--private-evidence` | successor plan; `--verify` checks it | none | yes |
| `d59_haiku_retry_execution.py` | Library: exact authorization and runtime binding for the retry successor | owner approval, execution plan | used by `run_grounding_v5_d59_haiku_retry_successor.py` | none | no |
| `run_grounding_v5_d59_haiku_retry_successor.py` | Prepare or execute the exactly approved Haiku D5.9 retry successor | successor plan, owner approval | run directory | paid provider | no |
| `prepare_grounding_v5_d59_haiku_network_retry.py` | Prepare or verify the response-free counted-network-retry D5.9 successor | `--source-revision` | successor plan; `--verify` checks it | none | yes |
| `run_grounding_v5_d59_haiku_network_retry.py` | Execute a separately approved D5.9 plan with counted connection-reset retries | `--approval` | `--output` run directory | paid provider | no |
| `report_grounding_v5_d59_haiku.py` | Publish an allowlisted D5.9 result projection without raw responses | `--input` run directory | `--output` projection; `--verify` checks it | none | yes |
| `analyze_grounding_v5_d59.py` | Generate the D5.9 confirmatory analysis from the public result projection | `artifacts/grounding-v5-d59-haiku-results`, execution plan | confirmatory analysis JSON and Markdown; `--check` verifies them | none | yes |
| `report_grounding_v5_d59_replication.py` | Audit retained replication journals and both archives read-only; export full and pilot results separately without responses | `--input` run root, `--archive`, `--backup` | `--output` projections; `--verify` checks them | private retained evidence; no credentials or model calls | yes |
| `analyze_grounding_v5_d59_replication.py` | Apply the frozen statistical analysis to audited replication results and report both historical and replication estimates | replication projections, frozen plan, historical analysis | replication analysis JSON and Markdown; `--check` verifies them | none | yes |
| `report_grounding_v5_d59_extraction.py` | Audit the retained parser-sensitivity campaign and apply frozen statistical mechanics, with all five unresolved timeouts disclosed and original results preserved | `audit --input --archive --backup`; `analyze` | separate successor projections and sensitivity analysis; `audit --verify` and `analyze --check` | private retained evidence for audit; no credentials, network or model calls | yes |
| `restore_grounding_v5_d510.py` | Restore pilot and full parser-sensitivity evidence from both local copies and reproduce their published audited projections without changing restored bytes | `--run`, `--archive`, `--backup`, fresh `--destination`, `--output` | private restored directories and a response-free restore receipt | existing private archives; no authentication or model calls | yes |
| `observe_b2_object_lock.py` | Read-only listing of a private Backblaze B2 bucket's Object Lock configuration and per-file retention for off-host evidence copies | bucket path prefixes; `BACKBLAZE_KEY_ID`, `BACKBLAZE_APPLICATION_KEY`, `BACKBLAZE_BUCKET_NAME` from the environment | observation JSON on stdout (names, sizes, SHA-1, retention mode and retain-until) | network access to Backblaze; credentials never printed; no model calls, uploads or deletions | yes |
| `analyze_grounding_v5_d59_replication_prose_signature.py` | Exploratory read-only pass over the retained replication attempt journal: shape of every rejected response, failure reasons, task stage, and last committed action, published as counts only | private `attempts.sqlite` (`--journal`), replication projection | `prose-signature-diagnostic.json` and `.md`; `--check` verifies them | none | yes |
| `generate_d510_evidence_report.py` | Index stored D5.10 gate command records against the checklist map without rerunning or judging them | `render --evidence-dir`; `scan --path` | `REPORT.md`, `evidence-manifest.json`, `redaction-scan.json` in the evidence directory; `scan` prints counts only | none | yes |
| `verify_v5_at_revision.py` | Verify the eight frozen packages identified by records 27, 42–44, 46, 48–50 of the superseded b0f00f8d D5.10 package (retained in Git history) against historical source | one or more original record numbers, or `all`; optional `--output` | raw JSON and exit status; never overwrites an output | local Git history, dev dependencies; no credentials | yes |
| `diagnose_grounding_v5_d59_action_extraction.py` | Compare original and opt-in parsers on retained canonical responses without replaying actions | `--journal` read-only SQLite input | response-free offline diagnostic JSON | retained local evidence; no CLI or model calls | yes |
| `prepare_grounding_v5_d59_extraction.py` | Prepare or verify a separate disabled post-hoc parser-sensitivity candidate | `--source-revision`; `--verify` | successor plan and exact changed-field inventory | none; uses frozen runtime identity without probing | yes |
| `prepare_grounding_v5_d59_replication.py` | Prepare or verify the no-call D5.9 replication freeze candidate | `--source-revision`; `--verify` | `artifacts/grounding-v5-d59-replication/execution-plan.json` | installed `claude` for `--version` and `--help` when preparing; none when verifying; no login, no provider call | yes |
| `run_grounding_v5_d59_replication.py` | Prepare or execute one approved phase (`pilot` or `full`) of the D5.9 replication under the kernel sandbox, then capture the run into the retention archive and backup | `prepare`/`execute`, `--phase`, `--output`, `--approval`, `--retention-archive`, `--retention-backup` | bound inputs, journals, `summary.json`, retention receipt | route login in the runner environment, Darwin `sandbox-exec`, subscription | no |
| `probe_grounding_v5_cli_sandbox.py` | Launch the installed Claude Code CLI three times under the v5 kernel sandbox with a synthetic token and a refusing egress proxy, and print what it could reach | optional `--cli-executable`, `--timeout-seconds` | JSON probe result on stdout; exit 0 only when every expected observation holds | Darwin `sandbox-exec`, installed `claude`; no credentials, no provider call | no |

### Verify the frozen D5.10 inputs with historical source

The eight original commands compare source-bound artifacts with the checkout that runs them.
Later formatting and implementation changes can therefore produce a mismatch even when the frozen
artifact still reproduces with its original source. Use the historical entry point to check that
specific snapshot:

```sh
python -m scripts.verify_v5_at_revision 42 43 44
python -m scripts.verify_v5_at_revision all --output /tmp/v5-historical-new-run.json
```

Run from the repository root using its Python 3.12 development environment. The local Git object
database must contain the source revisions listed in the entry point and evidence revision
`b0f00f8dc0a5f588e62ce4846cf7ba9fab037f61`. A shallow checkout may lack those objects; the command
records the missing-object error and never fetches automatically. Choose a new output path for
each run. `--timeout-seconds` bounds each verifier process (default 1800 seconds).

This command verifies **archived artifacts at that evidence revision**, not modified artifacts in
the current working tree. It extracts historical source into temporary directories, checks the
recorded source-file hashes, runs only the fixed `--verify` entry points with an empty home and
allowlisted environment, and checks the artifact files for mutations. Record 46 includes full
192-task admission and takes several minutes. No provider CLI, credential probe, model call, or
private journal is needed. This is an offline reproduction workflow, not an OS sandbox claim.

The JSON preserves child exit statuses and full output. A setup failure or timeout has a null
child exit status and a `verification_errors` entry. The wrapper exits nonzero if any child fails,
times out, or changes artifacts; it continues collecting the other selected records. Source hashes
remain strict: the wrapper does not rewrite old bindings to match newer code.
