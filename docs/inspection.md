# Inspecting MiniDB queries and pages

MiniDB offers two inspection methods on an open database handle. Use the same thread that opened the database. The CLI and `Database.execute` retain their existing results.

## Follow one lookup

Run the example from the extracted MiniDB folder using Python 3.11 or newer. It creates and removes a temporary database and its WAL. It needs no GUI packages.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from minidb import Database

with TemporaryDirectory() as folder, Database.create(Path(folder) / "stock.mdb") as db:
    with db.transaction():
        db.execute("CREATE TABLE stock(sku TEXT, qty INT)")
        for n in range(1, 17):
            db.insert("stock", {"sku": f"K{n:03}", "qty": 10 * n})

    query = "SELECT qty FROM stock WHERE sku = ?"
    result, plan, trace = db.inspect_query(query, ("K014",), trace=True)
    assert result.rows == [{"qty": 140}]
    assert (plan.scan, trace.reads, trace.rows_decoded) == ("sequential", 1, 16)
    db.create_index("stock_sku", "stock", "sku")
    indexed, plan, trace = db.inspect_query(query, ("K014",), trace=True)
    assert indexed == result
    assert (plan.scan, trace.reads, trace.rows_decoded) == ("equality", 2, 1)

    db.begin()
    db.insert("stock", {"sku": "K017", "qty": 170})
    root = db.inspect_page(db.indexes("stock")[0][2])
    assert root.source == "staged" and root.physical_page is None
    assert [len(db.inspect_page(i).entries) for i in root.children] == [8, 9]
    db.rollback()
    restored = db.inspect_page(db.indexes("stock")[0][2])
    assert restored.kind == "leaf" and len(restored.entries) == 16
