# PixelGym-OSWorld

PixelGym is a screenshot-only Gymnasium environment for reproducible evaluations of computer-use agents.

Can an agent pass a visual test without looking at the screen? Can it use information from earlier screens, recover from mistakes, and receive credit for submitting a form on the correct step?

The same synthetic vendor-onboarding task runs in a fast local simulator and a pinned OSWorld-V2 guest. Agents see screenshots. The host scores their submissions independently. A local platform tracks experiments and evidence, manages human approval, and supports deployment and rollback.

[![CI](https://github.com/elanthus/PixelGym-OSWorld/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/elanthus/PixelGym-OSWorld/actions/workflows/ci.yml) [![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE) ![Python](https://img.shields.io/badge/python-3.12-blue)

## Key findings

| Question | What we observed |
| --- | --- |
| Can a shortcut solve the task? | An instruction-only lookup predicted correct click coordinates for [100/100 targets on a fixed form](artifacts/grounding-lookup-baseline-v1.md) and [26/300 on randomized layouts](artifacts/grounding-layout-control-v1.json) (8.7%). The [layout control](docs/grounding-layout-control.md) shows the fixed form allowed a shortcut. We don’t know whether a model used it. |
| Do numbered marks help? | On the same [randomized form tasks](docs/randomized-grounding.md), GPT-5.4 mini was most accurate returning mark IDs. Haiku 4.5 was most accurate returning coordinates on marked images. Compare methods within each model. |
| Does the simulator agree with Chromium? | Form state and submissions matched after every action across [480 seeded sequences and 2,865 actions](artifacts/browser-differential-v1/REPORT.md). |
| Did better keystroke accuracy lead to more completed tasks? | [Longer training](artifacts/bc-experiment-v3/REPORT.md) improved keystroke accuracy on scripted frames. The policy still completed 0 of 200 episode evaluations across four runs. |

[Platform architecture and component responsibilities](docs/platform-design.md#components) ·
[How changes are reviewed and what escaped review](docs/development-process.md) ·
[Quickstart](#quickstart)

**Related work.** [MiniWoB++](https://openreview.net/forum?id=ryTp3f-0-) provides controlled web
tasks. [WebArena](https://proceedings.iclr.cc/paper_files/paper/2024/hash/4410c0711e9154a7a2d26f9b3816d1ef-Abstract-Conference.html)
and [OSWorld](https://proceedings.neurips.cc/paper_files/paper/2024/hash/5d413e48f84dc61244b6be550f1cd8f5-Abstract-Datasets_and_Benchmarks_Track.html)
evaluate agents on realistic websites and desktops.
[BrowserGym](https://openreview.net/forum?id=5298fKGmv3) provides a common interface across web
benchmarks. Like [ScreenSpot](https://aclanthology.org/2024.acl-long.505/), PixelGym tests whether
an agent can locate a control from an instruction and a screenshot. Running the same form on
two backends also lets us check what repeats after reset and when the agent receives reward.

## Results

**Getting reward on the right step.** An input can reach the browser before its submission
reaches the server. If the evaluator reads too soon, an episode at its step limit can end with zero reward for a
correct submission. The page now acknowledges an input after it finishes processing it, and the
backend waits for that acknowledgement. With a submission deliberately held back, the evaluator
saw 0 submissions on the action step without the barrier and 1 with it. Under injected latency,
the golden trajectory earned its only reward on step 109. Across 480 seeded sequences and
2,865 actions, the in-process form and Chromium agreed on form state and submissions after every
action. A separate guest check exercised final-step reward on OSWorld.
[Barrier controls and differential replay](artifacts/browser-differential-v1/REPORT.md) ·
[OSWorld guest check](artifacts/osworld-guest-check-2026-11-12-248097d/README.md) ·
[Historical guest episode (GIF)](artifacts/day-3/review/real-osworld-episode.gif)

**What repeats after reset.** In the guest, task and form-state hashes repeated on 8/8 seeds
across five resets each. Screenshots were byte-identical on 6/8 seeds. In a separate Chromium
experiment, frames repeated within each host, but differed between macOS and Linux on 8/8 seeds.
Both reports retain the raw pixel differences.
[Guest reset measurements](artifacts/osworld-reset-determinism-2026-11-15-report.md) ·
[Cross-host Chromium comparison](artifacts/chromium-reset-determinism-v1/REPORT.md)

**What the grounding score measures.** On a fixed form, the moving model alias `gpt-5.4-mini` placed raw coordinates
inside the target on 56/100 screenshots. It selected the correct numbered mark on 100/100.
The paired difference was +44 points, with a target-clustered 95% interval of [+21, +67].
The interval resamples 10 controls. Each appeared in only one screen state.
The marks came from offline DOM geometry. Proposal coverage was 100/100 by the retention rule.
Of the 44 raw misses, 22 landed on the matching row of the read-only
request card.

![The raw click lands on the read-only company name. The numbered mark selects the editable field.](artifacts/grounding/gallery/marks_win-vendor-form-0001-company-name.png)

**Could a policy ignore the screenshot?** Each instruction kept the same box and mark ID across
seeds. An [instruction-only lookup](artifacts/grounding-lookup-baseline-v1.md) learned the
answers from the other seeds and scored 100/100 on coordinates and 100/100 on marks without
seeing a screenshot. A perfect score here cannot establish that a policy used the image.
The lookup does not show that the model memorized answers. A separate
[offline control](docs/grounding-layout-control.md) varies the layout and shuffles mark IDs
to test how well the same lookup works on unseen layouts.

In a separate run, Claude Haiku 4.5 scored 100/100 with raw coordinates on the same screenshots.
The recorded raw prompts matched across runs. The CLI harness and parser differed.
[Paired results](artifacts/grounding-report-v2.md) ·
[Target-clustered analysis](artifacts/grounding-clustered-analysis-v2.md) ·
[Error review](artifacts/grounding-ambiguity-split-v1.md) ·
[Haiku comparison](artifacts/grounding-v3-haiku-gemini-report.md)

**Do marks help when the layout moves?** Another experiment moved the controls and shuffled the
mark numbers, then asked two models for the same 300 targets in three ways.

| Answer | GPT-5.4 mini | Haiku 4.5 |
| --- | ---: | ---: |
| Coordinates on the raw image | 247/300 | 274/300 |
| Coordinates on the marked image | 278/300 | 296/300 |
| Mark number on the marked image | 299/300 | 227/300 |

Both models gave more accurate coordinates on the marked image, whose prompt also described the
marks. Answering with a mark number was the most accurate method for GPT-5.4 mini and the least
accurate for Haiku 4.5. An instruction-only lookup fitted to the other layouts scored 26/300 on
coordinates and 19/300 on mark numbers. Every target had a mark, so the scores do not cover finding
the controls to mark. This is one synthetic form with one request per model, method and target. The
models ran through different transports and system prompts, so compare methods within a model, not
the models with each other.
[Method, intervals and limits](docs/randomized-grounding.md) ·
[Recorded results](artifacts/grounding-randomized-v4/results.json)

**What the learned policy could do.** A behavior-cloning policy trained on scripted demonstrations
completed 0/800 held-out episode evaluations across 16 training runs. The runs reused the test
seeds within each split. In every largest-training-set run, the first wrong action in every test
episode was a company-name keystroke. This gave a specific failure to investigate even when the
episode success metric stayed flat.

Those runs stopped at 6,000 steps. Retraining the largest-training-set runs until validation accuracy
stopped improving made the policy more accurate, but it still completed 0/200 episodes across 4 runs.

| Key accuracy on scripted test frames, by training seed | 6,000 steps | Until validation stopped improving | Card-blind baseline |
| --- | ---: | ---: | ---: |
| Company names that also occur in training | 56.0%, 55.0% | 84.8%, 84.8% | 81.3% |
| Company names held out of training | 48.6%, 47.2% | 55.8%, 60.9% | 48.4% |

The baseline knows what has been typed but never reads the request card. Phone and tax-ID characters
are random after a fixed prefix, so only the card shows them. Of the keys the baseline missed in those
fields, the best longer run got 57/338 right for phone numbers and 22/398 for tax IDs. The longer runs
reused the earlier test seeds, so they are a comparison with the first runs, not a fresh confirmation.
[Training and baselines](artifacts/bc-experiment-v2/REPORT.md) ·
[First-error diagnosis](artifacts/bc-diagnosis-v1/REPORT.md) ·
[Longer training](artifacts/bc-experiment-v3/REPORT.md)

**Recovering an evaluation job.** A scripted Metaflow run injected a branch failure and resumed.
Its provider ledger recorded 80 attempts and 80 unique request IDs across the failure and recovery.
In a separate scripted rehearsal, the approval API rejected a candidate that failed its evaluation
gate. After a later deployment, rollback restored the earlier approved policy version.
[Recovery measurements and capacity estimates](docs/million-episode-design-note.md) ·
[Approval and rollback evidence](artifacts/platform/d4.12/4c4a7fb2fcb983e81084542365abc0ec2d7df538/REPORT.md)

## Start here

An agent reads RGB frames and sends a no-op, a bounded click or an allowlisted key.
The host compares the submitted fields with the task specification. Keeping that comparison
outside the agent interface makes the same reward rule usable on both backends.

```mermaid
flowchart LR
    Agent -->|action| Env[Gymnasium environment]
    Env --> Backend[In-process form or OSWorld guest]
    Backend -->|RGB frame| Env
    Backend -->|submissions| Evaluator[Host evaluator]
    Task[Task specification] --> Evaluator
    Evaluator -->|success| Env
    Env -->|RGB frame, reward and episode status| Agent
```

Follow a step through the [environment](pixelgym/env.py), [action validator](pixelgym/actions.py),
[backend protocol and implementations](pixelgym/backends/), [task specification](pixelgym/task_spec.py),
and [evaluator](pixelgym/evaluator.py). The [environment contract](docs/environment-contract.md)
maps each invariant to its tests. The [reward-hacking audit](artifacts/day-2-rev-2026-09-06-issues-95-101/raw/reward-hacking.json)
and [input-boundary addendum](artifacts/reward-hacking-addendum-2026-11.json) record what was
tested and what remains exposed.

## Quickstart

From the repository root with Python 3.12, replay the golden trajectory and recompute the
grounding scores and target-clustered interval from checked-in predictions. These checks run
locally without provider credentials or a guest VM.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python scripts/golden_trajectory.py check
.venv/bin/python scripts/verify_grounding_report.py
.venv/bin/python -m pytest -q tests/unit/test_grounding_clustered_analysis_v2.py::test_committed_artifacts_match_regeneration
```

The replay checks the reward timeline and frame hashes. To use the in-process environment directly:

<!-- readme-snippet:start -->
```python
import gymnasium as gym
from pixelgym.actions import KEY_ALLOWLIST as KEYS, ActionType

env = gym.make("PixelGym/VendorForm-v0")  # in-process fake backend, registered on install
obs, info = env.reset(seed=7)  # info holds only an opaque episode id
env.step({"action_type": ActionType.CLICK, "x": 768, "y": 94, "key": 0})  # focus a field
obs, reward, *_ = env.step({"action_type": ActionType.KEY, "x": 0, "y": 0, "key": KEYS.index("A")})
assert obs.shape == (768, 1024, 3) and reward == 0.0  # 0 until an exact submission, then 1 once
```
<!-- readme-snippet:end -->

The [reproduction guide](docs/reproduction.md) covers lint, type checks and the unit suite,
which uses loopback sockets. See the [manual platform workflow](.github/workflows/platform-integration.yml)
and [integration test commands](deploy/README.md#test-suite-boundaries) for platform checks.

## Platform and benchmark status

The local control plane serves an exact policy version after approval.
The control plane has no caller authentication. Keep it and the MLflow UI on loopback and off
any shared network.

The owner recorded [S8 PASS](artifacts/s8-serving-gate/human-gate.json) on 2026-12-14 against
`ebaa22d5` for the scripted stateful serving rehearsal. The service recovered an interrupted
action without sending it twice. In a separate test, it kept the current deployment active
when the rollback target had reached its attempt limit. These runs tested local serving
controls. They establish neither model quality nor production readiness. Stateful serving
remains disabled by default.
[Platform design](docs/platform-design.md) · [Rehearsal status](docs/s8-rehearsal.md)

The separate [v5 benchmark](docs/v5-benchmark-design.md#task-design) spans
[six workflow families](artifacts/grounding-v5-manifests/development.json), including recovery from visible
errors and revision after new information appears. The tasks hid two references needed on later screens.
Claude Haiku succeeded more often with screenshot history in each campaign, with different
effect sizes. The result is descriptive. The models saw frames from the in-process simulator,
and the final campaign tested parser sensitivity on the same tasks.
The owner closed D5.10 on 2026-10-25 at `fd54dc2` for the environment, platform and evidence
discipline. [Owner decision](artifacts/grounding-v5-d510/human-gate.json) ·
[Benchmark design](docs/v5-benchmark-design.md) · [Chance analysis](artifacts/grounding-v5-stateless-chance-ceiling-v2.md)

The [evidence index](docs/evidence-index.md) lists source records, available revisions,
corrections, and limits on public replay. The [development record](docs/development-process.md)
traces design decisions and defects that escaped automated review.
The grounding experiment adapts [Set-of-Mark Prompting](https://arxiv.org/abs/2310.11441).

## License

Copyright 2026 Michael Swailes. [Apache License 2.0](LICENSE). Bundled fonts retain their
[separate notices](NOTICE). See [AGENTS.md](AGENTS.md) before contributing.
