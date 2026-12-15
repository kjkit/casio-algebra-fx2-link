"""PyQt6 graphical user interface for afx20 (Casio Algebra FX 2.0 / 2.0 PLUS)."""

from __future__ import annotations

import struct
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QSettings, Qt
from PyQt6.QtGui import QColor, QDragEnterEvent, QDropEvent
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from afx20 import __version__
from afx20.bcd import (
    decode_cas100_list,
    decode_cas100_matrix,
    encode_cas100_list,
    encode_cas100_matrix,
    normalize_cas100_data_name,
)
from afx20.flash import (
    DRIVE_TO_SEGMENT,
    FLASH_DRIVE_LETTERS,
    FLASH_DRIVE_SIZE,
    FlashInfo,
    FlashManager,
    add_or_replace_inf1_drive_entry,
    inspect_addin_file,
    parse_inf1_slots,
    prepare_addin_payload,
    remove_inf1_drive_entry,
)
from afx20.inf1 import move_inf1_drive_entry
from afx20.formats import (
    DATA_PREFIX,
    CasioObject,
    read_cat,
    read_csv_list,
    read_csv_matrix,
    read_fxi,
    write_cat,
    write_csv_list,
    write_csv_matrix,
    write_fxi,
)
from afx20.tokens import detokenize_basic, tokenize_basic
from afx20.transport import (
    CAS100_BASIC_EOF,
    CAS100_PROGRAM_PREFIX,
    FRAME_START,
    SEGMENT_FRAME_START,
    Cas100Header,
    SerialConfig,
    SerialTransport,
    SniffEvent,
    format_hexdump,
)
from afx20.gui.i18n import tr, tr_drive_name, tr_drive_status, translate_backend_msg
from afx20.gui.icons import action_icon, app_icon, tab_icon
from afx20.gui.widgets import (
    DARK_STYLESHEET,
    BasicHighlighter,
    FlashMemoryBar,
    SerialWorker,
    format_duration,
)


