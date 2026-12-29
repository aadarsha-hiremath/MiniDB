"""Single-owner Studio session. All database operations are serialized by the caller."""

import csv
import json
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory

from minidb import Database, QueryPlan, RecordID, TransactionError, ValidationError
from minidb.sql import Control, Explain, Select, parse
from minidb.tracing import LOCATION_LIMIT

PAGE_ROWS = 128
RESULT_ROWS = LOCATION_LIMIT
MAP_LIMIT = 20
STOCK_LOOKUP = "SELECT qty FROM stock WHERE sku = 'K014'"
STOCK_ACTIONS = (
    ("Find K014", STOCK_LOOKUP),
    ("Create index", "CREATE INDEX stock_sku ON stock(sku)"),
    ("Insert K017", "INSERT INTO stock VALUES ('K017', 170)"),
    ("Find K017", "SELECT qty FROM stock WHERE sku = 'K017'"),
    (
        "Range from K012",
        "SELECT sku, qty\nFROM stock\nWHERE sku >= 'K012'\nORDER BY sku",
    ),
)


def plan_explanation(plan: QueryPlan) -> str:
    if plan.scan == "sequential":
        return "A sequential scan reads rows in physical record order."
    lookup = "An equality lookup" if plan.scan == "equality" else "A range scan"
    return f"{lookup} visits matching B+ tree entries and retrieves their heap records."


def write_new(path, writer):
    """Exclusive creation also protects database files and hard-link aliases."""
    with Path(path).open("x", encoding="utf-8", newline="") as stream:
        try:
            writer(stream)
            stream.flush()
        except BaseException:
            stream.close()
            Path(path).unlink(missing_ok=True)
            raise


def export(path, columns, rows, kind):
    def write(stream):
        if kind == "JSON":
            json.dump(rows, stream, ensure_ascii=False, indent=2)
        elif kind == "CSV":
            writer = csv.DictWriter(stream, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)
        else:
            raise ValueError("Choose CSV or JSON")

    write_new(path, write)


