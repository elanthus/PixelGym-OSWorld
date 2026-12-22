# Behaviour cloning v3: train until validation accuracy stops improving

Generated from stored results `results.json`, recorded at revision `b4ff067604cfe40f066627c140e84219bfe34648` between `2026-12-22T08:26:44.429196+00:00` and `2026-12-22T21:29:51.453397+00:00` by `scripts/run_bc_experiment_v3.py`. The design is in [the proposal](../../docs/bc-v3-proposal.md).

The only change from version 2 is how long each run trains. Version 2 stopped at 6,000 steps. Version 3 stops after 6 validation evaluations without improvement, or at 60,000 steps.

Host: Darwin 27.0.0 (arm64); Python 3.12.16, NumPy 1.26.4, torch 2.15.0; device `mps`. Total time 14.0 h.

## Sanity gates

| Gate | Result | Passed |
| --- | --- | --- |
| Demonstrations regenerated from the v2 revision `72428d0` | 6/6 parts have the same SHA-256; seed lists equal: yes | yes |
| Key loss alone fits one episode's 105 key frames (1500 steps) | 99.0% key accuracy; at least 99.0% needed | yes |
| Overfit 30 training click frames | 30/30 correct; at least 29 needed | yes |
| One demonstration, replayed closed-loop on its own seed | success: yes | yes |
| Lookup table on the `name_holdout` test seeds | 50/50 episodes; 0 conflicting frames | yes |
| Lookup table on the `standard` test seeds | 50/50 episodes; 0 conflicting frames | yes |

## Training

| Run | Steps | Why it stopped | Selected step | Validation step accuracy | Time | Weights SHA-256 |
| --- | ---: | --- | ---: | ---: | ---: | --- |
| `standard-n256-seed0-converged` | 34000 | no improvement for the full patience | 31000 | 86.0% | 3.8 h | `d764579325620c79…` |
| `standard-n256-seed1-converged` | 29000 | no improvement for the full patience | 26000 | 85.8% | 3.4 h | `59c04743972dba09…` |
| `name_holdout-n256-seed0-converged` | 19500 | no improvement for the full patience | 16500 | 84.3% | 2.2 h | `93e7b7626c7b8f0d…` |
| `name_holdout-n256-seed1-converged` | 29500 | no improvement for the full patience | 26500 | 86.7% | 3.5 h | `f1d15dde78f169bd…` |

## Test results against version 2

Accuracy is on the oracle's own test frames. Successes and fields are from 50 closed-loop test episodes per run. Every run uses 256 demonstrations. The card-blind baseline uses privileged form state and never the request card.

### Split `standard`

| Policy | Action type | Click target | Key | Whole step | Successes | Fields |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| v2, training seed 0 | 99.5% | 83.8% | 56.0% | 57.7% | 0/50 | 0.96/7 |
| v3, training seed 0 | 99.9% | 99.7% | 84.8% | 85.8% | 0/50 | 3.60/7 |
| v2, training seed 1 | 99.5% | 84.6% | 55.0% | 56.7% | 0/50 | 0.96/7 |
| v3, training seed 1 | 100.0% | 99.2% | 84.8% | 85.7% | 0/50 | 3.68/7 |
| Baseline: always key | 93.1% | 0.0% | 6.9% | 6.4% | 0/50 | 0.48/7 |
| Baseline: constant click | 6.9% | 13.3% | 1.1% | 0.9% | 0/50 | 0.48/7 |
| Baseline: card blind | 100.0% | 0.0% | 81.3% | 75.7% | — | — |
| Baseline: lookup table | 100.0% | 100.0% | 100.0% | 100.0% | 50/50 | 7.00/7 |
| Baseline: oracle | 100.0% | 100.0% | 100.0% | 100.0% | 50/50 | — |

Key frames split by whether the correct key is the card-blind guess. The guess is one simple rule, so a key it misses can sometimes be worked out without the card. For example, the e-mail address follows from the company name:

