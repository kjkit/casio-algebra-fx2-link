**English** | [Polski](README.pl.md)

# afx20 — Casio Algebra FX 2.0 / 2.0 PLUS Link

[![Tests](https://github.com/kjkit/casio-algebra-fx2-link/actions/workflows/tests.yml/badge.svg)](https://github.com/kjkit/casio-algebra-fx2-link/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/kjkit/casio-algebra-fx2-link)](https://github.com/kjkit/casio-algebra-fx2-link/releases)
[![Downloads](https://img.shields.io/github/downloads/kjkit/casio-algebra-fx2-link/total)](https://github.com/kjkit/casio-algebra-fx2-link/releases)
[![Stars](https://img.shields.io/github/stars/kjkit/casio-algebra-fx2-link)](https://github.com/kjkit/casio-algebra-fx2-link/stargazers)
[![License: MIT](https://img.shields.io/github/license/kjkit/casio-algebra-fx2-link)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](pyproject.toml)
[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D6.svg)](#)

Universal **Windows (CLI + GUI)** application for bidirectional communication with **Casio Algebra FX 2.0 / FX 2.0 PLUS** calculators using a **Casio SB-87** cable and a USB-RS232 adapter (e.g., Digitus Prolific PL2303GT).

> This project (protocol analysis, implementation, and contract tests) was developed with the assistance of Google's **Gemini** AI model using **SDD (Spec-Driven Development)** — specifications live in `specs/`, tests in `tests/`, and source code in `src/afx20/`.

<p align="center">
  <img src="docs/images/hardware_setup_clean.jpg" alt="Casio Algebra FX 2.0, Algebra FX 2.0 PLUS, SB-87 cable, and Digitus USB-RS232 adapter" width="760" /><br />
  <em>Test hardware: Casio Algebra FX 2.0, Algebra FX 2.0 PLUS, Casio SB-87 cable, and Digitus DA-70167 USB-RS232 adapter.</em>
</p>

---

## Key Features

* **Hardware & Diagnostics:** Automatic `COM` port detection (highlighting Prolific PL2303 adapters), SB-87 parasitic power (`38400 bps`, `8N2`, `DTR=True`, `RTS=False`), 1-byte/2 ms TX pacing, and live `sniff` hexdump mode.
* **Casio BASIC:** Bidirectional `.cat` / `.txt` ↔ Casio token conversion (`0x7F`, `0xF7`, etc.) with lossless `\xXX` fallback for unknown/PLUS tokens.
* **Numeric Data:** Transfer variables, lists, and matrices (`.csv` / `.json` ↔ 10-byte Casio BCD format).
* **Memory Backups:** Read and write `.cat` (FA-123 / Program-Link) and `.fxi` frame archives.
* **Flash Add-In Manager (`L:`–`Q:`):** Read, install (`.cfx`/`.cdr`/`.lec`/`.exe`/`.bin`, including 256 KiB multi-drive images), update Main Menu `INF1` + `NOTE` partition table + `30×19` icons, move drives (`FMV1`), and safely erase (`ADN1 0xFF`).
* **Dual Interface:** Fast **CLI** (`typer` + `rich`) and modern **PyQt6 GUI** (**EN / PL**).

---

## Quick Start (`uv`)

Requires Windows 10/11 and Python `>= 3.11`. Install [`uv`](https://docs.astral.sh/uv/) if not already installed:

```powershell
winget install --id=astral-sh.uv -e
```

Clone the repository and launch:

```powershell
git clone https://github.com/kjkit/casio-algebra-fx2-link.git
cd casio-algebra-fx2-link

# 1. Sync environment and dependencies (CLI + GUI + tests)
uv sync --extra all

# 2. Launch the GUI (or simply run .\start.bat on Windows)
uv run --extra all afx20 gui

# 3. Or use the CLI:
uv run afx20 ports
uv run afx20 sniff --port COM5
uv run afx20 send-basic --port COM5 --input program.txt --name PROG1
uv run afx20 recv-basic --port COM5 --output program.cat
uv run afx20 backup --port COM5 --output backup.cat

# 4. Run all contract tests
uv run --extra all pytest -v
```

<details>
<summary>Alternative installation using standard <code>python -m venv</code> + <code>pip</code> (without <code>uv</code>)</summary>

```powershell
git clone https://github.com/kjkit/casio-algebra-fx2-link.git
cd casio-algebra-fx2-link

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[all]"

afx20 gui
pytest -v
```

</details>

### Building Standalone Windows Executables (`.exe`)
```powershell
.\scripts\build_exe.ps1
```
Standalone executables (`afx20-gui.exe` and `afx20.exe`) will be created in `dist/`.

> [!WARNING]
> **Flash Memory Safety (Use at Your Own Risk):**
> All operations on calculator Flash memory (`L:`–`Q:` user drives and `INF1` menu registry) are performed **at your own risk**.
> Casio Algebra FX calculators include a built-in safety mechanism: if a Flash write fails, is interrupted, or corrupts a drive, **the calculator may automatically wipe all user Flash drives and user programs in Main Memory**, leaving only the factory built-in ROM modules (`A:`–`K:`) intact.
> Always back up your Main Memory (`.cat`) and `INF1` (`Dump INF1 (Menu)`) before modifying Flash.

---

## Screenshots & Connection

```mermaid
flowchart LR
    PC["PC (Windows)\nafx20 CLI / PyQt6 GUI"]
    USB["USB-RS232 Adapter\n(e.g. Digitus PL2303GT)"]
    SB87["Casio SB-87 Cable\nDTR=1, RTS=0 (MAX232 power)\n38400 bps 8N2 | TX 1 B / 2 ms"]
    CALC["Casio Algebra FX 2.0 / PLUS\n2.5 mm TRS (TXD, RXD, GND)\nLINK -> RECV / TRAN"]

    PC <-->|"USB"| USB
    USB <-->|"DB9 RS-232"| SB87
    SB87 <-->|"TTL UART (SYN / DC3 / CAS100)"| CALC
```

<p align="center">
  <img src="docs/images/connected_setup_clean.jpg" alt="Connected Casio Algebra FX 2.0 PLUS during transfer via SB-87 and Digitus USB-RS232" width="760" /><br />
  <em>Active transfer connection: Casio Algebra FX 2.0 PLUS + SB-87 cable + Digitus DA-70167 USB-RS232 adapter.</em>
</p>

<p align="center">
  <img src="docs/images/gui_flash_manager.png" alt="afx20 PyQt6 GUI — Flash Add-In Manager" width="760" /><br />
  <em>afx20 PyQt6 GUI (Flash Add-In Manager).</em>
</p>

---

## Documentation & Specifications (SDD)

* **[User Guide — GUI & CLI (USER_GUIDE.md)](USER_GUIDE.md)** | **[Polska instrukcja (USER_GUIDE.pl.md)](USER_GUIDE.pl.md)**

| Module | English | Polski |
| :--- | :--- | :--- |
| System Architecture | [specs/en/00-architecture.md](specs/en/00-architecture.md) | [specs/00-architecture.md](specs/00-architecture.md) |
| Transport Layer & `sniff` | [specs/en/01-transport-protocol.md](specs/en/01-transport-protocol.md) | [specs/01-transport-protocol.md](specs/01-transport-protocol.md) |
| BCD Codec | [specs/en/02-bcd-codec.md](specs/en/02-bcd-codec.md) | [specs/02-bcd-codec.md](specs/02-bcd-codec.md) |
| Casio BASIC Tokenizer | [specs/en/03-basic-tokens.md](specs/en/03-basic-tokens.md) | [specs/03-basic-tokens.md](specs/03-basic-tokens.md) |
| File Formats | [specs/en/04-file-formats.md](specs/en/04-file-formats.md) | [specs/04-file-formats.md](specs/04-file-formats.md) |
| CLI Interface | [specs/en/05-cli-interface.md](specs/en/05-cli-interface.md) | [specs/05-cli-interface.md](specs/05-cli-interface.md) |
| GUI Interface (PyQt6) | [specs/en/06-gui-interface.md](specs/en/06-gui-interface.md) | [specs/06-gui-interface.md](specs/06-gui-interface.md) |
| Flash Add-In Manager | [specs/en/07-flash-manager.md](specs/en/07-flash-manager.md) | [specs/07-flash-manager.md](specs/07-flash-manager.md) |
