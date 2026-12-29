# MiniDB Studio

Studio is a local Qt Widgets client for MiniDB. The first window is empty. Create or open a MiniDB file, or pick one from File → Open recent. The connected database filename in the header has a full-path tooltip. Core-only installations can continue to use the CLI and the Python API.

![Empty MiniDB Studio with Create database, Open file and an optional stock example](../assets/studio/workspace.png)

## Follow a stock lookup

The example is optional. Choose **Try the stock example** on the welcome screen or in the File menu. Studio creates a temporary database with SKUs K001 through K016. The first statement appears in the editor, ready for you to run. The example list only loads text. Studio never adds the temporary file to your recent databases.

Use **Run with trace** for one SELECT in the editor. **Run** executes normally. **Explain** shows a plan without reading rows. To compare the same query before and after building an index, use the following steps.

| Action in SQL editor | Expected observation |
| --- | --- |
| Choose Find K014 and Run with trace | Quantity 140. Sequential scan, one logical read, 16 rows decoded. |
| Choose Create index and Run | The Indexes tab lists stock_sku. The new root is a leaf with 16 entries. |
| Choose Find K014 and Run with trace | Quantity 140. One leaf read, one data page read and one row decoded. |
| Click Begin, then choose Insert K017 and Run | The transaction is active. Inserting the seventeenth entry splits the root. |
| Choose Find K017 and Run with trace | Quantity 170. The trace shows a staged branch, leaf and data page. |

For a wider view, choose **Range from K012** and **Run with trace**. Select K014, then click **Index map** or press **Ctrl+M**. The same SQL and result grid stay beside the map in a wide window. A compact window gives the map the full workspace. **Esc**, **Workbench** or **Ctrl+M** brings back the editor with its selection.

![Index map of stock_sku highlighting K014 in the returned range](../assets/studio/index-map.png)

Use **F6** and **Shift+F6** to move between visible panes in the SQL workspace. **Tab** moves out of the editor and visits individual controls. In the map, press **F6** from Workbench to reach a card, then use **Tab** to move through the cards or **F6** again to jump to the read order. Press **Esc** to return to the workbench. If you opened the map from the results using **Ctrl+M**, focus returns to that grid.

Each page card opens the underlying page. Use Tab and Enter from the keyboard. Double-click a cell in **Read order** or press Enter on it to inspect a repeated visit. The workbench groups reads by page and shows the logical page and zero-based slot of the selected row. **Page map** shows data pages for a sequential scan.

Open **Trace** and activate the branch read with Enter or **Inspect selected page**. On **Pages**, follow **Child 1**. The right leaf holds nine entries. A record ID such as `2:16` gives the logical data page and zero-based slot. Open that link, select **Slot 16** and press **Open selected link** to inspect K017. Branch values mark the lower bounds of their children. They can outlive the original records.

![Staged right leaf with nine stock keys and links to their data page](../assets/studio/stock-leaf.png)

Return to **SQL editor** and choose **Rollback**. Inspect the index again through **Indexes → Inspect selected root** or the root selector on **Pages**. The root is a leaf with 16 entries again. To try persistence, repeat the insertion, choose **Commit**, then **Health → Check integrity** and look up K017. Closing or replacing the example removes the temporary directory. Use a database you create yourself for lasting work.

### Reading the map

A solid branch link leads to a child in the captured reads. A dashed link shows a child outside that captured path. Leaf-to-data links follow returned record IDs. The strip highlights matching slots and draws a taller mark for the selected record. Dense pages group slots into blocks. Use the exact numeric slot in the inspector for individual records.

The worker takes up to 20 distinct page snapshots after a traced SELECT, prioritizing observed pages and filling the remaining space with children of observed branches. Snapshot work contributes to elapsed time but sits outside the query counters. The map opens on demand. **Partial map** flags omitted reads, omitted pages or missing children. The full event list remains available in **Trace** up to the capture limit.

### Reading the measurements

The first 256 logical reads appear in execution order. Totals include repeated reads and all omitted events. A node visit counts toward logical reads. The number of decoded rows includes rows rejected by filters. Operating system caching and physical disk I/O are outside these counters. A query with LIMIT 0 can show zero reads. A failed query shows no partial trace.

Page inspection uses the same session as the editor. A staged page reflects the current transaction. Where an older file page exists, its number identifies the backing location. A new staged page has no backing location yet. A live slot opens a record on request. Deleted slots have no link. The page inspector reads one page at a time and does not change the query counters.

