# MiniDB Studio 0.5.0rc1

**Source-only prerelease candidate for educational use.** Python 3.11 or later is required. Install the GUI extra to use Studio. See the [quick start](../README.md#install-and-run-on-windows).

## What to try

Start with an empty workspace or load the temporary stock example. Trace a SELECT, follow the read order and inspect a result's page and slot. Insert a seventeenth key in a transaction, open the index map and roll back the split. The [walkthrough](studio.md#follow-a-stock-lookup) gives the expected values.

The workbench adds keyboard pane navigation, a compact map view and larger content sizes. Changing rows repaints only the affected map cards. The [benchmark](phase-5.md) records the observed change on Linux.

## Compatibility and verification

The file format stays at v3. A v1 database requires copy migration before writes. Back up the closed database and its WAL together before migration or testing. The application supports one owner and a single-table SQL subset. Keep the 2,000-row result, 256-event trace and 20-page map limits in mind.

The Phase 5 owner review covered the same Studio code on Windows. The release candidate changes the version, packaging checks, workflow and documentation. No separate native Windows run is claimed for this archive. Physical power-loss testing, native Linux dialogs and macOS are outside the verified scope.

See [reporting and data handling](../SECURITY.md), [MIT license](../LICENSE) and [dependency notices](attribution.md).
