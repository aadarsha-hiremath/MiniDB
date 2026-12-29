"""MiniDB's public storage API."""

__version__ = "0.5.0rc1"

from .database import Database, RecordID
from .errors import (
    Busy,
    CommitError,
    Corruption,
    DatabaseError,
    NoSpace,
    NotFound,
    StorageError,
    TransactionError,
    UnsupportedVersion,
    ValidationError,
)
from .executor import Result
from .inspection import IndexEntry, PageSnapshot
from .schema import Column, Schema
from .sql import SQLError
from .tracing import TRACE_LIMIT, Condition, PageRead, QueryPlan, QueryTrace

__all__ = [
    "TRACE_LIMIT",
    "Busy",
    "Column",
    "CommitError",
    "Condition",
    "Corruption",
    "Database",
    "DatabaseError",
    "IndexEntry",
    "NoSpace",
    "NotFound",
    "PageRead",
    "PageSnapshot",
    "QueryPlan",
    "QueryTrace",
    "RecordID",
    "Result",
    "SQLError",
    "Schema",
    "StorageError",
    "TransactionError",
    "UnsupportedVersion",
    "ValidationError",
]