Changing the SQL text or selection labels the displayed rows as a previous result and clears the plan and trace. Running a new statement clears the old result before execution. Writes, transaction transitions and connection changes invalidate storage views. An export rejected by the filesystem leaves the complete result available for a retry. A rollback-only session requires rollback before further inspection.

### Verification scope

The new workbench, index map and first-launch screenshots show Qt running offscreen on Linux. The leaf detail screenshot shows Phase 3. The owner reported that the Phase 5 build passed all nine [Windows review checks](windows-acceptance.md), including native dialogs, screen reading, display scaling and keyboard focus. See the [Phase 5 comparison](phase-5.md) for the offscreen benchmark. The older gallery and release measurements describe the original 0.4.0 client.

## Using the workspace

| Task | Action |
| --- | --- |
| Browse | Select a table in the explorer. Smaller windows use tabs for workspace navigation. If a selected record hides the explorer, use **Workspace → Toggle inspector** to restore space. Table data reads up to 128 records in physical RID order. Next advances the existing iterator. Refresh or F5 reloads the first record window for the selected table. Selecting a column opens its schema. |
| Inspect | Select a record, schema field or index. The side inspector displays the selection. Drag the dividers or use the Workspace menu to hide either side panel. |
| Write SQL | Enter one complete statement, including multiline SQL. Ctrl+Enter runs the whole editor. Ctrl+Shift+Enter runs a traced SELECT. When the map hides the editor, pressing either shortcut first reveals the statement without submitting it. Use the **•••** menu for **Run selection**, **Save SQL as** and **Clear editor**. Run selection submits only selected text as one statement. The engine rejects extra statements before running any. Ctrl+S saves the draft to a new SQL file. |
| Manage data | Use CREATE TABLE, INSERT, UPDATE or DELETE in the editor. The grid is read-only. Studio asks before UPDATE, DELETE, DROP INDEX and ROLLBACK. The engine supports integer, text, and Boolean fields. |
| Work in a transaction | Begin, Commit, and Rollback operate on the editor's handle. The status bar shows current transaction state. The last-operation text records events such as a successful commit. A failed SQL statement in an active transaction can require rollback. |
| Manage indexes | Open Indexes to inspect the name, table, column and root page. Create index selects a table and column. Drop index asks which index to remove and requests confirmation. Outside the selected Table data view, F5 refreshes catalog metadata. Run SQL again to refresh its results. |
| Explain | With one SELECT in the editor, choose Explain. The Query plan tab shows the engine's access path and the inspected statement. EXPLAIN SELECT also works directly. |
| Copy and export | Ctrl+C copies the current cell. The grid context menu can copy selected rows as tab-separated text. Right-click the header to change column visibility. Export writes the entire successful SQL result, including hidden columns, to a new UTF-8 CSV or JSON file. CSV preserves the original text. For untrusted values, prefer JSON or import columns as text to prevent spreadsheet formula evaluation. See [local data safety](../SECURITY.md). |
| Check health | Health shows format, transaction, checkpoint, main and WAL byte sizes, actual replay on open, and the last validation. Check integrity closes the idle handle and opens and validates it again. A failure reacquiring the lock is surfaced. |
| Migrate v1 | Opening v1 selects Health. Choose Migrate to v3 and a new destination. The engine validates and copies the source, then Studio opens and verifies the destination. The source remains the backup. |
| Find and navigate | Ctrl+N creates, Ctrl+O opens. Ctrl+F searches the current editor, grid window or text view. The explorer has its own name filter. Use the keyboard to navigate tree items and rows. Escape cancels standard dialogs. |

A SELECT may return up to **2,000 rows** in Studio. A larger result fails with a suggestion to narrow the filter or add LIMIT. A small LIMIT can still require scanning every match to preserve ordering. Parsing and statement failure semantics are shared with the engine. An oversized SELECT in an explicit transaction makes it rollback-only. UPDATE and DELETE use the engine's original target materialization and transaction dirty-page limits. Table browsing uses sequential windows. There is no OFFSET pagination, editable spreadsheet grid, multiple concurrent connections, or arbitrary script runner.

## Ownership, shutdown and recovery

