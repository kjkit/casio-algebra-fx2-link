"""Reusable PyQt6 widgets, styling, syntax highlighter, memory bar, and worker."""

from __future__ import annotations

import re
from typing import Any, Callable

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat, QTextDocument
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from afx20.gui.i18n import tr, tr_drive_name, tr_drive_status
from afx20.transport import SniffEvent

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #1e1f22;
    color: #e6e8eb;
    font-family: "Segoe UI", sans-serif;
    font-size: 10pt;
}
QFrame#topBar {
    background-color: #25272b;
    border: 1px solid #393b40;
    border-radius: 6px;
}
QGroupBox {
    border: 1px solid #393b40;
    border-radius: 6px;
    margin-top: 10px;
    padding-top: 10px;
    font-weight: bold;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    color: #8ab4f8;
}
QPushButton {
    background-color: #2b2d30;
    border: 1px solid #43454a;
    border-radius: 4px;
    padding: 6px 14px;
}
QPushButton:hover { background-color: #393b40; }
QPushButton:pressed { background-color: #4a4d52; }
QPushButton:disabled { color: #777; background-color: #232427; border-color: #2f3136; }
QPushButton[role="primary"] {
    background-color: #3574f0;
    border: 1px solid #4d88ff;
    color: #ffffff;
    font-weight: bold;
}
QPushButton[role="primary"]:hover { background-color: #4682f5; }
QPushButton[role="primary"]:pressed { background-color: #2b5ec4; }
QPushButton[role="primary"]:disabled { background-color: #243454; color: #7e8da8; border-color: #2d3e61; }
QPushButton[role="danger"] {
    background-color: #9e3636;
    border: 1px solid #c24646;
    color: #ffffff;
}
QPushButton[role="danger"]:hover { background-color: #b84242; }
QPushButton[role="danger"]:pressed { background-color: #822929; }
QPushButton[role="danger"]:disabled { background-color: #3a2424; color: #7a6666; border-color: #452c2c; }
QPushButton[role="subtle"] {
    background-color: #232427;
    border: 1px solid #393b40;
    color: #b0b7c3;
    padding: 5px 10px;
}
QPushButton[role="subtle"]:checked {
    background-color: #2d3a52;
    border-color: #4d88ff;
    color: #8ab4f8;
}
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTableWidget {
    background-color: #141517;
    border: 1px solid #393b40;
    border-radius: 4px;
    padding: 4px;
    color: #e6e8eb;
}
QTableWidget {
    alternate-background-color: #191b1f;
    gridline-color: #2b2d30;
}
QHeaderView::section {
    background-color: #25272b;
    color: #b8c0cc;
    border: 1px solid #393b40;
    padding: 5px 8px;
    font-weight: bold;
}
QSplitter::handle {
    background-color: #2e3035;
    height: 4px;
}
QTabWidget::pane { border: 1px solid #393b40; }
QTabBar::tab {
    background: #2b2d30;
    padding: 8px 16px;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    margin-right: 2px;
}
QTabBar::tab:selected { background: #3c3f44; color: #8ab4f8; font-weight: bold; }
QProgressBar {
    border: 1px solid #393b40;
    border-radius: 4px;
    text-align: center;
    background-color: #141517;
    min-height: 20px;
}
QProgressBar::chunk { background-color: #3574f0; }
QStatusBar {
    background-color: #18191c;
    border-top: 1px solid #2e3035;
    color: #9aa0a6;
    font-size: 9pt;
}
QMenu {
    background-color: #25272b;
    color: #e6e8eb;
    border: 1px solid #43454a;
    border-radius: 6px;
    padding: 4px;
}
QMenu::item {
    padding: 6px 24px 6px 10px;
    border-radius: 4px;
    background-color: transparent;
}
QMenu::item:selected {
    background-color: #3574f0;
    color: #ffffff;
}
QMenu::item:disabled {
    color: #6e737d;
}
QMenu::separator {
    height: 1px;
    background: #393b40;
    margin: 4px 8px;
}
QComboBox QAbstractItemView {
    background-color: #25272b;
    color: #e6e8eb;
    selection-background-color: #3574f0;
    selection-color: #ffffff;
    border: 1px solid #43454a;
}
"""


class BasicHighlighter(QSyntaxHighlighter):
    """Syntax highlighter for Casio BASIC keywords, strings, numbers, and operators."""

    def __init__(self, parent: QTextDocument | None = None) -> None:
        super().__init__(parent)
        self._rules: list[tuple[re.Pattern[str], QTextCharFormat]] = []

        kw_fmt = QTextCharFormat()
        kw_fmt.setForeground(QColor("#cf8e6d"))
        kw_fmt.setFontWeight(QFont.Weight.Bold)
        keywords = (
            r"\b(?:If|Then|Else|IfEnd|For|To|Step|Next|While|WhileEnd|"
            r"Do|LpWhile|Return|Break|Stop|Locate|Send|Receive|ClrText|"
            r"ClrGraph|ClrList|Menu|Getkey|Lbl|Goto|Prog|Mat|List|"
            r"Dim|Fill|And|Or|Not|Abs|Int|Frac|sin|cos|tan|ln|log|Ans|Pi)\b"
        )
        self._rules.append((re.compile(keywords), kw_fmt))

        op_fmt = QTextCharFormat()
        op_fmt.setForeground(QColor("#56b6c2"))
        self._rules.append((re.compile(r"->|=>|<=|!=|>=|[+\-*/^=]"), op_fmt))

        num_fmt = QTextCharFormat()
        num_fmt.setForeground(QColor("#2aacb8"))
        self._rules.append((re.compile(r"\b\d+(?:\.\d+)?\b"), num_fmt))

        str_fmt = QTextCharFormat()
        str_fmt.setForeground(QColor("#6aab73"))
        self._rules.append((re.compile(r'"[^"\n]*"'), str_fmt))

    def highlightBlock(self, text: str | None) -> None:
        if not text:
            return
        for pattern, fmt in self._rules:
            for match in pattern.finditer(text):
                self.setFormat(match.start(), match.end() - match.start(), fmt)


def format_duration(seconds: float) -> str:
    """Format elapsed or remaining seconds as M:SS or H:MM:SS."""
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


class FlashMemoryBar(QWidget):
    """Compact 6-segment (768 KB) visual Flash drive usage bar (L:-Q:)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 2, 0, 2)
        root.setSpacing(4)

        self.summary_label = QLabel(
            tr("en", "mem_bar_summary", used=0, total=768, free=768, free_drives=6)
        )
        self.summary_label.setStyleSheet("color: #9aa0a6; font-size: 9pt;")
        root.addWidget(self.summary_label)

        bar_row = QHBoxLayout()
        bar_row.setSpacing(4)
        self._segments: list[QLabel] = []
        for letter in ("L", "M", "N", "O", "P", "Q"):
            seg = QLabel(f"{letter}:")
            seg.setAlignment(Qt.AlignmentFlag.AlignCenter)
            seg.setFixedHeight(22)
            seg.setStyleSheet(
                "background-color: #2b2d30; border: 1px solid #393b40; "
                "border-radius: 3px; color: #9aa0a6; font-size: 8.5pt;"
            )
            bar_row.addWidget(seg, 1)
            self._segments.append(seg)
        root.addLayout(bar_row)

    def update_slots(
        self, slots: list[tuple[str, str, str]], lang: str = "pl"
    ) -> None:
        """Update segment colors and summary from (letter, status, name) tuples."""
        used_drives = 0
        for idx, seg in enumerate(self._segments):
            if idx >= len(slots):
                continue
            letter, status, name = slots[idx]
            disp_status = tr_drive_status(lang, status)
            disp_name = tr_drive_name(lang, name)
            if status.startswith(("Zajęty (cz.", "Occupied (pt.", "Occupied (part)")):
                used_drives += 1
                bg, border, fg = "#6e5218", "#d99b26", "#ffd479"
                m = re.search(r"(\d+)", status)
                part_num = m.group(1) if m else "2"
                label = f"{letter}: pt.{part_num}" if lang == "en" else f"{letter}: cz.{part_num}"
            elif status in ("Zajęty", "Wgrano", "Occupied", "Flashed"):
                used_drives += 1
                bg, border, fg = "#244785", "#4d88ff", "#dce8ff"
                short_name = disp_name.split(" ", 1)[0][:10] if disp_name and disp_name != "-" else "OK"
                label = f"{letter}: {short_name}"
            else:
                bg, border, fg = "#25272b", "#393b40", "#7c8490"
                label = f"{letter}: —"
            seg.setText(label)
            seg.setToolTip(f"{letter}: — {disp_status} ({disp_name or '-'})")
            seg.setStyleSheet(
                f"background-color: {bg}; border: 1px solid {border}; "
                f"border-radius: 3px; color: {fg}; font-size: 8.5pt; font-weight: bold;"
            )

        used_kb = used_drives * 128
        free_drives = max(0, 6 - used_drives)
        free_kb = free_drives * 128
        self.summary_label.setText(
            tr(
                lang,
                "mem_bar_summary",
                used=used_kb,
                total=768,
                free=free_kb,
                free_drives=free_drives,
            )
        )


class SerialWorker(QThread):
    """Background worker running blocking SerialTransport operations off the UI thread."""

    progress = pyqtSignal(int, int, str)
    log = pyqtSignal(str)
    sniff_event = pyqtSignal(object)
    result_ready = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(
        self,
        fn: Callable[[Callable[[], bool], Callable[[int, int, str], None], Callable[[SniffEvent], None]], Any],
    ) -> None:
        super().__init__()
        self._fn = fn
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled

    def run(self) -> None:
        try:
            res = self._fn(
                self.is_cancelled,
                lambda cur, tot, msg: self.progress.emit(cur, tot, msg),
                lambda ev: self.sniff_event.emit(ev),
            )
            self.result_ready.emit(res)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
