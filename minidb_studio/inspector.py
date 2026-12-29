"""Keyboard-accessible navigation through a single validated page at a time."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from minidb import QueryPlan


def describe(plan: QueryPlan):
    def terms(items):
        return " AND ".join(f"{c.column} {c.op} {c.value!r}" for c in items)

    parts = []
    if plan.index:
        parts.append(f"Index   {plan.index} on {plan.table}.{plan.column}")
    if plan.bounds:
        parts.append(f"Bounds   {terms(plan.bounds)}")
    if plan.residuals:
        parts.append(f"Other filters   {terms(plan.residuals)}")
    if plan.order_by:
        parts.append(f"Order   {plan.order_by} {'DESC' if plan.descending else 'ASC'}")
    if plan.limit is not None:
        parts.append(f"Limit   {plan.limit}")
    return "\n".join(parts)


def heading(plan: QueryPlan):
    if plan.scan == "sequential":
        return f"Sequential Scan on {plan.table}"
    title = "Index Scan" if plan.scan == "equality" else "Index Range Scan"
    return f"{title} using {plan.index} on {plan.table}"


class Pages(QWidget):
    invalid = Signal()
    visit = Signal(object)
    record = Signal(str, object, int)

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.roots = QComboBox()
        self.roots.setAccessibleName("Index root pages")
        self.roots.setMinimumContentsLength(10)
        self.roots.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.roots.activated.connect(self.open_root)
        bar.addWidget(self.roots, 1)
        self.number = QLineEdit()
        self.number.setAccessibleName("Logical page number")
        self.number.setPlaceholderText("Page ID")
        self.number.setMaximumWidth(108)
        self.number.setMaxLength(10)
        self.number.returnPressed.connect(self.open_number)
        bar.addWidget(self.number)
        self.go = QPushButton("Inspect")
        self.go.clicked.connect(self.open_number)
        bar.addWidget(self.go)
        layout.addLayout(bar)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        self.summary.setAccessibleName("Page metadata")
        layout.addWidget(self.summary)
        self.items = QTreeWidget()
        self.items.setHeaderLabels(["Item", "Value", "Destination"])
        self.items.setColumnWidth(0, 125)
        self.items.setColumnWidth(1, 220)
        self.items.setRootIsDecorated(False)
        self.items.setAccessibleName("Page entries and links")
        self.items.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.items.itemActivated.connect(self.follow)
        self.items.currentItemChanged.connect(self.selection)
        layout.addWidget(self.items, 1)
        self.open_link = QPushButton("Open selected link")
        self.open_link.clicked.connect(lambda: self.follow(self.items.currentItem()))
        layout.addWidget(self.open_link)
        self.reset()

    def set_indexes(self, indexes):
        self.roots.clear()
        self.roots.addItem("Choose index root…", None)
        for name, table, column, page in indexes:
            self.roots.addItem(f"{name} · page {page}", page)
        self.roots.setEnabled(bool(indexes))

    def open_root(self, index):
        page = self.roots.itemData(index)
        if page is not None:
            self.visit.emit(page)

    def open_number(self):
        text = self.number.text().strip()
        if text.isascii() and text.isdecimal() and int(text) > 0:
            self.visit.emit(int(text))
        else:
            self.invalid.emit()
            self.reset("Enter a positive logical page number.")

    def reset(
        self,
        message="Choose an index root, open a trace event or enter a logical page ID.",
    ):
        self.items.clear()
        self.open_link.setEnabled(False)
        self.summary.setText(message)
        self.number.clear()
        self.roots.setCurrentIndex(0)
        self.page = None
        self.loading = False

    def start_read(self, page_id):
        self.reset(f"Reading page {page_id}…")
        self.loading = True

    def cancel_read(self):
        if self.loading:
            draft = self.number.text()
            self.reset()
            self.number.setText(draft)

    def selection(self, item, *_):
        self.open_link.setEnabled(bool(item and item.data(0, Qt.ItemDataRole.UserRole)))

    def follow(self, item, *_):
        link = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if link:
            if link[0] == "page":
                self.visit.emit(link[1])
            else:
                self.record.emit(*link[1:])

    def show_page(self, page):
        self.reset()
        self.page = page
        self.number.setText(str(page.page_id))
        if page.root:
            self.roots.setCurrentIndex(max(0, self.roots.findData(page.root)))
        owner = " › ".join(x for x in (page.table, page.index) if x)
        backing = (
            f"file page {page.physical_page}" if page.physical_page else "new page"
        )
        title = f"Page {page.page_id} · {page.kind.title()} · {page.source.title()} · {backing}"
        if page.kind == "data":
            title += f"\n{page.live} live · {page.deleted} deleted · {page.free_bytes} free bytes"
        if page.kind in ("branch", "leaf"):
            title += (
                " · 1 entry"
                if len(page.entries) == 1
                else f" · {len(page.entries)} entries"
            )
        self.summary.setText(f"{owner}\n{title}" if owner else title)

        def add(label, value, destination="", link=None):
            item = QTreeWidgetItem(self.items, [label, str(value), destination])
            item.setData(0, Qt.ItemDataRole.UserRole, link)
            item.setToolTip(1, str(value))

        def jump(label, target, value=""):
            if target:
                add(label, value, f"Page {target}", ("page", target))

        jump(
            "Owner",
            page.owner_id,
            page.index if page.children or page.kind == "leaf" else page.table,
        )
        if page.kind == "index":
            jump("Root", page.root, page.column)
        for col in page.columns:
            add("Column", col.name, col.kind)
        for i, size in enumerate(page.slots):
            if size is None:
                add(f"Slot {i}", "Deleted")
            else:
                add(
                    f"Slot {i}",
                    f"{size} bytes",
                    "View record",
                    ("record", page.table, page.page_id, i),
                )
        if page.children:
            jump("Child 0", page.children[0], "Below first fence")
        for i, entry in enumerate(page.entries):
            rid = f"{entry.rid.page}:{entry.rid.slot}"
            if page.children:
                # Separators can outlive their original rows.
                jump(
                    f"Child {i + 1}",
                    page.children[i + 1],
                    f"From {entry.key!r} · {rid}",
                )
            else:
                jump(f"Record {rid}", entry.rid.page, repr(entry.key))
        jump("Next leaf", page.next_leaf)