| Policy | Correct key is not the guess | Correct key is the guess |
| --- | ---: | ---: |
| v2, training seed 0 | 148/950 (15.6%) | 2695/4125 (65.3%) |
| v3, training seed 0 | 264/950 (27.8%) | 4041/4125 (98.0%) |
| v2, training seed 1 | 164/950 (17.3%) | 2625/4125 (63.6%) |
| v3, training seed 1 | 235/950 (24.7%) | 4067/4125 (98.6%) |

The keys whose correct value is not the guess, by field. Phone and tax-ID characters are random after a fixed prefix, so only the card shows them:

| Policy | `company_name` | `contact_email` | `contact_phone` | `tax_id` | `country` |
| --- | ---: | ---: | ---: | ---: | ---: |
| v2, training seed 0 | 59/89 (66.3%) | 37/89 (41.6%) | 29/335 (8.7%) | 15/396 (3.8%) | 8/41 (19.5%) |
| v3, training seed 0 | 89/89 (100.0%) | 88/89 (98.9%) | 39/335 (11.6%) | 19/396 (4.8%) | 29/41 (70.7%) |
| v2, training seed 1 | 68/89 (76.4%) | 44/89 (49.4%) | 25/335 (7.5%) | 15/396 (3.8%) | 12/41 (29.3%) |
| v3, training seed 1 | 89/89 (100.0%) | 86/89 (96.6%) | 18/335 (5.4%) | 15/396 (3.8%) | 27/41 (65.9%) |

### Split `name_holdout`

| Policy | Action type | Click target | Key | Whole step | Successes | Fields |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| v2, training seed 0 | 99.0% | 82.4% | 48.6% | 50.3% | 0/50 | 0.78/7 |
| v3, training seed 0 | 99.2% | 85.9% | 55.8% | 57.3% | 0/50 | 1.10/7 |
| v2, training seed 1 | 99.2% | 85.9% | 47.2% | 49.2% | 0/50 | 1.14/7 |
| v3, training seed 1 | 99.6% | 99.7% | 60.9% | 63.2% | 0/50 | 1.74/7 |
| Baseline: always key | 93.0% | 0.0% | 7.1% | 6.6% | 0/50 | 0.60/7 |
| Baseline: constant click | 7.0% | 13.5% | 1.0% | 0.9% | 0/50 | 0.60/7 |
| Baseline: card blind | 100.0% | 0.0% | 48.4% | 45.0% | — | — |
| Baseline: lookup table | 100.0% | 100.0% | 100.0% | 100.0% | 50/50 | 7.00/7 |
| Baseline: oracle | 100.0% | 100.0% | 100.0% | 100.0% | 50/50 | — |

Key frames split by whether the correct key is the card-blind guess. The guess is one simple rule, so a key it misses can sometimes be worked out without the card. For example, the e-mail address follows from the company name:

| Policy | Correct key is not the guess | Correct key is the guess |
| --- | ---: | ---: |
| v2, training seed 0 | 741/2526 (29.3%) | 1641/2371 (69.2%) |
| v3, training seed 0 | 857/2526 (33.9%) | 1877/2371 (79.2%) |
| v2, training seed 1 | 694/2526 (27.5%) | 1615/2371 (68.1%) |
| v3, training seed 1 | 927/2526 (36.7%) | 2053/2371 (86.6%) |

The keys whose correct value is not the guess, by field. Phone and tax-ID characters are random after a fixed prefix, so only the card shows them:

| Policy | `company_name` | `contact_email` | `contact_phone` | `tax_id` | `country` |
| --- | ---: | ---: | ---: | ---: | ---: |
| v2, training seed 0 | 240/709 (33.9%) | 434/1040 (41.7%) | 41/338 (12.1%) | 13/398 (3.3%) | 13/41 (31.7%) |
| v3, training seed 0 | 320/709 (45.1%) | 447/1040 (43.0%) | 57/338 (16.9%) | 22/398 (5.5%) | 11/41 (26.8%) |
| v2, training seed 1 | 228/709 (32.2%) | 408/1040 (39.2%) | 40/338 (11.8%) | 10/398 (2.5%) | 8/41 (19.5%) |
| v3, training seed 1 | 289/709 (40.8%) | 561/1040 (53.9%) | 39/338 (11.5%) | 17/398 (4.3%) | 21/41 (51.2%) |

