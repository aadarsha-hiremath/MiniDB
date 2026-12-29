# MiniDB CLI and Python examples

Follow the [installation instructions](../README.md#install-and-run-on-windows) first. Run each section from the project root in PowerShell with a fresh database name. The Python transaction example uses the file created directly above it.

## Try an indexed SQL query

Run these against a new file. Each invocation starts a fresh process, reopens the file, and validates the persisted index before using it.

```powershell
$mini = ".\.venv\Scripts\minidb.exe"
& $mini create school.mdb
& $mini sql school.mdb "CREATE TABLE students (id INT, name TEXT)"
& $mini sql school.mdb "INSERT INTO students VALUES (101, 'Ada')"
& $mini sql school.mdb "CREATE INDEX students_id ON students(id)"
& $mini sql school.mdb "EXPLAIN SELECT name FROM students WHERE id = 101"
# Index Scan using students_id on students
& $mini sql school.mdb "SELECT name FROM students WHERE id = 101"
# {"rows": [{"name": "Ada"}], "rowcount": 1}
& $mini check school.mdb
# ok
```

The Python equivalent is `db.execute("SELECT name FROM students WHERE id = ?", (101,)).rows`. SQL supports CREATE TABLE, INSERT, SELECT, UPDATE, DELETE, CREATE INDEX, DROP INDEX, and EXPLAIN SELECT. Comparisons and AND, one ORDER BY column, and LIMIT are available. [Grammar, binding and planning](sql.md) · [B+ tree design and validation](indexes.md).

## Commit and roll back in one session

Use a fresh filename. Each input line is one SQL statement. The session holds the lock across all lines. A standalone `sql` invocation handles one statement and closes its handle.

```powershell
$mini = ".\.venv\Scripts\minidb.exe"
& $mini create bank.mdb
@'
BEGIN
CREATE TABLE accounts (id INT, balance INT)
INSERT INTO accounts VALUES (1, 100)
CREATE INDEX accounts_id ON accounts(id)
COMMIT
BEGIN
UPDATE accounts SET balance=0 WHERE id=1
ROLLBACK
'@ | & $mini session bank.mdb

& $mini sql bank.mdb "SELECT balance FROM accounts WHERE id=1"
# {"rows": [{"balance": 100}], "rowcount": 1}
& $mini status bank.mdb
& $mini check bank.mdb
# ok
```

The Python API supports `db.begin()`, `db.commit()`, `db.rollback()`, and `db.transaction_state`. A transaction context commits on normal exit and rolls back on an exception.

```python
from minidb import Database

with Database.open("bank.mdb") as db:
    with db.transaction():
        db.execute("UPDATE accounts SET balance=? WHERE id=?", (80, 1))
        print(db.execute("SELECT balance FROM accounts WHERE id=?", (1,)).rows)
```

## Use the record CLI

Choose a new filename. Each command below starts a process, opens the database, performs one operation, and closes the file. An existing file makes `create` fail.

```powershell
$mini = ".\.venv\Scripts\minidb.exe"
& $mini create demo.mdb
& $mini create-table demo.mdb notes number:int title:text saved:bool
& $mini insert demo.mdb notes number=7 "title=Storage works" saved=true
# 2:0
& $mini get demo.mdb notes 2:0
# {"number": 7, "title": "Storage works", "saved": true}
& $mini tables demo.mdb
& $mini schema demo.mdb notes
& $mini update demo.mdb notes 2:0 number=7 "title=Reopened" saved=true
& $mini scan demo.mdb notes
# {"rid": "2:0", "row": {"number": 7, "title": "Reopened", "saved": true}}
& $mini delete demo.mdb notes 2:0
```

The CLI emits one JSON object per scanned row. It reports engine errors on stderr and exits with status 1. Invoke any command with `--help` for its arguments.

## Python API

```python
from minidb import Column, Database, Schema

with Database.create("library.mdb") as db:
    db.create_table(Schema("books", (Column("title", "text"), Column("pages", "int"))))
    rid = db.insert("books", {"title": "Database Internals", "pages": 376})

with Database.open("library.mdb") as db:
    print(db.get("books", rid))
    db.update("books", rid, {"title": "Database Internals", "pages": 377})
    for physical_id, book in db.scan("books"):
        print(physical_id, book)
    db.delete("books", rid)
```

`RecordID(page, slot)` identifies a physical location in one database. Updates preserve the ID. Names and values such as the example's `number` are ordinary fields and may repeat. There are no logical primary keys. Table names and column names are case-sensitive ASCII identifiers matching `[A-Za-z_][A-Za-z_0-9]{0,62}`. Each table requires 1–63 uniquely named columns and a schema that fits one catalog page.

| Type | Accepted value |
| --- | --- |
| `int` | Signed 64-bit Python integer. Booleans are rejected. |
| `text` | Strict UTF-8 string, including empty strings and embedded NULs. |
| `bool` | Python `True` or `False`. CLI spelling is `true` or `false`. |

Inserts and record-API updates require values for every column. SQL `UPDATE` changes the columns named in `SET`. Missing, extra, null, and incorrectly typed record values raise `ValidationError`. A missing table or record raises `NotFound`. Expected engine errors derive from `DatabaseError`.
