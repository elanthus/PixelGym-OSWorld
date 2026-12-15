# Randomized grounding experiment

**Version 4 prepared, awaiting approval.** The
[version 4 plan](../artifacts/grounding-randomized-v4/plan.json) authorizes zero calls. The 60
[screenshots](../artifacts/grounding-randomized-v1/frames/) are frozen inputs shared by every
version. No provider results exist in this package.

## Versions

Every version sends the same 1,800 requests in the same order. Each needs its own pilot and
approvals. Responses from earlier pilots are excluded from later results. Their call counts,
charges and source revisions are in the `supersedes` entry of the version 4 plan.

| Version | Change | Pilot |
| --- | --- | --- |
| [1](../artifacts/grounding-randomized-v1/plan.json) | First freeze | Stopped 2026-12-15 with 65 of 72 calls complete and one unresolved |
| [2](../artifacts/grounding-randomized-v2/plan.json) | Code fences and failure categories | Completed 2026-12-15 with 72 of 72 calls |
| [3](../artifacts/grounding-randomized-v3/plan.json) | Recovery from lost calls | Stopped 2026-12-15 with 61 of 72 calls complete and one unresolved |
| [4](../artifacts/grounding-randomized-v4/plan.json) | Cut-off responses | Not approved |

An earlier plan can be verified only at its own source revision.

- **Code fences.** All 33 Haiku 4.5 responses in version 1 were invalid because each was wrapped
  in a Markdown code fence, which the frozen parsers reject. One fence that surrounds the whole
  response is now removed before the frozen parser runs. The fence may be unlabelled or labelled
  `json`. The rule is the same for both models and all three conditions. Prose outside the fence,
  a second fence or another label leaves the response invalid. Each record says whether a fence
  was removed, the report counts them, and the raw response is stored unchanged. This rule was
  chosen after reading version 1 responses.
- **Failure categories.** An unresolved attempt records a fixed label such as
  `openrouter_http_502` or `timeout_after_send`. Provider error text is never stored.
- **Lost calls.** An unresolved call can be recorded as lost, within an approved limit or by an
  individual owner decision, so the run can continue. It is never sent again. The
  [recovery design](randomized-grounding-recovery.md) gives the rules and reasons.
- **Cut-off responses.** Only the first response counts when a model reaches the 512-token output
  limit. OpenRouter returns a cut-off GPT response once. Claude Code instead adds its own message
  and asks Haiku again, up to three times, despite `--max-turns 1`. Version 3 could not verify
  such a stream and stopped. Version 4 keeps the first turn, discards the later ones and checks
  the model, tools and session of every turn. A cut-off response is usually invalid, because the
  limit tends to fall before the answer is complete. Records and reports mark cut-off responses
  for both models. For Haiku, the recorded token usage includes the discarded turns.

  Three owner-approved diagnostic calls on 2026-12-15 used output limits of 64, 200 and 200 tokens
  and reproduced this behavior. They stored event structure without response text. The version 3
  stop is consistent with it, but that response was not stored, so its cause is not proven.

## Question and comparison

How accurately can a model locate a control when its position and mark number vary?
Each of the 300 examples combines a vendor seed, screen state and instruction from the
[offline layout control](grounding-layout-control.md). Use its stored lookup results as
baselines. Each model gets three independent requests for the same target.

| Condition | Image | Answer | Prompt and parser |
| --- | --- | --- | --- |
| `raw_xy` | Raw | Screenshot pixel coordinates | v1 |
| `marked_xy` | Marked | Screenshot pixel coordinates | v2 |
| `mark_id` | Same marked image | Integer mark ID | v1 |

The two primary paired differences are marked coordinates minus raw coordinates, and ID
selection minus marked coordinates. The first varies the annotations and the instructions
that describe them. The second changes the response task while holding the image fixed.
ID selection minus raw coordinates summarizes the combined change. Compare within each
model. The transports, system prompts and model versions differ. This cannot isolate a
causal model effect or compare a new simulator score directly to the old browser result.

A case contains all six model and condition combinations. A seeded shuffle orders cases.
Within each block of six cases a shuffled order rotates through all six positions. The
12 pilot cases cover all ten targets, all layout families and both states. The full
analysis includes the unchanged pilot once. If pilot inspection changes any model,
prompt, scoring rule or input, prepare a new plan before proceeding.

| Phase | GPT-5.4 mini | Haiku 4.5 | New requests |
| --- | ---: | ---: | ---: |
| Pilot | 36 | 36 | 72 |
| Remaining after pilot review | 864 | 864 | 1,728 |
| Total | 900 | 900 | 1,800 |

## Verify without credentials

Run these commands from the repository root. Verification checks the input bytes, policy
sources, prompts and request order against the plan. Rehearsal uses deliberately invalid
fixture responses and an in-memory journal. It tests retention without creating scores
that could be mistaken for model evidence. The ticket command prints an unsigned template.

```bash
.venv/bin/python -m scripts.prepare_randomized_grounding
.venv/bin/python -m scripts.run_randomized_grounding rehearse
.venv/bin/python -m scripts.run_randomized_grounding ticket --phase pilot
.venv/bin/python -m pytest -q tests/unit/test_randomized_grounding.py
```

The digest on the ticket is SHA-256 of the canonical JSON plan. The freeze stores the original PNG
bytes since fonts and Pillow builds can change rendering. The scorer uses the boxes and mark
mappings from the [control record](../artifacts/grounding-layout-control-v1.json). Only one inline
PNG and the question reach the model. The host keeps the answer, file paths and candidate map. The
`--freeze` option writes a new plan and refuses an existing directory.

