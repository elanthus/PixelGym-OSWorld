# Behaviour cloning v3: evidence note

[REPORT.md](REPORT.md) is generated from [results.json](results.json). Rebuild it without training:

```bash
.venv/bin/python scripts/generate_bc_report_v3.py
```

| File | Contents |
| --- | --- |
| `gates.json` | Sanity gates, baselines and host details, stored before the first training run |
| `runs/` | One record per training run, with its validation curve and closed-loop episodes |
| `predictions/` | Each run's prediction for every test frame |
| `results.json` | The gates and the four run records together |
| `private-copy-SHA256SUMS` | SHA-256 of the 15 data files in the private copy |

The run used revision `b4ff067604cfe40f066627c140e84219bfe34648` from a clean worktree, on
2026-12-21 and 2026-12-22 (Pacific time). No run was repeated or discarded, and no run was finished
from stored weights after a failure. No paid model was called.

## Private copy of the untracked data

The weights and demonstrations are not in Git. A copy is in the owner's private Backblaze B2 bucket
under the prefix `bc-experiment-v3`. It holds the four selected weights, their training records, the
run log, and the six demonstration files compressed with zstd. Each compressed file was
decompressed and matched the original's SHA-256 before the upload.

On 2026-12-22, `rclone check --download` compared 16 files with the local copy and found 0
differences: the 15 data files and the checksum list itself. `scripts/observe_b2_object_lock.py` listed the same 16 files, 71,088,413 bytes, with no
retention lock.