## First wrong action

Compared with the oracle, over each run's closed-loop test episodes. Steps count from 0.

| Run | Episodes with a wrong action | Kind | Field, for keys | Median step (range) |
| --- | ---: | --- | --- | ---: |
| `standard-n256-seed0-converged` | 50/50 | action_type 2, key 48 | company_name 5, contact_email 27, contact_phone 16 | 57 (14–88) |
| `standard-n256-seed1-converged` | 50/50 | key 50 | company_name 9, contact_email 13, contact_phone 28 | 72 (20–90) |
| `name_holdout-n256-seed0-converged` | 50/50 | key 50 | company_name 49, contact_email 1 | 4 (1–41) |
| `name_holdout-n256-seed1-converged` | 50/50 | key 50 | company_name 50 | 5 (1–16) |

## Validation curves over version 2's steps

Validation step accuracy as v2 / v3. The two train identically up to the point where v2 stopped, but this hardware is not guaranteed to reproduce training bit for bit. This check is reported, not gated. 48 of 48 accuracies are exactly equal.

| Step | `standard-n256-seed0-converged` | `standard-n256-seed1-converged` | `name_holdout-n256-seed0-converged` | `name_holdout-n256-seed1-converged` |
| ---: | ---: | ---: | ---: | ---: |
| 500 | 13.6% / 13.6% | 12.3% / 12.3% | 11.7% / 11.7% | 11.9% / 11.9% |
| 1000 | 18.0% / 18.0% | 20.1% / 20.1% | 21.8% / 21.8% | 16.7% / 16.7% |
| 1500 | 21.5% / 21.5% | 26.2% / 26.2% | 20.9% / 20.9% | 22.5% / 22.5% |
| 2000 | 28.2% / 28.2% | 30.1% / 30.1% | 35.5% / 35.5% | 31.5% / 31.5% |
| 2500 | 38.8% / 38.8% | 38.1% / 38.1% | 39.6% / 39.6% | 36.2% / 36.2% |
| 3000 | 42.4% / 42.4% | 40.5% / 40.5% | 43.9% / 43.9% | 43.1% / 43.1% |
| 3500 | 43.8% / 43.8% | 45.1% / 45.1% | 47.2% / 47.2% | 45.2% / 45.2% |
| 4000 | 49.0% / 49.0% | 47.5% / 47.5% | 49.8% / 49.8% | 48.7% / 48.7% |
| 4500 | 49.8% / 49.8% | 50.0% / 50.0% | 53.5% / 53.5% | 49.3% / 49.3% |
| 5000 | 54.8% / 54.8% | 52.9% / 52.9% | 54.3% / 54.3% | 51.5% / 51.5% |
| 5500 | 57.0% / 57.0% | 52.4% / 52.4% | 53.0% / 53.0% | 54.8% / 54.8% |
| 6000 | 59.3% / 59.3% | 59.1% / 59.1% | 59.9% / 59.9% | 57.1% / 57.1% |

## Limits

- This is a comparison with version 2, not a fresh confirmation. The same test seeds were scored in version 2 and informed the decision to train longer.
- 0 of 4 runs reached the step limit. A run that stopped early met the stopping rule, which does not show that more training could never help.
- Each split has 2 training seeds, on one host.
- Validation decides when to stop and which step to keep. In the `name_holdout` split it holds no held-out names, so it does not measure accuracy on new names. In the `standard` split every test name also occurs in training.
- The policy sees one grayscale frame per step, has no memory, and is trained only on the oracle's own states.
- Weights are not checked in; [the evidence note](README.md) describes the private copy. Per-frame test predictions are under `predictions/`, in the order of version 2's `test-frames-<split>.json`.
