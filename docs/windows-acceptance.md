# MiniDB Studio · Phase 5 Windows review

**Owner result · 29 December 2026** — All nine checks passed on the Phase 5 build, including Narrator, native dialogs and display scaling. The owner reported a combined result. Exact environment versions and scale factors were unspecified. For a new run, record PASS, FAIL or BLOCKED for each item. Use disposable files. Keep your real databases and their WAL files out of this test.

## Start on Windows

Extract the source archive into a new folder under Documents\GitHub. Open PowerShell in the extracted MiniDB folder containing pyproject.toml. Use Python 3.11 or later. Installation needs internet access for the Qt packages. The commands install into a local virtual environment.

```powershell
py -3 --version
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install ".[gui]"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -c "from PySide6.QtWidgets import QApplication; app=QApplication([]); print(app.platformName())"
.\.venv\Scripts\minidb-gui.exe
```

Stop if installation fails or the platform printed is anything other than **windows**. The desktop launcher opens a separate window. The first run may show existing local preferences and recent paths if you have used Studio on this PC.

## Review the desktop build

| # | What to try | Expected result |
| --- | --- | --- |
| 1 | Launch Studio. Cancel Create and Open once each. | The workspace starts disconnected with no results. Neither cancellation changes it. |
| 2 | Choose **Try the stock example**. Focus the editor. Press Ctrl+Shift+Enter, then F6. | The result is 140. Focus reaches the results. Shift+F6 returns to the editor. Tab leaves it. |
| 3 | Choose **Create index** and Run. Click **Begin**. Choose **Insert K017** and Run. Choose **Range from K012** and Run with trace. Select K014 and press Ctrl+M. | Six rows appear. The map shows root P6, leaves P4 and P5, and data page P2. K014 selects slot 13. In a wide window, selecting K017 changes the highlight to slot 16. |
| 4 | From the map's Workbench button, press F6. Tab between cards, then F6 to reach read order. Press Enter on a read. | The focus outline stays visible. Pages opens the chosen page. Return to SQL editor, open the map from Results, press Esc and check the selection. |
| 5 | Narrow the window until the map hides the SQL editor. Press Ctrl+Enter once. Click **Rollback**, confirm and trace the range again. | The first shortcut reveals SQL without executing it. After rollback K017 disappears, five rows remain and the root is a single leaf. |
| 6 | Turn on Windows Narrator with Win+Ctrl+Enter. Repeat the result, card and read-order navigation. Turn Narrator off when done. | Listen for the column and value, page identifiers and read position. Record anything missing, confusing or repeated. |
| 7 | Check dark and light themes with 100% and 150% Windows scaling where available. Try 20 pt content and wrapping. Restore your prior settings. | Controls remain reachable, text is readable and the selected slot has a taller mark. Record unavailable scaling modes as BLOCKED. |
| 8 | Cancel an export, then save both CSV and JSON to new files. Create a separate disposable database, close it and reopen it through the native dialog. | Cancel creates no file. Both exports contain five rows. Reopening succeeds. |
| 9 | In the disposable database, click Begin, then try closing. Cancel once. Roll back and exit. Relaunch, then close again. | Cancel keeps the transaction active. Exit completes cleanly. No SQL or data is preloaded on restart. |

For a failure, include the step number, expected and observed behavior, and a screenshot with private information removed. Keep the archive name and environment with each result so that later runs can be distinguished.

```text
Windows version / display scale / Python / Qt
1 ___  2 ___  3 ___  4 ___  5 ___  6 ___  7 ___  8 ___  9 ___
Notes
```
