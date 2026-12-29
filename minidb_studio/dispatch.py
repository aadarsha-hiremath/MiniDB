"""Single-owner command boundary. No Qt objects or open handles cross it."""

import logging
from dataclasses import dataclass, field
from time import perf_counter
from types import MappingProxyType
from typing import Any

from minidb import CommitError, Corruption, DatabaseError, TransactionError

from .service import Session, export


@dataclass(frozen=True, slots=True)
class Version:
    session: int = 0
    generation: int = 0


@dataclass(frozen=True, slots=True)
class Request:
    serial: int
    version: Version
    name: str
    args: tuple = field(repr=False)


@dataclass(frozen=True, slots=True)
class Reply:
    serial: int
    origin: Version
    version: Version
    name: str
    snapshot: MappingProxyType = field(repr=False)
    data: Any = field(repr=False)
    error: str = field(repr=False)
    ms: float


def freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({k: freeze(v) for k, v in value.items()})
    if isinstance(value, (tuple, list)):
        return tuple(freeze(v) for v in value)
    return value


class Dispatcher:
    def __init__(self):
        self.session = Session()
        self.version = Version()
        self.last_serial = 0

    def dispatch(self, request: Request) -> Reply:
        start = perf_counter()
        session = self.session
        before = session.db
        name = request.name
        error = ""
        data: Any = None
        try:
            if request.serial <= self.last_serial or request.version != self.version:
                raise TransactionError(
                    "The workspace changed. Refresh before retrying."
                )
            self.last_serial = request.serial
            if name == "export":
                path, columns, rows, kind = request.args
                export(path, columns, [dict(r) for r in rows], kind)
                data = "Export complete"
            else:
                action = {
                    "open": session.connect,
                    "sample": session.stock,
                    "close": session.close,
                    "sql": session.sql,
                    "browse": session.browse,
                    "page": session.page,
                    "record": session.record,
                    "check": session.check,
                    "migrate": session.migrate,
                    "refresh": lambda: "Refreshed metadata",
                }[name]
                data = action(*request.args)
        except Exception as exc:  # noqa: BLE001 - worker must deliver an outcome
            logging.getLogger("minidb.studio").warning(
                "%s failed (%s)", name, type(exc).__name__
            )
            error = (
                (str(exc) or "Operation failed.")
                if isinstance(exc, (OSError, DatabaseError, ValueError))
                else "Operation failed unexpectedly. See the diagnostic log."
            )
            if isinstance(exc, CommitError):
                session.failed = True
                error = f"Commit outcome: {exc.outcome}. Reopen and inspect the database before retrying."
            if isinstance(exc, Corruption):
                error = "Integrity failure: " + str(exc)
                if name not in ("open", "migrate", "sample"):
                    session.failed = bool(session.db)
        try:
            snapshot = session.snapshot()
        except Exception:  # noqa: BLE001 - preserve any commit error and require reopen
            session.failed = True
            snapshot = {
                "path": session.path,
                "example": session.example is not None,
                "state": "reopen required",
                "tables": {},
                "indexes": (),
            }
            error = error or "Database status unavailable. Reopen for recovery."
        replaced = before is not session.db
        changed = replaced or bool(error) or (name == "sql" and data["changed"])
        if changed:
            session.cursor = None
            self.version = Version(
                self.version.session + int(replaced), self.version.generation + 1
            )
        return Reply(
            request.serial,
            request.version,
            self.version,
            name,
            freeze(snapshot),
            None if error else freeze(data),
            error,
            (perf_counter() - start) * 1000,
        )