class MainWindow(QMainWindow):
    """Main application window for afx20 GUI."""

    def __init__(self, lang: str | None = None) -> None:
        super().__init__()
        self._settings = QSettings("afx20", "CasioAFX20Link")
        self._lang: str = lang or str(self._settings.value("lang", "en"))
        if self._lang not in ("pl", "en"):
            self._lang = "en"
        self._last_dir: str = str(self._settings.value("last_dir", ""))

        self.resize(1040, 740)
        self.setWindowIcon(app_icon())
        self.setAcceptDrops(True)
        self._worker: SerialWorker | None = None
        self._active_transport: SerialTransport | None = None
        self._last_model_info: Any = None
        self._last_steps: list[str] = []
        self._active_log_target: str = "transfer"
        self._last_inf1: bytes = b""
        self._op_start_time: float | None = None
        self._phase_start_time: float | None = None
        self._phase_last_cur: int = 0
        self._phase_last_tot: int = 0

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        root.addWidget(self._build_connection_bar())

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_transfer_tab(), tab_icon("transfer"), tr(self._lang, "tab_transfer"))
        self.tabs.addTab(self._build_basic_tab(), tab_icon("basic"), tr(self._lang, "tab_basic"))
        self.tabs.addTab(self._build_data_tab(), tab_icon("data"), tr(self._lang, "tab_data"))
        self.tabs.addTab(self._build_flash_tab(), tab_icon("flash"), tr(self._lang, "tab_flash"))
        self.tabs.addTab(self._build_sniff_tab(), tab_icon("sniff"), tr(self._lang, "tab_sniff"))
        root.addWidget(self.tabs)

        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)

        self.refresh_ports()
        saved_port = str(self._settings.value("last_port", ""))
        if saved_port:
            idx = self.port_combo.findData(saved_port)
            if idx >= 0:
                self.port_combo.setCurrentIndex(idx)
        self.apply_language(self._lang)

    def _build_connection_bar(self) -> QFrame:
        self.conn_box = QFrame()
        self.conn_box.setObjectName("topBar")
        outer = QVBoxLayout(self.conn_box)
        outer.setContentsMargins(8, 6, 8, 6)
        outer.setSpacing(4)

        main_row = QHBoxLayout()
        self.port_label = QLabel(tr(self._lang, "port_label"))
        main_row.addWidget(self.port_label)
        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(260)
        self.port_combo.currentIndexChanged.connect(self._on_port_changed)
        main_row.addWidget(self.port_combo)

        self.refresh_btn = QPushButton(tr(self._lang, "refresh_btn"))
        self.refresh_btn.clicked.connect(self.refresh_ports)
        main_row.addWidget(self.refresh_btn)

        self.uart_summary_label = QLabel("38400 8N2 | DTR=1 RTS=0")
        self.uart_summary_label.setStyleSheet(
            "color: #9aa0a6; background-color: #141517; border: 1px solid #393b40; "
            "border-radius: 4px; padding: 4px 8px; font-size: 9pt;"
        )
        main_row.addWidget(self.uart_summary_label)

        self.uart_adv_btn = QPushButton(tr(self._lang, "uart_btn"))
        self.uart_adv_btn.setProperty("role", "subtle")
        self.uart_adv_btn.setCheckable(True)
        self.uart_adv_btn.setChecked(False)
        self.uart_adv_btn.clicked.connect(lambda on: self.uart_adv_widget.setVisible(on))
        main_row.addWidget(self.uart_adv_btn)

        main_row.addStretch()

        self.lang_label = QLabel(tr(self._lang, "lang_label"))
        main_row.addWidget(self.lang_label)
        self.lang_combo = QComboBox()
        self.lang_combo.addItem("EN", userData="en")
        self.lang_combo.addItem("PL", userData="pl")
        lang_idx = self.lang_combo.findData(self._lang)
        self.lang_combo.setCurrentIndex(lang_idx if lang_idx >= 0 else 0)
        self.lang_combo.currentIndexChanged.connect(
            lambda: self.apply_language(self.lang_combo.currentData() or "en")
        )
        main_row.addWidget(self.lang_combo)

        self.cancel_btn = QPushButton(tr(self._lang, "cancel_btn"))
        self.cancel_btn.setProperty("role", "danger")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel_worker)
        main_row.addWidget(self.cancel_btn)
        outer.addLayout(main_row)

        self.uart_adv_widget = QWidget()
        adv_row = QHBoxLayout(self.uart_adv_widget)
        adv_row.setContentsMargins(0, 2, 0, 0)

        self.baud_label = QLabel(tr(self._lang, "baud_label"))
        adv_row.addWidget(self.baud_label)
        self.baud_combo = QComboBox()
        self.baud_combo.addItems(["9600", "38400", "115200"])
        self.baud_combo.setCurrentText("38400")
        self.baud_combo.currentTextChanged.connect(self._update_uart_summary)
        adv_row.addWidget(self.baud_combo)

        self.stop_label = QLabel(tr(self._lang, "stop_label"))
        adv_row.addWidget(self.stop_label)
        self.stopbits_combo = QComboBox()
        self.stopbits_combo.addItems(["1", "2"])
        self.stopbits_combo.setCurrentText("2")
        self.stopbits_combo.currentTextChanged.connect(self._update_uart_summary)
        adv_row.addWidget(self.stopbits_combo)

        self.parity_label = QLabel(tr(self._lang, "parity_label"))
        adv_row.addWidget(self.parity_label)
        self.parity_combo = QComboBox()
        self.parity_combo.addItems(["N", "E", "O"])
        self.parity_combo.setCurrentText("N")
        self.parity_combo.currentTextChanged.connect(self._update_uart_summary)
        adv_row.addWidget(self.parity_combo)

        self.dtr_check = QCheckBox("DTR")
        self.dtr_check.setChecked(True)
        self.dtr_check.toggled.connect(self._update_uart_summary)
        adv_row.addWidget(self.dtr_check)

        self.rts_check = QCheckBox("RTS")
        self.rts_check.setChecked(False)
        self.rts_check.toggled.connect(self._update_uart_summary)
        adv_row.addWidget(self.rts_check)
        adv_row.addStretch()

        self.uart_adv_widget.setVisible(False)
        outer.addWidget(self.uart_adv_widget)
        return self.conn_box

    def _build_transfer_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        btn_row = QHBoxLayout()
        self.backup_btn = QPushButton(tr(self._lang, "backup_btn"))
        self.backup_btn.setProperty("role", "primary")
        self.backup_btn.clicked.connect(self._on_backup)
        btn_row.addWidget(self.backup_btn)

        self.restore_btn = QPushButton(tr(self._lang, "restore_btn"))
        self.restore_btn.clicked.connect(self._on_restore)
        btn_row.addWidget(self.restore_btn)

        self.clear_transfer_btn = QPushButton(tr(self._lang, "clear_log_btn"))
        self.clear_transfer_btn.clicked.connect(
            lambda: (self.transfer_log.clear(), self.transfer_progress.setValue(0))
        )
        btn_row.addWidget(self.clear_transfer_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        self.transfer_progress = QProgressBar()
        self.transfer_progress.setValue(0)
        layout.addWidget(self.transfer_progress)

        self.transfer_log = QPlainTextEdit()
        self.transfer_log.setReadOnly(True)
        self.transfer_log.setStyleSheet(
            'font-family: "Consolas", "Courier New", monospace; font-size: 9.5pt;'
        )
        layout.addWidget(self.transfer_log)
        return tab

    def _build_basic_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        top = QHBoxLayout()
        self.basic_name_label = QLabel(tr(self._lang, "basic_name_label"))
        top.addWidget(self.basic_name_label)
        self.basic_name_edit = QLineEdit("PROG1")
        self.basic_name_edit.setMaxLength(8)
        self.basic_name_edit.setMaximumWidth(140)
        top.addWidget(self.basic_name_edit)

        self.basic_recv_btn = QPushButton(tr(self._lang, "recv_casio_btn"))
        self.basic_recv_btn.setProperty("role", "primary")
        self.basic_recv_btn.clicked.connect(self._on_recv_basic)
        top.addWidget(self.basic_recv_btn)

        self.basic_send_btn = QPushButton(tr(self._lang, "send_casio_btn"))
        self.basic_send_btn.clicked.connect(self._on_send_basic)
        top.addWidget(self.basic_send_btn)

        self.basic_open_btn = QPushButton(tr(self._lang, "open_txt_btn"))
        self.basic_open_btn.clicked.connect(self._on_open_basic_txt)
        top.addWidget(self.basic_open_btn)

        self.basic_save_btn = QPushButton(tr(self._lang, "save_txt_btn"))
        self.basic_save_btn.clicked.connect(self._on_save_basic_txt)
        top.addWidget(self.basic_save_btn)

        self.clear_basic_btn = QPushButton(tr(self._lang, "clear_btn"))
        self.clear_basic_btn.clicked.connect(lambda: self.basic_editor.clear())
        top.addWidget(self.clear_basic_btn)
        top.addStretch()
        layout.addLayout(top)

        self.basic_editor = QPlainTextEdit()
        self.basic_editor.setStyleSheet(
            'font-family: "Consolas", "Courier New", monospace; font-size: 11pt;'
        )
        self.basic_editor.setPlainText('ClrText\nLocate 1,1,"HELLO AFX2.0"\n')
        self._highlighter = BasicHighlighter(self.basic_editor.document())
        layout.addWidget(self.basic_editor)
        return tab

    def _build_data_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        ctrl = QHBoxLayout()
        self.data_type_label = QLabel(tr(self._lang, "data_type_label"))
        ctrl.addWidget(self.data_type_label)
        self.data_kind_combo = QComboBox()
        self.data_kind_combo.addItems(["List", "Matrix"])
        ctrl.addWidget(self.data_kind_combo)

        self.data_name_label = QLabel(tr(self._lang, "data_name_label"))
        ctrl.addWidget(self.data_name_label)
        self.data_name_edit = QLineEdit("List 1")
        self.data_name_edit.setMaxLength(8)
        self.data_name_edit.setMaximumWidth(100)
        ctrl.addWidget(self.data_name_edit)

        self.rows_label = QLabel(tr(self._lang, "rows_label"))
        ctrl.addWidget(self.rows_label)
        self.rows_spin = QSpinBox()
        self.rows_spin.setRange(1, 255)
        self.rows_spin.setValue(3)
        self.rows_spin.valueChanged.connect(self._resize_table)
        ctrl.addWidget(self.rows_spin)

        self.cols_label = QLabel(tr(self._lang, "cols_label"))
        ctrl.addWidget(self.cols_label)
        self.cols_spin = QSpinBox()
        self.cols_spin.setRange(1, 255)
        self.cols_spin.setValue(1)
        self.cols_spin.valueChanged.connect(self._resize_table)
        ctrl.addWidget(self.cols_spin)

        self.import_csv_btn = QPushButton(tr(self._lang, "import_csv_btn"))
        self.import_csv_btn.clicked.connect(self._on_import_csv)
        ctrl.addWidget(self.import_csv_btn)

        self.export_csv_btn = QPushButton(tr(self._lang, "export_csv_btn"))
        self.export_csv_btn.clicked.connect(self._on_export_csv)
        ctrl.addWidget(self.export_csv_btn)

        self.recv_data_btn = QPushButton(tr(self._lang, "recv_casio_btn"))
        self.recv_data_btn.setProperty("role", "primary")
        self.recv_data_btn.clicked.connect(self._on_recv_data)
        ctrl.addWidget(self.recv_data_btn)

        self.send_data_btn = QPushButton(tr(self._lang, "send_casio_btn"))
        self.send_data_btn.clicked.connect(self._on_send_data)
        ctrl.addWidget(self.send_data_btn)

        self.clear_data_btn = QPushButton(tr(self._lang, "clear_btn"))
        self.clear_data_btn.clicked.connect(self._clear_data_table)
        ctrl.addWidget(self.clear_data_btn)

        layout.addLayout(ctrl)

        self.data_table = QTableWidget(3, 1)
        for r in range(3):
            self.data_table.setItem(r, 0, QTableWidgetItem("0"))
        layout.addWidget(self.data_table)
        return tab

    def _build_flash_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        self.flash_model_label = QLabel(tr(self._lang, "flash_hint_default"))
        self.flash_model_label.setStyleSheet("color: #8ab4f8; font-weight: bold;")
        layout.addWidget(self.flash_model_label)

        btn_row = QHBoxLayout()
        self.flash_probe_btn = QPushButton(tr(self._lang, "scan_drives_btn"))
        self.flash_probe_btn.setProperty("role", "primary")
        self.flash_probe_btn.clicked.connect(self._on_flash_probe)
        btn_row.addWidget(self.flash_probe_btn)

        self.flash_write_btn = QPushButton(tr(self._lang, "install_addin_btn"))
        self.flash_write_btn.setProperty("role", "primary")
        self.flash_write_btn.clicked.connect(self._on_flash_write)
        btn_row.addWidget(self.flash_write_btn)

        self.flash_read_btn = QPushButton(tr(self._lang, "dump_drive_btn"))
        self.flash_read_btn.clicked.connect(self._on_flash_read)
        btn_row.addWidget(self.flash_read_btn)

        self.flash_move_btn = QPushButton(tr(self._lang, "move_drive_btn"))
        self.flash_move_btn.clicked.connect(self._on_flash_move)
        btn_row.addWidget(self.flash_move_btn)

        self.flash_dump_inf1_btn = QPushButton(tr(self._lang, "dump_inf1_btn"))
        self.flash_dump_inf1_btn.clicked.connect(self._on_flash_dump_inf1)
        btn_row.addWidget(self.flash_dump_inf1_btn)

        self.flash_erase_btn = QPushButton(tr(self._lang, "erase_drive_btn"))
        self.flash_erase_btn.setProperty("role", "danger")
        self.flash_erase_btn.clicked.connect(self._on_flash_erase)
        btn_row.addWidget(self.flash_erase_btn)

        self.clear_flash_btn = QPushButton(tr(self._lang, "clear_log_btn"))
        self.clear_flash_btn.clicked.connect(
            lambda: (self.flash_log.clear(), self.flash_progress.setValue(0))
        )
        btn_row.addWidget(self.clear_flash_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        opt_row = QHBoxLayout()
        self.drive_label = QLabel(tr(self._lang, "drive_label"))
        opt_row.addWidget(self.drive_label)
        self.flash_drive_combo = QComboBox()
        for letter in FLASH_DRIVE_LETTERS:
            seg = DRIVE_TO_SEGMENT[letter].decode("ascii")
            self.flash_drive_combo.addItem(f"{letter}: ({seg})", userData=letter)
        opt_row.addWidget(self.flash_drive_combo)

        self.flash_update_menu_check = QCheckBox(tr(self._lang, "update_menu_chk"))
        self.flash_update_menu_check.setChecked(True)
        opt_row.addWidget(self.flash_update_menu_check)

        self.flash_adv_btn = QPushButton(tr(self._lang, "flash_adv_btn"))
        self.flash_adv_btn.setProperty("role", "subtle")
        self.flash_adv_btn.setCheckable(True)
        self.flash_adv_btn.setChecked(False)
        self.flash_adv_btn.clicked.connect(lambda on: self.flash_adv_widget.setVisible(on))
        opt_row.addWidget(self.flash_adv_btn)
        opt_row.addStretch()
        layout.addLayout(opt_row)

        self.flash_adv_widget = QWidget()
        adv_opt = QHBoxLayout(self.flash_adv_widget)
        adv_opt.setContentsMargins(0, 0, 0, 0)

        self.erase_method_label = QLabel(tr(self._lang, "erase_method_label"))
        adv_opt.addWidget(self.erase_method_label)
        self.flash_erase_method_combo = QComboBox()
        self.flash_erase_method_combo.addItem(
            tr(self._lang, "erase_method_fill_ff"), userData="fill_ff"
        )
        adv_opt.addWidget(self.flash_erase_method_combo)

        self.frame_byte_label = QLabel(tr(self._lang, "frame_byte_label"))
        adv_opt.addWidget(self.frame_byte_label)
        self.flash_frame_combo = QComboBox()
        self.flash_frame_combo.addItem("0x3A (Standard)", userData=FRAME_START)
        self.flash_frame_combo.addItem("0x3E (Segment)", userData=SEGMENT_FRAME_START)
        adv_opt.addWidget(self.flash_frame_combo)

        self.flash_pad_check = QCheckBox(tr(self._lang, "pad_drive_chk"))
        adv_opt.addWidget(self.flash_pad_check)

        self.flash_req2_check = QCheckBox(tr(self._lang, "req2_chk"))
        adv_opt.addWidget(self.flash_req2_check)
        adv_opt.addStretch()

        self.flash_adv_widget.setVisible(False)
        layout.addWidget(self.flash_adv_widget)

        self.flash_mem_bar = FlashMemoryBar()
        layout.addWidget(self.flash_mem_bar)

        self.flash_table = QTableWidget(len(FLASH_DRIVE_LETTERS), 5)
        self.flash_table.setAlternatingRowColors(True)
        self.flash_table.verticalHeader().setVisible(False)
        self.flash_table.verticalHeader().setDefaultSectionSize(28)
        self.flash_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.flash_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        header = self.flash_table.horizontalHeader()
        for col in range(5):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        self.flash_table.setColumnWidth(0, 60)
        self.flash_table.setColumnWidth(1, 85)
        self.flash_table.setColumnWidth(2, 140)
        self.flash_table.setColumnWidth(3, 380)
        self.flash_table.setColumnWidth(4, 95)
        for row_idx, letter in enumerate(FLASH_DRIVE_LETTERS):
            seg = DRIVE_TO_SEGMENT[letter].decode("ascii")
            self.flash_table.setItem(row_idx, 0, QTableWidgetItem(f"{letter}:"))
            self.flash_table.setItem(row_idx, 1, QTableWidgetItem(seg))
            st_item = QTableWidgetItem(tr_drive_status(self._lang, "Nieznany"))
            st_item.setData(Qt.ItemDataRole.UserRole, "Nieznany")
            nm_item = QTableWidgetItem("-")
            nm_item.setData(Qt.ItemDataRole.UserRole, "-")
            self.flash_table.setItem(row_idx, 2, st_item)
            self.flash_table.setItem(row_idx, 3, nm_item)
            self.flash_table.setItem(row_idx, 4, QTableWidgetItem("-"))
        self.flash_table.cellClicked.connect(
            lambda r, _c: self.flash_drive_combo.setCurrentIndex(r)
        )
        self.flash_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.flash_table.customContextMenuRequested.connect(self._on_flash_table_context_menu)

        bottom_panel = QWidget()
        bottom_layout = QVBoxLayout(bottom_panel)
        bottom_layout.setContentsMargins(0, 4, 0, 0)

        self.flash_step_label = QLabel(tr(self._lang, "step_idle"))
        self.flash_step_label.setStyleSheet("color: #9aa0a6; font-size: 9pt;")
        bottom_layout.addWidget(self.flash_step_label)

        self.flash_progress = QProgressBar()
        self.flash_progress.setValue(0)
        bottom_layout.addWidget(self.flash_progress)

        self.flash_log = QPlainTextEdit()
        self.flash_log.setReadOnly(True)
        self.flash_log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.flash_log.setStyleSheet(
            'font-family: "Consolas", "Courier New", monospace; font-size: 9.5pt;'
        )
        bottom_layout.addWidget(self.flash_log)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.flash_table)
        splitter.addWidget(bottom_panel)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter)
        return tab

    def _build_sniff_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        top = QHBoxLayout()
        self.sniff_start_btn = QPushButton(tr(self._lang, "sniff_start_btn"))
        self.sniff_start_btn.setProperty("role", "primary")
        self.sniff_start_btn.clicked.connect(self._on_start_sniff)
        top.addWidget(self.sniff_start_btn)

        self.sniff_stop_btn = QPushButton(tr(self._lang, "sniff_stop_btn"))
        self.sniff_stop_btn.setProperty("role", "danger")
        self.sniff_stop_btn.setEnabled(False)
        self.sniff_stop_btn.clicked.connect(self.cancel_worker)
        top.addWidget(self.sniff_stop_btn)

        self.clear_sniff_btn = QPushButton(tr(self._lang, "clear_btn"))
        self.clear_sniff_btn.clicked.connect(lambda: self.sniff_view.clear())
        top.addWidget(self.clear_sniff_btn)

        self.save_sniff_btn = QPushButton(tr(self._lang, "sniff_save_btn"))
        self.save_sniff_btn.clicked.connect(self._on_save_sniff_log)
        top.addWidget(self.save_sniff_btn)
        top.addStretch()
        layout.addLayout(top)

        self.sniff_hint_label = QLabel(tr(self._lang, "sniff_hint"))
        self.sniff_hint_label.setStyleSheet("color: #9aa0a6; font-size: 9pt;")
        layout.addWidget(self.sniff_hint_label)

        self.sniff_view = QPlainTextEdit()
        self.sniff_view.setReadOnly(True)
        self.sniff_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.sniff_view.setStyleSheet(
            'font-family: "Consolas", "Courier New", monospace; font-size: 10pt;'
        )
        layout.addWidget(self.sniff_view)
        return tab

    def refresh_ports(self) -> None:
        self.port_combo.clear()
        prolific_idx = -1
        for idx, p in enumerate(SerialTransport.list_ports()):
            label = f"{p.device} — {p.description}"
            if p.is_prolific:
                label = f"[Prolific PL2303] {label}"
                if prolific_idx == -1:
                    prolific_idx = idx
            self.port_combo.addItem(label, userData=p.device)
        if prolific_idx >= 0:
            self.port_combo.setCurrentIndex(prolific_idx)
        if self.port_combo.count() == 0:
            self.port_combo.addItem(tr(self._lang, "no_com_ports"), userData="")

    def _current_config(self, timeout: float = 5.0) -> SerialConfig:
        port = self.port_combo.currentData()
        if not port:
            raise ValueError(tr(self._lang, "invalid_com_port"))
        baud = int(self.baud_combo.currentText())
        stopbits = int(self.stopbits_combo.currentText())
        parity = self.parity_combo.currentText()
        return SerialConfig(
            port=port,
            baudrate=baud,
            timeout=timeout,
            dtr=self.dtr_check.isChecked(),
            rts=self.rts_check.isChecked(),
            stopbits=stopbits,
            parity=parity,
        )

    def _set_busy(self, busy: bool) -> None:
        self.cancel_btn.setEnabled(busy)
        self.sniff_start_btn.setEnabled(not busy)
        self.sniff_stop_btn.setEnabled(busy)
        self.backup_btn.setEnabled(not busy)
        self.restore_btn.setEnabled(not busy)
        self.basic_recv_btn.setEnabled(not busy)
        self.basic_send_btn.setEnabled(not busy)
        self.flash_probe_btn.setEnabled(not busy)
        self.flash_read_btn.setEnabled(not busy)
        self.flash_write_btn.setEnabled(not busy)
        self.flash_erase_btn.setEnabled(not busy)
        self.flash_move_btn.setEnabled(not busy)
        self.flash_dump_inf1_btn.setEnabled(not busy)

    def _on_port_changed(self) -> None:
        port = self.port_combo.currentData() or ""
        if port:
            self._settings.setValue("last_port", port)
        self._update_uart_summary()

    def _update_uart_summary(self) -> None:
        baud = self.baud_combo.currentText()
        stop = self.stopbits_combo.currentText()
        par = self.parity_combo.currentText()
        dtr = 1 if self.dtr_check.isChecked() else 0
        rts = 1 if self.rts_check.isChecked() else 0
        self.uart_summary_label.setText(f"{baud} 8{par}{stop} | DTR={dtr} RTS={rts}")
        port = self.port_combo.currentData() or "-"
        self.status_bar.showMessage(f"{port} ({baud} 8{par}{stop}) — {tr(self._lang, 'status_ready')}")

    def apply_language(self, lang: str) -> None:
        self._lang = lang if lang in ("pl", "en") else "en"
        self._settings.setValue("lang", self._lang)
        self.setWindowTitle(tr(self._lang, "window_title", version=__version__))
        self.port_label.setText(tr(self._lang, "port_label"))
        self.refresh_btn.setText(tr(self._lang, "refresh_btn"))
        self.uart_adv_btn.setText(tr(self._lang, "uart_btn"))
        self.uart_adv_btn.setToolTip(tr(self._lang, "uart_tip"))
        self.baud_label.setText(tr(self._lang, "baud_label"))
        self.stop_label.setText(tr(self._lang, "stop_label"))
        self.parity_label.setText(tr(self._lang, "parity_label"))
        self.lang_label.setText(tr(self._lang, "lang_label"))
        self.cancel_btn.setText(tr(self._lang, "cancel_btn"))

        self.tabs.setTabText(0, tr(self._lang, "tab_transfer"))
        self.tabs.setTabText(1, tr(self._lang, "tab_basic"))
        self.tabs.setTabText(2, tr(self._lang, "tab_data"))
        self.tabs.setTabText(3, tr(self._lang, "tab_flash"))
        self.tabs.setTabText(4, tr(self._lang, "tab_sniff"))

        self.backup_btn.setText(tr(self._lang, "backup_btn"))
        self.restore_btn.setText(tr(self._lang, "restore_btn"))
        self.clear_transfer_btn.setText(tr(self._lang, "clear_log_btn"))

        self.basic_name_label.setText(tr(self._lang, "basic_name_label"))
        self.basic_recv_btn.setText(tr(self._lang, "recv_casio_btn"))
        self.basic_send_btn.setText(tr(self._lang, "send_casio_btn"))
        self.basic_open_btn.setText(tr(self._lang, "open_txt_btn"))
        self.basic_save_btn.setText(tr(self._lang, "save_txt_btn"))
        self.clear_basic_btn.setText(tr(self._lang, "clear_btn"))

        self.data_type_label.setText(tr(self._lang, "data_type_label"))
        self.data_name_label.setText(tr(self._lang, "data_name_label"))
        self.rows_label.setText(tr(self._lang, "rows_label"))
        self.cols_label.setText(tr(self._lang, "cols_label"))
        self.import_csv_btn.setText(tr(self._lang, "import_csv_btn"))
        self.export_csv_btn.setText(tr(self._lang, "export_csv_btn"))
        self.recv_data_btn.setText(tr(self._lang, "recv_casio_btn"))
        self.send_data_btn.setText(tr(self._lang, "send_casio_btn"))
        self.clear_data_btn.setText(tr(self._lang, "clear_btn"))

        if self.port_combo.count() == 1 and not self.port_combo.itemData(0):
            self.port_combo.setItemText(0, tr(self._lang, "no_com_ports"))
        if hasattr(self, "_last_model_info") and self._last_model_info is not None:
            m = self._last_model_info
            self.flash_model_label.setText(
                tr(
                    self._lang,
                    "flash_model_fmt",
                    model=m.model_id,
                    rom=m.rom_version,
                    baud=m.baudrate,
                    parity=m.parity,
                )
            )
        elif self.flash_model_label.text().startswith(("Kalkulator: nieodczytany", "Calculator: not scanned")):
            self.flash_model_label.setText(tr(self._lang, "flash_hint_default"))
        if self.flash_erase_method_combo.count() > 0:
            self.flash_erase_method_combo.setItemText(0, tr(self._lang, "erase_method_fill_ff"))
        self.flash_probe_btn.setText(tr(self._lang, "scan_drives_btn"))
        self.flash_probe_btn.setToolTip(tr(self._lang, "scan_drives_tip"))
        self.flash_write_btn.setText(tr(self._lang, "install_addin_btn"))
        self.flash_write_btn.setToolTip(tr(self._lang, "install_addin_tip"))
        self.flash_read_btn.setText(tr(self._lang, "dump_drive_btn"))
        self.flash_move_btn.setText(tr(self._lang, "move_drive_btn"))
        self.flash_dump_inf1_btn.setText(tr(self._lang, "dump_inf1_btn"))
        self.flash_erase_btn.setText(tr(self._lang, "erase_drive_btn"))
        self.clear_flash_btn.setText(tr(self._lang, "clear_log_btn"))
        self.drive_label.setText(tr(self._lang, "drive_label"))
        self.flash_update_menu_check.setText(tr(self._lang, "update_menu_chk"))
        self.flash_adv_btn.setText(tr(self._lang, "flash_adv_btn"))
        self.flash_adv_btn.setToolTip(tr(self._lang, "flash_adv_tip"))
        self.erase_method_label.setText(tr(self._lang, "erase_method_label"))
        self.frame_byte_label.setText(tr(self._lang, "frame_byte_label"))
        self.flash_pad_check.setText(tr(self._lang, "pad_drive_chk"))
        self.flash_req2_check.setText(tr(self._lang, "req2_chk"))
        self.flash_table.setHorizontalHeaderLabels([
            tr(self._lang, "col_drive"),
            tr(self._lang, "col_segment"),
            tr(self._lang, "col_status"),
            tr(self._lang, "col_name"),
            tr(self._lang, "col_size"),
        ])
        for r in range(len(FLASH_DRIVE_LETTERS)):
            st_item = self.flash_table.item(r, 2)
            if st_item is not None:
                raw_st = st_item.data(Qt.ItemDataRole.UserRole) or st_item.text()
                st_item.setData(Qt.ItemDataRole.UserRole, raw_st)
                st_item.setText(tr_drive_status(self._lang, raw_st))
            nm_item = self.flash_table.item(r, 3)
            if nm_item is not None:
                raw_nm = nm_item.data(Qt.ItemDataRole.UserRole) or nm_item.text()
                nm_item.setData(Qt.ItemDataRole.UserRole, raw_nm)
                nm_item.setText(tr_drive_name(self._lang, raw_nm))
        self._refresh_flash_mem_bar()
        self.flash_step_label.setText(tr(self._lang, "step_idle"))
        self.flash_progress.setFormat(tr(self._lang, "progress_idle"))
        self.transfer_progress.setFormat(tr(self._lang, "progress_idle"))

        self.sniff_start_btn.setText(tr(self._lang, "sniff_start_btn"))
        self.sniff_stop_btn.setText(tr(self._lang, "sniff_stop_btn"))
        self.clear_sniff_btn.setText(tr(self._lang, "clear_btn"))
        self.save_sniff_btn.setText(tr(self._lang, "sniff_save_btn"))
        self.sniff_hint_label.setText(tr(self._lang, "sniff_hint"))
        self._update_uart_summary()

    def _refresh_flash_mem_bar(self) -> None:
        slots: list[tuple[str, str, str]] = []
        for r in range(len(FLASH_DRIVE_LETTERS)):
            letter = FLASH_DRIVE_LETTERS[r]
            st_item = self.flash_table.item(r, 2)
            nm_item = self.flash_table.item(r, 3)
            st = (st_item.data(Qt.ItemDataRole.UserRole) or st_item.text()) if st_item else ""
            nm = (nm_item.data(Qt.ItemDataRole.UserRole) or nm_item.text()) if nm_item else ""
            slots.append((letter, st, nm))
        self.flash_mem_bar.update_slots(slots, lang=self._lang)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if Path(url.toLocalFile()).suffix.lower() in {".cfx", ".bin", ".exe", ".cdr", ".lec"}:
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            path = Path(url.toLocalFile())
            if path.suffix.lower() in {".cfx", ".bin", ".exe", ".cdr", ".lec"}:
                self.tabs.setCurrentIndex(3)
                self._flash_write_path(path)
                event.acceptProposedAction()
                return

    def _on_flash_table_context_menu(self, pos) -> None:
        row = self.flash_table.rowAt(pos.y())
        if row < 0 or row >= len(FLASH_DRIVE_LETTERS):
            return
        self.flash_drive_combo.setCurrentIndex(row)
        letter = FLASH_DRIVE_LETTERS[row]
        menu = QMenu(self)
        act_install = menu.addAction(action_icon("install"), tr(self._lang, "ctx_install", drive=letter))
        act_dump = menu.addAction(action_icon("dump"), tr(self._lang, "ctx_dump", drive=letter))
        act_move = menu.addAction(action_icon("move"), tr(self._lang, "ctx_move", drive=letter))
        menu.addSeparator()
        act_erase = menu.addAction(action_icon("erase"), tr(self._lang, "ctx_erase", drive=letter))
        chosen = menu.exec(self.flash_table.viewport().mapToGlobal(pos))
        if chosen == act_install:
            self._on_flash_write()
        elif chosen == act_dump:
            self._on_flash_read()
        elif chosen == act_move:
            self._on_flash_move()
        elif chosen == act_erase:
            self._on_flash_erase()

    def _start_worker(
        self,
        fn: Callable[[Callable[[], bool], Callable[[int, int, str], None], Callable[[SniffEvent], None]], Any],
        on_success: Callable[[Any], None],
        log_target: str = "transfer",
    ) -> None:
        if self._worker is not None and self._worker.isRunning():
            QMessageBox.warning(self, tr(self._lang, "busy_title"), tr(self._lang, "busy_msg"))
            return
        self._active_log_target = log_target
        self._set_busy(True)
        self._last_steps.clear()
        now = time.monotonic()
        self._op_start_time = now
        self._phase_start_time = now
        self._phase_last_cur = 0
        self._phase_last_tot = 0
        pbar = self.flash_progress if log_target == "flash" else self.transfer_progress
        pbar.setValue(0)
        pbar.setFormat(tr(self._lang, "progress_idle"))
        self.status_bar.showMessage(tr(self._lang, "status_running"))
        worker = SerialWorker(fn)
        worker.progress.connect(self._on_worker_progress)
        worker.sniff_event.connect(self._append_sniff_event)
        worker.result_ready.connect(lambda res: self._finish_worker_success(res, on_success))
        worker.failed.connect(self._on_worker_failed)
        self._worker = worker
        worker.start()

    def _finish_worker_success(self, res: Any, on_success: Callable[[Any], None]) -> None:
        self._set_busy(False)
        if self._op_start_time is not None:
            elapsed = max(0.0, time.monotonic() - self._op_start_time)
            pbar = self.flash_progress if self._active_log_target == "flash" else self.transfer_progress
            pbar.setFormat(tr(self._lang, "progress_done", elapsed=format_duration(elapsed)))
            self._op_start_time = None
        if self._active_log_target == "flash":
            self.flash_step_label.setText(tr(self._lang, "step_idle"))
        self._update_uart_summary()
        on_success(res)

    def _on_worker_progress(self, cur: int, tot: int, msg: str) -> None:
        pbar = self.flash_progress if self._active_log_target == "flash" else self.transfer_progress
        log_view = self.flash_log if self._active_log_target == "flash" else self.transfer_log
        now = time.monotonic()
        if self._op_start_time is None:
            self._op_start_time = now
        if self._phase_start_time is None or cur < self._phase_last_cur or tot != self._phase_last_tot:
            self._phase_start_time = now
        self._phase_last_cur = cur
        self._phase_last_tot = tot

        total_elapsed = max(0.0, now - self._op_start_time)
        phase_elapsed = max(0.0, now - self._phase_start_time)

        pbar.setMaximum(max(1, tot))
        pbar.setValue(cur)
        if 0 < cur < tot:
            eta = phase_elapsed * (tot - cur) / cur
            pbar.setFormat(
                tr(self._lang, "progress_eta", elapsed=format_duration(total_elapsed), eta=format_duration(eta))
            )
        elif tot > 0 and cur >= tot:
            pbar.setFormat(tr(self._lang, "progress_done", elapsed=format_duration(total_elapsed)))
        else:
            pbar.setFormat(tr(self._lang, "progress_wait", elapsed=format_duration(total_elapsed)))
        if msg:
            msg = translate_backend_msg(self._lang, msg)
            self._last_steps.append(msg)
            log_view.appendPlainText(msg)
            if self._active_log_target == "flash":
                self.flash_step_label.setText(msg.splitlines()[0][:96])

    def _on_worker_failed(self, err: str) -> None:
        was_cancelled = self._worker is not None and self._worker.is_cancelled()
        self._set_busy(False)
        if self._op_start_time is not None:
            elapsed = max(0.0, time.monotonic() - self._op_start_time)
            pbar = self.flash_progress if self._active_log_target == "flash" else self.transfer_progress
            pbar.setFormat(tr(self._lang, "progress_done", elapsed=format_duration(elapsed)))
            self._op_start_time = None
        if self._active_log_target == "flash":
            self.flash_step_label.setText(tr(self._lang, "step_idle"))
        log_view = self.flash_log if self._active_log_target == "flash" else self.transfer_log
        if was_cancelled:
            log_view.appendPlainText(tr(self._lang, "cancelled_log"))
            self.status_bar.showMessage(tr(self._lang, "status_cancelled"))
            return
        log_view.appendPlainText(tr(self._lang, "error_prefix", err=err))
        trace = "\n".join(self._last_steps[-6:])
        details = f"{err}\n\n{tr(self._lang, 'last_steps')}\n{trace}" if trace else err
        QMessageBox.critical(self, tr(self._lang, "comm_error_title"), details)

    @contextmanager
    def _open_transport(self, cfg: SerialConfig):
        tr_dev = SerialTransport(cfg)
        self._active_transport = tr_dev
        try:
            with tr_dev:
                if self._worker is not None and self._worker.is_cancelled():
                    tr_dev.abort()
                yield tr_dev
        finally:
            if self._active_transport is tr_dev:
                self._active_transport = None

    def cancel_worker(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self.cancel_btn.setEnabled(False)
            self.status_bar.showMessage(tr(self._lang, "status_cancelling"))
            tr_dev = self._active_transport
            if tr_dev is not None:
                tr_dev.abort()

    def _append_sniff_event(self, ev: SniffEvent) -> None:
        ts = datetime.fromtimestamp(ev.timestamp).strftime("%H:%M:%S.%f")[:-3]
        chk = ""
        if ev.checksum_ok is True:
            chk = " [CHK: OK]"
        elif ev.checksum_ok is False:
            chk = " [CHK: BAD]"
        self.sniff_view.appendPlainText(f"[{ts}] {ev.direction:<4} {ev.note}{chk}")
        if ev.direction == "INFO":
            self.sniff_view.appendPlainText(
                "OFFS:  00 01 02 03 04 05 06 07 | 08 09 0A 0B 0C 0D 0E 0F  |  0123456789ABCDEF"
            )
            self.sniff_view.appendPlainText("-" * 77)
        dump = format_hexdump(ev.raw_bytes)
        if dump:
            self.sniff_view.appendPlainText(dump)

    def _on_backup(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self, tr(self._lang, "save_backup_title"), "backup.cat", "Casio Backup (*.cat *.fxi)"
        )
        if not path_str:
            return
        out_path = Path(path_str)
        try:
            cfg = self._current_config(timeout=1.0)
        except ValueError as exc:
            QMessageBox.warning(self, tr(self._lang, "port_com_title"), str(exc))
            return

        lang = self._lang
        self.transfer_log.appendPlainText(tr(lang, "waiting_casio", port=cfg.port))

        def task(should_cancel, prog, _sniff):
            with self._open_transport(cfg) as tr_dev:
                received = tr_dev.receive_cas100_objects(
                    should_cancel=should_cancel, on_progress=prog
                )
            if not received:
                raise RuntimeError(tr(lang, "no_object_recv"))
            objs = [CasioObject(header=h, payload=p) for h, p in received]
            if out_path.suffix.lower() == ".fxi":
                write_fxi(objs, out_path)
            else:
                write_cat(objs, out_path)
            summary = ", ".join(f"{o.header.name!r} ({o.header.data_size} B)" for o in objs)
            return tr(lang, "saved_summary_to", summary=summary, path=out_path)

        self._start_worker(task, lambda msg: self.transfer_log.appendPlainText(msg))

    def _on_restore(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self, tr(self._lang, "select_backup_title"), "", "Casio Backup (*.cat *.fxi)"
        )
        if not path_str:
            return
        in_path = Path(path_str)
        try:
            cfg = self._current_config()
            objs = read_fxi(in_path) if in_path.suffix.lower() == ".fxi" else read_cat(in_path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, tr(self._lang, "file_error_title"), str(exc))
            return

        lang = self._lang

        def task(_cancel, prog, _sniff):
            with self._open_transport(cfg) as tr_dev:
                if objs and isinstance(objs[0].header, Cas100Header):
                    prog(0, len(objs), tr(lang, "sending_cas100", count=len(objs)))
                    tr_dev.send_cas100_objects([(o.header, o.payload) for o in objs], on_progress=prog)
                    prog(len(objs), len(objs), tr(lang, "sent_cas100_done"))
                else:
                    for idx, obj in enumerate(objs, start=1):
                        prog(idx - 1, len(objs), tr(lang, "sending_item", name=repr(obj.header.name)))
                        tr_dev.send_object(obj.header, obj.payload)
                        prog(idx, len(objs), tr(lang, "sent_item", name=repr(obj.header.name)))
            return tr(lang, "sent_objects_done", count=len(objs))

        self._start_worker(task, lambda msg: self.transfer_log.appendPlainText(msg))

    def _on_flash_addin(self) -> None:
        self.tabs.setCurrentIndex(3)

    def _update_flash_table_row(self, letter: str, status: str, name: str, size_text: str) -> None:
        if letter not in FLASH_DRIVE_LETTERS:
            return
        idx = FLASH_DRIVE_LETTERS.index(letter)
        st_item = QTableWidgetItem(tr_drive_status(self._lang, status))
        st_item.setData(Qt.ItemDataRole.UserRole, status)
        if status.startswith(("Zajęty (cz.", "Occupied (pt.", "Occupied (part)")):
            st_item.setForeground(QColor("#e5a93c"))
        elif status in ("Zajęty", "Wgrano", "Zgrano", "Przeniesiono", "Occupied", "Flashed", "Dumped", "Moved"):
            st_item.setForeground(QColor("#8ab4f8"))
        elif status.startswith(("Wolny", "Free")):
            st_item.setForeground(QColor("#6aab73"))
        nm_item = QTableWidgetItem(tr_drive_name(self._lang, name))
        nm_item.setData(Qt.ItemDataRole.UserRole, name)
        self.flash_table.setItem(idx, 2, st_item)
        self.flash_table.setItem(idx, 3, nm_item)
        self.flash_table.setItem(idx, 4, QTableWidgetItem(size_text))
        self._refresh_flash_mem_bar()

    def _on_flash_probe(self) -> None:
        try:
            cfg = self._current_config(timeout=2.0)
        except ValueError as exc:
            QMessageBox.warning(self, tr(self._lang, "port_com_title"), str(exc))
            return

        def task(should_cancel, prog, _sniff):
            with self._open_transport(cfg) as tr_dev:
                return FlashManager(tr_dev).probe(on_progress=prog, should_cancel=should_cancel)

        def done(info: FlashInfo) -> None:
            self._last_inf1 = info.raw_inf1
            self._last_model_info = info.model
            self.flash_model_label.setText(
                tr(
                    self._lang,
                    "flash_model_fmt",
                    model=info.model.model_id,
                    rom=info.model.rom_version,
                    baud=info.model.baudrate,
                    parity=info.model.parity,
                )
            )
            for slot in info.slots:
                size_txt = f"{slot.size_bytes // 1024} KB" if slot.size_bytes > 0 else "-"
                self._update_flash_table_row(slot.letter, slot.status, slot.name or "-", size_txt)
            self.flash_log.appendPlainText(
                tr(self._lang, "mdl1_read_log", model=info.model.model_id, rom=info.model.rom_version)
            )

        self._start_worker(task, done, log_target="flash")

    def _on_flash_dump_inf1(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self, tr(self._lang, "save_inf1_title"), "inf1_menu_backup.bin", "Binary (*.bin)"
        )
        if not path_str:
            return
        out_path = Path(path_str)
        try:
            cfg = self._current_config(timeout=2.0)
        except ValueError as exc:
            QMessageBox.warning(self, tr(self._lang, "port_com_title"), str(exc))
            return

        def task(should_cancel, prog, _sniff):
            with self._open_transport(cfg) as tr_dev:
                data = FlashManager(tr_dev).read_inf1(on_progress=prog, should_cancel=should_cancel)
            out_path.write_bytes(data)
            return data

        def done(data: bytes) -> None:
            self._last_inf1 = data
            for idx, slot in enumerate(parse_inf1_slots(data)):
                st_item = QTableWidgetItem(tr_drive_status(self._lang, slot.status))
                st_item.setData(Qt.ItemDataRole.UserRole, slot.status)
                raw_name = slot.name or "-"
                nm_item = QTableWidgetItem(tr_drive_name(self._lang, raw_name))
                nm_item.setData(Qt.ItemDataRole.UserRole, raw_name)
                self.flash_table.setItem(idx, 2, st_item)
                self.flash_table.setItem(idx, 3, nm_item)
            self._refresh_flash_mem_bar()
            self.flash_log.appendPlainText(
                tr(self._lang, "saved_inf1_log", size=len(data), path=out_path)
            )

        self._start_worker(task, done, log_target="flash")

    def _on_flash_read(self) -> None:
        letter = self.flash_drive_combo.currentData() or "L"
        path_str, _ = QFileDialog.getSaveFileName(
            self, tr(self._lang, "dump_drive_title", letter=letter), f"drive_{letter}.bin", "Binary (*.bin)"
        )
        if not path_str:
            return
        out_path = Path(path_str)
        try:
            cfg = self._current_config(timeout=2.0)
        except ValueError as exc:
            QMessageBox.warning(self, tr(self._lang, "port_com_title"), str(exc))
            return
        fstart = self.flash_frame_combo.currentData() or FRAME_START
        use_req2 = self.flash_req2_check.isChecked()
        lang = self._lang

        def task(should_cancel, prog, _sniff):
            with self._open_transport(cfg) as tr_dev:
                data = FlashManager(tr_dev).read_drive(
                    letter,
                    size=FLASH_DRIVE_SIZE,
                    use_req2=use_req2,
                    frame_start=fstart,
                    on_progress=prog,
                    should_cancel=should_cancel,
                )
            out_path.write_bytes(data)
            return tr(lang, "saved_drive_log", size=len(data), letter=letter, path=out_path)

        def done(msg: str) -> None:
            self._update_flash_table_row(letter, "Zgrano", out_path.name, "128 KB")
            self.flash_log.appendPlainText(msg)

        self._start_worker(task, done, log_target="flash")

    def _on_flash_write(self) -> None:
        letter = self.flash_drive_combo.currentData() or "L"
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            tr(self._lang, "select_addin_title", letter=letter),
            self._last_dir,
            "Casio Add-In (*.cfx *.lec *.cdr *.exe *.bin);;All Files (*.*)",
        )
        if not path_str:
            return
        in_path = Path(path_str)
        self._last_dir = str(in_path.parent)
        self._settings.setValue("last_dir", self._last_dir)
        self._flash_write_path(in_path)

    def _flash_write_path(self, in_path: Path) -> None:
        letter = self.flash_drive_combo.currentData() or "L"
        try:
            cfg = self._current_config(timeout=15.0)
            raw = in_path.read_bytes()
            prepared = prepare_addin_payload(raw, in_path.name)
            info = inspect_addin_file(prepared.disk_image, in_path.name)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, tr(self._lang, "file_error_title"), str(exc))
            return

        start_idx = FLASH_DRIVE_LETTERS.index(letter)
        if start_idx + prepared.drive_count > len(FLASH_DRIVE_LETTERS):
            avail = len(FLASH_DRIVE_LETTERS) - start_idx
            QMessageBox.warning(
                self,
                tr(self._lang, "not_enough_drives_title"),
                tr(
                    self._lang,
                    "not_enough_drives_msg",
                    name=in_path.name,
                    req=prepared.drive_count,
                    letter=letter,
                    avail=avail,
                ),
            )
            return

        target_drives = [
            f"{FLASH_DRIVE_LETTERS[start_idx + i]}:"
            for i in range(prepared.drive_count)
        ]
        drives_label = ", ".join(target_drives)
        icon_note = tr(self._lang, "icon_bmp") if prepared.icon_bmp_76 else tr(self._lang, "icon_auto")
        span_warnings: list[str] = []
        for i in range(prepared.drive_count):
            row_idx = start_idx + i
            st_item = self.flash_table.item(row_idx, 2)
            nm_item = self.flash_table.item(row_idx, 3)
            st_raw = (st_item.data(Qt.ItemDataRole.UserRole) or st_item.text()) if st_item else ""
            nm_txt = nm_item.text() if nm_item else ""
            if st_raw.startswith(("Zajęty (cz.", "Occupied (pt.", "Occupied (part)")):
                span_warnings.append(
                    tr(
                        self._lang,
                        "span_overwrite_warn",
                        letter=FLASH_DRIVE_LETTERS[row_idx],
                        name=nm_txt,
                    )
                )
        span_warn_txt = "".join(span_warnings)
        reply = QMessageBox.question(
            self,
            tr(self._lang, "confirm_flash_title"),
            tr(
                self._lang,
                "confirm_flash_msg",
                file=in_path.name,
                fmt=prepared.format_kind,
                exe=prepared.exe_name,
                size=len(prepared.disk_image),
                sectors=info.sector_count,
                icon_note=icon_note,
                drives=drives_label,
                span_warn=span_warn_txt,
            ),
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        fstart = self.flash_frame_combo.currentData() or FRAME_START
        pad_drive = self.flash_pad_check.isChecked()
        update_menu = self.flash_update_menu_check.isChecked()
        cached_inf1 = self._last_inf1 or None

        def task(should_cancel, prog, _sniff):
            with self._open_transport(cfg) as tr_dev:
                sectors = FlashManager(tr_dev).write_drive(
                    letter,
                    prepared.disk_image,
                    frame_start=fstart,
                    pad_to_drive=pad_drive,
                    on_progress=prog,
                    should_cancel=should_cancel,
                    update_menu=update_menu,
                    exe_name=prepared.exe_name,
                    version=prepared.version,
                    current_inf1=cached_inf1,
                    icon_bmp_76=prepared.icon_bmp_76,
                )
            return sectors

        def done(sectors: int) -> None:
            if update_menu and self._last_inf1:
                self._last_inf1 = add_or_replace_inf1_drive_entry(
                    self._last_inf1,
                    letter,
                    prepared.exe_name,
                    version=prepared.version,
                    icon_bmp_76=prepared.icon_bmp_76,
                    drive_count=len(target_drives),
                )
            for idx_d, drv_lbl in enumerate(target_drives):
                drv_chr = drv_lbl.rstrip(":")
                if idx_d == 0:
                    self._update_flash_table_row(
                        drv_chr,
                        "Wgrano",
                        prepared.title or prepared.exe_name,
                        tr(self._lang, "size_sectors", size=len(prepared.disk_image), sectors=sectors),
                    )
                else:
                    self._update_flash_table_row(
                        drv_chr,
                        f"Zajęty (cz. {idx_d + 1})",
                        f"{prepared.exe_name} (cz. {idx_d + 1})",
                        "128 KB",
                    )
            self.flash_log.appendPlainText(
                tr(
                    self._lang,
                    "flashed_log",
                    file=in_path.name,
                    fmt=prepared.format_kind,
                    exe=prepared.exe_name,
                    drives=drives_label,
                    sectors=sectors,
                )
            )

        self._start_worker(task, done, log_target="flash")

    def _on_flash_erase(self) -> None:
        letter = self.flash_drive_combo.currentData() or "L"
        method = self.flash_erase_method_combo.currentData() or "fill_ff"
        start_idx = FLASH_DRIVE_LETTERS.index(letter)
        drive_count = 1
        while start_idx + drive_count < len(FLASH_DRIVE_LETTERS):
            st_item = self.flash_table.item(start_idx + drive_count, 2)
            nm_item = self.flash_table.item(start_idx + drive_count, 3)
            st_raw = (st_item.data(Qt.ItemDataRole.UserRole) or st_item.text()) if st_item else ""
            nm_raw = (nm_item.data(Qt.ItemDataRole.UserRole) or nm_item.text()) if nm_item else ""
            if st_raw.startswith(("Zajęty (cz.", "Occupied (pt.", "Occupied (part)")) and (
                f"(z {letter}:)" in nm_raw or f"(from {letter}:)" in nm_raw or "(cz." in nm_raw or "(pt." in nm_raw
            ):
                drive_count += 1
            else:
                break
        target_drives = [
            f"{FLASH_DRIVE_LETTERS[start_idx + i]}:" for i in range(drive_count)
        ]
        drives_label = ", ".join(target_drives)
        reply = QMessageBox.question(
            self,
            tr(self._lang, "confirm_erase_title"),
            tr(self._lang, "confirm_erase_msg", drives=drives_label, method=method),
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            cfg = self._current_config(timeout=15.0)
        except ValueError as exc:
            QMessageBox.warning(self, tr(self._lang, "port_com_title"), str(exc))
            return
        fstart = self.flash_frame_combo.currentData() or FRAME_START
        update_menu = self.flash_update_menu_check.isChecked()
        cached_inf1 = self._last_inf1 or None
        lang = self._lang

        def task(should_cancel, prog, _sniff):
            with self._open_transport(cfg) as tr_dev:
                FlashManager(tr_dev).erase_drive(
                    letter,
                    method=method,
                    frame_start=fstart,
                    on_progress=prog,
                    should_cancel=should_cancel,
                    update_menu=update_menu,
                    current_inf1=cached_inf1,
                    drive_count=drive_count,
                )
            return tr(lang, "erased_log", drives=drives_label, method=method)

        def done(msg: str) -> None:
            if update_menu and self._last_inf1:
                self._last_inf1 = remove_inf1_drive_entry(
                    self._last_inf1, letter, drive_count=drive_count
                )
            for drv_lbl in target_drives:
                self._update_flash_table_row(drv_lbl.rstrip(":"), "Wolny", "-", "-")
            self.flash_log.appendPlainText(msg)

        self._start_worker(task, done, log_target="flash")

    def _on_flash_move(self) -> None:
        src = self.flash_drive_combo.currentData() or "L"
        choices = [f"{ltr}:" for ltr in FLASH_DRIVE_LETTERS if ltr != src]
        from PyQt6.QtWidgets import QInputDialog

        dst_str, ok = QInputDialog.getItem(
            self,
            tr(self._lang, "move_drive_title"),
            tr(self._lang, "move_drive_prompt", src=src),
            choices,
            0,
            False,
        )
        if not ok or not dst_str:
            return
        dst = dst_str.rstrip(":")
        reply = QMessageBox.question(
            self,
            tr(self._lang, "confirm_move_title"),
            tr(self._lang, "confirm_move_msg", src=src, dst=dst),
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            cfg = self._current_config(timeout=15.0)
        except ValueError as exc:
            QMessageBox.warning(self, tr(self._lang, "port_com_title"), str(exc))
            return

        fstart = self.flash_frame_combo.currentData() or FRAME_START
        update_menu = self.flash_update_menu_check.isChecked()
        cached_inf1 = self._last_inf1 or None
        lang = self._lang

        def task(_cancel, prog, _sniff):
            with self._open_transport(cfg) as tr_dev:
                FlashManager(tr_dev).move_drive(
                    src,
                    dst,
                    on_progress=prog,
                    update_menu=update_menu,
                    current_inf1=cached_inf1,
                    frame_start=fstart,
                )
            return tr(lang, "moved_log", src=src, dst=dst)

        def done(msg: str) -> None:
            if update_menu and self._last_inf1:
                self._last_inf1 = move_inf1_drive_entry(self._last_inf1, src, dst)
            self._update_flash_table_row(src, "Wolny", "-", "0 B")
            self._update_flash_table_row(dst, "Przeniesiono", f"z {src}:", "128 KB")
            self.flash_log.appendPlainText(msg)

        self._start_worker(task, done, log_target="flash")

    def _on_recv_basic(self) -> None:
        try:
            cfg = self._current_config(timeout=1.0)
        except ValueError as exc:
            QMessageBox.warning(self, tr(self._lang, "port_com_title"), str(exc))
            return

        lang = self._lang

        def task(should_cancel, _prog, _sniff):
            with self._open_transport(cfg) as tr_dev:
                objects = tr_dev.receive_cas100_objects(should_cancel=should_cancel)
            if not objects:
                raise RuntimeError(tr(lang, "no_program_recv"))
            hdr, payload = objects[0]
            raw_code = (
                payload[len(CAS100_PROGRAM_PREFIX) :]
                if len(payload) >= len(CAS100_PROGRAM_PREFIX)
                else payload
            )
            return hdr.name, detokenize_basic(raw_code)

        def done(res):
            name, text = res
            self.basic_name_edit.setText(name)
            self.basic_editor.setPlainText(text)

        self._start_worker(task, done)

    def _on_send_basic(self) -> None:
        try:
            cfg = self._current_config(timeout=1.0)
        except ValueError as exc:
            QMessageBox.warning(self, tr(self._lang, "port_com_title"), str(exc))
            return
        prog_name = (self.basic_name_edit.text().strip() or "PROG1")[:8]
        tokenized = tokenize_basic(
            self.basic_editor.toPlainText(),
            append_eof=True,
            eof_byte=CAS100_BASIC_EOF,
        )
        payload = CAS100_PROGRAM_PREFIX + tokenized
        hdr = Cas100Header(data_size=len(payload), item_type=0x01, name=prog_name)
        lang = self._lang

        def task(_cancel, prog, _sniff):
            with self._open_transport(cfg) as tr_dev:
                tr_dev.send_cas100_objects([(hdr, payload)], on_progress=prog)
            return tr(lang, "sent_program", name=repr(prog_name), size=len(payload))

        self._start_worker(
            task, lambda msg: QMessageBox.information(self, tr(self._lang, "success_title"), msg)
        )

    def _on_open_basic_txt(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            tr(self._lang, "open_basic_title"),
            "",
            "Casio BASIC (*.cat *.txt);;Casio CAT (*.cat);;Text (*.txt)",
        )
        if not path_str:
            return
        in_path = Path(path_str)
        if in_path.suffix.lower() == ".cat":
            try:
                objs = read_cat(in_path)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.critical(self, tr(self._lang, "file_error_title"), str(exc))
                return
            if not objs:
                QMessageBox.warning(
                    self, tr(self._lang, "cat_title"), tr(self._lang, "cat_empty_msg")
                )
                return
            obj = objs[0]
            prefix_len = (
                len(CAS100_PROGRAM_PREFIX)
                if isinstance(obj.header, Cas100Header)
                else len(DATA_PREFIX)
            )
            raw_code = obj.payload[prefix_len:] if len(obj.payload) >= prefix_len else obj.payload
            self.basic_name_edit.setText(obj.header.name)
            self.basic_editor.setPlainText(detokenize_basic(raw_code))
        else:
            self.basic_editor.setPlainText(in_path.read_text(encoding="utf-8"))

    def _on_save_basic_txt(self) -> None:
        prog_name = (self.basic_name_edit.text().strip() or "PROGRAM")[:8]
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            tr(self._lang, "save_basic_title"),
            f"{prog_name}.cat",
            "Casio CAT (*.cat);;Text (*.txt)",
        )
        if not path_str:
            return
        out_path = Path(path_str)
        if out_path.suffix.lower() == ".txt":
            out_path.write_text(self.basic_editor.toPlainText(), encoding="utf-8")
        else:
            tokenized = tokenize_basic(
                self.basic_editor.toPlainText(),
                append_eof=True,
                eof_byte=CAS100_BASIC_EOF,
            )
            payload = CAS100_PROGRAM_PREFIX + tokenized
            hdr = Cas100Header(data_size=len(payload), item_type=0x01, name=prog_name)
            write_cat([CasioObject(header=hdr, payload=payload)], out_path)

    def _resize_table(self) -> None:
        self.data_table.setRowCount(self.rows_spin.value())
        self.data_table.setColumnCount(self.cols_spin.value())

    def _clear_data_table(self) -> None:
        for r in range(self.data_table.rowCount()):
            for c in range(self.data_table.columnCount()):
                self.data_table.setItem(r, c, QTableWidgetItem("0"))

    def _table_to_matrix(self) -> list[list[Decimal]]:
        rows: list[list[Decimal]] = []
        for r in range(self.data_table.rowCount()):
            row: list[Decimal] = []
            for c in range(self.data_table.columnCount()):
                item = self.data_table.item(r, c)
                txt = item.text().strip() if item and item.text().strip() else "0"
                row.append(Decimal(txt))
            rows.append(row)
        return rows

    def _matrix_to_table(self, matrix: list[list[Decimal]]) -> None:
        if not matrix:
            return
        self.rows_spin.setValue(len(matrix))
        self.cols_spin.setValue(len(matrix[0]))
        self._resize_table()
        for r, row in enumerate(matrix):
            for c, val in enumerate(row):
                self.data_table.setItem(r, c, QTableWidgetItem(str(val)))

    def _on_import_csv(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self, tr(self._lang, "import_csv_title"), "", "CSV (*.csv)"
        )
        if path_str:
            self._matrix_to_table(read_csv_matrix(Path(path_str)))

    def _on_export_csv(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self, tr(self._lang, "export_csv_title"), "data.csv", "CSV (*.csv)"
        )
        if path_str:
            write_csv_matrix(self._table_to_matrix(), Path(path_str))

    def _on_recv_data(self) -> None:
        try:
            cfg = self._current_config(timeout=1.0)
        except ValueError as exc:
            QMessageBox.warning(self, tr(self._lang, "port_com_title"), str(exc))
            return

        lang = self._lang

        def task(should_cancel, prog, _sniff):
            with self._open_transport(cfg) as tr_dev:
                objects = tr_dev.receive_cas100_objects(
                    should_cancel=should_cancel, on_progress=prog
                )
            if not objects:
                raise RuntimeError(tr(lang, "no_data_recv"))
            hdr, payload = objects[0]
            if hdr.item_type == 0x06:
                return "Matrix", hdr.name, decode_cas100_matrix(payload)
            vals = decode_cas100_list(payload)
            return "List", hdr.name, [[v] for v in vals]

        def done(res):
            kind, name, mat = res
            self.data_kind_combo.setCurrentText(kind)
            self.data_name_edit.setText(name)
            self._matrix_to_table(mat)

        self._start_worker(task, done)

    def _on_send_data(self) -> None:
        try:
            cfg = self._current_config()
            mat = self._table_to_matrix()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, tr(self._lang, "data_title"), str(exc))
            return

        kind = self.data_kind_combo.currentText()
        raw_name = self.data_name_edit.text().strip() or ("1LIST1" if kind == "List" else "MAT_A")
        obj_name = normalize_cas100_data_name(kind, raw_name)
        if kind == "List":
            flat = [cell for row in mat for cell in row]
            payload = encode_cas100_list(flat)
            hdr = Cas100Header(data_size=len(payload), item_type=0x05, name=obj_name)
        else:
            payload = encode_cas100_matrix(mat)
            hdr = Cas100Header(data_size=len(payload), item_type=0x06, name=obj_name)

        lang = self._lang

        def task(_cancel, prog, _sniff):
            with self._open_transport(cfg) as tr_dev:
                tr_dev.send_cas100_objects([(hdr, payload)], on_progress=prog)
            return tr(lang, "sent_data", kind=kind, name=repr(obj_name), size=len(payload))

        self._start_worker(
            task, lambda msg: QMessageBox.information(self, tr(self._lang, "success_title"), msg)
        )

    def _on_start_sniff(self) -> None:
        try:
            cfg = self._current_config(timeout=0.4)
        except ValueError as exc:
            QMessageBox.warning(self, tr(self._lang, "port_com_title"), str(exc))
            return

        lang = self._lang

        def task(should_cancel, _prog, sniff_cb):
            with self._open_transport(cfg) as tr_dev:
                tr_dev.sniff(on_event=sniff_cb, should_cancel=should_cancel)
            return tr(lang, "sniffer_stopped")

        self._start_worker(task, lambda msg: self.sniff_view.appendPlainText(msg))

    def _on_save_sniff_log(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self, tr(self._lang, "save_log_title"), "sniff.log", "Log (*.log *.txt)"
        )
        if path_str:
            Path(path_str).write_text(self.sniff_view.toPlainText(), encoding="utf-8")


def main() -> None:
    app = QApplication(sys.argv)
    app.setWindowIcon(app_icon())
    app.setStyleSheet(DARK_STYLESHEET)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
