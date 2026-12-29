# Security and local data

MiniDB is an educational, single-owner database for local files. Use trusted files in a directory you control. Keep sensitive or production data out of the example workflows.

## Reporting a concern

Use the repository's private **Report a vulnerability** option when available. If that option is missing, ask the maintainer for a private channel without posting technical details. During a private review, contact the person who provided the archive directly.

Include the package version, operating system, Python version, expected behavior and a minimal example using invented records. Remove personal paths, credentials and real records from logs and screenshots. Keep database files, WALs and exports out of public issues.

## Handling data

- The main file, WAL and exports can contain readable data. Checksums help detect damage. They provide neither encryption nor user authentication. Use operating-system permissions to control access.
- Keep both files together. Allow recovery and validation to finish before backing up a closed database. After an uncertain commit, reopen and inspect the state before retrying the operation.
- Studio saves recent paths, column settings and other preferences locally. Reset preferences in Settings to clear recent paths. Diagnostic logging records operation names and exception classes. Review any material before sharing it.
- Exports include every result column, including hidden ones after confirmation. CSV preserves values literally. A spreadsheet may interpret some text as a formula. Prefer JSON for untrusted rows or explicitly import the CSV columns as plain text.
- Bind values through the Python API with `?` parameters. Run only statements you understand. The CLI can expose statement text through shell history.
