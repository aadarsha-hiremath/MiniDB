"""Detached descriptions of validated pages on a single open database handle."""

from dataclasses import dataclass, field
from typing import Literal

from . import btree, catalog, pages
from .binary import U32
from .database import Database, RecordID
from .errors import Corruption, ValidationError
from .schema import Column, Value
from .tracing import Source

Kind = Literal["catalog", "data", "index", "branch", "leaf", "retired"]


@dataclass(frozen=True, slots=True)
class IndexEntry:
    key: Value = field(repr=False)
    rid: RecordID


@dataclass(frozen=True, slots=True)
class PageSnapshot:
    page_id: int
    kind: Kind
    source: Source
    physical_page: int | None
    table: str | None = None
    index: str | None = None
    owner_id: int | None = None
    columns: tuple[Column, ...] = ()
    column: str | None = None
    root: int | None = None
    children: tuple[int, ...] = ()
    entries: tuple[IndexEntry, ...] = ()
    next_leaf: int | None = None
    slots: tuple[int | None, ...] = ()
    free_bytes: int | None = None

    @property
    def deleted(self) -> int:
        return self.slots.count(None)

    @property
    def live(self) -> int:
        return len(self.slots) - self.deleted


def _entry(kind: str, entry: btree.Entry) -> IndexEntry:
    raw, page, slot = entry
    key: Value
    if kind == "int":
        key = int.from_bytes(raw, "big") - (1 << 63)
    elif kind == "bool":
        key = bool(raw[0])
    else:
        key = raw.decode("utf-8")
    return IndexEntry(key, RecordID(page, slot))


def snapshot(db: Database, page_id: int) -> PageSnapshot:
    pager = db._pager
    if type(page_id) is not int or not 0 < page_id < pager.count:
        raise ValidationError("expected a logical page ID in the open database")
    body = pager.read(page_id)
    source = pager.page_source(page_id)
    physical: int | None = page_id
    if not pager.legacy:
        physical = page_id + 2 if page_id < pager.stamp.count else None
    tag = body[:4]
    if tag == btree.FREE:
        if U32.unpack_from(body, 4)[0] != page_id or any(body[8:]):
            raise Corruption("malformed retired page")
        return PageSnapshot(page_id, "retired", source, physical)
    if tag == catalog.TAG:
        schema = catalog.unpack_schema(body, page_id)
        owner = db._tables.get(schema.name)
        if owner is None or owner.page_id != page_id or schema != owner.schema:
            raise Corruption("catalog page disagrees with open schema")
        return PageSnapshot(
            page_id, "catalog", source, physical, schema.name, columns=schema.columns
        )
    if tag == pages.TAG:
        data = pages.DataPage.unpack(body, page_id)
        owner = next(
            (t for t in db._tables.values() if t.page_id == data.table_id), None
        )
        if owner is None or page_id not in owner.pages:
            raise Corruption("data page disagrees with open catalog")
        for record in data.slots:
            if record is not None:
                owner.schema.decode(record)
        return PageSnapshot(
            page_id,
            "data",
            source,
            physical,
            owner.schema.name,
            owner_id=owner.page_id,
            free_bytes=data.free,
            slots=tuple(len(r) if r is not None else None for r in data.slots),
        )
    if tag == btree.INDEX:
        definition = btree.Definition.read(body, page_id)
        tree = db._indexes.get(definition.name)
        if tree is None or definition != tree.info:
            raise Corruption("index definition disagrees with open catalog")
    elif tag in (btree.BRANCH, btree.LEAF):
        index_id = U32.unpack_from(body, 8)[0]
        tree = next((t for t in db._indexes.values() if t.info.page == index_id), None)
        if tree is None:
            raise Corruption("index node has no owner")
        definition = tree.info
    else:
        raise Corruption("unknown page type")
    table = next(
        (t for t in db._tables.values() if t.page_id == definition.table), None
    )
    if table is None or tree not in table.indexes:
        raise Corruption("unknown index owner")
    column = table.schema.columns[definition.column].name
    if tag == btree.INDEX:
        return PageSnapshot(
            page_id,
            "index",
            source,
            physical,
            table.schema.name,
            definition.name,
            owner_id=table.page_id,
            column=column,
            root=definition.root,
        )
    node = tree.decode_node(page_id, body)
    return PageSnapshot(
        page_id,
        "branch" if node.children else "leaf",
        source,
        physical,
        table.schema.name,
        definition.name,
        owner_id=definition.page,
        column=column,
        root=definition.root,
        children=tuple(node.children),
        entries=tuple(_entry(definition.kind, e) for e in node.entries),
        next_leaf=node.next_leaf or None,
    )
