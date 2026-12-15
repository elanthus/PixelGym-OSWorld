# Can a fixed answer solve the vendor form across layouts?

The [original lookup](../artifacts/grounding-lookup-baseline-v1.md) can answer every instruction
on the frozen form without seeing a screenshot. This offline control asks whether one click or
one mark number per instruction can still do that when the form moves.

The [generator](../scripts/grounding_layout_control.py) uses the in-process vendor form renderer.
It leaves the Gym environment, browser app, frozen examples and model scores unchanged. No model
participates. The [structured record](../artifacts/grounding-layout-control-v1.json) contains the
screen geometry, mark assignments, fitted responses and scores. It makes no claim about how a
model would perform or whether it would use the image.

## What varies

Every seed produces an empty form and a form with company name and contact email filled in.
Each screen supplies the same ten [instructions](../pixelgym/grounding/schema.py). All ten share
one raw frame and one marked frame. The renderer draws every control before an instruction is
selected. Only the host uses control identities, boxes, seeds and the mapping from marks to boxes.

| Layout family | Vendor seeds | Extra vertical space per row |
| --- | --- | --- |
| Compact | 100–104 | 0 pixels |
| Regular | 105–109 | 12 pixels |
| Spacious | 110–114 | 24 pixels |

Each layout shuffles the editable fields and payment options. Odd seeds move the form controls
down another 38 pixels so even the checkbox and Submit button vary within a family. The checkbox
has room for its full caption in the simulator. A separate random stream shuffles the mark
numbers for each seed and state from a stable list of control identities. State changes leave
the layout fixed. The original experiment still assigns marks in spatial order.

## How to read the record

- **Fitted lookup.** Hold out one entire family and its vendor seeds. For each instruction,
  memorize the most frequent integer box centre and the most frequent mark ID on the other
  families. The [original lookup rule](../scripts/generate_grounding_lookup_baseline.py) breaks
  ties with the smallest answer. The v1 parser and point-in-box scorer count invalid responses
  as misses. Each family serves as the test set once.
- **Best fixed answer.** For each instruction, allow access to the held-out answers and pick the
  most frequent mark ID or the single point inside the most target boxes. A point shared by
  several boxes can move to the largest left and top edges of those boxes and stay inside them.
  Checking all pairs of left and top edges therefore covers overlaps that a centre lookup misses.
  This is an upper bound for constant answers within a family. It uses test labels and is
  unsuitable as a prediction score.
- **Coverage.** The generator requires one disjoint proposal per control on every screen.
  Missing, overlapping or duplicate controls invalidate the record. Read proposal coverage as
  `proposal_covered / examples` and conditional selection as `summary.marks.correct / proposal_covered`.
  The coordinates use `summary.raw.correct / examples`. The control measures selection with a
  complete inventory. It cannot measure how well a detector proposes controls from pixels.

The regression test requires `best_fixed_correct` to be smaller than the number of held-out
screens for **every** instruction, family and response format. Multiple instructions share a
frame and both states share a layout. Treat the counts as descriptive. A policy with access to
a seed, example order or previous answers falls outside this test.

## Reproduce

From the repository root, verify the checked-in record without changing it.

```bash
.venv/bin/python -m pytest -q tests/unit/test_grounding_layout_control.py
```

To regenerate the JSON explicitly, run `.venv/bin/python -m scripts.grounding_layout_control`.
The script renders frames in memory and writes only the JSON. The tests check repeated RGB
frames within the same renderer build, hit regions, independence from held-out labels and
byte-for-byte regeneration of the record.

## When to add another task

Keep the vendor form for this question. Adding another fixed screen could give each new
instruction another memorized answer. A second application would answer a different question
about transfer across interfaces. That experiment would need an application held out in full,
a fresh split and a new lookup control. A provider run would also need a separate approved plan.
