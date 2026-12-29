"""Native database workspace. Widgets consume detached replies on the GUI thread."""

from html import escape
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QFont, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTabWidget,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from minidb import DatabaseError, __version__
from minidb.sql import Delete, DropIndex, Update, parse

from . import style
from .dialogs import Preferences
from .dispatch import Request, Version, freeze
from .inspector import Pages, describe, heading
from .mapview import IndexMap, TracePanel
from .service import STOCK_ACTIONS, STOCK_LOOKUP, plan_explanation, write_new
from .settings import Settings
from .widgets import Editor, Grid
from .worker import SessionThread, Worker


def count_text(n, noun):
    return f"{n:,} {noun}" if n == 1 else f"{n:,} {noun}s"


def label(text, role=""):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setObjectName(role)
    return w


def box(horizontal=False, name="", margin=8):
    w = QWidget()
    w.setObjectName(name)
    layout = (QHBoxLayout if horizontal else QVBoxLayout)(w)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(6)
    return w, layout


def button(text, callback, tip="", primary=False):
    b = QPushButton(text)
    b.setAccessibleName(text)
    b.setToolTip(tip or text)
    if primary:
        b.setObjectName("primary")
    b.clicked.connect(lambda: callback())
    return b


class Window(QMainWindow):
    request = Signal(object)

    def __init__(self, prefs=None):
        super().__init__()
        self.settings = prefs or Settings()
        self.snap = {"path": "", "state": "disconnected", "tables": {}, "indexes": []}
        self.busy = False
        self.serial = 0
        self.version = Version()
        self.active = None
        self.pending = None
        self.view_epoch = 0
        self.editor_epoch = 0
        self.executed = ""
        self.measurement = None
        self.map_open = False
        self.map_origin = None
        self.trace_details = None
        self.closing = False
        self.exit_confirmed = False
        self.stopped = False
        self.current_table = ""
        self.has_more = False
        self.notice_text = ""
        self.scope = ""
        self.setWindowTitle("MiniDB Studio")
        self.resize(*self.settings.values["window"])
        self.setMinimumSize(720, 460)
        self.worker = Worker()
        self.thread = SessionThread(self.worker, self)
        self.worker.moveToThread(self.thread)
        self.request.connect(self.thread.enqueue)
        self.worker.completed.connect(self.finished)
        self.thread.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread_stopped)
        self.thread.start()
        self.build()
        self.apply_settings()
        self.populate()
        self.controls()
        QApplication.styleHints().colorSchemeChanged.connect(self.apply_settings)

    def build(self):
        central, layout = box(name="canvas", margin=0)
        layout.setSpacing(0)
        self.setCentralWidget(central)
        header = QFrame()
        header.setObjectName("bar")
        bar = QHBoxLayout(header)
        bar.setContentsMargins(17, 10, 16, 10)
        self.logo = QLabel()
        bar.addWidget(self.logo)
        bar.addWidget(label("MiniDB", "brand"))
        bar.addWidget(label("Studio", "muted"))
        bar.addSpacing(12)
        self.filename = label("No database", "muted")
        self.filename.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        bar.addWidget(self.filename, 1)
        self.tx_buttons = {}
        self.tx_state = label("", "warning")
        bar.addWidget(self.tx_state)
        for op in ("Begin", "Commit", "Rollback"):
            self.tx_buttons[op] = button(op, lambda op=op: self.transaction_action(op))
            bar.addWidget(self.tx_buttons[op])
        bar.addSpacing(12)
        for title, cb in [
            ("Create", lambda: self.pick(True)),
            ("Open", self.pick),
            ("Settings", self.preferences),
        ]:
            bar.addWidget(button(title, cb))
        layout.addWidget(header)
        self.panels = QSplitter()
        self.panels.setChildrenCollapsible(False)
        self.panels.setHandleWidth(2)
        layout.addWidget(self.panels, 1)
        self.rail, rail = box(name="rail")
        self.rail.setMinimumWidth(130)
        rail.setContentsMargins(14, 16, 14, 12)
        self.nav_title = label("WORKSPACE", "section")
        rail.addWidget(self.nav_title)
        self.navigation = []
        for i, title in enumerate(
            (
                "SQL editor",
                "Table data",
                "Schema",
                "Indexes",
                "Query plan",
                "Health",
                "Trace",
                "Pages",
            )
        ):
            item = button(title, lambda index=i: self.tabs.setCurrentIndex(index))
            item.setObjectName("nav")
            item.setCheckable(True)
            item.setAutoExclusive(True)
            item.setIcon(style.glyph(i, "#d1d0cb"))
            self.navigation.append(item)
            rail.addWidget(item)
        self.navigation[0].setChecked(True)
        rail.setSpacing(3)
        rail.addSpacing(14)
        rail.addWidget(label("EXPLORER", "section"))
        rail.addSpacing(5)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter explorer")
        self.filter.setAccessibleName("Filter database explorer")
        self.filter.textChanged.connect(self.filter_tree)
        rail.addWidget(self.filter)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setIndentation(12)
        self.tree.setAccessibleName("Database explorer")
        self.tree.itemActivated.connect(self.navigate)
        self.tree.itemClicked.connect(self.navigate)
        rail.addWidget(self.tree, 1)
        self.panels.addWidget(self.rail)
        self.stack = QStackedWidget()
        self.panels.addWidget(self.stack)
        welcome, center = box(True, margin=18)
        center.addStretch()
        self.hero_logo = QLabel()
        center.addWidget(self.hero_logo)
        center.addSpacing(54)
        content, hero = box(margin=0)
        hero.addStretch()
        hero.addWidget(label("MINIDB   STUDIO", "section"))
        hero.addSpacing(10)
        hero.addWidget(label("Open a database", "title"))
        detail = label("Work with a local MiniDB file or create a new one.", "muted")
        detail.setWordWrap(True)
        hero.addWidget(detail)
        actions, ac = box(True, margin=0)
        ac.addWidget(button("Create database", lambda: self.pick(True), primary=True))
        ac.addWidget(button("Open file…", self.pick))
        ac.addStretch()
        hero.addSpacing(16)
        hero.addWidget(actions)
        hero.addSpacing(24)
        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        hero.addWidget(divider)
        hero.addSpacing(10)
        self.sample_btn = button(
            "Try the stock example   →",
            self.try_sample,
            "Open 16 temporary rows. Closing the example removes them.",
        )
        self.sample_btn.setObjectName("link")
        hero.addWidget(self.sample_btn, 0, Qt.AlignmentFlag.AlignLeft)
        tip = label(
            "Explore 16 temporary rows. Closing the example removes them.", "muted"
        )
        tip.setWordWrap(True)
        hero.addWidget(tip)
        hero.addStretch()
        content.setMaximumWidth(395)
        center.addWidget(content, 2)
        center.addStretch()
        self.stack.addWidget(welcome)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setUsesScrollButtons(True)
        self.stack.addWidget(self.tabs)
        self.build_sql()
        data, d = box()
        top, t = box(True, margin=0)
        self.table_title = label("Select a table", "section")
        t.addWidget(self.table_title, 1)
        t.addWidget(button("Refresh", self.refresh))
        self.next = button("Next 128", lambda: self.browse(True))
        t.addWidget(self.next)
        d.addWidget(top)
        self.data = Grid("Table data", self.settings)
        d.addWidget(self.data)
        self.page_info = label("Choose a table in the explorer.", "muted")
        d.addWidget(self.page_info)
        self.tabs.addTab(data, "Table data")
        self.schema = Grid("Table schema", self.settings)
        self.tabs.addTab(self.schema, "Schema")
        idx, ix = box()
        row, r = box(True, margin=0)
        r.addWidget(label("PERSISTENT INDEXES", "section"), 1)
        self.create_idx = button("Create index", self.index_dialog)
        self.drop_idx = button("Drop index", self.drop_index)
        r.addWidget(self.create_idx)
        r.addWidget(self.drop_idx)
        ix.addWidget(row)
        self.index_grid = Grid("Index definitions", self.settings)
        ix.addWidget(self.index_grid)
        self.index_grid.activated.connect(self.index_page)
        self.root_btn = button(
            "Inspect selected root",
            lambda: self.index_page(self.index_grid.currentIndex()),
        )
        ix.addWidget(self.root_btn)
        self.tabs.addTab(idx, "Indexes")
        self.plan = QTextBrowser()
        self.plan.setAccessibleName("Query plan")
        self.tabs.addTab(self.plan, "Query plan")
        health, h = box(margin=16)
        h.addWidget(label("Database health", "title"))
        self.health = QTextBrowser()
        self.health.setAccessibleName("Database health details")
        h.addWidget(self.health, 1)
        row, r = box(True, margin=0)
        self.verify = button("Check integrity", lambda: self.submit("check"))
        self.migrate_btn = button("Migrate to v3…", self.migrate)
        r.addWidget(self.verify)
        r.addWidget(self.migrate_btn)
        r.addStretch()
        h.addWidget(row)
        self.tabs.addTab(health, "Health")
        trace, tr = box()
        self.trace_info = label("Use Run with trace on a SELECT.", "muted")
        self.trace_info.setWordWrap(True)
        tr.addWidget(self.trace_info)
        self.trace_grid = Grid("Logical page reads", self.settings)
        self.trace_grid.activated.connect(self.event_page)
        tr.addWidget(self.trace_grid, 1)
        self.event_btn = button(
            "Inspect selected page",
            lambda: self.event_page(self.trace_grid.currentIndex()),
        )
        tr.addWidget(self.event_btn)
        self.tabs.addTab(trace, "Trace")
        self.pages = Pages()
        self.pages.invalid.connect(self.selection_changed)
        self.pages.number.textEdited.connect(self.selection_changed)
        self.pages.visit.connect(self.visit)
        self.pages.record.connect(self.read_record)
        self.pages.items.currentItemChanged.connect(self.selection_changed)
        self.tabs.addTab(self.pages, "Pages")
        self.side, si = box(name="rail")
        si.setContentsMargins(13, 10, 13, 12)
        self.side_title = label("Inspector", "subhead")
        si.addWidget(self.side_title)
        self.trace_panel = TracePanel()
        self.trace_panel.visit.connect(self.visit)
        si.addWidget(self.trace_panel, 3)
        self.selection_title = label("SELECTED RECORD", "section")
        si.addWidget(self.selection_title)
        self.side.setMinimumWidth(175)
        self.inspect_text = QTextBrowser()
        self.inspect_text.setAccessibleName("Selected item details")
        si.addWidget(self.inspect_text, 2)
        self.panels.addWidget(self.side)
        self.panels.setStretchFactor(1, 1)
        self.panels.setSizes(self.settings.values["panels"])
        self.panels.splitterMoved.connect(self.remember_splits)
        self.sql_split.splitterMoved.connect(self.remember_splits)
        self.side.hide()
        for g in self.grids():
            g.inspected.connect(self.inspect)
        self.results.selectionModel().currentChanged.connect(self.pick_result)
        self.tabs.currentChanged.connect(self.tab_changed)
        self.tabs.tabBar().hide()
        self.rail.hide()
        self.notice = label("", "error")
        self.notice.setWordWrap(True)
        self.notice.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.notice.setContentsMargins(10, 4, 10, 4)
        self.notice.hide()
        layout.addWidget(self.notice)
        status = QStatusBar()
        self.setStatusBar(status)
        self.connection = label("Disconnected", "accent")
        self.transaction = label("", "muted")
        self.last = label("", "muted")
        self.last.setContentsMargins(12, 0, 0, 0)
        status.addWidget(self.connection)
        status.addWidget(self.transaction)
        status.addPermanentWidget(self.last, 1)
        self.menus()

    def grids(self):
        return (self.results, self.data, self.schema, self.index_grid, self.trace_grid)

    def build_sql(self):
        page, p = box(margin=0)
        self.sql_split = QSplitter(Qt.Orientation.Vertical)
        self.sql_split.setHandleWidth(2)
        self.work = QSplitter()
        self.work.setChildrenCollapsible(False)
        self.work.setHandleWidth(2)
        self.map_view = IndexMap()
        self.map_view.visit.connect(self.visit)
        self.map_view.back.clicked.connect(lambda: self.set_map(False))
        self.work.addWidget(self.map_view)
        self.work.addWidget(self.sql_split)
        self.map_view.hide()
        p.addWidget(self.work)
        pane, e = box(margin=0)
        e.setSpacing(0)
        bar, b = box(True, "tools", 8)
        self.run_btn = button(
            "Run", self.run_sql, "Run the editor as one statement (Ctrl+Enter)"
        )
        self.sel_btn = button("Run selection", lambda: self.run_sql(True))
        self.trace_btn = button(
            "Run with trace",
            lambda: self.run_sql(trace=True),
            "Execute one SELECT and record its logical page reads (Ctrl+Shift+Enter)",
            True,
        )
        self.explain = button("Explain", lambda: self.run_sql(explain=True))
        self.sql_title = label("SQL editor", "subhead")
        b.addWidget(self.sql_title)
        b.addStretch()
        self.examples = QComboBox()
        self.examples.setAccessibleName("Load stock example statement")
        self.examples.addItem("Examples")
        for title, sql in STOCK_ACTIONS:
            self.examples.addItem(title, sql)
            self.examples.setItemData(
                self.examples.count() - 1, sql, Qt.ItemDataRole.ToolTipRole
            )
        self.examples.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.examples.setMinimumContentsLength(7)
        self.examples.view().setMinimumWidth(190)
        self.examples.activated.connect(self.choose_example)
        self.examples.hide()
        b.addWidget(self.examples)
        self.more = QPushButton("•••")
        self.more.setAccessibleName("Editor actions")
        self.more.setToolTip("Run selection, save or clear SQL")
        menu = QMenu(self.more)
        self.selection_action = menu.addAction(
            "Run selection", lambda: self.run_sql(True)
        )
        menu.addAction("Save SQL as…", self.save_sql)
        menu.addAction("Clear editor", self.clear_editor)
        self.more.setMenu(menu)
        self.sel_btn.setToolTip("Run only the selected SQL text")
        b.addWidget(self.sel_btn)
        self.sel_btn.hide()
        for item in (self.more, self.explain, self.run_btn, self.trace_btn):
            b.addWidget(item)
        e.addWidget(bar)
        self.editor = Editor()
        self.editor.textChanged.connect(self.editor_changed)
        self.editor.selectionChanged.connect(self.editor_changed)
        self.editor.selectionChanged.connect(self.controls)
        e.addWidget(self.editor, 1)
        self.hint = label(
            "F6   Next pane      Ctrl + Enter   Run      Ctrl + Shift + Enter   Trace",
            "muted",
        )
        self.hint.setContentsMargins(10, 3, 12, 6)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignRight)
        e.addWidget(self.hint)
        self.sql_split.addWidget(pane)
        pane, r = box(margin=0)
        r.setSpacing(0)
        bar, b = box(True, "tools", 7)
        self.results_title = label("Results", "subhead")
        b.addWidget(self.results_title, 1)
        self.map_btn = button(
            "Index map",
            lambda: self.set_map(True),
            "Show the captured page path (Ctrl+M)",
        )
        self.map_btn.hide()
        b.addWidget(self.map_btn)
        self.export_btn = button(
            "Export…",
            self.export_dialog,
            "Export all rows from the last successful result",
        )
        self.trace_link = button("View trace", lambda: self.tabs.setCurrentIndex(6))
        self.trace_link.hide()
        b.addWidget(self.trace_link)
        b.addWidget(self.export_btn)
        r.addWidget(bar)
        self.results = Grid("Query results", self.settings)
        r.addWidget(self.results, 1)
        self.result_info = label("Run a statement to see its result.", "muted")
        self.result_info.setContentsMargins(12, 7, 8, 8)
        self.result_info.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        r.addWidget(self.result_info)
        self.sql_split.addWidget(pane)
        self.sql_split.setSizes(self.settings.values["sql_split"])
        self.tabs.addTab(page, "SQL editor")

    def menus(self):
        def action(menu, title, cb, key=None):
            a = QAction(title, self)
            if key:
                a.setShortcut(QKeySequence(key))
            a.triggered.connect(lambda: cb())
            menu.addAction(a)
            return a

        file = self.menuBar().addMenu("&File")
        action(file, "Create database…", lambda: self.pick(True), "Ctrl+N")
        action(file, "Open database…", self.pick, "Ctrl+O")
        self.recents = file.addMenu("Open recent")
        action(file, "Try the stock example", self.try_sample)
        action(file, "Close database", self.disconnect)
        action(file, "Save SQL as…", self.save_sql, "Ctrl+S")
        action(file, "Exit", self.close)
        edit = self.menuBar().addMenu("&Workspace")
        action(edit, "Run SQL", self.run_sql, "Ctrl+Return")
        action(
            edit,
            "Run with trace",
            lambda: self.run_sql(trace=True),
            "Ctrl+Shift+Return",
        )
        self.map_action = action(
            edit, "Toggle index map", lambda: self.set_map(not self.map_open), "Ctrl+M"
        )
        self.leave_map = action(
            edit, "Return to workbench", lambda: self.set_map(False), "Esc"
        )
        self.next_pane = action(edit, "Next pane", self.cycle_pane, "F6")
        self.previous_pane = action(
            edit, "Previous pane", lambda: self.cycle_pane(-1), "Shift+F6"
        )
        action(edit, "Inspect pages", lambda: self.tabs.setCurrentIndex(7))
        action(edit, "Find…", self.find, "Ctrl+F")
        action(edit, "Refresh", self.refresh, "F5")
        action(edit, "Toggle explorer", self.toggle_rail)
        action(edit, "Toggle inspector", self.toggle_inspector)
        action(edit, "Settings…", self.preferences)
        help_menu = self.menuBar().addMenu("&Help")
        action(
            help_menu,
            "About MiniDB Studio",
            lambda: QMessageBox.about(
                self,
                "About MiniDB Studio",
                f"MiniDB Studio {__version__}\nNative local database workspace\nMIT license · PySide6 / Qt Widgets",
            ),
        )

    def apply_settings(self, *_):
        pref = self.settings.values
        accent, _, literal = style.apply(self, pref)
        self.logo.setPixmap(style.mark(30, accent))
        self.hero_logo.setPixmap(style.stack_art(accent))
        for i, item in enumerate(self.navigation):
            item.setIcon(style.glyph(i, accent))
        self.setWindowIcon(QIcon(style.mark(48, accent)))
        font = QFont(pref["editor_font"]) if pref["editor_font"] else style.mono()
        font.setPointSize(pref["font_size"] + 1)
        self.editor.setFont(font)
        self.editor.setLineWrapMode(
            QPlainTextEdit.LineWrapMode.WidgetWidth
            if pref["wrap"]
            else QPlainTextEdit.LineWrapMode.NoWrap
        )
        self.editor.position_gutter()
        self.editor.highlighter.accent = (
            "#a4c6e5" if accent == style.DARK[6] else "#25537c"
        )
        self.editor.highlighter.literal = literal
        with QSignalBlocker(self.editor):
            self.editor.highlighter.rehighlight()
        content_font = QFont(QApplication.font())
        content_font.setPointSize(pref["font_size"])
        for view in (self.inspect_text, self.plan, self.pages.items, self.tree):
            view.setFont(content_font)
        for grid in self.grids():
            grid.setFont(content_font)
            grid.dataset.metadata_font.setPointSize(pref["font_size"])
            grid.verticalHeader().setDefaultSectionSize(
                max(style.HEIGHT[pref["density"]], grid.fontMetrics().height() + 4)
            )
        self.map_view.diagram.arrange()
        self.sync_panels()

    def preferences(self):
        dlg = Preferences(self.settings.values, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        if dlg.reset_requested:
            self.settings.reset()
            self.resize(*self.settings.values["window"])
            self.panels.setSizes(self.settings.values["panels"])
            self.sql_split.setSizes(self.settings.values["sql_split"])
            for g in self.grids():
                g.replace(g.scope, g.dataset.columns, g.dataset.rows)
            self.populate()
        else:
            self.settings.values.update(dlg.values())
        self.apply_settings()
        self.persist()

    def remember_splits(self, *_):
        pref = self.settings.values
        if self.map_open:
            return
        if (
            self.stack.currentIndex() == 1
            and self.tabs.currentIndex() == 0
            and all(self.sql_split.sizes())
        ):
            pref["sql_split"] = self.sql_split.sizes()
        sizes = self.panels.sizes()
        if self.side.isVisible() and self.rail.isVisible():
            pref["panels"] = sizes
        elif self.side.isVisible() and sizes[2]:
            pref["panels"][2] = sizes[2]
        elif self.rail.isVisible() and sizes[0]:
            pref["panels"][0] = sizes[0]

    def persist(self):
        self.settings.values["window"] = [self.width(), self.height()]
        self.remember_splits()
        try:
            self.settings.save()
        except OSError as exc:
            self.error(f"Could not save settings: {exc}")

    def sync_panels(self):
        active = bool(self.snap["path"])
        small = (
            self.width() < 990
            or self.settings.values["font_size"] > 13
            or self.height() < 635
        )
        # Give the map the full pane on compact screens. The editor and
        # results stay alive and keep their cursor/selection while hidden.
        self.sql_split.setVisible(
            not self.map_open
            or self.width() >= 990
            and self.settings.values["font_size"] <= 13
        )
        self.nav_title.setVisible(not small)
        for item in self.navigation:
            item.setVisible(not small)
        self.tx_state.setVisible(not small)
        self.sel_btn.setVisible(
            self.editor.textCursor().hasSelection() and not small and not self.map_open
        )
        self.hint.setVisible(
            self.height() >= 600 and self.width() >= 990 and not self.map_open
        )
        rail = active and not self.map_open and self.settings.values["sidebar"]
        self.tabs.tabBar().setVisible((not rail or small) and not self.map_open)
        self.hero_logo.setVisible(self.width() >= 820)
        self.sql_title.setVisible(
            not small and not self.map_open and self.sel_btn.isHidden()
        )
        tracing = self.tabs.currentIndex() == 0 and self.measurement is not None
        self.trace_panel.setVisible(tracing and not small)
        self.side_title.setText("Query trace" if tracing and not small else "Inspector")
        detail = bool(self.inspect_text.toPlainText())
        self.selection_title.setVisible(detail and tracing and not small)
        self.inspect_text.setVisible(detail)
        show = (
            active
            and not self.map_open
            and self.settings.values["inspector"]
            and (detail or (tracing and not small))
        )
        changed = self.side.isHidden() == show
        self.side.setVisible(show)
        if changed and show:
            self.panels.setSizes(self.settings.values["panels"])
        self.rail.setVisible(
            rail
            and not (
                show and (self.width() < 900 or self.settings.values["font_size"] > 13)
            )
        )
        self.trace_panel.page_btn.setEnabled(tracing and not self.busy)
        self.map_view.diagram.setEnabled(not self.busy)
        self.map_btn.setVisible(tracing and not self.map_open)
        self.trace_link.setVisible(tracing)
        self.leave_map.setEnabled(self.map_open)
        for action in (self.next_pane, self.previous_pane):
            action.setEnabled(active and self.tabs.currentIndex() == 0)
        self.map_action.setEnabled(tracing)
        self.map_btn.setText(
            "Index map"
            if self.trace_details and self.trace_details[0].index
            else "Page map"
        )
        self.map_btn.setAccessibleName(self.map_btn.text())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "map_action"):
            self.sync_panels()

    def cycle_pane(self, step=1):
        panes = [
            self.tree,
            self.editor,
            self.results,
            self.trace_panel.list,
            self.inspect_text,
        ]
        focus = self.focusWidget()
        if self.map_open:
            diagram = self.map_view.diagram
            cards = [diagram.cards[n] for level in diagram.levels for n in level]
            panes = [
                self.map_view.back,
                *([focus] if focus in cards else cards[:1]),
                self.map_view.reads,
                self.editor,
                self.results,
            ]
        panes = [item for item in panes if item.isVisible() and item.isEnabled()]
        if not panes:
            return
        start = panes.index(focus) if focus in panes else (-1 if step > 0 else 0)
        panes[(start + step) % len(panes)].setFocus(Qt.FocusReason.ShortcutFocusReason)

    def set_map(self, enabled):
        if enabled == self.map_open:
            return
        if enabled and (self.measurement is None or self.tabs.currentIndex() != 0):
            return
        if enabled:
            self.map_origin = self.focusWidget()
            if not self.map_view.loaded:
                self.map_view.load(*self.trace_details)
            self.map_view.pick(self.trace_panel.selected)
        self.map_open = enabled
        self.map_view.setVisible(enabled)
        self.sync_panels()
        if enabled:
            if not self.sql_split.isHidden():
                self.work.setSizes([max(340, self.width() - 410), 410])
            self.map_view.back.setFocus()
        else:
            origin, self.map_origin = self.map_origin, None
            self.panels.setSizes(self.settings.values["panels"])
            if self.tabs.currentIndex() == 0:
                if self.measurement is not None:
                    self.results.inspect(self.results.currentIndex())
                if (
                    origin
                    in (
                        self.results,
                        self.map_btn,
                        self.tree,
                        self.trace_panel.list,
                        self.inspect_text,
                    )
                    and origin.isVisible()
                    and origin.isEnabled()
                ):
                    origin.setFocus()
                else:
                    self.editor.setFocus()

    def pick_result(self, index, *_):
        if self.measurement is None:
            return
        ids = self.measurement.locations
        rid = ids[index.row()] if index.isValid() and index.row() < len(ids) else None
        self.trace_panel.pick(rid)
        if self.map_open:
            self.map_view.pick(rid)

    def toggle_rail(self):
        self.settings.values["sidebar"] = not self.settings.values["sidebar"]
        self.sync_panels()

    def toggle_inspector(self):
        self.settings.values["inspector"] = not self.settings.values["inspector"]
        self.sync_panels()

    def inspect(self, text):
        if self.map_open and text:
            return
        had_detail = not self.inspect_text.document().isEmpty()
        self.inspect_text.setPlainText(text)
        if had_detail != bool(text):
            self.sync_panels()

    def tab_changed(self, *_):
        self.view_epoch += 1
        self.pending = None
        self.navigation[self.tabs.currentIndex()].setChecked(True)
        if self.map_open:
            self.set_map(False)
        self.inspect("")
        if self.tabs.currentIndex() == 0 and self.results.currentIndex().isValid():
            self.results.inspect(self.results.currentIndex())
        self.controls()

    def error(self, text):
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    def controls(self, *_):
        if not hasattr(self, "notice"):
            return
        state = self.snap["state"]
        live = bool(self.snap["path"]) and state != "reopen required" and not self.busy
        can_run = live and state != "rollback-only"
        self.sample_btn.setEnabled(not self.busy)
        self.examples.setVisible(bool(self.snap.get("example")))
        self.examples.setEnabled(can_run)
        self.root_btn.setEnabled(can_run and bool(self.snap["indexes"]))
        self.event_btn.setEnabled(can_run and bool(self.trace_grid.dataset.rows))
        self.pages.setEnabled(
            can_run
            or (
                self.busy
                and self.active is not None
                and self.active.name in ("page", "record")
            )
        )
        self.trace_btn.setEnabled(can_run)
        self.run_btn.setEnabled(can_run)
        self.sel_btn.setEnabled(can_run and self.editor.textCursor().hasSelection())
        self.selection_action.setEnabled(self.sel_btn.isEnabled())
        self.explain.setEnabled(can_run)
        self.tx_state.setText("Transaction active" if state == "active" else "")
        for name, item in self.tx_buttons.items():
            item.setVisible(
                bool(self.snap["path"])
                and self.snap.get("format") == 3
                and ((name == "Begin") == (state == "idle"))
            )
        self.sync_panels()
        for op, b in self.tx_buttons.items():
            b.setEnabled(
                live
                and self.snap.get("format") == 3
                and state
                in {
                    "Begin": ("idle",),
                    "Commit": ("active",),
                    "Rollback": ("active", "rollback-only"),
                }[op]
            )
        self.verify.setEnabled(live and state == "idle")
        self.migrate_btn.setVisible(self.snap.get("format") == 1)
        self.create_idx.setEnabled(
            can_run and self.snap.get("format") == 3 and bool(self.snap["tables"])
        )
        self.drop_idx.setEnabled(can_run and bool(self.snap["indexes"]))
        self.next.setEnabled(can_run and self.has_more)
        self.export_btn.setEnabled(not self.busy and bool(self.results.dataset.columns))
        self.connection.setText(
            "Connected"
            if live or self.snap["path"] and state != "reopen required"
            else ("Recovery required" if self.snap["path"] else "Disconnected")
        )
        self.transaction.setText(
            "   Transaction · " + state if self.snap["path"] else ""
        )
        self.filename.setText(Path(self.snap["path"]).name or "Workspace")
        self.filename.setToolTip(self.snap["path"])
        if self.snap["path"]:
            self.filename.setText(
                f"{Path(self.snap['path']).name}   ·   {self.connection.text()}"
            )
            if self.snap.get("example"):
                self.filename.setText("Stock example · temporary")
                self.filename.setToolTip(
                    "Changes are deleted when you close this example."
                )

    def submit(self, name, *args):
        if self.exit_confirmed and name != "close":
            return False
        if self.busy or self.stopped or self.thread.isFinished():
            return False
        self.busy = True
        self.serial += 1
        self.active = Request(self.serial, self.version, name, freeze(args))
        self.start_view = self.view_epoch
        self.start_editor = self.editor_epoch
        if name == "sql":
            self.clear_query("Executing statement…")
        if name in ("open", "sample", "migrate", "close"):
            self.editor.setReadOnly(True)
        self.error("")
        self.last.setText(
            {
                "open": "Opening and validating database…",
                "sample": "Preparing the temporary stock example…",
                "page": "Reading page…",
                "record": "Reading record…",
                "check": "Checking all pages and indexes…",
                "sql": "Executing statement…",
                "migrate": "Migrating and verifying…",
                "close": "Closing database…",
                "export": "Exporting result…",
                "browse": "Reading table…",
                "refresh": "Refreshing catalog…",
            }[name]
        )
        self.controls()
        self.request.emit(self.active)
        return True

    def confirm(self, title, text):
        return (
            QMessageBox.question(
                self,
                title,
                text,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            == QMessageBox.StandardButton.Yes
        )

    def discard_ok(self):
        return self.snap["state"] not in ("active", "rollback-only") or self.confirm(
            "Active transaction",
            "Discard all changes in the active transaction? Cancel to return and commit or roll back.",
        )

    def pick(self, create=False):
        if self.busy:
            return
        picker = QFileDialog.getSaveFileName if create else QFileDialog.getOpenFileName
        path, _ = picker(
            self,
            "Create database" if create else "Open database",
            "",
            "MiniDB databases (*.mdb);;All files (*)",
        )
        if path:
            self.open_path(path, create)

    def draft_ok(self):
        return not self.editor.document().isModified() or self.confirm(
            "Unsaved SQL", "Discard the current SQL draft? Cancel to keep or save it."
        )

    def try_sample(self):
        if not self.busy and self.draft_ok() and self.discard_ok():
            self.submit("sample", True)

    def choose_example(self, index):
        sql = self.examples.itemData(index)
        self.examples.setCurrentIndex(0)
        if sql and not self.busy and self.draft_ok():
            self.editor.setPlainText(sql)
            self.editor.setFocus()

    def open_path(self, path, create=False):
        if not self.busy and self.draft_ok() and self.discard_ok():
            self.submit("open", path, create, True)

    def disconnect(self):
        if self.snap["path"] and not self.busy and self.discard_ok():
            self.submit("close", True)

    def migrate(self):
        if self.busy:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Migrate to a new v3 file · original is preserved",
            "",
            "MiniDB (*.mdb)",
        )
        if path:
            self.submit("migrate", path)

    def transaction_action(self, op):
        if op == "Rollback" and not self.confirm(
            "Roll back transaction", "Discard all changes since BEGIN?"
        ):
            return
        self.submit("sql", op.upper())

    def run_sql(self, selected=False, explain=False, trace=False):
        if (
            self.busy
            or not self.snap["path"]
            or self.snap["state"] in ("reopen required", "rollback-only")
        ):
            return
        if self.tabs.currentIndex() != 0:
            self.tabs.setCurrentIndex(0)
        if self.map_open and self.sql_split.isHidden():
            self.set_map(False)
            self.editor.setFocus()
            self.last.setText("Review the SQL before running it.")
            return
        source = (
            self.editor.textCursor().selectedText().replace("\u2029", "\n")
            if selected
            else self.editor.toPlainText()
        )
        if not source.strip():
            return
        if explain:
            source = "EXPLAIN " + source
        try:
            ast, _ = parse(source)
        except DatabaseError:
            ast = None  # Let the engine apply its rollback-only semantics.
        if (
            isinstance(ast, (Delete, DropIndex, Update))
            or getattr(ast, "command", "") == "ROLLBACK"
        ) and not self.confirm(
            "Confirm statement",
            "Execute this statement on the active database?\n\n" + source[:300],
        ):
            return
        self.submit("sql", source, trace)

    def safe_destination(self, path):
        if not path:
            return False
        if self.snap.get("example"):
            try:
                temporary = Path(self.snap["path"]).parent.resolve()
                if Path(path).resolve().is_relative_to(temporary):
                    self.error("Choose a location outside the temporary stock example.")
                    return False
            except (OSError, RuntimeError) as exc:
                self.error(str(exc))
                return False
        return True

    def save_sql(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save SQL to a new file", "", "SQL (*.sql)"
        )
        if not self.safe_destination(path):
            return False
        try:
            write_new(path, lambda f: f.write(self.editor.toPlainText()))
        except OSError as exc:
            self.error(str(exc))
            return False
        self.editor.document().setModified(False)
        return True

    def clear_editor(self):
        if not self.editor.toPlainText() or self.confirm(
            "Clear editor", "Clear the SQL text?"
        ):
            self.editor.clear()

    def export_dialog(self):
        hidden = [
            c
            for i, c in enumerate(self.results.dataset.columns)
            if self.results.isColumnHidden(i)
        ]
        if hidden and not self.confirm(
            "Export hidden columns",
            "Include hidden columns in the export? " + ", ".join(hidden),
        ):
            return
        path, kind = QFileDialog.getSaveFileName(
            self,
            "Export complete SQL result to a new file",
            "",
            "CSV (*.csv);;JSON (*.json)",
        )
        if self.safe_destination(path):
            self.submit(
                "export",
                path,
                self.results.dataset.columns,
                self.results.dataset.rows,
                kind.split()[0],
            )

    def index_dialog(self):
        tables = self.snap["tables"]
        table, ok = QInputDialog.getItem(
            self, "Create index", "Table", list(tables), editable=False
        )
        if not ok:
            return
        col, ok = QInputDialog.getItem(
            self,
            "Create index",
            "Column",
            [c for c, _ in tables[table]],
            editable=False,
        )
        if not ok:
            return
        name, ok = QInputDialog.getText(
            self, "Create index", "Index name", text=f"idx_{table}_{col}"
        )
        if ok:
            from minidb.schema import validate_name

            try:
                validate_name(name)
            except DatabaseError as exc:
                self.error(str(exc))
                return
            self.submit("sql", f"CREATE INDEX {name} ON {table}({col})")

    def drop_index(self):
        names = [i[0] for i in self.snap["indexes"]]
        name, ok = QInputDialog.getItem(
            self, "Drop index", "Index", names, editable=False
        )
        if ok and self.confirm("Drop index", f"Drop index {name}?"):
            self.submit("sql", f"DROP INDEX {name}")

    def browse(self, advance=False):
        if self.current_table:
            self.submit("browse", self.current_table, advance)

    def refresh(self):
        if not self.snap["path"] or self.busy:
            return
        if self.tabs.currentIndex() == 1 and self.current_table:
            self.browse()
        else:
            self.submit("refresh")

    def find(self):
        if self.stack.currentIndex() == 0:
            self.last.setText("Open a database to search the workspace.")
            return
        text, ok = QInputDialog.getText(self, "Find", "Search active view")
        if not ok or not text:
            return
        view = [
            self.editor,
            self.data,
            self.schema,
            self.index_grid,
            self.plan,
            self.health,
            self.trace_grid,
            self.pages.items,
        ][self.tabs.currentIndex()]
        if view is self.pages.items:
            for i in range(view.topLevelItemCount()):
                item = view.topLevelItem(i)
                if any(text.casefold() in item.text(c).casefold() for c in range(3)):
                    view.setCurrentItem(item)
                    return
            self.last.setText("No match in this view")
            return
        if isinstance(view, Grid):
            for row, items in enumerate(view.dataset.rows):
                for col, value in enumerate(items.values()):
                    if text.casefold() in str(value).casefold():
                        view.setCurrentIndex(view.dataset.index(row, col))
                        return
        else:
            if view.find(text):
                return
            cursor = view.textCursor()
            cursor.movePosition(cursor.MoveOperation.Start)
            view.setTextCursor(cursor)
            if view.find(text):
                return
        self.last.setText("No match in this view")

    def filter_tree(self, text):
        def visit(item):
            children = [visit(item.child(i)) for i in range(item.childCount())]
            visible = text.casefold() in item.text(0).casefold() or any(children)
            item.setHidden(not visible)
            if text and any(children):
                item.setExpanded(True)
            return visible

        for i in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(i))

    def populate(self):
        expanded = set()

        def collect(node):
            if node.isExpanded():
                expanded.add(node.data(0, Qt.ItemDataRole.UserRole))
            for i in range(node.childCount()):
                collect(node.child(i))

        for i in range(self.tree.topLevelItemCount()):
            collect(self.tree.topLevelItem(i))
        self.tree.clear()

        def add(parent, title, kind, *args, expand=False):
            item = QTreeWidgetItem(parent, [title])
            key = (kind, *args)
            item.setData(0, Qt.ItemDataRole.UserRole, key)
            item.setExpanded(expand or key in expanded)
            item.setToolTip(0, title)
            return item

        path = self.snap["path"]
        if path:
            root = add(self.tree, Path(path).name, "root", expand=True)
            group = add(root, "Tables", "tables", expand=True)
            for table, cols in self.snap["tables"].items():
                n = add(
                    group, table, "table", table, expand=len(self.snap["tables"]) == 1
                )
                for c, k in cols:
                    add(n, f"{c}   ·   {k}", "column", table, c, k)
            idx = add(root, "Indexes", "indexes", expand=True)
            for name, table, col, root_page in self.snap["indexes"]:
                add(idx, name, "index", name, table, col, root_page)
        recent = self.settings.values["recent"]
        self.recents.clear()
        self.recents.setEnabled(bool(recent))
        group = add(self.tree, "Recent databases", "recent", expand=not path)
        for p in recent:
            item = add(group, Path(p).name, "file", p)
            item.setToolTip(0, p)
            self.recents.addAction(Path(p).name, lambda p=p: self.open_path(p))
        self.filter_tree(self.filter.text())

    def navigate(self, item, *_):
        if self.busy:
            return
        kind, *args = item.data(0, Qt.ItemDataRole.UserRole)
        if kind == "file":
            if args[0] != self.snap["path"]:
                self.open_path(args[0])
        elif kind in ("indexes", "index"):
            self.tabs.setCurrentIndex(3)
            if kind == "index":
                self.visit(args[3])
        elif kind in ("table", "column"):
            if self.current_table != args[0]:
                self.current_table = args[0]
                self.clear_data()
            self.schema_view()
            self.tabs.setCurrentIndex(1 if kind == "table" else 2)
            if kind == "table":
                self.browse()
            else:
                self.inspect(f"{args[1]}\n\nType   {args[2]}\nTable   {args[0]}")

    def schema_view(self):
        cols = self.snap["tables"].get(self.current_table, [])
        self.schema.replace(
            "schema", ["Column", "Type"], [{"Column": n, "Type": k} for n, k in cols]
        )

    def clear_data(self):
        self.has_more = False
        self.data.replace("", [], [])
        self.table_title.setText(self.current_table or "Select a table")
        self.page_info.setText(
            "Refresh to read this table."
            if self.current_table
            else "Choose a table in the explorer."
        )
        self.inspect("")

    def clear_query(self, message="Run a statement to see its result."):
        self.executed = ""
        self.results_title.setText("Results")
        self.results.replace("", [], [])
        self.result_info.setText(message)
        self.result_info.setToolTip("")
        self.plan.setPlainText("Run SELECT or Explain to inspect a plan.")
        self.clear_trace()
        self.inspect("")

    def clear_trace(self):
        self.measurement = None
        self.trace_details = None
        self.map_view.clear()
        self.trace_panel.reset()
        if self.map_open:
            self.set_map(False)
        self.map_btn.hide()
        self.map_action.setEnabled(False)
        self.trace_grid.replace("", [], [])
        self.trace_info.setText("Use Run with trace on a SELECT.")
        self.trace_link.hide()

    def editor_changed(self):
        self.editor_epoch += 1
        if self.executed:
            self.mark_previous()

    def mark_previous(self):
        self.plan.setPlainText("SQL changed. Run the statement to see its plan.")
        self.clear_trace()
        self.result_info.setText(
            "Previous result · " + " ".join(self.executed.split())[:55]
        )
        self.result_info.setToolTip(self.executed)
        self.executed = ""
        self.inspect("")
        self.controls()

    def show_query(self, payload, elapsed):
        self.results.replace(
            "results", payload["columns"], [dict(r) for r in payload["rows"]]
        )
        if payload["columns"]:
            self.results_title.setText(f"Results   {len(payload['rows'])}")
        self.result_info.setText(f"{payload['message']}   ·   {elapsed:.1f} ms")
        plan = payload["plan_info"]
        if not plan:
            return
        self.executed = payload["plan_sql"]
        self.result_info.setToolTip(self.executed)
        if self.start_editor != self.editor_epoch:
            self.mark_previous()
            return
        self.plan.setHtml(
            f"<h2>{escape(heading(plan))}</h2><p>{escape(plan_explanation(plan))}</p>"
            f"<pre>{escape(describe(plan))}</pre><h3>Inspected statement</h3>"
            f"<pre>{escape(self.executed)}</pre>"
        )
        if payload["plan"] and self.start_view == self.view_epoch:
            self.tabs.setCurrentIndex(4)
        trace = payload["trace"]
        if trace is not None:
            self.measurement = trace
            self.trace_details = (plan, payload["map_pages"], trace)
            self.trace_panel.load(*self.trace_details)

            self.trace_info.setText(
                f"{heading(plan)}\n{count_text(trace.reads, 'logical read')} · {count_text(trace.node_visits, 'node visit')} · "
                f"{count_text(trace.rows_decoded, 'row')} decoded · {trace.rows_returned:,} returned\n"
                f"{count_text(len(trace.events), 'read')} shown · {trace.omitted:,} omitted"
            )
            self.trace_grid.replace(
                "trace",
                ["Read", "Page", "Kind", "Source"],
                [
                    {
                        "Read": e.sequence,
                        "Page": e.page_id,
                        "Kind": e.kind,
                        "Source": e.source,
                    }
                    for e in trace.events
                ],
            )
            self.trace_link.setText(f"Trace · {count_text(trace.reads, 'read')}")
            self.trace_link.setAccessibleName(self.trace_link.text())
            self.trace_link.show()

    def event_page(self, index):
        if index.isValid():
            self.visit(self.trace_grid.dataset.rows[index.row()]["Page"])
        else:
            self.last.setText("Select a logical read first.")

    def index_page(self, index):
        if index.isValid():
            self.visit(self.index_grid.dataset.rows[index.row()]["Root page"])
        else:
            self.last.setText("Select an index first.")

    def selection_changed(self, *_):
        self.view_epoch += 1
        self.pending = None
        self.inspect("")

    def visit(self, page_id):
        self.navigate_storage("page", page_id)

    def read_record(self, table, page_id, slot):
        self.navigate_storage("record", table, page_id, slot)

    def navigate_storage(self, name, *args):
        if self.closing or self.snap["state"] not in ("idle", "active"):
            return
        if self.busy and self.active.name not in ("page", "record"):
            return
        self.tabs.setCurrentIndex(7)
        self.pages.items.setFocus()
        self.selection_changed()
        if name == "page":
            self.pages.start_read(args[0])
        if self.busy:
            self.pending = (name, args)
        else:
            self.submit(name, *args)

    @Slot(object)
    def finished(self, reply):
        command = self.active
        if (
            command is None
            or reply.serial != command.serial
            or reply.origin != self.version
            or reply.name != command.name
        ):
            return
        self.busy = False
        self.active = None
        if not self.exit_confirmed:
            self.editor.setReadOnly(False)
        old = self.snap
        self.snap = reply.snapshot
        name, payload = reply.name, reply.data
        path = self.snap["path"]
        connection_changed = self.version.session != reply.version.session
        changed = self.version != reply.version
        self.version = reply.version
        outdated = self.start_view != self.view_epoch
        if changed:
            self.pending = None
            if (
                name == "export"
                and not connection_changed
                and self.snap["state"] in ("idle", "active")
            ):
                # The filesystem rejected the destination. Keep the result for retry.
                self.clear_trace()
                self.plan.clear()
            else:
                self.clear_query()
            self.pages.reset()
            self.pages.set_indexes(self.snap["indexes"])
            self.clear_data()
        if connection_changed:
            self.current_table = ""
            self.clear_data()
            if path:
                if not self.snap.get("example"):
                    self.settings.values["recent"] = [
                        path,
                        *[p for p in self.settings.values["recent"] if p != path],
                    ][:8]
                if name in ("open", "migrate", "sample") and not reply.error:
                    self.tabs.setCurrentIndex(5 if self.snap.get("format") == 1 else 0)
                    if name == "sample":
                        self.editor.setPlainText(STOCK_LOOKUP)
                    elif name == "open":
                        self.editor.clear()
            self.persist()
        self.stack.setCurrentIndex(int(bool(path)))
        if self.current_table not in self.snap["tables"]:
            self.current_table = ""
        message = ""
        if reply.error:
            self.error(reply.error)
            message = "Operation failed"
            if name == "sql":
                self.result_info.setText("Statement failed. See the error below.")
        elif name == "sql":
            message = payload["message"]
            self.show_query(payload, reply.ms)
        elif name == "page":
            message = "Page read"
            if not outdated:
                self.pages.show_page(payload)
            elif self.pending is None:
                self.pages.cancel_read()
        elif name == "record":
            message = "Record read"
            if not outdated:
                text = "\n\n".join(f"{k}\n{v}" for k, v in payload.items())
                self.inspect(text)
        elif name == "browse":
            self.data.replace(
                "table/" + payload["table"],
                payload["columns"],
                [dict(r) for r in payload["rows"]],
            )
            self.has_more = payload["more"]
            n = len(payload["rows"])
            self.table_title.setText(payload["table"])
            self.page_info.setText(
                f"Rows {payload['offset'] + 1}–{payload['offset'] + n}"
                if n
                else (
                    "End of table"
                    if payload["offset"]
                    else "This table has no records."
                )
            )
            message = "Table loaded"
        else:
            message = payload or ("Closed database" if name == "close" else "Complete")
        self.last.setText(
            "Query complete"
            if name == "sql" and not reply.error and payload["plan_info"]
            else f"{message}   ·   {reply.ms:.1f} ms"
        )
        if path:
            health = [
                ("Database", Path(path).name),
                ("Format", self.snap.get("format")),
                ("Current transaction", self.snap["state"]),
                ("Checkpoint generation", self.snap.get("checkpoint")),
                ("Database bytes", self.snap.get("database_bytes")),
                ("WAL bytes", self.snap.get("wal_bytes")),
                ("Committed WAL replay on last open", self.snap.get("recovered")),
                ("Last integrity check", self.snap.get("integrity")),
            ]
            self.health.setHtml(
                '<table cellspacing="8" cellpadding="3">'
                + "".join(
                    f"<tr><td>{escape(k)}</td><td><b>{escape(str(v)) if v is not None else 'Unavailable'}</b></td></tr>"
                    for k, v in health
                )
                + "</table>"
            )
            if self.snap.get("format") == 1:
                self.health.append(
                    "Legacy v1 opens read-only. Migrate to a new v3 destination to edit."
                )
        if (
            connection_changed
            or old["tables"] != self.snap["tables"]
            or old["indexes"] != self.snap["indexes"]
            or name == "refresh"
        ):
            self.populate()
            self.schema_view()
            keys = ["Name", "Table", "Column", "Root page"]
            self.index_grid.replace(
                "indexes", keys, [dict(zip(keys, i)) for i in self.snap["indexes"]]
            )
        if not path:
            self.health.clear()
        self.controls()
        if name == "record" and not outdated and not reply.error:
            self.side.show()
        if self.pending and not self.closing:
            next_name, next_args = self.pending
            self.pending = None
            self.submit(next_name, *next_args)
        if self.closing:
            if self.exit_confirmed and name == "close" and not reply.error:
                self.thread.stop()
            elif self.exit_confirmed and name == "close":
                self.closing = False
                self.exit_confirmed = False
                self.editor.setReadOnly(False)
            else:
                self.closing = False
                QTimer.singleShot(0, self.close)

    def closeEvent(self, event):
        if self.stopped:
            event.accept()
            return
        event.ignore()
        if self.closing:
            return
        if self.busy:
            self.closing = True
            self.last.setText("Waiting for current operation before closing…")
            return
        if self.editor.document().isModified():
            choice = QMessageBox.question(
                self,
                "Unsaved SQL",
                "Save the SQL editor text before closing?",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if (
                choice == QMessageBox.StandardButton.Cancel
                or choice == QMessageBox.StandardButton.Save
                and not self.save_sql()
            ):
                return
        if not self.discard_ok():
            return
        self.persist()
        self.closing = True
        self.exit_confirmed = True
        self.editor.setReadOnly(True)
        self.submit("close", True)

    @Slot()
    def thread_stopped(self):
        self.stopped = True
        self.close()