class Session:
    def __init__(self):
        self.db = None
        self.path = ""
        self.cursor = None
        self.table = ""
        self.offset = 0
        self.integrity = ""
        self.failed = False
        self.example = None

    def state(self):
        if self.failed:
            return "reopen required"
        return self.db.transaction_state if self.db else "disconnected"

    def snapshot(self):
        data = {
            "path": self.path,
            "example": self.example is not None,
            "state": self.state(),
            "tables": {},
            "indexes": [],
            "integrity": self.integrity,
        }
        if self.db and not self.failed:
            data.update(self.db.storage_status(), recovered=self.db.replayed_on_open)
            if data["state"] != "rollback-only":
                for name in self.db.tables():
                    data["tables"][name] = [
                        (c.name, c.kind) for c in self.db.schema(name).columns
                    ]
                    data["indexes"].extend(
                        (idx, name, col, root)
                        for idx, col, root in self.db.indexes(name)
                    )
        return data

    def close(self, discard=False):
        if self.db:
            if self.state() in ("active", "rollback-only") and not discard:
                raise TransactionError("Resolve the active transaction before closing.")
            self.db.close()
        folder = self.example
        self.__init__()
        if folder:
            folder.cleanup()

    def stock(self, discard=False):
        """Prepare the entire sample before replacing the current handle."""
        folder = TemporaryDirectory(prefix="minidb-stock-")
        path = Path(folder.name) / "stock.mdb"
        candidate = None
        try:
            candidate = Database.create(path)
            with candidate.transaction():
                candidate.execute("CREATE TABLE stock(sku TEXT, qty INT)")
                for n in range(1, 17):
                    candidate.insert("stock", {"sku": f"K{n:03}", "qty": 10 * n})
            self.close(discard)
        except BaseException:
            if candidate is not None:
                candidate.close()
            folder.cleanup()
            raise
        self.db, self.path, self.example = candidate, str(path), folder
        self.integrity = "Created in temporary storage"
        return "Temporary stock example · 16 rows"

    def _reopen(self, discard=False):
        # Keep the temporary directory alive across a same-file integrity check.
        path, folder = self.path, self.example
        self.example = None
        try:
            self.close(discard)
            self.db = Database.open(path)
        except BaseException:
            if self.db is not None:
                self.example = folder
            elif folder:
                folder.cleanup()
            raise
        self.path, self.example = path, folder
        self.integrity = "Passed on open"

    def page(self, page_id):
        if not self.db or self.failed:
            raise TransactionError("Reopen the database before inspecting pages.")
        return self.db.inspect_page(page_id)

    def record(self, table, page_id, slot):
        if not self.db or self.failed:
            raise TransactionError("Reopen the database before inspecting records.")
        return self.db.get(table, RecordID(page_id, slot))

    def connect(self, path, create=False, discard=False):
        path = str(Path(path).absolute())
        if self.db and Path(path) == Path(self.path):
            if create:
                raise FileExistsError("Choose a new database filename.")
            self._reopen(discard)
            return (
                "Recovered committed WAL and opened database"
                if self.db.replayed_on_open
                else "Opened database"
            )
        if self.example and Path(path).resolve().is_relative_to(
            Path(self.example.name).resolve()
        ):
            raise ValidationError("Choose a location outside the temporary example.")
        candidate = Database.create(path) if create else Database.open(path)
        try:
            self.close(discard)
        except BaseException:
            candidate.close()
            raise
        self.db, self.path = candidate, path
        self.integrity = "Passed on open"
        return (
            "Created database"
            if create
            else (
                "Recovered committed WAL and opened database"
                if candidate.replayed_on_open
                else "Opened database"
            )
        )

    def migrate(self, destination):
        if not self.db or self.db.storage_status()["format"] != 1:
            raise ValidationError("Migration requires an open v1 database.")
        source = self.path
        self.close()
        try:
            Database.migrate(source, destination)
            self.connect(destination)
        except Exception:
            self.connect(source)
            raise
        return "Migrated and verified destination"

    def check(self):
        if self.state() != "idle":
            raise TransactionError("Finish the transaction before checking integrity.")
        self._reopen()
        self.integrity = "Passed explicit integrity check"
        return self.integrity

    def browse(self, name, advance=False):
        if not self.db:
            raise TransactionError("Open a database first.")
        if not advance or self.table != name or self.cursor is None:
            self.cursor = self.db.scan(name)
            self.offset = 0
            self.table = name
        fields = [col.name for col in self.db.schema(name).columns]
        rows = [
            {"Record ID": f"{rid.page}:{rid.slot}", **row}
            for rid, row in islice(self.cursor, PAGE_ROWS)
        ]
        self.offset += len(rows)
        return {
            "columns": ["Record ID", *fields],
            "rows": rows,
            "offset": self.offset - len(rows),
            "more": len(rows) == PAGE_ROWS,
            "table": name,
        }

    def trace_pages(self, trace):
        # Detached page metadata, collected after measurement on the worker.
        # Prefer observed pages over unvisited siblings for large trees.
        ids = dict.fromkeys(event.page_id for event in trace.events)
        pages = {pid: self.page(pid) for pid in islice(ids, MAP_LIMIT)}
        for node in tuple(pages.values()):
            for child in node.children:
                if len(pages) >= MAP_LIMIT:
                    return pages
                if child not in pages:
                    pages[child] = self.page(child)
        return pages

    def sql(self, statement, trace=False):
        if not self.db or self.failed:
            raise TransactionError("Reopen the database before running SQL.")
        try:
            ast, _ = parse(statement)
        except ValidationError:
            # Let the engine handle invalid SQL and its rollback-only transition.
            ast = None
        plan_info = measured = None
        if trace and ast is not None and not isinstance(ast, Select):
            raise ValidationError("Run with trace requires a SELECT statement.")
        if isinstance(ast, (Explain, Select)) or trace:
            result, plan_info, measured = self.db.inspect_query(
                statement,
                trace=trace,
                include_locations=trace,
                max_result_rows=RESULT_ROWS,
            )
        else:
            result = self.db.execute(statement, max_result_rows=RESULT_ROWS)
        changed = not isinstance(ast, (Select, Explain))
        if changed:
            self.cursor = None
        outcome = (
            {
                "COMMIT": "Committed",
                "ROLLBACK": "Rolled back",
                "BEGIN": "Transaction started",
            }.get(ast.command, "")
            if isinstance(ast, Control)
            else ""
        )
        return {
            "columns": result.columns,
            "rows": result.rows,
            "count": result.rowcount,
            "plan": result.plan,
            "plan_info": plan_info,
            "plan_sql": statement if plan_info else "",
            "trace": measured,
            "map_pages": self.trace_pages(measured) if measured else {},
            "changed": changed,
            "message": outcome
            or (
                f"{result.rowcount} {'row' if result.rowcount == 1 else 'rows'} returned"
                if isinstance(ast, Select)
                else (
                    "Plan ready"
                    if result.plan
                    else f"Statement complete · {result.rowcount} rows affected"
                )
            ),
        }
