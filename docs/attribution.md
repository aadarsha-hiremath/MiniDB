# Attribution and dependencies

The database engine and desktop application continue the earlier MiniDB engine and MiniDB Studio codebases. Both carry the same [MIT notice](../LICENSE), including the original line “Copyright (c) 2026 Aadarsh”. The source package preserves that notice.

The workbench and index map screenshots show the application running with synthetic stock data. The earlier screenshots in the Studio guide are labelled separately. AI tools assisted in development, verification and writing. The owner supplied the Windows acceptance results.

## Runtime and tooling

| Component | How it is used |
| --- | --- |
| Python 3.11 or later | The engine and CLI use the standard library. Install Python separately. |
| PySide6 Essentials and Shiboken | Installing the GUI extra resolves these separately. The local review used version 6.12.1 of both. Their package metadata lists LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only. Qt components have their own notices. |
| Setuptools | Used during packaging. The project declares its build requirements in [pyproject.toml](../pyproject.toml). |

The source ZIP includes reference copies of the [LGPL v3](../third_party_licenses/LGPL-3.0-only.txt) and [GPL v3](../third_party_licenses/GPL-3.0-only.txt). It contains no Python interpreter, Qt libraries, bundled dependency wheels or frozen executable. Any future binary distribution needs a separate review of the exact files, applicable licenses and notices it ships.
