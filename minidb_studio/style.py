"""Studio's native palette, density and original stacked-page mark."""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QIcon,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import QApplication

DARK = (
    "#0d0e10",
    "#141517",
    "#1c1d20",
    "#2c2d30",
    "#f0efec",
    "#abaeb4",
    "#d1d0cb",
    "#2b2c2f",
    "#e6b875",
    "#ffaaa3",
)
LIGHT = (
    "#ffffff",
    "#f5f5f4",
    "#eaeaea",
    "#d4d4d2",
    "#1c1c1b",
    "#5c6066",
    "#27282a",
    "#dedfe2",
    "#87500b",
    "#a72d29",
)
HEIGHT = {"Comfortable": 36, "Standard": 29, "Compact": 24}


def mono():
    return QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)


def mark(size, color):
    px = QPixmap(size, size)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 48, size / 48)
    p.setPen(
        QPen(
            QColor(color),
            2.2,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
    )
    p.setBrush(QColor(color))
    p.drawPolygon(
        QPolygonF([QPointF(4, 15), QPointF(24, 5), QPointF(44, 15), QPointF(24, 25)])
    )
    for y in (23, 31):
        p.drawPolyline(QPolygonF([QPointF(4, y), QPointF(24, y + 10), QPointF(44, y)]))
    p.end()
    return px


def apply(window, prefs):
    system = QApplication.styleHints().colorScheme()
    dark = prefs["theme"] == "Dark" or (
        prefs["theme"] == "System" and system == Qt.ColorScheme.Dark
    )
    bg, panel, raised, line, ink, muted, accent, selected, warn, error = (
        DARK if dark else LIGHT
    )
    font = QFont(QApplication.font())
    font.setPointSize(prefs["font_size"])
    window.setFont(font)
    pal = QPalette()
    for role, col in {
        "Window": bg,
        "WindowText": ink,
        "Base": bg,
        "AlternateBase": panel,
        "Text": ink,
        "Button": raised,
        "ButtonText": ink,
        "Highlight": selected,
        "HighlightedText": ink,
        "ToolTipBase": raised,
        "ToolTipText": ink,
        "PlaceholderText": muted,
        "Link": accent,
    }.items():
        pal.setColor(getattr(QPalette.ColorRole, role), QColor(col))
    QApplication.setPalette(pal)
    window.setStyleSheet(f"""
    QMenuBar,QMenu,QListWidget,QScrollArea {{background:{panel};border:0;}}
    QMenu::item {{padding:7px 18px;}}
    QMenu::item:selected,QMenuBar::item:selected,QListWidget::item:selected {{background:{selected};}}
    QMenu::item:disabled {{color:{muted};}}
    QMenuBar {{padding:1px 8px;}}
    QMenuBar::item {{padding:3px 7px;color:{muted};}}
    QWidget {{color:{ink};}} QMainWindow,QWidget#canvas,QPlainTextEdit,QTableView,QTreeWidget,QTextBrowser {{background:{bg};}}
    QFrame#bar,QWidget#rail,QWidget#tools,QStatusBar,QTabBar::tab,QHeaderView::section,QWidget#box {{background:{panel};}}
    QFrame#bar,QWidget#tools,QHeaderView::section {{border:0;border-bottom:1px solid {line};}}
    QLabel#brand {{font-weight:700;font-size:14pt;}} QLabel#title {{font-weight:bold;font-size:24pt;}}
    QLabel#section {{color:{muted};font-size:9pt;letter-spacing:1px;}} QLabel#muted {{color:{muted};}}
    QLabel#metric {{font-size:17pt;}}
    QLabel#subhead {{font-weight:bold;padding:5px 4px;}}
    QLabel#warning {{color:{warn};}}
    QFrame#divider {{background:{line};}}
    QWidget#rail QTreeWidget,QWidget#rail QTextBrowser {{background:{panel};border:1px solid transparent;}}
    QWidget#rail QTreeWidget:focus,QWidget#rail QTextBrowser:focus,QListWidget:focus {{border:1px solid {accent};}}
    QListWidget::item {{padding:9px 4px;border-bottom:1px solid {line};}}
    QListWidget::item:hover {{background:{selected};}}
    QLabel#accent {{color:{accent};font-weight:bold;}} QLabel#error {{color:{error};}}
    QPushButton,QToolButton,QComboBox,QSpinBox {{background:{raised};border:1px solid {line};border-radius:4px;padding:6px 9px;}}
    QPushButton:hover,QToolButton:hover,QTreeView::item:hover,QTabBar::tab:hover {{background:{selected};}}
    QPushButton#primary {{color:{bg};background:{accent};font-weight:bold;border:1px solid {accent};}}
    QPushButton#nav,QPushButton#link {{text-align:left;background:transparent;padding:7px 9px;border:1px solid transparent;color:{muted};}}
    QPushButton#link {{color:{ink};font-weight:bold;padding-left:0;}}
    QPushButton#nav:checked,QPushButton#nav:hover,QPushButton#link:hover {{background:{selected};color:{ink};}}
    QPushButton#nav:focus,QPushButton#link:focus,QComboBox:focus,QSpinBox:focus,QPushButton#primary:focus {{border:1px solid {warn};}}
    QPushButton#primary:hover {{background:{ink};}}
    QPushButton::menu-indicator {{width:0;}}
    QPushButton:disabled,QToolButton:disabled,QTabBar::tab:disabled {{color:{muted};background:{panel};}}
     QPushButton:focus,QToolButton:focus,QLineEdit:focus,QTreeWidget:focus,QTableView:focus,QPlainTextEdit:focus,QTabBar::tab:focus {{border:1px solid {accent};}}
    QTreeWidget,QTableView,QPlainTextEdit,QTextBrowser {{border:1px solid {line};selection-background-color:{selected};selection-color:{ink};}}
    QTreeView::item {{height:{max(25, QFontMetrics(font).height() + 4)}px;}} QTreeView::item:selected,QTableView::item:selected {{background:{selected};color:{ink};}}
    QTableView::item {{border-bottom:1px solid {line};padding:0 6px;}}
    QTableView::item:selected {{border-bottom:1px solid {accent};}}
    QTableView::item:selected:focus {{border:1px solid {accent};}}
    QHeaderView::section {{color:{muted};padding:7px;text-align:left;}} QTableView {{gridline-color:{line};}}
    QTabWidget::pane {{border:0;}} QTabBar::tab {{padding:8px 10px;color:{muted};border-bottom:2px solid {line};}}
    QTabBar QToolButton {{padding:0px;background:{raised};color:{ink};border-radius:0px;}}
    QTabBar::tab:selected {{color:{accent};border-bottom:2px solid {accent};}}
    QSplitter::handle {{background:{line};}} QLineEdit {{background:{bg};padding:5px;border:1px solid {line};border-radius:4px;}}
    QStatusBar {{padding:3px 12px;border-top:1px solid {line};}}
    QStatusBar::item {{border:0;}}
    QScrollBar:vertical {{width:11px;background:{panel};}}
    QScrollBar:horizontal {{height:11px;background:{panel};}}
    QScrollBar::handle {{background:{muted};border:3px solid {panel};border-radius:5px;min-height:20px;min-width:20px;}}
    QScrollBar::add-line,QScrollBar::sub-line {{width:0;height:0;}}
    QScrollBar::add-page,QScrollBar::sub-page {{background:transparent;}}
    QToolTip {{background:{raised};color:{ink};border:1px solid {line};}}
    """)
    window.setAnimated(not prefs["reduced_motion"])
    return accent, muted, warn


def stack_art(accent):
    """Isometric layers on the empty workspace, drawn at double resolution."""
    px = QPixmap(480, 420)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(2, 2)
    col = QColor(accent)
    col.setAlpha(48)
    p.setPen(col)
    for y in range(0, 210, 10):
        for x in range(0, 240, 10):
            p.drawPoint(x, y)
    for y, alpha in ((139, 110), (103, 170), (67, 255)):
        col.setAlpha(alpha)
        p.setPen(QPen(col, 1.15))
        fill = QColor("#202123" if accent == DARK[6] else "#eaeae9")
        p.setBrush(fill.darker(115))
        p.drawPolygon(
            QPolygonF(
                [
                    QPointF(x, y + v)
                    for x, v in [(12, 0), (228, 0), (228, 15), (120, 69), (12, 15)]
                ]
            )
        )
        p.setBrush(fill)
        p.drawPolygon(
            QPolygonF(
                [
                    QPointF(x, y + v)
                    for x, v in [(12, 0), (120, -54), (228, 0), (120, 54)]
                ]
            )
        )
        p.drawLine(120, y + 54, 120, y + 69)
        p.drawLine(29, y + 15, 41, y + 21)
        p.drawLine(46, y + 24, 50, y + 26)
    col.setAlpha(155)
    p.setPen(col)
    p.drawLine(78, 34, 197, 94)
    p.drawLine(51, 86, 151, 36)
    p.end()
    px.setDevicePixelRatio(2)
    return px


def glyph(index, color):
    px = QPixmap(36, 36)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(2, 2)
    p.setPen(QPen(QColor(color), 1.15))
    if index == 0:
        p.drawLine(2, 4, 7, 9)
        p.drawLine(7, 9, 2, 14)
        p.drawLine(9, 14, 16, 14)
    elif index in (1, 2, 4):
        p.drawRoundedRect(2, 3, 14, 12, 2, 2)
        p.drawLine(2, 7, 16, 7)
        if index == 1:
            p.drawLine(8, 7, 8, 15)
        if index == 2:
            p.drawLine(2, 11, 16, 11)
        if index == 4:
            p.drawLine(5, 11, 11, 11)
    elif index in (3, 6):
        for x, y in [(2, 3), (12, 11), (2, 11)]:
            p.drawRect(x, y, 4, 4)
        p.drawLine(4, 7, 4, 11)
        p.drawLine(4, 9, 14, 9)
        p.drawLine(14, 9, 14, 11)
    elif index == 5:
        p.drawPolyline(
            QPolygonF(
                [
                    QPointF(x, y)
                    for x, y in [(1, 9), (5, 9), (7, 3), (11, 15), (13, 9), (17, 9)]
                ]
            )
        )
    else:
        for y in (5, 9, 13):
            p.drawPolyline(
                QPolygonF([QPointF(2, y), QPointF(9, y + 3), QPointF(16, y)])
            )
        p.drawLine(2, 5, 9, 2)
        p.drawLine(9, 2, 16, 5)
    p.end()
    px.setDevicePixelRatio(2)
    return QIcon(px)
