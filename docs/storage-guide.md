# Storage guide

## Storage architecture

| Module | Responsibility |
| --- | --- |
| `cli` | Parse command arguments and render results. |
| `sql` and `executor` | Tokenize and parse statements into typed syntax trees, bind values, select an access path, and evaluate queries. |
| `btree` | Encode index keys, route searches through disk pages, split nodes, maintain leaf entries, and validate persisted trees. |
| `database` | Apply table operations, route record IDs, and iterate pages in physical order. |
| `schema` and `catalog` | Validate typed rows and serialize schemas into dedicated catalog pages. |
| `pages` and `binary` | Pack slotted data pages, bound field reads, and compute CRC-32. |
| `pager` | Own the file pair, exclusive locks, transaction overlay, page allocation, and checkpoint lifecycle. |

The v3 database starts with an immutable identity page and separate completed and intended checkpoint stamps. The `wal` module serializes full-page redo, validates commit markers and installs checkpoints. Tagged pages hold schemas, table records, index definitions, tree nodes, and retired space. Opening validates all pages, decodes every live row, checks index coverage, and retains a catalog of names, roots, and table page IDs. A record lookup reads its target page directly. Inserts use the first table page with space, then append a page if necessary. Table scans visit live records by ascending page and slot. A mutation invalidates a scan in progress.

The maximum encoded row is **4,074 bytes**, including field lengths. Delete compacts the payload and retains a four-byte tombstone. A growing update that cannot fit its original page raises `NoSpace` and preserves the old record. The byte-level specification includes offsets, type tags, allocation order, and validation rules. [Read the file format](format.md).

## Durability and compatibility

A successful write outside an explicit transaction commits the complete record operation or SQL statement. The exclusive handle sees its own tentative writes. Commit synchronizes the WAL before installing a checkpoint. Recovery runs on open while both files are locked. Errors during commit report a known abort, an uncertain outcome, or a committed change awaiting recovery. Reopen and inspect the result before retrying an uncertain operation. [Protocol, file layout, diagrams and error handling](transactions.md).

New databases use format v3. Existing v1 databases from Phases 1 and 2 open for inspection and queries. To enable writes, run `minidb migrate original.mdb upgraded.mdb` with a fresh destination. The source is validated and retained as a backup. Migration preserves record IDs and indexes. For a v3 backup, validate and close the database, keep other writers out, then copy **both** the main file and its clean WAL. A pending WAL is bound to the original file identity.

The engine supports one process and thread per open handle on a local filesystem. A transaction may dirty 4,096 distinct pages (16 MiB of page images). Indexed text fits 240 UTF-8 bytes. Empty leaves and retired pages stay allocated. Joins, aggregation, savepoints, MVCC, and simultaneous readers remain outside this release. Physical power-loss behavior depends on filesystem and hardware sync guarantees.
