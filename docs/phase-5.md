# Phase 5 · Workbench and map responsiveness

The measured build kept the earlier engine, SQL semantics, database format and 2,000-row Studio limit. The owner subsequently reported all nine [Windows checks](windows-acceptance.md) passed on that build. The comparison below covers Linux offscreen measurements.

## What changed

Selecting a row used to repaint every page card. Studio now groups the returned slots by page and prepares the map buckets once per captured trace. Changing the selection updates only the previous and current leaf and data cards present in the snapshot. Uncaptured pages have no card. The map still labels incomplete captures. Leaving the map refreshes the inspector from the current row.

A taller marker distinguishes the chosen bucket from other matches. The exact slot remains available as text. Keyboard users can move between panes with F6 and Shift+F6, trace a SELECT with Ctrl+Shift+Enter, and return from the map with Esc. A run shortcut in the full-width map reveals the hidden SQL for review before execution.

## Measured effect

The largest observed improvement came while changing the selection with the map open. The median for 40 selections fell by 49%. Returning to the workbench took about 0.4 ms longer. No change to storage performance is claimed.

| Operation | Phase 4 median (ms) | Phase 5 median (ms) |
| --- | ---: | ---: |
| Traced query and UI update | 211.09 | 207.47 |
| 40 result selections in workbench | 92.58 | 79.34 |
| Open map | 32.71 | 30.15 |
| 40 result selections with map open | 158.52 | 80.89 |
| Return to workbench | 16.54 | 16.90 |

Each number is the median of three process medians, alternating Phase 4 and Phase 5. Each process ran one warm-up and seven measured cycles on a fresh disposable indexed table. The map selection medians were 137.493, 189.130 and 158.524 ms for Phase 4 and 80.890, 94.602 and 80.793 ms for Phase 5. Host load varied. These measurements cover Qt event processing on Linux with Python 3.12.16, Qt 6.12.1, Fusion style, a 1200 × 760 window and the offscreen plugin. Native rendering, screen readers, physical display latency and Windows hardware require separate checks.

Run the [benchmark](../benchmarks/workbench.py) in an environment with the GUI extra installed. To compare versions, use the same script against each installed build. The script inserts 2,000 rows, traces an ordered indexed range returning all 2,000, and cycles through the first 12 visible results. The query recorded 2,020 logical reads and retained 256 events. Times include GUI event processing after each selection. The benchmark excludes installation, database creation and index construction.

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe benchmarks/workbench.py
Remove-Item Env:QT_QPA_PLATFORM
```

## Regression coverage

Five Studio tests cover keyboard navigation, the hidden-editor safeguard, movement across leaves and rollback, accessible cell labels and read navigation, and 20 pt content with a compact-to-wide layout change. Keyboard and metadata checks cannot establish what Narrator announces. Keep the desktop checklist separate from the automated results.
