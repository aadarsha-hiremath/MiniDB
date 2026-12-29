# MiniDB Studio & Storage Engine

Follow a SQL query from the editor to a slot on disk. MiniDB is a small Python database with its own parser, B+ trees, page format and write-ahead log. Studio is the optional desktop client for inspecting what the engine did.

**0.5.0rc1 · Educational release candidate · Python 3.11+ · MIT**

[Run the example](#trace-a-stock-lookup) · [Engine internals](#how-a-query-reaches-disk) · [Release notes](docs/release-notes-0.5.0rc1.md) · [Security](SECURITY.md)

![MiniDB workbench with K014 selected, quantity 140 and the trace pointing to page 2, slot 13](assets/studio/workbench.png)

*The optional stock example after a staged insert. [First launch](assets/studio/workspace.png) opens an empty workspace. Studio loads the sample only when you ask.*

## Install and run on Windows

Extract the source ZIP. Open PowerShell in the folder containing `pyproject.toml`. The desktop install downloads PySide6 Essentials and Shiboken. No prebuilt Windows installer is included.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install ".[gui]"
.\.venv\Scripts\minidb.exe --version
.\.venv\Scripts\minidb-gui.exe
```

**Linux desktop** — Run `python3 -m venv .venv`, then `.venv/bin/python -m pip install ".[gui]"` and `.venv/bin/minidb-gui`. You need a graphical session and a working Qt platform plugin.

**Engine only** — Replace `".[gui]"` with `.` in the install command. The core has no runtime dependencies outside the Python standard library. Use `minidb --help` or `python -m minidb --help` in the environment. See [CLI and Python examples](docs/examples.md).

## Trace a stock lookup

Why can an index read **more pages** while decoding **fewer rows**? Try the same lookup twice.

1. Choose **Try the stock example**, then **Run with trace**. The table contains K001 through K016.
2. Choose **Create index** from Examples and click **Run**. Choose **Find K014** and click **Run with trace** again.

| Access path | Logical reads | Rows decoded | Quantity |
| --- | ---: | ---: | ---: |
| Sequential scan | 1 | 16 | 140 |
| Index lookup | 2 | 1 | 140 |

All 16 records fit on one page. The index adds a leaf read, then points straight to the matching record. The counters measure work inside the engine. Physical disk traffic and wall-clock speed depend on other factors.

3. Click **Begin**, choose **Insert K017** and click **Run**. The seventeenth key splits the root.
4. Choose **Range from K012** and **Run with trace**. Select K014, then press **Ctrl+M**. Follow root P6 through leaf P5 to data page P2, slot 13.
5. Press **Esc**, choose **Rollback**, confirm and trace the range again. The result shrinks from six rows to five and the root returns to a single leaf.

![Index map showing the split root, the read path to K014 and a dashed link to the unvisited leaf](assets/studio/index-map.png)

The sample lives in temporary storage. Closing it removes the database, even after a commit. Create your own database to keep changes.

**Keyboard** — Ctrl+Enter runs one statement. Ctrl+Shift+Enter traces a SELECT. F6 and Shift+F6 move between panes. Tab and Enter navigate page cards. On a narrow screen, a run shortcut first reveals hidden SQL for review. [Studio guide](docs/studio.md)

## How a query reaches disk

```mermaid
flowchart TD
    A[SQL editor] --> B[Session worker]
    B --> C[Parse and bind]
    C --> D{Access path}
    D -->|Indexed predicate| E[B+ tree search]
    E -->|Record IDs| F[Heap pages]
    D -->|Sequential scan| F
    F --> G[Filter and order]
    G --> H[Rows and optional trace]
```

- **One session per handle.** A Qt worker thread owns the open database. The interface receives detached results and page snapshots. The CLI and Python API use the same engine directly.
- **Predictable planning.** The first indexed equality takes priority over a range. Without an eligible predicate, MiniDB scans the table. A lookup visits one node per tree level. A range also walks the relevant leaf chain and fetches matching records. Sorting *m* matches can cost O(*m* log *m*). [SQL rules](docs/sql.md) · [B+ trees](docs/indexes.md)
- **Bounded inspection.** Studio returns up to 2,000 rows, keeps the first 256 logical reads and draws up to 20 page snapshots. Counters include omitted reads. A partial map is labelled. A small LIMIT can still require scanning all matches. [Inspection API](docs/inspection.md)
- **Recovery.** A transaction stages changes in memory. Commit syncs full-page redo and its commit marker before installing the checkpoint. On open, MiniDB checks the file pair and validates the database. [Storage guide](docs/storage-guide.md) · [Page layout](docs/format.md) · [Recovery protocol](docs/transactions.md)

## Scope and data safety

Use disposable or backed-up data on a local filesystem. One owner holds the database exclusively. Keep the closed, validated database and its `.wal` companion together. Opening a file can replay a committed transaction. Physical power-loss behavior remains unverified.

| Boundary | Supported scope |
| --- | --- |
| Data | Signed 64-bit integers, UTF-8 text and Booleans. Encoded rows up to 4,074 bytes. Indexed text up to 240 UTF-8 bytes. |
| SQL | Single-table queries, typed parameters, one ordering column and transactions. Joins, aggregates, NULL and concurrent readers are outside this subset. |
| Writes | Up to 4,096 dirty pages per transaction. Sparse index leaves and retired pages remain allocated. |
| Files | New files use format v3. Older v1 files open for inspection and require copy migration for writes. |

## Verification

Run from the extracted source folder after installing the GUI extra. The tests use temporary files. The recovery suite terminates disposable child processes to exercise interrupted commits.

```powershell
.\.venv\Scripts\python.exe -W error::ResourceWarning tests/ci_checks.py core
$env:QT_QPA_PLATFORM = "offscreen"
try {
    .\.venv\Scripts\python.exe tests/ci_checks.py studio
} finally {
    Remove-Item Env:QT_QPA_PLATFORM
}
```

The accepted build passed 93 core and 30 Studio tests on Linux with Qt offscreen. The owner reported all nine [Windows checks](docs/windows-acceptance.md) passed, including Narrator, native dialogs and scaling. Native Linux dialogs and macOS remain unverified.

With 2,000 results and the map open, 40 selection changes took **80.89 ms** in the revised client and **158.52 ms** in the preceding build. These are Linux offscreen medians for the same workload. The change limits repaints to the affected cards. [Method and results](docs/phase-5.md) · [Benchmark script](benchmarks/workbench.py)

## License and development

MiniDB builds on the earlier MiniDB engine and Studio code. The original [MIT notice](LICENSE) is preserved. Qt, PySide6 and Shiboken have separate terms. See [attribution and dependencies](docs/attribution.md).

AI tools assisted with implementation, testing, documentation and release preparation. The project owner performed the Windows review. Independent certification is outside the scope of this candidate.
