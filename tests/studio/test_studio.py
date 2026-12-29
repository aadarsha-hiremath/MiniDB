"""Installed-package Qt integration tests. All files and preferences are disposable."""

import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest
from functools import wraps
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from minidb import Busy, Database, wal
from minidb.binary import PAGE_SIZE, seal
from minidb.pager import HEADER
from minidb_studio.service import Session
from minidb_studio.settings import Settings
from minidb_studio.window import Window


def until(predicate, *, describe=lambda: "Studio"):
    if predicate():
        return
    start = monotonic()
    loop = QEventLoop()
    poll = QTimer()
    deadline = QTimer()

    def check():
        if predicate():
            loop.quit()

    poll.timeout.connect(check)
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    poll.start(10)
    deadline.start(30_000)
    loop.exec()
    poll.stop()
    deadline.stop()
    if not predicate():
        raise AssertionError(
            f"Timed out after {monotonic() - start:.2f}s waiting for {describe()}"
        )


def dispose_stopped_window(window):
    if not window.thread.wait(5000) or not window.thread.isFinished():
        raise AssertionError("Studio worker thread survived window close")
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def restart_studio(root, operation):
    helper = Path(__file__).with_name("restart.py")
    subprocess.run(
        [sys.executable, str(helper), str(root), operation],
        env={**os.environ, "QT_SCALE_FACTOR": "1.5"},
        check=True,
        timeout=40,
    )


class StudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        cls.app.setStyle("Fusion")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "studio.mdb"
        self.win = Window(Settings(self.root / "settings.json"))
        self.win.show()
        QApplication.processEvents()
        self.addCleanup(self.shutdown)

    def shutdown(self):
        if not self.win.stopped:
            self.wait(lambda: not self.win.busy, "pending operation before shutdown")
            self.win.editor.document().setModified(False)
            with patch.object(self.win, "confirm", return_value=True):
                self.win.close()
                self.wait(lambda: self.win.stopped, "worker shutdown")
        dispose_stopped_window(self.win)

    def wait(self, predicate, operation, *, progress=None):
        def describe():
            window = self.win
            return (
                f"{operation}; worker_running={window.thread.isRunning()}, "
                f"queued={window.thread.commands.qsize()}, busy={window.busy}, "
                f"closing={window.closing}, error_visible={bool(window.notice.text())}, "
                f"progress={dict(progress or {})}"
            )

        until(predicate, describe=describe)

    def go(self, name, *args, ok=True, progress=None):
        self.assertTrue(self.win.submit(name, *args))
        self.wait(lambda: not self.win.busy, name, progress=progress)
        if ok:
            self.assertFalse(self.win.notice.text(), self.win.notice.text())
        else:
            self.assertTrue(self.win.notice.text())

    def create(self):
        self.go("open", str(self.path), True)
        self.go("sql", "CREATE TABLE notes(id INT, body TEXT, flag BOOL)")

    def test_table_name_is_not_a_scan_kind(self):
        self.create()
        self.go("sql", "CREATE TABLE IndexCards(id INT)")
        self.go("sql", "EXPLAIN SELECT * FROM IndexCards")
        display = self.win.plan.toPlainText()
        self.assertIn("Sequential Scan on IndexCards", display)
        self.assertIn("A sequential scan", display)
        self.assertNotIn("B+ tree", display)

    def query(self, text):
        self.win.editor.setPlainText(text)
        self.win.editor.setFocus()
        QTest.keyClick(
            self.win.editor, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier
        )
        until(lambda: not self.win.busy)

    def test_empty_and_sql_shortcut_selection_and_invalid_sql(self):
        self.assertEqual(self.win.stack.currentIndex(), 0)
        self.assertFalse(self.win.run_btn.isEnabled())
        self.create()
        self.query("INSERT INTO notes VALUES(9, 'A', TRUE)")
        self.query("SELECT * FROM notes")
        self.assertEqual(
            self.win.results.dataset.rows, [{"id": 9, "body": "A", "flag": True}]
        )
        self.query("SELECT * FROM notes; DELETE FROM notes")
        self.assertIn("expected", self.win.notice.text())
        self.assertIn("DELETE", self.win.editor.toPlainText())
        self.win.editor.selectAll()
        self.win.editor.insertPlainText("SELECT id FROM notes\nDELETE")
        cursor = self.win.editor.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(20, cursor.MoveMode.KeepAnchor)
        self.win.editor.setTextCursor(cursor)
        self.win.sel_btn.click()
        until(lambda: not self.win.busy)
        self.assertEqual(self.win.results.dataset.rows, [{"id": 9}])

    def test_lock_and_failed_switch_preserves_session(self):
        self.create()
        with self.assertRaises(Busy):
            Database.open(self.path)
        bad = self.root / "bad.mdb"
        bad.write_bytes(b"bad")
        self.go("open", str(bad), False, False, ok=False)
        self.assertEqual(self.win.snap["path"], str(self.path))
        self.go("open", str(self.path), True, ok=False)
        self.go("sql", "SELECT * FROM notes")
        self.assertEqual(self.win.results.dataset.columns, ["id", "body", "flag"])

    def test_transaction_buttons_rollback_only_switch_and_rollback(self):
        self.create()
        self.win.tx_buttons["Begin"].click()
        until(lambda: not self.win.busy)
        self.go("sql", "INSERT INTO notes VALUES(1,'pending',TRUE)")
        other = self.root / "other.mdb"
        with Database.create(other):
            pass
        with patch.object(self.win, "confirm", return_value=False):
            self.win.open_path(str(other))
        self.assertEqual(self.win.snap["state"], "active")
        self.go("sql", "bad statement", ok=False)
        self.assertEqual(self.win.snap["state"], "rollback-only")
        self.assertFalse(self.win.tx_buttons["Commit"].isEnabled())
        with patch.object(self.win, "confirm", return_value=True):
            self.win.tx_buttons["Rollback"].click()
        until(lambda: not self.win.busy)
        self.go("sql", "SELECT * FROM notes")
        self.assertEqual(self.win.results.dataset.rows, [])
        self.go("sql", "BEGIN")
        self.go("sql", "INSERT INTO notes VALUES(2,'kept',TRUE)")
        self.win.tx_buttons["Commit"].click()
        until(lambda: not self.win.busy)
        self.assertIn("Committed", self.win.last.text())
        self.go("open", str(other))
        with Database.open(self.path) as db:
            self.assertEqual(db.execute("SELECT id FROM notes").rows, [{"id": 2}])

    def test_real_unknown_commit_requires_reopen(self):
        self.create()
        self.go("sql", "BEGIN")
        self.go("sql", "INSERT INTO notes VALUES(7,'uncertain',FALSE)")

        def fail(stage):
            if stage == "marker_written":
                raise OSError("injected failure before marker sync")

        with patch.object(wal, "boundary", fail):
            self.go("sql", "COMMIT", ok=False)
        self.assertIn("outcome: unknown", self.win.notice.text())
        self.assertFalse(self.win.run_btn.isEnabled())
        self.go("open", str(self.path))
        self.assertTrue(self.win.snap["recovered"])
        self.go("sql", "SELECT id FROM notes")
        self.assertEqual(self.win.results.dataset.rows, [{"id": 7}])

    def test_explorer_index_plan_check_and_unicode_exports(self):
        self.create()
        s = 'line\nsecond, "naïve"'
        self.go("sql", f"INSERT INTO notes VALUES(2,'{s}',TRUE)")
        self.go("sql", "CREATE INDEX note_id ON notes(id)")
        self.assertEqual(self.win.index_grid.dataset.rows[0]["Column"], "id")
        item = self.win.tree.findItems(
            "notes", Qt.MatchFlag.MatchExactly | Qt.MatchFlag.MatchRecursive
        )[0]
        self.win.navigate(item)
        until(lambda: not self.win.busy)
        self.assertEqual(self.win.data.dataset.rows[0]["Record ID"], "2:0")
        self.win.navigate(item.child(1))
        self.assertEqual(self.win.tabs.currentIndex(), 2)
        self.assertIn("body", self.win.inspect_text.toPlainText())
        self.go("sql", "EXPLAIN SELECT * FROM notes WHERE id=2")
        self.assertIn("using note_id", self.win.plan.toPlainText())
        self.go("sql", "SELECT * FROM notes")
        g = self.win.results
        g.setCurrentIndex(g.dataset.index(0, 1))
        g.copy_value()
        self.assertEqual(QApplication.clipboard().text(), s)
        g.copy_rows()
        self.assertIn("naïve", QApplication.clipboard().text())
        for kind in ("JSON", "CSV"):
            path = self.root / f"out.{kind}"
            self.go("export", str(path), g.dataset.columns, g.dataset.rows, kind)
            with path.open(encoding="utf-8", newline="") as f:
                if kind == "JSON":
                    self.assertEqual(json.load(f), g.dataset.rows)
                else:
                    self.assertEqual(next(iter(csv.DictReader(f)))["body"], s)
            self.go("export", str(path), g.dataset.columns, [], kind, ok=False)
        self.go("sql", "DROP INDEX note_id")
        self.go("check")
        self.assertEqual(self.win.snap["indexes"], ())
        self.assertIn("Passed explicit", self.win.health.toPlainText())

    def test_large_grid_windows_and_bounded_sorted_index_results(self):
        with Database.create(self.path) as db, db.transaction():
            db.execute("CREATE TABLE numbers(i INT, rank INT)")
            for i in range(2010):
                db.insert("numbers", {"i": i, "rank": i % 5})
            db.execute("CREATE INDEX by_rank ON numbers(rank)")
            sql = "SELECT i FROM numbers WHERE rank>=0 ORDER BY rank DESC LIMIT 19"
            wanted = db.execute(sql).rows
        self.go("open", str(self.path))
        self.go("browse", "numbers")
        self.assertEqual(len(self.win.data.dataset.rows), 128)
        self.go("browse", "numbers", True)
        self.assertEqual(self.win.data.dataset.rows[0]["i"], 128)
        self.go("sql", "SELECT * FROM numbers", ok=False)
        self.assertIn("2000", self.win.notice.text())
        self.go("sql", "SELECT * FROM numbers", True, ok=False)
        self.assertIn("2000", self.win.notice.text())
        self.assertIsNone(self.win.measurement)
        self.go("sql", sql)
        self.assertEqual(self.win.results.dataset.rows, wanted)

    def test_legacy_migration_preserves_original_and_verifies_destination(self):
        legacy = seal(HEADER.pack(b"MINIDB\r\n", 1, PAGE_SIZE, 1))
        self.path.write_bytes(legacy)
        self.go("open", str(self.path))
        self.assertTrue(self.win.migrate_btn.isVisible())
        occupied = self.root / "occupied.mdb"
        companion = occupied.with_suffix(".mdb.wal")
        companion.write_bytes(b"keep this prior sidecar")
        self.go("migrate", str(occupied), ok=False)
        self.assertFalse(occupied.exists())
        self.assertEqual(companion.read_bytes(), b"keep this prior sidecar")
        self.assertEqual(self.win.snap["path"], str(self.path))
        self.go("close")
        self.assertEqual(self.path.read_bytes(), legacy)
        self.go("open", str(self.path))

        destination = self.root / "current.mdb"
        progress = {"phase": "queued"}

        def trace(phase, action):
            @wraps(action)
            def timed(*args, **kwargs):
                progress["phase"] = phase
                start = monotonic()
                try:
                    return action(*args, **kwargs)
                except BaseException as error:
                    progress["error_type"] = type(error).__name__
                    raise
                finally:
                    progress[f"{phase}_ms"] = round((monotonic() - start) * 1000, 2)
                    progress["phase"] = f"{phase} returned"

            return timed

        with (
            patch.object(Session, "migrate", trace("session_migrate", Session.migrate)),
            patch.object(Database, "migrate", trace("core_migrate", Database.migrate)),
            patch.object(
                Session, "connect", trace("reopen_destination", Session.connect)
            ),
            patch.object(
                Session, "snapshot", trace("worker_snapshot", Session.snapshot)
            ),
        ):
            self.go("migrate", str(destination), progress=progress)
        self.assertEqual(self.win.snap["format"], 3)
        self.assertEqual(self.path.read_bytes(), legacy)
        self.assertEqual(self.win.snap["path"], str(destination))
        self.go("close")
        with Database.open(destination) as db:
            self.assertEqual(db.storage_status()["format"], 3)
            self.assertEqual(db.tables(), ())

    def test_close_during_operation_and_skip_rapid_duplicate(self):
        self.assertTrue(self.win.submit("open", str(self.path), True))
        self.assertFalse(self.win.submit("sql", "CREATE TABLE raced(i INT)"))
        self.win.close()
        until(lambda: self.win.stopped)
        with Database.open(self.path) as db:
            self.assertEqual(db.tables(), ())

    def test_cancel_shutdown_with_unsaved_sql(self):
        self.create()
        self.win.editor.insertPlainText("unfinished")
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel
        ):
            self.win.close()
        self.assertTrue(self.win.isVisible())
        self.assertEqual(self.win.editor.toPlainText(), "unfinished")

    def test_exit_while_disconnect_pending_still_protects_sql(self):
        self.create()
        self.win.editor.insertPlainText("preserve this draft")
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel
        ) as prompt:
            self.win.disconnect()
            self.win.close()
            until(lambda: prompt.called)
        self.assertFalse(self.win.stopped)
        self.assertEqual(self.win.editor.toPlainText(), "preserve this draft")

    def test_committed_process_crash_replays_on_studio_open(self):
        with Database.create(self.path) as db:
            db.execute("CREATE TABLE pending_samples(sample INT)")
        demo = Path(__file__).resolve().parents[2] / "benchmarks" / "studio.py"
        child = subprocess.run(
            [sys.executable, str(demo), "--recover-child", str(self.path)],
            check=False,
            timeout=20,
        )
        self.assertEqual(child.returncode, 86)
        self.go("open", str(self.path))
        self.assertIn("Recovered committed WAL", self.win.last.text())
        self.go("sql", "SELECT sample FROM pending_samples")
        self.assertEqual(self.win.results.dataset.rows, [{"sample": 42}])

    def test_preferences_restart_process_and_reset(self):
        for operation in ("save", "read", "reset", "defaults"):
            with self.subTest(operation=operation):
                restart_studio(self.root, operation)

    def test_preferences_save_repeated_clean_interpreter_exit(self):
        for index in range(3):
            with self.subTest(process=index):
                profile = self.root / str(index)
                profile.mkdir()
                restart_studio(profile, "save")
                with Database.open(profile / "prefs.mdb") as db:
                    self.assertEqual(db.tables(), ("settings_test",))

    def test_one_invalid_preference_keeps_valid_preferences(self):
        path = self.root / "prefs.json"
        path.write_text('{"theme":"Light","font_size":"bad","recent":null}')
        prefs = Settings(path).values
        self.assertEqual(
            (prefs["theme"], prefs["font_size"], prefs["recent"]), ("Light", 10, [])
        )

    def test_blank_launch_optional_stock_and_trace(self):
        w = self.win
        self.assertFalse(w.snap["path"])
        self.assertFalse(w.editor.toPlainText())
        self.assertFalse(w.results.dataset.rows)
        self.assertIsNone(w.measurement)
        self.assertTrue(w.sample_btn.isVisible())
        w.sample_btn.click()
        until(lambda: not w.busy)
        self.assertTrue(w.snap["example"])
        self.assertFalse(w.snap["indexes"])
        self.assertFalse(w.settings.values["recent"])
        self.assertFalse(w.results.dataset.rows)
        self.assertIsNone(w.measurement)
        folder = Path(w.snap["path"]).parent
        checkpoint = w.snap["checkpoint"]
        w.trace_btn.click()
        until(lambda: not w.busy)
        self.assertEqual(w.results.dataset.rows, [{"qty": 140}])
        self.assertEqual((w.measurement.reads, w.measurement.rows_decoded), (1, 16))
        self.assertEqual(w.snap["checkpoint"], checkpoint)
        w.trace_link.click()
        w.trace_grid.selectRow(0)
        w.event_btn.click()
        until(lambda: not w.busy)
        self.assertEqual(w.pages.page.live, 16)
        self.assertEqual(w.pages.page.kind, "data")
        w.tabs.setCurrentIndex(0)
        w.examples.activated.emit(2)
        self.assertFalse(w.snap["indexes"])
        self.assertIsNone(w.measurement)
        self.assertIn("Previous result", w.result_info.text())
        w.run_btn.click()
        until(lambda: not w.busy)
        self.assertIsNone(w.pages.page)
        w.examples.activated.emit(1)
        w.trace_btn.click()
        until(lambda: not w.busy)
        self.assertEqual(w.results.dataset.rows, [{"qty": 140}])
        self.assertEqual((w.measurement.reads, w.measurement.rows_decoded), (2, 1))
        self.assertIn("Index Scan", w.plan.toPlainText())
        self.go("close")
        self.assertFalse(folder.exists())
        self.assertFalse(w.settings.values["recent"])
        self.assertIsNone(w.measurement)

    def test_inspect_staged_split_follow_links_then_rollback(self):
        w = self.win
        self.go("sample")
        self.go("sql", "CREATE INDEX stock_sku ON stock(sku)")
        original = w.snap["indexes"][0][3]
        self.go("sql", "BEGIN")
        self.go("sql", "INSERT INTO stock VALUES ('K017', 170)")
        self.go("sql", "SELECT qty FROM stock WHERE sku='K017'", True)
        self.assertEqual(w.results.dataset.rows, [{"qty": 170}])
        w.tabs.setCurrentIndex(3)
        w.index_grid.selectRow(0)
        w.root_btn.click()
        until(lambda: not w.busy)
        p = w.pages
        self.assertEqual((p.page.kind, p.page.source), ("branch", "staged"))
        self.assertIsNone(p.page.physical_page)

        def follow(label):
            item = next(
                p.items.topLevelItem(i)
                for i in range(p.items.topLevelItemCount())
                if p.items.topLevelItem(i).text(0) == label
            )
            p.items.setCurrentItem(item)
            p.open_link.click()
            until(lambda: not w.busy)

        follow("Child 1")
        self.assertEqual(len(p.page.entries), 9)
        rid = p.page.entries[-1].rid
        follow(f"Record {rid.page}:{rid.slot}")
        self.assertEqual(p.page.live, 17)
        follow(f"Slot {rid.slot}")
        self.assertIn("K017", w.inspect_text.toPlainText())
        self.go("sql", "ROLLBACK")
        self.assertIsNone(p.page)
        self.assertFalse(w.inspect_text.toPlainText())
        self.assertFalse(w.results.dataset.rows)
        self.assertIsNone(w.measurement)
        self.assertEqual(w.snap["indexes"][0][3], original)
        p.roots.activated.emit(1)
        until(lambda: not w.busy)
        self.assertEqual((p.page.kind, len(p.page.entries)), ("leaf", 16))

    def test_commit_check_reopen_and_switch(self):
        w = self.win
        self.go("sample")
        path = Path(w.snap["path"])
        self.go("sql", "BEGIN")
        self.go("sql", "INSERT INTO stock VALUES ('K017',170)")
        self.go("sql", "SELECT qty FROM stock WHERE sku='K017'", True)
        self.go("page", w.measurement.events[0].page_id)
        self.go("sql", "COMMIT")
        self.assertIsNone(w.pages.page)
        self.assertIsNone(w.measurement)
        prior = w.version.session
        self.go("check")
        self.assertGreater(w.version.session, prior)
        self.assertTrue(path.exists())
        self.assertFalse(w.settings.values["recent"])
        self.go("sql", "SELECT qty FROM stock WHERE sku='K017'", True)
        self.assertEqual(w.results.dataset.rows, [{"qty": 170}])
        self.go("open", str(self.path), True)
        self.assertFalse(path.exists())
        self.assertEqual(w.settings.values["recent"], [str(self.path)])
        self.assertFalse(w.results.dataset.rows)
        self.assertIsNone(w.measurement)
        self.assertFalse(w.examples.isVisible())

    def test_delayed_reply_and_rapid_page_navigation(self):
        w = self.win
        self.go("sample")
        self.go("sql", "CREATE INDEX stock_sku ON stock(sku)")
        captured = []
        w.worker.completed.connect(captured.append)
        self.go("page", 1)
        until(lambda: bool(captured))
        old = captured[-1]
        self.go("check")
        root = w.snap["indexes"][0][3]
        before = w.serial
        w.visit(1)
        w.visit(2)
        w.visit(root)
        w.finished(old)
        self.assertTrue(w.busy)
        self.assertIsNone(w.pages.page)
        until(lambda: not w.busy)
        self.assertEqual(w.serial, before + 2)
        self.assertEqual(w.pages.page.page_id, root)
        w.visit(1)
        w.tabs.setCurrentIndex(0)
        until(lambda: not w.busy)
        self.assertIsNone(w.pages.page)
        self.assertEqual(w.tabs.currentIndex(), 0)
        w.visit(1)
        w.pages.number.setText("-1")
        w.pages.go.click()
        until(lambda: not w.busy)
        self.assertIsNone(w.pages.page)

    def test_edit_during_query_and_failed_retry(self):
        w = self.win
        self.go("sample")
        w.trace_btn.click()
        w.editor.insertPlainText("-- revised\n")
        until(lambda: not w.busy)
        self.assertIn("Previous result", w.result_info.text())
        self.assertIsNone(w.measurement)
        self.assertFalse(w.trace_grid.dataset.rows)
        self.assertNotIn("Sequential Scan", w.plan.toPlainText())
        self.go("sql", "SELECT qty FROM missing", True, ok=False)
        self.assertFalse(w.results.dataset.rows)
        self.assertFalse(w.export_btn.isEnabled())
        self.go("sql", "BEGIN")
        self.go("sql", "SELECT qty FROM missing", True, ok=False)
        self.assertEqual(w.snap["state"], "rollback-only")
        self.assertFalse(w.pages.isEnabled())
        self.assertFalse(w.trace_btn.isEnabled())
        self.assertTrue(w.tx_buttons["Rollback"].isEnabled())
        self.go("sql", "ROLLBACK")
        self.assertTrue(w.pages.isEnabled())

    def test_tracing_never_executes_writes_and_explain_has_no_reads(self):
        w = self.win
        self.go("sample")
        self.go("sql", "DELETE FROM stock", True, ok=False)
        self.go("sql", "SELECT * FROM stock")
        self.assertEqual(len(w.results.dataset.rows), 16)
        self.assertIsNone(w.measurement)
        self.go("sql", "SELECT * FROM stock LIMIT 0", True)
        self.assertEqual(w.measurement.reads, 0)
        self.go("sql", "EXPLAIN SELECT * FROM stock")
        self.assertIsNone(w.measurement)
        self.assertIn("Sequential Scan", w.plan.toPlainText())
        self.go("sql", "CREATE INDEX stock_sku ON stock(sku)")
        self.go("sql", "SELECT qty FROM stock WHERE sku='K014'", True)
        self.go("sql", "DROP INDEX stock_sku")
        self.assertIsNone(w.measurement)
        self.assertNotIn("stock_sku", w.plan.toPlainText())
        self.assertFalse(w.pages.roots.isEnabled())

    def test_stock_avoids_draft_loss_and_temporary_exports(self):
        w = self.win
        self.create()
        w.editor.insertPlainText("SELECT * FROM notes")
        with patch.object(w, "confirm", return_value=False):
            w.try_sample()
        self.assertEqual(w.snap["path"], str(self.path))
        self.assertTrue(w.editor.document().isModified())
        w.editor.document().setModified(False)
        self.go("sql", "BEGIN")
        with patch.object(w, "confirm", return_value=False):
            w.try_sample()
        self.assertEqual(w.snap["state"], "active")
        self.go("sql", "ROLLBACK")
        self.go("sample")
        destination = Path(w.snap["path"]).parent / "draft.sql"
        with patch(
            "minidb_studio.window.QFileDialog.getSaveFileName",
            return_value=(str(destination), "CSV (*.csv)"),
        ):
            self.assertFalse(w.save_sql())
            w.export_dialog()
        self.assertFalse(w.busy)
        self.assertFalse(destination.exists())
        self.assertIn("outside", w.notice.text())

    def test_read_trace_is_bounded_and_reports_omissions(self):
        with Database.create(self.path) as db, db.transaction():
            db.execute("CREATE TABLE numbers(n INT)")
            for n in range(300):
                db.insert("numbers", {"n": n})
            db.create_index("ix", "numbers", "n")
        self.go("open", str(self.path))
        self.go("sql", "SELECT n FROM numbers WHERE n < 254", True)
        self.assertEqual(len(self.win.trace_grid.dataset.rows), 256)
        self.assertEqual(self.win.measurement.reads, 257)
        self.assertIn("1 omitted", self.win.trace_info.text())
        self.win.map_btn.click()
        self.assertIn("Partial map", self.win.map_view.status.text())
        self.assertLessEqual(len(self.win.map_view.diagram.cards), 20)
        self.assertEqual(self.win.map_view.reads.columnCount(), 256)

    def test_map_and_row_inspector_follow_split_and_rollback(self):
        w = self.win
        self.assertTrue(w.rail.isHidden())
        self.assertTrue(w.map_btn.isHidden())
        self.go("sample")
        self.go("sql", "CREATE INDEX stock_sku ON stock(sku)")
        self.go("sql", "BEGIN")
        self.go("sql", "INSERT INTO stock VALUES ('K017', 170)")
        w.examples.activated.emit(5)
        w.trace_btn.click()
        self.wait(lambda: not w.busy, "range")
        self.assertEqual(len(w.results.dataset.rows), 6)
        self.assertTrue(w.trace_panel.isVisible())
        self.assertEqual(w.trace_panel.list.count(), 3)
        self.assertFalse(w.map_view.loaded)
        w.results.selectRow(2)
        self.assertEqual(w.trace_panel.selected.slot, 13)
        self.assertEqual(w.trace_panel.slots.marks[13], 2)
        w.map_btn.click()
        self.assertTrue(w.map_view.isVisible())
        self.assertTrue(w.sql_split.isVisible())
        m = w.map_view
        self.assertEqual(m.diagram.levels, [[6], [4, 5], [2]])
        self.assertEqual(m.diagram.cards[4].reads, 0)
        self.assertEqual(m.diagram.cards[2].reads, 6)
        self.assertEqual(m.diagram.cards[5].rid.slot, 13)
        self.assertEqual(
            [m.reads.item(0, i).text() for i in range(8)], ["P6", "P5"] + ["P2"] * 6
        )
        w.results.selectRow(5)
        self.assertEqual(m.diagram.cards[2].rid.slot, 16)
        w.settings.values["theme"] = "Light"
        w.apply_settings()
        self.assertTrue(w.map_open)
        m.diagram.cards[5].click()
        self.wait(lambda: not w.busy, "leaf navigation")
        self.assertEqual(w.pages.page.page_id, 5)
        self.assertFalse(w.map_open)
        w.navigation[0].click()
        self.assertEqual(w.trace_panel.selected.slot, 16)
        self.go("sql", "ROLLBACK")
        self.assertFalse(m.diagram.cards)
        self.assertFalse(w.map_action.isEnabled())
        w.trace_btn.click()
        self.wait(lambda: not w.busy, "restored range")
        self.assertEqual(len(w.results.dataset.rows), 5)
        w.map_action.trigger()
        self.assertEqual(m.diagram.levels, [[4], [2]])
        self.assertEqual(m.diagram.cards[4].page.source, "checkpoint")
        w.editor.insertPlainText(" ")
        self.assertFalse(w.map_open)
        self.assertFalse(m.diagram.cards)
        self.assertIsNone(w.trace_panel.selected)

    def test_map_compact_sequential_and_empty(self):
        w = self.win
        self.go("sample")
        w.resize(780, 500)
        QApplication.processEvents()
        self.assertTrue(w.tabs.tabBar().isVisible())
        self.assertTrue(w.tree.isVisible())
        self.go("sql", "SELECT * FROM stock WHERE qty = 901", True)
        self.assertEqual(w.map_btn.text(), "Page map")
        w.map_btn.click()
        self.assertTrue(w.sql_split.isHidden())
        self.assertEqual(w.map_view.diagram.levels, [[2]])
        self.assertEqual(w.trace_panel.location.text(), "No matching rows")
        w.map_view.back.click()
        self.assertTrue(w.sql_split.isVisible())
        self.go("sql", "SELECT * FROM stock LIMIT 0", True)
        w.map_btn.click()
        self.assertIn("No pages read", w.map_view.status.text())
        self.assertFalse(w.map_view.diagram.cards)
        self.go("close")
        self.assertFalse(w.map_open)
        self.assertFalse(w.map_view.loaded)
        self.assertTrue(w.sample_btn.isVisible())

    def test_keyboard_trace_focus_and_map_return(self):
        w = self.win
        self.go("sample")
        w.editor.setFocus()
        QApplication.processEvents()
        QTest.keyClick(w.editor, Qt.Key.Key_Tab)
        self.assertFalse(w.editor.hasFocus())
        w.editor.setFocus()
        ctrl = Qt.KeyboardModifier.ControlModifier
        shift = Qt.KeyboardModifier.ShiftModifier
        QTest.keyClick(w.editor, Qt.Key.Key_Return, ctrl | shift)
        self.wait(lambda: not w.busy, "keyboard trace")
        self.assertIsNotNone(w.measurement)
        QTest.keyClick(w.editor, Qt.Key.Key_F6)
        self.assertTrue(w.results.hasFocus())
        QTest.keyClick(w.results, Qt.Key.Key_F6, shift)
        self.assertTrue(w.editor.hasFocus())
        QTest.keyClick(w.editor, Qt.Key.Key_F6)
        w.results.selectRow(0)
        QTest.keyClick(w.results, Qt.Key.Key_M, ctrl)
        self.assertTrue(w.map_view.back.hasFocus())
        QTest.keyClick(w.map_view.back, Qt.Key.Key_F6)
        card = w.map_view.diagram.cards[2]
        self.assertTrue(card.hasFocus())
        QTest.keyClick(card, Qt.Key.Key_F6)
        self.assertTrue(w.map_view.reads.hasFocus())
        QTest.keyClick(w.map_view.reads, Qt.Key.Key_Escape)
        self.assertFalse(w.map_open)
        self.assertTrue(w.results.hasFocus())
        self.assertEqual(w.results.currentIndex().row(), 0)
        self.assertFalse(w.leave_map.isEnabled())

    def test_compact_map_shortcut_never_runs_hidden_statement(self):
        w = self.win
        self.go("sample")
        w.resize(780, 500)
        self.go("sql", w.editor.toPlainText(), True)
        w.map_btn.click()
        serial = w.serial
        self.assertTrue(w.sql_split.isHidden())
        QTest.keyClick(
            w.map_view.back, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier
        )
        self.assertEqual(w.serial, serial)
        self.assertFalse(w.map_open)
        self.assertTrue(w.editor.hasFocus())
        self.assertIsNotNone(w.measurement)

    def test_selection_crosses_leaves_and_refreshes_on_return(self):
        w = self.win
        self.go("sample")
        self.go("sql", "CREATE INDEX stock_sku ON stock(sku)")
        self.go("sql", "BEGIN")
        self.go("sql", "INSERT INTO stock VALUES ('K017', 170)")
        self.go("sql", "SELECT sku FROM stock WHERE sku >= 'K001' ORDER BY sku", True)
        w.results.selectRow(0)
        w.map_btn.click()
        diagram = w.map_view.diagram
        left, right, data = [diagram.cards[pid] for pid in (4, 5, 2)]
        self.assertEqual(left.rid.slot, 0)
        self.assertIsNone(right.rid)
        w.results.selectRow(16)
        self.assertIsNone(left.rid)
        self.assertFalse(left.accessibleDescription())
        self.assertEqual(right.rid.slot, 16)
        self.assertEqual(data.rid, right.rid)
        self.assertIn("slot 16", data.accessibleDescription())
        w.map_view.back.click()
        self.assertIn("K017", w.inspect_text.toPlainText())
        w.results.selectRow(1)
        w.map_btn.click()
        self.assertIsNone(right.rid)
        self.assertEqual(left.rid.slot, 1)
        self.go("sql", "ROLLBACK")
        self.assertFalse(diagram.leaves)
        self.assertIsNone(diagram.selected)
        self.assertFalse(w.trace_panel.hits)

    def test_accessible_table_text_and_read_navigation(self):
        w = self.win
        self.go("sample")
        self.go("sql", w.editor.toPlainText(), True)
        self.assertEqual(w.map_btn.accessibleName(), "Page map")
        self.assertEqual(w.trace_link.accessibleName(), w.trace_link.text())
        role = Qt.ItemDataRole.AccessibleTextRole
        self.assertEqual(w.results.dataset.index(0, 0).data(role), "qty, 140")
        w.results.selectRow(0)
        self.assertIn("Slot 13", w.trace_panel.slots.accessibleName())
        w.map_btn.click()
        reads = w.map_view.reads
        self.assertIn("data page 2", reads.item(0, 0).data(role))
        reads.setFocus()
        reads.setCurrentCell(0, 0)
        QTest.keyClick(reads, Qt.Key.Key_Return)
        self.wait(lambda: not w.busy, "keyboard page navigation")
        self.assertEqual(w.pages.page.page_id, 2)
        self.assertTrue(w.pages.items.hasFocus())

    def test_large_content_and_narrow_to_wide_map(self):
        w = self.win
        self.go("sample")
        self.go("sql", w.editor.toPlainText(), True)
        w.resize(900, 560)
        w.settings.values["font_size"] = 20
        w.apply_settings()
        w.results.selectRow(0)
        QApplication.processEvents()
        self.assertEqual(w.results.font().pointSize(), 20)
        self.assertGreaterEqual(
            w.results.rowHeight(0), w.results.fontMetrics().height()
        )
        self.assertTrue(w.map_btn.isVisible())
        w.map_btn.click()
        self.assertTrue(w.sql_split.isHidden())
        w.resize(1280, 800)
        w.settings.values["font_size"] = 10
        w.apply_settings()
        QApplication.processEvents()
        self.assertTrue(w.sql_split.isVisible())
        self.assertEqual(w.map_view.diagram.cards[2].rid.slot, 13)
        w.set_map(False)
        self.assertIn("140", w.inspect_text.toPlainText())