The window sends a named command to a queue and admits one outstanding operation. A QThread runs a persistent Python loop and owns the engine session for its entire lifetime. This matters because the pager checks the identity of the Python thread object. SQL controls, catalog inspection and table reads share this session. The worker returns read-only snapshots with a request number, session ID and generation. Studio ignores replies for superseded requests. During page navigation the newest pending destination replaces any earlier waiting destination. Only the GUI thread touches widgets and table models.

Open either installs a successfully validated candidate or reports failure. Switching away from an active transaction requires explicit confirmation to discard it. A failed commit reports its engine outcome. Studio blocks further SQL on a failed handle. Close and reopen the original database, inspect the recovered state, and decide whether the operation needs to be repeated. Studio does not retry it. The replay indicator comes from successful engine recovery. The permanent 4 KiB WAL also exists on a clean database.

Closing the window during work waits for the current command. The user can cancel closing, save or discard edited SQL, or return to an active transaction. Running commits, index builds and validation finish on their owner thread. Closing a file leaves SQL text in the editor for the next connection. Exports and SQL saves require new filenames to protect pre-existing files. Keep closed, validated database/WAL pairs together for backup. [Storage guarantees and failure model](transactions.md).

## Preferences and diagnostics

Settings are kept in `studio.json` under Qt's per-user AppConfigLocation for MiniDB Studio. QSaveFile atomically replaces the settings file. Invalid individual preferences fall back to defaults. Dark is the initial theme. Light and System are available, along with three row densities, content size for the editor, grids, explorer and details, editor family, wrap and reduced motion. Pane sizes, sidebar/inspector preference, window size, column widths/visibility, and up to eight recent paths survive restart. Reset preferences and history from Settings. SQL drafts and result values are excluded. A size-limited `studio.log` under AppLocalDataLocation records operation names and exception classes.

## Original Windows 0.4.0 screenshots

[Empty workspace](../assets/studio/first-launch.png) · [SQL and results](../assets/studio/sql-workspace.png) · [Table and inspector](../assets/studio/table-grid.png) · [Query plan](../assets/studio/query-plan.png) · [Database health](../assets/studio/health.png) · [Light theme and indexes](../assets/studio/light-indexes.png).

The screenshot harness explicitly creates a temporary field-observation database and runs real queries. The application never creates this dataset on first launch.

## First-time verification

Use the [source installation instructions](../README.md#install-and-run-on-windows) to install Studio. The [v0.4.0 verification results](release-notes-0.4.0.md#verification) cover offscreen CI on Windows and Ubuntu and five manual native Windows GUI checks. The steps below are a broader walkthrough for your own installation.

1. Launch Studio from the installed virtual environment. Confirm the empty workspace. Open the native **Create** dialog and cancel it, then open it again and create a fresh `studio-check.mdb` in a disposable folder. Use **File → Close database**. Open the native **Open** dialog and cancel it, then reopen `studio-check.mdb` using that dialog.
2. Run each of the following as a separate statement. Use the buttons or SQL commands for the transaction boundaries.

   ```sql
   CREATE TABLE notes (id INT, title TEXT)
   BEGIN
   INSERT INTO notes VALUES (1, 'First observation')
   COMMIT
   BEGIN
   UPDATE notes SET title='Draft' WHERE id=1
   ROLLBACK
   SELECT * FROM notes
   ```

3. Verify the title is `First observation`. Open the table in the explorer, select its row, and inspect its RID. Create an index on `id`, then Explain `SELECT title FROM notes WHERE id=1`. The plan should name that index.
4. Rerun the SELECT and copy the cell. Cancel the export picker once and confirm the folder is unchanged. Export to new CSV and JSON files and verify that each contains the result. Run Check integrity.
5. Generate an indexed v1 file in the disposable folder. Open it in Studio, run `SELECT s FROM records WHERE n=4`, and use **Health → Migrate to v3…** to create a different path. Reopen the migrated file. Confirm that Health reports v3, integrity passes, the query returns the same two rows, and Indexes still lists `by_n`.

   ```powershell
   .\.venv\Scripts\python.exe tests/legacy_fixture.py --indexed "$env:TEMP\studio-v1-check.mdb"
   ```

6. Start a transaction and try closing the file. Cancel and verify the transaction remains active. Roll back explicitly. Edit the SQL draft and close the application to exercise the save/discard prompt. Restart, reopen the disposable database, and confirm the persisted result. To check settings persistence, change the theme, density, wrap and a column width before exiting and verify them after restart.
