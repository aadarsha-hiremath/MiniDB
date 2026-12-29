"""Bounded, per-SELECT observation. No SQL text or record contents in events."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from .database import RecordID
    from .executor import Row

from .schema import Value

TRACE_LIMIT = 256
LOCATION_LIMIT = 2000
_KINDS = {b"IBRN": "branch", b"ILEF": "leaf", b"DATA": "data"}
Source = Literal["checkpoint", "staged"]
Scan = Literal["sequential", "equality", "range"]


@dataclass(frozen=True, slots=True)
class Condition:
    column: str
    op: str
    value: Value = field(repr=False)


@dataclass(frozen=True, slots=True)
class QueryPlan:
    scan: Scan
    table: str
    index: str | None
    column: str | None
    bounds: tuple[Condition, ...]
    residuals: tuple[Condition, ...]
    order_by: str | None
    descending: bool
    limit: int | None


@dataclass(frozen=True, slots=True)
class PageRead:
    sequence: int
    page_id: int
    source: Source
    kind: str


@dataclass(frozen=True, slots=True)
class QueryTrace:
    reads: int
    node_visits: int
    rows_decoded: int
    rows_returned: int
    events: tuple[PageRead, ...]
    locations: tuple["RecordID", ...] = field(default=(), repr=False)

    @property
    def omitted(self) -> int:
        return self.reads - len(self.events)


class Collector:
    """Only attached to the owning pager during an inspected SELECT."""

    def __init__(self, locations: bool = False) -> None:
        self.include_locations = locations
        self.locations: tuple[RecordID, ...] = ()
        self.reads = 0
        self.nodes = 0
        self.decoded = 0
        self.events: list[PageRead] = []

    def record(self, page_id: int, source: Source, tag: bytes) -> None:
        self.reads += 1
        if tag in (b"IBRN", b"ILEF"):
            self.nodes += 1
        if self.reads <= TRACE_LIMIT:
            kind = _KINDS.get(tag, "unknown")
            self.events.append(PageRead(self.reads, page_id, source, kind))

    def locate(self, matches: list[tuple["RecordID", "Row"]], count: int) -> None:
        # The executor has already sorted and limited these rows. Never infer
        # identity from projected values, which can be identical.
        if self.include_locations:
            self.locations = tuple(
                pair[0] for pair in matches[: min(count, LOCATION_LIMIT)]
            )

    def finish(self, returned: int) -> QueryTrace:
        return QueryTrace(
            self.reads,
            self.nodes,
            self.decoded,
            returned,
            tuple(self.events),
            self.locations,
        )


@dataclass
class Capture:
    """Query-local output shared by the dispatcher and executor."""

    plan: QueryPlan | None = None
    collector: Collector | None = None
