# Specification 06: Graphical User Interface (PyQt6)

**Status:** `Accepted`  
**Target Module:** `src/afx20/gui/app.py`  
**Contract Tests:** `tests/test_gui.py`  
**Language:** [Polski](../06-gui-interface.md) | English

---

## 1. Main Window Layout (`MainWindow`)

* **Connection Bar (top):**
  * `COM` port selector (`QComboBox`) with automatic **Prolific PL2303** highlighting + *Refresh* button.
  * Collapsible UART settings (`9600`, `38400`, `115200` bps, `8N2`, `DTR=True`, `RTS=False`).
  * **PL / EN** language switcher (`QSettings`-persisted) and *Cancel* button to abort the active worker thread.
* **5 Tabs (`QTabWidget`):**
  1. **Transfer & Backup:** Backup from Casio (`.cat`/`.fxi`), Restore to Casio (`.cat`/`.fxi`), Flash Add-In upload (`.bin`/`.exe`), `QProgressBar` (with elapsed/ETA), and operation log.
  2. **BASIC Editor:** Program name field (max 8 ASCII chars), code editor with `BasicHighlighter`, *Receive from Casio*, *Send to Casio*, *Open .txt*, *Save .txt*.
  3. **Data (Lists & Matrices):** Type selector (`List` / `Matrix`), object name, dimensions (rows × cols), `QTableWidget`, *Import CSV*, *Export CSV*, *Receive from Casio*, *Send to Casio*.
  4. **Flash Add-In:** 6-drive table (`L:`–`Q:`) with `FlashMemoryBar` (768 KiB), Drag & Drop support, right-click context menu, `Scan Drives`, `Install Add-In`, `Read Drive`, `Move Drive`, safe `Erase Drive` (`ADN1 0xFF`), and `Dump INF1 (Menu)`.
  5. **Sniffer / Hex:** *Start Sniffer*, *Stop*, *Clear*, *Save Log*, live `RX`/`TX`/`INFO` frame view and hexdump.

## 2. Threading Architecture (`SerialWorker(QThread)`)
* All serial I/O (`SerialTransport`) runs inside `SerialWorker(QThread)`.
* UI communication uses Qt signals only: `progress(int, int, str)`, `log(str)`, `sniff_event(object)`, `result_ready(object)`, `failed(str)`.
* Cancellation is cooperative via `cancel()` passed as `should_cancel` to `SerialTransport`.
