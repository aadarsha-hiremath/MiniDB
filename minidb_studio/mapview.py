"""Views of a detached trace. Opening a page delegates to the session worker."""

from collections import Counter

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

CENTER = Qt.AlignmentFlag.AlignCenter
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


def caption(text, role="muted"):
    label = QLabel(text)
    label.setObjectName(role)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setMinimumWidth(0)
    return label


def counts(trace):
    return Counter(event.page_id for event in trace.events)


class SlotStrip(QWidget):
    """Bucket dense pages into at most 32 marks without guessing slot counts."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(24)
        self.marks = []

    def load(self, page, rid, hits):
        self.marks = []
        self.setVisible(bool(page and rid))
        if not page or not rid:
            return
        size = len(page.slots)
        count = min(size, 32)
        for i in range(count):
            slots = range(i * size // count, (i + 1) * size // count)
            self.marks.append(
                2 if rid.slot in slots else 1 if hits.intersection(slots) else 0
            )
        self.setAccessibleName(
            f"Slot {rid.slot} selected on page {page.page_id} with {size} slots"
        )
        self.setToolTip(f"{size} slots · {len(hits)} matching rows on this page")
        self.update()

    def paintEvent(self, event):
        if not self.marks:
            return
        p = QPainter(self)
        pal = self.palette()
        p.setPen(Qt.PenStyle.NoPen)
        colors = [pal.highlight(), pal.placeholderText(), pal.link()]
        dx = self.width() / len(self.marks)
        for i, mark in enumerate(self.marks):
            p.setBrush(colors[mark])
            p.drawRoundedRect(
                QRectF(
                    i * dx,
                    0 if mark == 2 else 5,
                    max(1, dx - 1.5),
                    23 if mark == 2 else 15,
                ),
                2,
                2,
            )
        p.end()


class TracePanel(QWidget):
    visit = Signal(object)

    def __init__(self):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(6, 6, 6, 0)
        box.setSpacing(10)
        self.scan = caption("", "subhead")
        self.scan.setWordWrap(True)
        box.addWidget(self.scan)
        metrics = QHBoxLayout()
        self.values = []
        for name in ("Reads", "Nodes", "Decoded"):
            col = QVBoxLayout()
            value = caption("0", "metric")
            value.setAccessibleName(name)
            self.values.append(value)
            col.addWidget(value)
            col.addWidget(caption(name))
            metrics.addLayout(col, 1)
        box.addLayout(metrics)
        self.path = caption("READ PATH", "section")
        box.addWidget(self.path)
        self.list = QListWidget()
        self.list.setAccessibleName(
            "Reads grouped by page. Press Enter to inspect a page."
        )
        self.list.itemActivated.connect(
            lambda item: self.visit.emit(item.data(Qt.ItemDataRole.UserRole))
        )
        self.list.setMinimumHeight(48)
        box.addWidget(self.list, 1)
        self.location = caption("Select a result row")
        self.location.setWordWrap(True)
        box.addWidget(self.location)
        self.slots = SlotStrip()
        box.addWidget(self.slots)
        self.page_btn = QPushButton("Inspect page")
        self.page_btn.clicked.connect(lambda: self.visit.emit(self.selected.page))
        box.addWidget(self.page_btn)
        self.reset()

    def reset(self):
        self.list.clear()
        self.pages = {}
        self.hits = {}
        self.slots.load(None, None, ())
        self.selected = None
        self.page_btn.hide()
        self.hide()

    def load(self, plan, pages, trace):
        self.reset()
        self.pages = pages
        for rid in trace.locations:
            if rid.page in pages:
                self.hits.setdefault(rid.page, set()).add(rid.slot)
        self.scan.setText(
            {
                "sequential": "Sequential scan",
                "range": "Index range scan",
                "equality": "Index lookup",
            }[plan.scan]
            + "   ·   "
            + (plan.index or plan.table)
        )
        for label, n in zip(
            self.values, (trace.reads, trace.node_visits, trace.rows_decoded)
        ):
            label.setText(f"{n:,}")
            label.setAccessibleDescription(f"{n:,}")
        self.path.setText(
            "READ PATH" if not trace.omitted else f"FIRST {len(trace.events)} READS"
        )
        seen = counts(trace)
        for pid, event in {e.page_id: e for e in trace.events}.items():
            item = QListWidgetItem(
                f"{event.kind.title()}  {pid}    ·    {seen[pid]}×    {event.source}"
            )
            item.setData(Qt.ItemDataRole.UserRole, pid)
            item.setToolTip("Double-click or press Enter to inspect this page")
            self.list.addItem(item)
        self.has_rows = bool(trace.rows_returned)
        self.pick(None)
        self.show()

    def pick(self, rid):
        self.selected = rid
        self.slots.load(
            self.pages.get(rid.page) if rid else None,
            rid,
            self.hits.get(rid.page, set()) if rid else set(),
        )
        self.page_btn.setVisible(rid is not None)
        if rid:
            self.location.setText(f"Page {rid.page}    /    Slot {rid.slot}")
            self.page_btn.setText(f"Inspect page {rid.page}   →")
        else:
            self.location.setText(
                "Select a result row" if self.has_rows else "No matching rows"
            )


def compact(value):
    text = " ".join(str(value).split())
    return text[:12] + "…" if len(text) > 12 else text


class PageCard(QPushButton):
    """A real focusable button with a scaled overview of keys or heap slots."""

    def __init__(self, page, reads, hits, parent):
        super().__init__(parent)
        self.page = page
        self.reads = reads
        self.rid = None
        # Page snapshots never change. Bucket the keys once per captured page.
        keys = []
        if page.kind == "leaf":
            keys = [entry.rid for entry in page.entries]
        elif page.kind == "data":
            keys = range(len(page.slots))
        n = min(24, len(keys))
        self.buckets = []
        for i in range(n):
            group = keys[i * len(keys) // n : (i + 1) * len(keys) // n]
            self.buckets.append((group, not hits.isdisjoint(group)))
        kind = page.kind.title()
        if page.root == page.page_id:
            kind = "Root " + kind.lower()
        self.title = f"{kind}   ·   P{page.page_id}"
        if page.kind == "data":
            self.detail = f"{page.live} live  /  {len(page.slots)} slots"
        elif page.kind == "branch":
            self.detail = f"{len(page.children)} children"
            if page.entries:
                self.detail += "   ·   " + compact(page.entries[0].key)
        elif page.entries:
            self.detail = (
                compact(page.entries[0].key) + " – " + compact(page.entries[-1].key)
            )
        else:
            self.detail = "Empty leaf"
        self.setAccessibleName(
            f"{self.title}, {self.detail}, {reads} captured reads. Inspect page"
        )
        self.setToolTip(self.accessibleName())
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAutoDefault(True)
        self.show()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
            self.click()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self.palette()
        muted = QColor(
            "#abaeb4" if pal.window().color().lightness() < 128 else "#5c6066"
        )
        ink = pal.text().color()
        accent = pal.link().color()
        bg = pal.button().color()
        focused = self.hasFocus() or self.underMouse()
        p.setPen(QPen(accent if focused or self.reads else muted, 2 if focused else 1))
        p.setBrush(pal.highlight() if focused else pal.button())
        p.drawRoundedRect(QRectF(self.rect()).adjusted(2, 2, -2, -2), 9, 9)
        font = self.font()
        font.setBold(True)
        p.setFont(font)
        p.setPen(ink if self.reads else muted)
        line = self.height() // 4
        area = self.rect().adjusted(15, 8, -15, 0)
        area.setHeight(line)
        p.drawText(area, LEFT, self.title)
        p.drawText(
            area,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            f"{self.reads}×" if self.reads else "—",
        )
        font.setBold(False)
        p.setFont(font)
        p.setPen(muted)
        detail = self.detail
        page = self.page
        if self.rid and page.kind == "data" and self.rid.page == page.page_id:
            detail = f"{page.live} live   ·   Slot {self.rid.slot}"
        p.drawText(
            area.translated(0, line + 2),
            LEFT,
            p.fontMetrics().elidedText(
                detail, Qt.TextElideMode.ElideRight, area.width()
            ),
        )
        if page.kind != "branch":
            selected = self.rid.slot if self.rid and page.kind == "data" else self.rid
            for i, (group, matched) in enumerate(self.buckets):
                marked = selected in group
                col = (
                    accent if marked else muted if matched else pal.highlight().color()
                )
                step = area.width() / len(self.buckets)
                lift = 4 if marked else 0
                p.setPen(QPen(muted if focused else bg, 0.6))
                p.setBrush(col)
                p.drawRoundedRect(
                    QRectF(
                        15 + i * step,
                        self.height() - line - lift,
                        step - 2,
                        line * 0.56 + lift,
                    ),
                    2,
                    2,
                )
        else:
            p.drawText(area.translated(0, 2 * line + 2), LEFT, page.source)
        p.end()


class Diagram(QWidget):
    visit = Signal(object)

    def __init__(self):
        super().__init__()
        self.cards = {}
        self.leaves = {}
        self.selected = None
        self.levels = []
        self.links = []
        self.setAccessibleName("Query page map")

    def clear(self):
        for card in self.cards.values():
            card.hide()
            card.deleteLater()
        self.cards.clear()
        self.leaves.clear()
        self.selected = None
        self.levels = []
        self.links = []
        self.setMinimumSize(0, 0)
        self.update()

    def load(self, pages, trace):
        self.clear()
        seen = counts(trace)
        hits = set(trace.locations)
        slots = {}
        for rid in hits:
            if rid.page in pages:
                slots.setdefault(rid.page, set()).add(rid.slot)
        for pid, page in pages.items():
            if page.kind == "leaf" and seen[pid]:
                for entry in page.entries:
                    if entry.rid in hits:
                        self.leaves[entry.rid] = pid
            card = PageCard(
                page,
                seen[pid],
                slots.get(pid, set()) if page.kind == "data" else hits,
                self,
            )
            card.clicked.connect(lambda _, pid=pid: self.visit.emit(pid))
            self.cards[pid] = card
        # A truncated trace may end halfway through a level. Draw only known edges.
        roots = [pid for pid, page in pages.items() if page.root == pid]
        visited = set()
        while roots:
            level = list(
                dict.fromkeys(i for i in roots if i in pages and i not in visited)
            )
            if not level:
                break
            self.levels.append(level)
            visited.update(level)
            roots = [child for i in level for child in pages[i].children]
        rest = [i for i in pages if i not in visited and pages[i].kind != "data"]
        heap = [i for i in pages if pages[i].kind == "data"]
        if rest:
            self.levels.append(rest)
        if heap:
            self.levels.append(heap)
        for pid, page in pages.items():
            if page.kind == "branch":
                self.links.extend((pid, c) for c in page.children if c in pages)
            if page.kind == "leaf" and seen[pid]:
                self.links.extend(
                    (pid, c)
                    for c in dict.fromkeys(
                        e.rid.page for e in page.entries if e.rid in hits
                    )
                    if c in pages
                )
        self.arrange()

    def pick(self, rid):
        if rid == self.selected:
            return

        # A partial trace may lack either or both of the selected row's pages.
        def owners(row):
            return {row.page, self.leaves.get(row)} if row else set()

        current = owners(rid)
        for pid in (owners(self.selected) | current) & self.cards.keys():
            card = self.cards[pid]
            card.rid = rid if pid in current else None
            card.setAccessibleDescription(
                f"Selected record on page {rid.page}, slot {rid.slot}"
                if card.rid
                else ""
            )
            card.update()
        self.selected = rid

    def arrange(self):
        if not self.levels:
            return
        h = max(92, self.fontMetrics().height() * 5)
        w = max(
            218,
            self.fontMetrics().horizontalAdvance("Branch  ·  P0000000000   256×") + 34,
        )
        self.setMinimumSize(
            max(map(len, self.levels)) * (w + 22) + 16, len(self.levels) * (h + 50)
        )
        dy = self.height() / len(self.levels)
        for i, level in enumerate(self.levels):
            dx = self.width() / len(level)
            for j, pid in enumerate(level):
                self.cards[pid].setGeometry(
                    round((j + 0.5) * dx - w / 2), round((i + 0.5) * dy - h / 2), w, h
                )
        self.update()

    def resizeEvent(self, event):
        self.arrange()

    def paintEvent(self, event):
        p = QPainter(self)
        pal = self.palette()
        dot = pal.placeholderText().color()
        dot.setAlpha(50)
        tile = QPixmap(18, 18)
        tile.fill(Qt.GlobalColor.transparent)
        grid = QPainter(tile)
        grid.setPen(dot)
        grid.drawPoint(0, 0)
        grid.end()
        p.drawTiledPixmap(self.rect(), tile)
        for start, end in self.links:
            a, b = self.cards[start], self.cards[end]
            src, dst = a.geometry(), b.geometry()
            pen = QPen(
                pal.link().color() if b.reads else pal.placeholderText().color(), 1.3
            )
            if not b.reads:
                pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            x, y = src.center().x(), src.bottom() - 1
            u, v = dst.center().x(), dst.top() + 2
            mid = (y + v) // 2
            p.drawLine(x, y, x, mid)
            p.drawLine(x, mid, u, mid)
            p.drawLine(u, mid, u, v)
            p.setBrush(pen.color())
            p.drawEllipse(u - 2, v - 2, 4, 4)
        p.end()


class IndexMap(QWidget):
    visit = Signal(object)

    def __init__(self):
        super().__init__()
        col = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.title = caption("Index map", "subhead")
        bar.addWidget(self.title, 1)
        self.back = QPushButton("←   Workbench")
        self.back.setToolTip("Return to the workbench (Esc)")
        bar.addWidget(self.back)
        col.addLayout(bar)
        self.status = caption("")
        self.status.setWordWrap(True)
        col.addWidget(self.status)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.loaded = False
        self.diagram = Diagram()
        self.diagram.visit.connect(self.visit)
        self.scroll.setWidget(self.diagram)
        col.addWidget(self.scroll, 1)
        self.reads = QTableWidget(1, 0)
        self.reads.setAccessibleName("Read order. Press Enter to inspect a page.")
        self.reads.verticalHeader().hide()
        self.reads.horizontalHeader().hide()
        self.reads.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.reads.cellActivated.connect(
            lambda r, c: self.visit.emit(
                self.reads.item(r, c).data(Qt.ItemDataRole.UserRole)
            )
        )
        self.reads.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        col.addWidget(caption("READ ORDER", "section"))
        col.addWidget(self.reads)

    def clear(self):
        self.loaded = False
        self.diagram.clear()
        self.reads.setColumnCount(0)
        self.status.clear()

    def load(self, plan, pages, trace):
        self.title.setText("Index map" if plan.index else "Sequential scan")
        self.scroll.horizontalScrollBar().setValue(0)
        self.scroll.verticalScrollBar().setValue(0)
        self.diagram.load(pages, trace)
        self.loaded = True
        clipped = any(e.page_id not in pages for e in trace.events) or any(
            c not in pages for page in pages.values() for c in page.children
        )
        self.status.setText(
            "   ·   ".join(
                filter(
                    None,
                    [
                        plan.index or plan.table,
                        ("1 read" if trace.reads == 1 else f"{trace.reads:,} reads")
                        if trace.reads
                        else "No pages read",
                        "Partial map" if clipped or trace.omitted else "",
                        f"{trace.omitted} omitted" if trace.omitted else "",
                        "Dashed links show children outside the captured path"
                        if any(not c.reads for c in self.diagram.cards.values())
                        else "",
                    ],
                )
            )
        )
        strip = self.reads
        strip.setColumnCount(len(trace.events))
        height = max(34, self.fontMetrics().height() + 14)
        strip.setRowHeight(0, height)
        strip.setFixedHeight(
            height + strip.horizontalScrollBar().sizeHint().height() + 6
        )
        for i, e in enumerate(trace.events):
            item = QTableWidgetItem(f"P{e.page_id}")
            item.setTextAlignment(CENTER)
            item.setData(Qt.ItemDataRole.UserRole, e.page_id)
            item.setData(
                Qt.ItemDataRole.AccessibleTextRole,
                f"Read {e.sequence}, {e.kind} page {e.page_id}, {e.source}",
            )
            item.setToolTip(f"Read {e.sequence} · {e.kind} · {e.source}")
            strip.setItem(0, i, item)
            strip.setColumnWidth(
                i, max(46, self.fontMetrics().horizontalAdvance(item.text()) + 20)
            )
        strip.horizontalScrollBar().setValue(0)

    def pick(self, rid):
        if self.loaded:
            self.diagram.pick(rid)
