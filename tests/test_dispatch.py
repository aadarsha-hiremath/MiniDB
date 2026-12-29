"""Studio worker contract tests that also run with no Qt installed."""

import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import patch

from minidb import StorageError
from minidb_studio.dispatch import Dispatcher, Request
from minidb_studio.service import STOCK_LOOKUP


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.worker = Dispatcher()
        self.addCleanup(self.worker.session.close, True)
        self.opened = self.run_command("sample")
        self.assertFalse(self.opened.error)

    def run_command(self, name, *args):
        worker = self.worker
        return worker.dispatch(
            Request(worker.last_serial + 1, worker.version, name, args)
        )

    def test_read_only_results_and_redacted_representation(self):
        reply = self.run_command("sql", STOCK_LOOKUP, True)
        self.assertFalse(reply.error)
        self.assertEqual(reply.version, self.opened.version)
        self.assertNotIn("K014", repr(reply))
        self.assertNotIn(self.opened.snapshot["path"], repr(reply))
        with self.assertRaises(TypeError):
            reply.snapshot["tables"]["stock"][0] = "bogus"
        with self.assertRaises(TypeError):
            reply.data["rows"][0]["qty"] = -1
        with self.assertRaises(FrozenInstanceError):
            reply.data["trace"].events[0].page_id = -1

    def test_duplicate_and_superseded_commands_do_not_write(self):
        sql = ("INSERT INTO stock VALUES ('K017', 170)",)
        command = Request(2, self.worker.version, "sql", sql)
        result = self.worker.dispatch(command)
        self.assertFalse(result.error)
        self.assertGreater(result.version.generation, command.version.generation)
        self.assertTrue(
            self.worker.dispatch(Request(2, result.version, "sql", sql)).error
        )
        self.assertTrue(
            self.worker.dispatch(Request(3, command.version, "sql", sql)).error
        )
        self.assertEqual(
            self.run_command("sql", "SELECT * FROM stock").data["count"], 17
        )
        old = self.worker.version
        self.assertFalse(self.run_command("sample").error)
        self.assertTrue(self.worker.dispatch(Request(10, old, "sql", sql)).error)
        self.assertEqual(
            self.run_command("sql", "SELECT * FROM stock").data["count"], 16
        )

    def test_sample_creation_failure_keeps_current_session(self):
        with patch(
            "minidb_studio.service.Database.create",
            side_effect=StorageError("disk unavailable"),
        ):
            failed = self.run_command("sample")
        self.assertIn("disk unavailable", failed.error)
        self.assertEqual(failed.snapshot["path"], self.opened.snapshot["path"])
        self.assertEqual(failed.version.session, self.opened.version.session)
        self.assertEqual(
            self.run_command("sql", STOCK_LOOKUP).data["rows"][0]["qty"], 140
        )

    def test_status_failure_suppresses_result_until_reopen(self):
        with patch.object(
            self.worker.session, "snapshot", side_effect=OSError("status")
        ):
            failed = self.run_command("sql", STOCK_LOOKUP, True)
        self.assertIsNone(failed.data)
        self.assertEqual(failed.snapshot["state"], "reopen required")
        self.assertTrue(self.run_command("page", 1).error)
        self.assertTrue(self.run_command("sql", STOCK_LOOKUP).error)
        path = self.opened.snapshot["path"]
        self.assertFalse(self.run_command("open", path).error)
        self.assertFalse(self.run_command("sql", STOCK_LOOKUP).error)
        self.assertFalse(self.run_command("close").error)
        self.assertFalse(Path(path).parent.exists())
