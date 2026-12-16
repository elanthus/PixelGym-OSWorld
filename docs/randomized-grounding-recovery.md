# Recovering from an unresolved call in the randomized grounding run

- **Status:** approved by the owner and implemented in version 3, 2026-12-15. Version 4 keeps these
  rules and adds handling for cut-off responses. Its full run recorded one lost call under the
  approved limit of 20 and needed no owner decision.
- **Applies to:** the runner in [Randomized grounding experiment](randomized-grounding.md).

## Decision

When a call ends without a confirmed answer, record it as **lost** and continue with the next
call. A lost call is never sent again. It counts as not correct, and reports show it separately
from a wrong or invalid answer.

The owner approves a maximum number of lost calls before the run starts. The runner applies
that allowance only to ordinary transport failures. It stops for an individual decision on
anything else.

## Why version 2 was not enough

The runner writes a `pending` row before each send. In version 2, if the result could not be
confirmed, the row stayed `pending` and the runner refused all later work. That prevented a
double send, but no command existed to record a decision and continue.

The full run would probably reach this state. One of 69 GPT-5.4 mini calls across the two pilots
was left unresolved: one in the version 1 pilot, none in the version 2 pilot. At that rate the
864 GPT calls in the full run would lose about 12. One event says little about the true rate:
the exact 95% interval runs from about 0.3 to 67 lost calls. Stopping for the owner each time
could mean a dozen interruptions in a run of about 2.3 hours.

The failed call usually cannot be looked up afterwards. OpenRouter's
[generation endpoint](https://openrouter.ai/docs/api/reference/overview) needs an ID that arrives
in the response body. The pages read on 2026-12-15 describe no way to find a call whose body was
lost, and do not say whether a failed call is charged.

## Rules

### Which failures may use the allowance

| Failure category | Handling |
| --- | --- |
| `timeout_after_send`, `connection_lost_after_send` | Use the allowance |
| `openrouter_http_N` or `openrouter_error_N`, where N is 408, 429 or 500 to 599 | Use the allowance |
| Any other HTTP or OpenRouter error code, including 401, 402 and 403 | Stop |
| `openrouter_unexpected_route`, `openrouter_unverified_charge`, `openrouter_unconfirmed_completion`, `unverified_cost_or_model` | Stop |
| `claude_overage_active`, `claude_unverified_stream` | Stop |
| `malformed_json`, `missing_field`, `unclassified_*` | Stop |
| No category, because the process was interrupted | Stop |

The categories that stop can mean a wrong model, unexpected spending or a defect in the runner.
Continuing would repeat the problem.

Quota pauses and failures confirmed before sending keep their current retry rules. They are not
lost calls.

### When the allowance ends

The runner waits 30 seconds after each lost call. It stops when either limit is reached:

- **Total:** a lost call would exceed the approved maximum for the phase.
- **In a row:** three consecutive calls to the same model are lost. The count is per model because
  GPT and Haiku calls are interleaved, so a working model would otherwise delay the stop during an
  outage in the other. Version 2 of the [D5.9 stop rule](d59-replication-stop-rule-proposal.md)
  also uses three.

The call that reaches a limit stays unresolved until the owner decides. Every lost call in the
phase counts toward the total, including those the owner resolved. After three losses in a row,
each further loss stops the run until that model answers again.

The approval for an active phase cannot be changed. After a stop, the owner can only resolve
calls one at a time or end the run.

### Resolving one call by hand

1. `resolve --phase full` prints an unsigned decision for the single pending attempt. It shows the
   attempt number, model, condition, category, start time and a digest of the pending row.
2. The owner's decision is saved in the private run directory. `lost` is the only outcome offered.
3. The next `execute` checks the decision against the pending row, records it and continues.

The file is named `lost-N.json`, where N is the attempt number.

`resolve` refuses to run while a runner is active, or within five minutes of the attempt's start.
The lock file is the main check: once the runner has exited, nothing can record a late answer. The
five-minute wait is an added precaution, not a limit on how long a request can take. The runner
stops a Claude CLI call after three minutes, but OpenRouter's 120-second timeout applies to each
network operation, so a whole request can take longer.

## What is recorded

The `pending` row is never edited. A new `resolutions` table adds one row per lost call with the
attempt number, the digest of the pending row, the time, and the basis: `allowance` or `owner`.
The failure category and an allowance resolution are written in one transaction, so a crash
cannot leave them half applied.

The phase approval gains one field, `max_lost_calls`. The phase receipt covers both tables.

### Budget

Each lost GPT call keeps its $0.01 reservation for the rest of the run, even if the provider
probably charged nothing. The maximum is therefore unchanged at $9 across both phases. Reports
show confirmed charges and held reservations separately. After each phase, compare OpenRouter's
usage total for the dedicated key with the local ledger by hand.

One case can exceed the hold. If a call stops with `openrouter_unverified_charge`, the actual
charge may be above $0.01. Check the key's usage before resolving it. The $10 key limit remains
the outer bound.

### Scores

A lost call has status `lost` and `correct: false`, and stays in the denominator. This matches how
invalid answers are handled, but it can make a model look worse because of a network fault. Each
report therefore adds:

- the number of lost calls for each model and condition;
- the range of each paired difference if every lost call had been correct or incorrect.

If lost calls make that range include zero, the report says the direction is not established.

## Moving from the version 2 pilot

These changes alter the runner, so they needed a version 3 plan with a new digest. The version 2
pilot cannot authorize a version 3 full run, so the pilot must be rerun. At the version 2 rate,
that takes about 6 minutes and costs about $0.04. Carrying 72 records across plans would have
needed special import code and a second kind of receipt, only to avoid that cost.

Version 3 keeps the same requests, order, frames, prompts, parsers and fence rule. Its plan lists
both earlier pilots, their charges and the reason for each new version. Neither earlier pilot
enters its results. The decision to rerun does not depend on their scores.

## Alternatives not recommended

| Option | Why not |
| --- | --- |
| Send the call again | The first send may have been answered and charged. A second send gives that case two chances. The [v5 contracts](../artifacts/grounding-v5-contracts.md) also forbid it for an unknown outcome. |
| Drop the case from the results | Failures may not be random, and dropping cases after the fact hides them. |
| Ask the owner about every lost call | Safe, but could stop the run about a dozen times at the observed rate. |
| Leave the runner unchanged | The first lost call would end the full run with no usable report. |

## Tests

The cases below are covered in `tests/unit/test_randomized_grounding.py`, using local fixtures and
no model calls.

- A lost call is never sent again, including after a restart and after a crash between writes.
- Each category in the table is handled as listed. An unknown category stops.
- The total limit and the per-model limit of three both stop the run.
- A decision for another attempt, another plan or an altered pending row is rejected.
- `resolve` refuses while a runner is active and during the five-minute wait.
- Held reservations count toward the cap across restarts.
- Reports keep lost calls in the denominator and compute the range correctly.
- The version 3 requests and order match versions 1 and 2.

## Owner decisions, 2026-12-15

1. **Allowance:** at most 20 lost calls in the full run and 0 in the pilot. At the observed rate,
   the chance of exceeding 20 is about 2%. The true rate may be higher. These values take effect
   only when they appear in an approved phase ticket.
2. **Scoring:** count lost calls as not correct and report the range.
3. **Pilot:** rerun it under version 3.

This approval covered the code, tests and version 3 plan. The pilot and the full run each still
need their own approval.
