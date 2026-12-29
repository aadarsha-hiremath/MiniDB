"""Engine observations must match the real access path without repeating work."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from legacy_fixture import fixture

from minidb import (
    Condition,
    Corruption,
    Database,
    RecordID,
    Schema,
    SQLError,
    StorageError,
    TransactionError,
    ValidationError,
)
from minidb.binary import seal
from minidb.btree import Tree
from minidb.pager import Pager
from minidb.pages import DataPage
from minidb_studio.service import Session, plan_explanation

LOOKUP = "SELECT qty FROM stock WHERE sku = ?"


class InspectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "example.mdb"
        self.db = Database.create(self.path)
        self.addCleanup(self.db.close)

    def stock(self):
        with self.db.transaction():
            self.db.execute("CREATE TABLE stock(sku TEXT, qty INT)")
            for n in range(1, 17):
                self.db.insert("stock", {"sku": f"K{n:03}", "qty": 10 * n})

    def test_indexcards_explanation(self):
        session = Session()
        session.db = self.db
        session.sql("CREATE TABLE IndexCards(id INT, label TEXT)")
        sql = "EXPLAIN SELECT * FROM IndexCards WHERE id=42"
        reply = session.sql(sql)
        self.assertEqual(reply["plan"], "Sequential Scan on IndexCards")
        self.assertIn("sequential scan", plan_explanation(reply["plan_info"]))
        self.assertEqual(reply["plan_info"].residuals, (Condition("id", "=", 42),))
        session.sql("CREATE INDEX ids ON IndexCards(id)")
        reply = session.sql(sql)
        self.assertEqual(reply["plan"], "Index Scan using ids on IndexCards")
        self.assertIn("equality lookup", plan_explanation(reply["plan_info"]))
        reply = session.sql(sql.replace("id=42", "label='word'"))
        self.assertEqual(reply["plan_info"].scan, "sequential")
        session.sql("BEGIN")
        with self.assertRaises(SQLError):
            session.sql("invalid statement")
        self.assertEqual(session.state(), "rollback-only")
        session.sql("ROLLBACK")

    def test_bound_plan_and_explain(self):
        self.stock()
        self.db.create_index("stock_sku", "stock", "sku")
        sql = (
            "SELECT qty FROM stock WHERE sku >= ? AND sku < ? AND qty != ? "
            "ORDER BY qty DESC LIMIT ?"
        )
        args = ("K003", "K015", 130, 2)
        actual, plan, trace = self.db.inspect_query(sql, args)
        self.assertIsNone(trace)
        self.assertEqual(actual.rows, [{"qty": 140}, {"qty": 120}])
        self.assertEqual(
            (plan.scan, plan.index, plan.column), ("range", "stock_sku", "sku")
        )
        self.assertEqual(
            plan.bounds, (Condition("sku", ">=", "K003"), Condition("sku", "<", "K015"))
        )
        self.assertEqual(plan.residuals, (Condition("qty", "!=", 130),))
        self.assertEqual((plan.order_by, plan.descending, plan.limit), ("qty", True, 2))
        with patch.object(Pager, "read", side_effect=AssertionError("unexpected read")):
            result, explained, trace = self.db.inspect_query(
                "EXPLAIN " + sql, args, trace=True
            )
            self.assertEqual(explained, plan)
            self.assertEqual(result.plan, "Index Range Scan using stock_sku on stock")
            self.assertIsNone(trace)
            result, plan, trace = self.db.inspect_query(
                LOOKUP + " LIMIT 0", ("K001",), trace=True
            )
        self.assertEqual(plan.scan, "equality")
        self.assertEqual((result.rows, trace.reads, trace.events), ([], 0, ()))
        self.assertEqual(
            (trace.rows_returned, trace.rows_decoded, trace.node_visits), (0, 0, 0)
        )
        self.assertNotIn("K001", repr(plan))

    def test_stock_split_rollback_commit_reopen(self):
        self.stock()
        db = self.db
        result, plan, t = db.inspect_query(LOOKUP, ("K014",), trace=True)
        self.assertEqual(result.rows, [{"qty": 140}])
        self.assertEqual(
            (plan.scan, t.reads, t.node_visits, t.rows_decoded),
            ("sequential", 1, 0, 16),
        )
        db.create_index("stock_sku", "stock", "sku")
        indexed, plan, t = db.inspect_query(LOOKUP, ("K014",), trace=True)
        self.assertEqual(result, indexed)
        self.assertEqual(
            (plan.scan, t.reads, t.node_visits, t.rows_decoded), ("equality", 2, 1, 1)
        )
        self.assertEqual([e.kind for e in t.events], ["leaf", "data"])
        leaf = db.inspect_page(db.indexes("stock")[0][2])
        self.assertEqual((leaf.kind, len(leaf.entries)), ("leaf", 16))
        self.assertEqual(leaf.entries[13].key, "K014")
        self.assertEqual(db.inspect_page(leaf.owner_id).root, leaf.page_id)
        checkpoint = db.storage_status()
        db.begin()
        db.insert("stock", {"sku": "K017", "qty": 170})
        root = db.inspect_page(db.indexes("stock")[0][2])
        self.assertEqual(
            (root.kind, root.source, root.physical_page), ("branch", "staged", None)
        )
        left, right = map(db.inspect_page, root.children)
        self.assertEqual([len(left.entries), len(right.entries)], [8, 9])
        self.assertEqual(root.entries, (right.entries[0],))
        self.assertEqual(left.next_leaf, right.page_id)
        self.assertIsNone(right.next_leaf)
        self.assertEqual(left.physical_page, left.page_id + 2)
        self.assertIsNone(right.physical_page)
        self.assertEqual(db.storage_status(), checkpoint)
        _, _, staged = db.inspect_query(LOOKUP, ("K017",), trace=True)
        self.assertEqual([e.source for e in staged.events], ["staged"] * 3)
        db.rollback()
        self.assertEqual(db.inspect_page(leaf.page_id), leaf)
        self.assertEqual(db.execute(LOOKUP, ("K017",)).rows, [])
        with self.assertRaises(ValidationError):
            db.inspect_page(root.page_id)
        with db.transaction():
            db.insert("stock", {"sku": "K017", "qty": 170})
        db.close()
        with Database.open(self.path) as reopened:
            persisted = reopened.inspect_page(root.page_id)
            self.assertEqual(persisted.source, "checkpoint")
            self.assertEqual(persisted.children, root.children)
            self.assertEqual(reopened.execute(LOOKUP, ("K017",)).rows, [{"qty": 170}])
            again, _, t = reopened.inspect_query(LOOKUP, ("K014",), trace=True)
            self.assertEqual(again, result)
            self.assertEqual([e.kind for e in t.events], ["branch", "leaf", "data"])
            self.assertEqual((t.reads, t.rows_decoded), (3, 1))

    def test_trace_boundaries_and_independent_counts(self):
        db = self.db
        with db.transaction():
            db.execute("CREATE TABLE numbers(n INT)")
            for n in range(300):
                db.insert("numbers", {"n": n})
            db.create_index("ix", "numbers", "n")
        sql = "SELECT n FROM numbers WHERE n < ?"
        # The root and two leaves contribute three reads in addition to heap fetches.
        for total in (255, 256, 257):
            args = (total - 3,)
            expected = db.execute(sql, args)
            with (
                patch.object(
                    Pager, "read", autospec=True, side_effect=Pager.read
                ) as reads,
                patch.object(
                    Tree, "node", autospec=True, side_effect=Tree.node
                ) as nodes,
                patch.object(
                    Schema, "decode", autospec=True, side_effect=Schema.decode
                ) as decodes,
            ):
                result, _, t = db.inspect_query(sql, args, trace=True)
            self.assertEqual(result, expected)
            self.assertEqual(
                (t.reads, t.node_visits, t.rows_decoded, t.rows_returned),
                (
                    reads.call_count,
                    nodes.call_count,
                    decodes.call_count,
                    len(result.rows),
                ),
            )
            self.assertEqual(t.reads, total)
            self.assertEqual(len(t.events), min(256, total))
            self.assertEqual(t.omitted + len(t.events), total)
            self.assertEqual(
                [e.sequence for e in t.events], list(range(1, len(t.events) + 1))
            )
            self.assertEqual(
                [e.page_id for e in t.events],
                [r.args[1] for r in reads.call_args_list[:256]],
            )
            self.assertTrue(all(e.source == "checkpoint" for e in t.events))
            self.assertIsNone(db._pager.collector)

    def test_inspection_reads_once_and_never_writes(self):
        self.stock()
        self.db.create_index("stock_sku", "stock", "sku")
        db = self.db
        _, _, trace = db.inspect_query(LOOKUP, ("K014",), trace=True)
        before = {p: p.read_bytes() for p in self.path.parent.iterdir()}
        with patch.object(
            Pager, "read", autospec=True, side_effect=Pager.read
        ) as reads:
            for i in range(1, db._pager.count):
                page = db.inspect_page(i)
                self.assertEqual(reads.call_count, i)
                self.assertEqual(page.physical_page, i + 2)
        self.assertEqual(
            before, {p: p.read_bytes() for p in self.path.parent.iterdir()}
        )
        self.assertEqual(trace.reads, 2)
        self.assertEqual(db.inspect_page(1).columns, db.schema("stock").columns)
        self.assertNotIn("K014", repr(page))
        self.assertNotIn("K014", repr(trace))
        with self.assertRaises(FrozenInstanceError):
            page.kind = "other"
        with self.assertRaises(FrozenInstanceError):
            page.entries[0].key = "other"

    def test_errors_and_cleanup(self):
        self.stock()
        db = self.db
        for sql in ("SELECT * FROM stock", "SELECT bad FROM stock", "SELECT * FROM"):
            with self.assertRaises(SQLError) as ordinary:
                db.execute(sql, max_result_rows=1)
            with self.assertRaises(SQLError) as traced:
                db.inspect_query(sql, trace=True, max_result_rows=1)
            self.assertEqual(str(ordinary.exception), str(traced.exception))
            self.assertIsNone(db._pager.collector)
        db.begin()
        with self.assertRaises(SQLError):
            db.inspect_query("SELECT * FROM stock", trace=True, max_result_rows=1)
        self.assertEqual(db.transaction_state, "rollback-only")
        with self.assertRaises(TransactionError):
            db.inspect_page(1)
        self.assertIsNone(db._pager.collector)
        db.rollback()
        self.assertEqual(
            db.inspect_query(LOOKUP, ("K014",), trace=True)[2].rows_decoded, 16
        )

    def test_guards_and_nonqueries(self):
        self.stock()
        db = self.db
        for sql in ("BEGIN", "DELETE FROM stock", "CREATE TABLE bad(n INT)"):
            with self.assertRaises(ValidationError):
                db.inspect_query(sql, trace=True)
        self.assertEqual(db.transaction_state, "idle")
        self.assertEqual(db.tables(), ("stock",))
        self.assertEqual(db.execute("SELECT * FROM stock").rowcount, 16)
        for bad in (False, True, 0, -1, 3, "1", 1.0):
            with self.assertRaises(ValidationError):
                db.inspect_page(bad)
        with ThreadPoolExecutor(max_workers=1) as pool, self.assertRaises(StorageError):
            pool.submit(db.inspect_page, 1).result()
        db.close()
        with self.assertRaises(StorageError):
            db.inspect_page(1)

    def test_empty_sparse_retired_and_boolean(self):
        db = self.db
        db.execute("CREATE TABLE flags(enabled BOOL)")
        db.create_index("ix", "flags", "enabled")
        root = db.indexes("flags")[0][2]
        empty = db.inspect_page(root)
        self.assertEqual((empty.kind, empty.entries), ("leaf", ()))
        a = db.insert("flags", {"enabled": False})
        b = db.insert("flags", {"enabled": True})
        self.assertIs(db.inspect_page(root).entries[0].key, False)
        db.delete("flags", a)
        page = db.inspect_page(b.page)
        self.assertEqual((page.slots, page.live, page.deleted), ((None, 1), 1, 1))
        self.assertEqual(
            page.free_bytes, DataPage.unpack(db._pager.read(b.page), b.page).free
        )
        db.delete("flags", b)
        self.assertEqual(db.inspect_page(root).entries, ())
        db.drop_index("ix")
        for ident in (empty.owner_id, root):
            self.assertEqual(db.inspect_page(ident).kind, "retired")

    def test_v1_duplicate_keys_and_tombstones(self):
        p = self.path.with_name("legacy.mdb")
        original = fixture(indexed=True)
        p.write_bytes(original)
        with Database.open(p) as db:
            self.assertEqual(db.inspect_page(2).physical_page, 2)
            self.assertEqual(db.inspect_page(2).deleted, 1)
            root = db.inspect_page(5)
            left, right = map(db.inspect_page, root.children)
            self.assertEqual(left.entries[0].key, -7)
            duplicates = [e.rid for e in left.entries + right.entries if e.key == 4]
            self.assertEqual(duplicates, [RecordID(2, 2), RecordID(3, 0)])
            result, _, t = db.inspect_query(
                "SELECT * FROM records WHERE n=4", trace=True
            )
            self.assertEqual((result.rowcount, t.rows_decoded), (2, 2))
        self.assertEqual(p.read_bytes(), original)

    def test_staged_corruption_rejected(self):
        self.stock()
        self.db.begin()
        self.db.insert("stock", {"sku": "K017", "qty": 170})
        staged = self.db._pager.overlay
        image = staged[2]
        staged[2] = image[:-1] + bytes([image[-1] ^ 1])
        with self.assertRaises(Corruption):
            self.db.inspect_page(2)
        staged[2] = seal(b"DATA" + bytes(10))
        with self.assertRaises(Corruption):
            self.db.inspect_page(2)
        self.db.rollback()
        self.assertEqual(self.db.inspect_page(2).live, 16)

    def test_result_locations_follow_order_limit_and_duplicate_projection(self):
        self.stock()
        self.db.execute("UPDATE stock SET qty = 7 WHERE sku >= 'K012'")
        sql = "SELECT qty FROM stock WHERE sku >= 'K012' ORDER BY sku DESC LIMIT 2"
        for indexed in (False, True):
            if indexed:
                self.db.create_index("ix", "stock", "sku")
            result, _, basic = self.db.inspect_query(sql, trace=True)
            self.assertEqual(basic.locations, ())
            actual, _, trace = self.db.inspect_query(
                sql, trace=True, include_locations=True
            )
            self.assertEqual(result, actual)
            self.assertEqual(result.rows, [{"qty": 7}, {"qty": 7}])
            self.assertEqual(basic.events, trace.events)
            self.assertEqual(trace.locations, (RecordID(2, 15), RecordID(2, 14)))
            self.assertEqual(self.db.get("stock", trace.locations[1])["sku"], "K015")
        self.assertIsNone(self.db.inspect_query(sql, include_locations=True)[2])

    def test_locations_bounded_independently_of_one_page_trace(self):
        self.stock()
        from minidb import tracing

        with patch.object(tracing, "LOCATION_LIMIT", 3):
            result, _, trace = self.db.inspect_query(
                "SELECT * FROM stock", trace=True, include_locations=True
            )
        self.assertEqual(len(result.rows), 16)
        self.assertEqual(len(trace.locations), 3)
        self.assertEqual(trace.reads, 1)
