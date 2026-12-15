"""Contract tests for afx20.gui (specs/06-gui-interface.md)."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from afx20.gui.app import MainWindow, format_duration


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_mainwindow_creates_five_tabs(qapp: QApplication) -> None:
    win = MainWindow(lang="pl")
    assert win.tabs.count() == 5
    titles = [win.tabs.tabText(i) for i in range(5)]
    assert titles == [
        "Transfer i Backup",
        "Edytor BASIC",
        "Dane (Listy i Macierze)",
        "Flash Add-In",
        "Sniffer / Hex",
    ]
    assert win.baud_combo.count() == 3
    assert win.baud_combo.currentText() == "38400"
    assert win.stopbits_combo.count() == 2
    assert win.stopbits_combo.currentText() == "2"
    assert win.parity_combo.count() == 3
    assert win.dtr_check.isChecked() is True
    assert win.rts_check.isChecked() is False
    assert win.flash_table.rowCount() == 6
    assert win.flash_drive_combo.count() == 6
    assert win.flash_erase_method_combo.count() == 1
    assert win.flash_erase_method_combo.currentData() == "fill_ff"
    assert win.flash_frame_combo.count() == 2
    assert win.flash_probe_btn.text() == "Skanuj dyski"
    assert win.flash_dump_inf1_btn.text() == "Zrzut INF1 (Menu)"
    assert win.flash_update_menu_check.isChecked() is True
    assert win.uart_adv_widget.isHidden() is True
    assert win.flash_adv_widget.isHidden() is True
    win.close()


def test_language_switch_pl_en_and_memory_bar(qapp: QApplication) -> None:
    win = MainWindow(lang="pl")
    win.apply_language("en")
    assert [win.tabs.tabText(i) for i in range(5)] == [
        "Transfer & Backup",
        "BASIC Editor",
        "Data (Lists & Matrices)",
        "Flash Add-In",
        "Sniffer / Hex",
    ]
    assert win.flash_probe_btn.text() == "Scan Drives"
    assert win.flash_write_btn.text() == "Install Add-In"

    win.flash_mem_bar.update_slots(
        [
            ("L", "Zajęty", "PHYSIUM.EXE"),
            ("M", "Zajęty", "CAS2.EXE"),
            ("N", "Zajęty (cz. 2)", "CAS2.EXE (z M:)"),
            ("O", "Wolny", "-"),
            ("P", "Wolny", "-"),
            ("Q", "Wolny", "-"),
        ],
        lang="en",
    )
    assert "384 / 768 KB used" in win.flash_mem_bar.summary_label.text()

    win.apply_language("pl")
    assert win.flash_probe_btn.text() == "Skanuj dyski"
    win.close()


def test_progress_bar_shows_elapsed_and_eta(qapp: QApplication) -> None:
    assert format_duration(-5) == "0:00"
    assert format_duration(65) == "1:05"
    assert format_duration(3661) == "1:01:01"

    win = MainWindow(lang="pl")
    win._active_log_target = "flash"
    win._op_start_time = 100.0
    win._phase_start_time = 100.0
    win._on_worker_progress(64, 128, "Wysłano sektor 64/128 (L:)")
    fmt = win.flash_progress.format()
    assert "Upłynęło:" in fmt
    assert "Pozostało: ~" in fmt
    assert win.flash_progress.value() == 64
    win._on_worker_progress(128, 128, "Gotowe")
    assert "Pozostało:" not in win.flash_progress.format()
    win.close()


def test_app_icons_and_qmenu_hover_stylesheet(qapp: QApplication) -> None:
    from pathlib import Path

    from afx20.gui.icons import action_icon
    from afx20.gui.widgets import DARK_STYLESHEET

    win = MainWindow(lang="pl")
    assert not win.windowIcon().isNull()
    for i in range(5):
        assert not win.tabs.tabIcon(i).isNull()
    for kind in ("install", "dump", "move", "erase"):
        assert not action_icon(kind).isNull()

    assert "QMenu::item:selected" in DARK_STYLESHEET
    ico_path = Path(__file__).resolve().parent.parent / "src" / "afx20" / "gui" / "assets" / "afx20.ico"
    assert ico_path.exists()
    assert ico_path.read_bytes()[:4] == b"\x00\x00\x01\x00"
    win.close()


def test_default_language_is_en_and_basic_save_uses_cat(qapp: QApplication) -> None:
    from PyQt6.QtCore import QSettings

    settings = QSettings("afx20", "CasioAFX20Link")
    settings.remove("lang")

    win = MainWindow()
    assert win._lang == "en"
    assert win.tabs.tabText(0) == "Transfer & Backup"
    assert win.basic_save_btn.text() == "Save .cat"
    assert win.basic_open_btn.text() == "Open .cat / .txt"

    win.apply_language("pl")
    assert win.basic_save_btn.text() == "Zapisz .cat"
    assert win.basic_open_btn.text() == "Otwórz .cat / .txt"
    settings.remove("lang")
    win.close()


def test_en_translations_complete_and_dynamic_flash_status_translation(qapp: QApplication) -> None:
    from afx20.gui.i18n import TRANSLATIONS, translate_backend_msg

    assert set(TRANSLATIONS["pl"].keys()) == set(TRANSLATIONS["en"].keys())

    win = MainWindow(lang="en")
    assert win.flash_table.item(0, 2).text() == "Unknown"
    assert win.flash_erase_method_combo.itemText(0) == "Fill 0xFF (ADN1 — safe)"

    win._update_flash_table_row("L", "Zajęty", "CAS2.EXE", "128 KB")
    win._update_flash_table_row("M", "Zajęty (cz. 2)", "CAS2.EXE (z L:)", "128 KB")
    win._update_flash_table_row("N", "Wolny", "-", "-")
    assert win.flash_table.item(0, 2).text() == "Occupied"
    assert win.flash_table.item(1, 2).text() == "Occupied (pt. 2)"
    assert win.flash_table.item(1, 3).text() == "CAS2.EXE (from L:)"
    assert win.flash_table.item(2, 2).text() == "Free"
    assert win.flash_mem_bar._segments[1].text() == "M: pt.2"

    win.apply_language("pl")
    assert win.flash_table.item(0, 2).text() == "Zajęty"
    assert win.flash_table.item(1, 2).text() == "Zajęty (cz. 2)"
    assert win.flash_table.item(1, 3).text() == "CAS2.EXE (z L:)"
    assert win.flash_table.item(2, 2).text() == "Wolny"
    assert win.flash_mem_bar._segments[1].text() == "M: cz.2"
    assert win.flash_erase_method_combo.itemText(0) == "Nadpisanie 0xFF (ADN1 — bezpieczne)"

    assert translate_backend_msg("en", "Wysyłanie END1...") == "Sending END1..."
    assert (
        translate_backend_msg("en", "Wykryto: ZX945 ROM 1.02 (38400 bps)")
        == "Detected: ZX945 ROM 1.02 (38400 bps)"
    )
    assert (
        translate_backend_msg("en", "Wysłano sektor 64/128 (L:)")
        == "Sent sector 64/128 (L:)"
    )
    assert (
        translate_backend_msg("en", "Odczyt informacji Flash zakończony.")
        == "Flash info scan complete."
    )
    assert (
        translate_backend_msg("en", "Brak zainstalowanych Add-Inów na dyskach L:-Q:.")
        == "No user Add-Ins installed on drives L:-Q:."
    )
    win.close()


def test_cancel_aborts_serial_transport_and_handshake(qapp: QApplication) -> None:
    from afx20.transport import SerialConfig, SerialTransport, TransferTimeoutError

    class DummyPort:
        def __init__(self) -> None:
            self.dtr = False
            self.rts = False
            self.timeout = 2.0
            self.is_open = True
            self.cancel_read_called = False
            self.cancel_write_called = False

        def read(self, size: int = 1) -> bytes:
            return b""

        def write(self, data: bytes) -> int:
            return len(data)

        def flush(self) -> None:
            pass

        def close(self) -> None:
            self.is_open = False

        def cancel_read(self) -> None:
            self.cancel_read_called = True

        def cancel_write(self) -> None:
            self.cancel_write_called = True

    dummy = DummyPort()
    tr_dev = SerialTransport(
        SerialConfig(port="COM5", stabilize_delay=0.0),
        port_factory=lambda _cfg: dummy,
        sleep_fn=lambda _s: None,
    )
    tr_dev.open()
    tr_dev.abort()
    assert dummy.cancel_read_called is True
    assert dummy.cancel_write_called is True

    with pytest.raises(TransferTimeoutError, match="cancelled"):
        tr_dev.cas100_handshake_as_sender()

    tr_dev2 = SerialTransport(
        SerialConfig(port="COM5", stabilize_delay=0.0),
        port_factory=lambda _cfg: DummyPort(),
        sleep_fn=lambda _s: None,
    )
    tr_dev2.open()
    with pytest.raises(TransferTimeoutError, match="cancelled"):
        tr_dev2.handshake_as_sender(should_cancel=lambda: True)