```

The indexed lookup decodes one row and reads two pages, a leaf and the data page. The sequential scan decodes all 16 rows on one page. Both return 140. This example illustrates the work each plan performs. It does not establish a speed advantage.

## API and limits

- `inspect_query(sql, params=(), *, trace=False, include_locations=False, max_result_rows=None)` returns the usual result, an immutable plan and an optional immutable trace. Only SELECT and EXPLAIN SELECT are accepted. The standard parser, binder, planner and executor run once per engine call. An error clears the collector and preserves the ordinary SQL error and transaction rules.
- With both `trace=True` and `include_locations=True`, `trace.locations` holds up to the first 2,000 record IDs in final result order, after sorting and LIMIT. Otherwise the location tuple is empty when a trace exists. The executor captures these IDs before projection so equal output values still have separate positions. Use locations only while the database state is unchanged.
- The plan records the scan, table, index, indexed column, bound constraints, other predicates, ordering and limit. Bounds retain the constraints used to form the index interval. The executor still checks all predicates. The Studio explanation now reads the scan kind. A table named `IndexCards` gets a sequential explanation when the planner scans the table.
- EXPLAIN only plans. It always returns `None` for the trace. An executed SELECT with tracing disabled also returns `None`. A traced SELECT with LIMIT 0 returns a trace containing zeros.
- Each successful pager read counts once, including repeated visits to a page. Node visits are part of that total. Decodes count successful record decodes before filtering. The first 256 reads carry sequence, logical ID, source and page kind. The remaining reads contribute to exact counters and `omitted`. The trace contains no SQL, paths, keys or row values.
- `inspect_page(page_id)` reads a single validated logical page. The database guard rejects closed, failed, foreign-thread and rollback-only handles. The inspector checks the checksum and local structure. The full database validation still runs on open. No follow-up page reads occur during a snapshot.
- Catalog pages provide the schema. Data pages report slot byte lengths, deleted slots as `None`, live and deleted counts, and free bytes. Use `db.get(table, RecordID(page_id, slot))` to retrieve a chosen live row. Index definitions point to the root. Branch entries are separator fences. Leaf entries reference records. Duplicate keys retain distinct record IDs. Empty leaves and retired pages have separate kinds.
- A v1 logical page maps directly to its file page. A v3 file-backed page maps to logical ID plus two. For an existing staged page, the physical number identifies the older backing location. The values come from the overlay. Newly allocated staged pages have no backing number.
- A snapshot describes a moment in the current handle. Refetch after writes, transaction changes and reopen. Keep snapshots local. Bound conditions and selected index entries may contain user values, even though their default representations omit those values.

## Local verification

The baseline was MiniDB Studio commit `c09a95e984b882c89276b37471044c3996fd6331`. The local environment was Linux x86-64 with CPython 3.12.16. The engine wheel was installed into a fresh virtual environment without Qt. Its package metadata, CLI and persistence smoke checks passed. All 77 existing core tests and 10 new inspection tests passed with zero skips. They include crash recovery, locks, rollback-only handling, migration and the stock split through rollback, commit and reopen.

To repeat the engine checks from the project root, run the following commands.

```sh
python -W error::ResourceWarning -m unittest discover -s tests -v
python -m benchmarks.inspection
```

The regression tests exercise 255, 256 and 257 actual reads. They compare calls to the pager, node reader and decoder with the trace. The larger fixture uses the existing Studio generator and a separate Python profiler. Both runs compare the returned rows against ordinary execution.

| Input rows | Logical reads | Node visits | Decoded | Returned | Retained | Omitted |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 3,000 | 1,330 | 10 | 1,320 | 24 | 256 | 1,074 |
| 12,000 | 5,318 | 38 | 5,280 | 24 | 256 | 5,062 |

### Exploratory engine timings

The query selects stations with elevation at least 240, sorts by descending elevation and returns the first 24 rows. Each mode used the same database at each size with a 2,000-row result capacity. Each trial ran in a fresh process. Timing covered the engine call on an open handle. Seeding, startup, open, profiling, Qt and painting were excluded. The order alternated between legacy/off/on and its reverse. One untimed round preceded 20 recorded rounds. The p95 is the 19th sorted sample.

| Rows | Mode | Median (ms) | p95 (ms) | Median change from preceding mode |
| ---: | --- | ---: | ---: | ---: |
| 3,000 | Legacy execute | 61.894 | 78.260 | — |
| 3,000 | Candidate execute | 64.266 | 89.436 | +2.372 ms (+3.83%) |
| 3,000 | Candidate inspect with trace | 65.638 | 78.578 | +1.373 ms (+2.14%) |
| 12,000 | Legacy execute | 239.707 | 290.007 | — |
| 12,000 | Candidate execute | 239.709 | 297.988 | +0.002 ms (+0.001%) |
| 12,000 | Candidate inspect with trace | 248.056 | 357.759 | +8.348 ms (+3.48%) |

The large traced sample showed a higher p95. These variable Linux engine timings cannot establish Windows service or GUI latency. The Studio explanation passed the headless session regression. PySide6 was unavailable, so the new rendered explanation test and existing Qt suite remain unverified here. Native Windows usability, memory and latency measurements remain open. The Studio trace panel, selection invalidation and sample actions belong to later work.

<details>
<summary>Raw engine timings in milliseconds</summary>

```text
3000
legacy 61.893617500000005 78.260327 [58.010429, 51.554279, 55.621358, 69.898914, 65.048644, 88.215092, 78.260327, 74.459957, 58.789737, 61.475536, 55.186146, 61.348294, 67.432823, 64.953203, 58.117146, 71.284722, 59.282588, 61.971134, 78.171699, 61.816101]
off 64.265923 89.435793 [60.625841, 64.295865, 84.532742, 66.734223, 83.772948, 64.235981, 55.227832, 74.555752, 89.435793, 55.96934, 58.089736, 69.491771, 57.608117, 55.720453, 57.676711, 59.661101, 70.084442, 54.331001, 92.074016, 76.400987]
on 65.63845 78.577757 [60.206351, 78.577757, 70.999062, 69.766343, 79.493768, 62.988294, 58.863329, 65.94201, 66.445966, 66.326034, 56.599733, 61.792645, 66.204675, 63.593016, 71.093883, 62.684819, 59.484815, 57.122642, 65.33489, 72.33166]
12000
legacy 239.706611 290.006502 [245.554989, 246.319662, 249.897613, 460.7201, 212.436067, 290.006502, 227.791836, 261.984979, 216.363851, 267.975573, 261.129879, 199.20852, 245.835997, 207.87735, 233.858233, 257.631795, 221.93607, 226.019567, 216.679899, 217.856076]
off 239.70871449999999 297.988373 [270.07892, 297.988373, 230.823638, 272.80136, 260.325731, 242.437868, 236.979561, 217.048135, 230.778977, 309.142816, 234.199967, 262.082434, 201.315136, 185.3545, 289.508609, 275.303297, 220.33642, 245.204492, 218.883058, 205.170232]
on 248.05643450000002 357.75863 [357.75863, 272.285241, 245.17356, 360.661952, 243.935727, 222.947871, 243.247428, 209.152678, 258.451597, 251.153299, 274.905293, 232.881162, 216.438733, 261.76948, 250.939309, 311.750514, 293.501204, 212.119529, 218.953031, 227.966712]
```

</details>