## Spending and provider identity

The **$10 cumulative ceiling** covers incremental inference charges across both phases and the
$0.0972795 charged in the three earlier pilots, plus one cent held for the unresolved version 1 call.
There is no automatic provider substitution. The following checks precede live use.

- **Haiku 4.5** uses Claude Code 2.1.311 with Max sign-in, no tools, one turn, no session
  persistence, a fresh inline screenshot and `claude-haiku-4-5-20251001`. Check that extra usage
  is disabled in the account before confirming the ticket. Claude's [subscription
  rules](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan)
  apply. The CLI's dollar estimate is recorded separately from incremental charges. An active
  overage signal stops the experiment. Account settings cannot be established from the plan or the
  CLI version alone.
- **GPT-5.4 mini** uses [OpenRouter](https://openrouter.ai/openai/gpt-5.4-mini) because
  [ChatGPT sign-in for Codex retired this model](https://learn.chatgpt.com/docs/models).
  The request uses the routing alias `openai/gpt-5.4-mini`, OpenAI upstream only, low
  reasoning effort, a 512-token output limit and no provider fallback. The runner records
  the returned model identifier. This route cannot guarantee a dated snapshot.
- Use one dedicated `OPENROUTER_API_KEY` from the ignored environment with a
  [non-resetting key limit](https://openrouter.ai/docs/api/reference/limits) at most $10
  and sufficient remaining credit. The route limits prices to $0.75 input and $4.50
  output per million tokens. One cent must remain available in the local budget before
  each send. Across all 900 GPT requests that allowance totals $9. A reported charge
  above one cent, unknown cost or unexpected route stops the run for reconciliation.
  The key limit is the provider-side backstop. No credits are purchased by these scripts.
  The owner waived this limit for the version 1 pilot only. Version 4 requires it.

## Owner gates and recovery

Keep one checkout and one private directory, `.cache/grounding-randomized-v4/`, throughout. Keep
it out of Git, and leave the earlier directories and journals untouched. After explicit owner
authorization only, save the completed ticket as `pilot-approval.json` there. Bind the owner's
name, UTC timestamp, affirmative approval, overage confirmation, the approved number of zero-usage
quota retries and the maximum number of lost calls to the printed allocation and digest. Zero lost
calls is a valid limit. These receipts document a human decision. They are not digital signatures.
Never edit an active receipt, start a second copy or reset the journal.

The paid command is `.venv/bin/python -m scripts.run_randomized_grounding execute --phase pilot`.
It stops after 72 terminal records, counting lost calls. Inspect the private responses, route
identities, charges, parsing, latency, retries and lost calls before requesting permission for
the remaining calls.
The `ticket --phase full` command requires a complete pilot and binds the receipt digest.
Only a second approval in `full-approval.json` permits `execute --phase full`.

Each attempt is committed to `attempts.sqlite` before dispatch. Repeating the approved
command resumes at the first unfinished request. It never repeats a terminal response.

- **Claude usage exhausted.** A structured quota rejection with zero usage, no model
  completion and zero charge pauses both models. At the next 03:05 in
  `America/Los_Angeles`, recheck the routes and retry the same request first. Each such
  rejection uses the explicit retry allowance. The deadline persists across restarts.
  Leave the process running and the machine awake for autonomous resumption. A stopped
  process needs relaunching and honors the stored deadline.
- **Network.** A confirmed failure before dispatch can retry after 2 then 8 seconds.
  Log each attempt separately. An exhausted allowance stops the run. A post-send timeout,
  dropped connection, interrupted dispatch or unverified response leaves an unresolved
  reservation with its failure category. Never assume a missing reply cost zero.
- **Lost calls.** A timeout, dropped connection, rate limit or server error after sending is
  recorded as lost while the approved limit lasts. The runner waits 30 seconds and moves on.
  Anything else stops the run, and so does the third loss in a row for one model. Wait five
  minutes, then run `.venv/bin/python -m scripts.run_randomized_grounding resolve --phase pilot`
  or `--phase full`. It prints an unsigned decision and the file name to use. After the owner
  decides, fill in `owner`, `decided_utc` and `"outcome": "lost"`, save the file, and repeat the
  approved command.
- **Model output.** Wrong, malformed and out-of-bounds answers are terminal misses.
  Zero-usage rejections and confirmed pre-send failures add attempts to the journal,
  never extra scored cases. No model receives a previous answer.

## Read the results

After a complete phase, `.venv/bin/python -m scripts.report_randomized_grounding --phase pilot`
or `--phase full` reads the stored scores without making requests. It refuses incomplete
records. Proposal coverage and conditional mark selection are separate. All ten controls
are proposed by construction, so this measures selection with complete proposals.

The full report gives paired wins, losses and percentage-point differences with descriptive
95% percentile intervals. Each of 10,000 bootstrap draws resamples five whole vendor seeds within
each layout family, retaining both states and all ten targets together. The three families are
fixed. Lost calls count as not correct and are reported separately. Each paired difference also
has a range over every possible outcome of the lost calls, and says whether its direction holds
across that range. The experiment says little about transfer to new applications. The pilot is an
operational check with no interval or score-based continuation rule.

Keep the journal and raw responses private. Before committing any result manifest or reporting
completion, follow the [evidence and backup
rules](../AGENTS.md#7-evidence-and-reporting-standards) for all generated data outside Git.
Publish only checked, redacted derivatives after approval.
