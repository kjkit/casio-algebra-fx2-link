[English](README.md) | **Polski**

# afx20 — Casio Algebra FX 2.0 / 2.0 PLUS Link

[![Tests](https://github.com/kjkit/casio-algebra-fx2-link/actions/workflows/tests.yml/badge.svg)](https://github.com/kjkit/casio-algebra-fx2-link/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/kjkit/casio-algebra-fx2-link)](https://github.com/kjkit/casio-algebra-fx2-link/releases)
[![Downloads](https://img.shields.io/github/downloads/kjkit/casio-algebra-fx2-link/total)](https://github.com/kjkit/casio-algebra-fx2-link/releases)
[![Stars](https://img.shields.io/github/stars/kjkit/casio-algebra-fx2-link)](https://github.com/kjkit/casio-algebra-fx2-link/stargazers)
[![License: MIT](https://img.shields.io/github/license/kjkit/casio-algebra-fx2-link)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](pyproject.toml)
[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D6.svg)](#)

Uniwersalna aplikacja dla systemu **Windows (CLI + GUI)** do dwukierunkowej komunikacji z kalkulatorami **Casio Algebra FX 2.0 / FX 2.0 PLUS** za pomocą kabla **Casio SB-87** i adaptera USB-RS232 (np. Digitus Prolific PL2303GT).

> Projekt (analiza protokołu, implementacja i testy) powstał przy wykorzystaniu modelu AI **Gemini** firmy Google w metodyce **SDD (Spec-Driven Development)** — pełne specyfikacje znajdują się w `specs/`, testy kontraktowe w `tests/`, a kod w `src/afx20/`.

<p align="center">
  <img src="docs/images/hardware_setup_clean.jpg" alt="Casio Algebra FX 2.0, Algebra FX 2.0 PLUS, kabel SB-87 i adapter Digitus USB-RS232" width="760" /><br />
  <em>Zestaw testowy: Casio Algebra FX 2.0, Algebra FX 2.0 PLUS, kabel Casio SB-87 oraz adapter USB-RS232 Digitus DA-70167.</em>
</p>

---

## Główne możliwości

* **Warstwa sprzętowa i diagnostyka:** automatyczne wykrywanie portów `COM` (w tym adapterów Prolific PL2303), zasilanie pasożytnicze kabla SB-87 (`38400 bps`, `8N2`, `DTR=True`, `RTS=False`), taktowanie TX `1 B / 2 ms`, tryb `sniff` z hexdumpem na żywo.
* **Programy Casio BASIC:** dwukierunkowa konwersja `.cat` / `.txt` ↔ tokeny Casio (`0x7F`, `0xF7`, itp.) z obsługą nieznanych tokenów `\xXX`.
* **Dane numeryczne:** transfer zmiennych, list i macierzy (`.csv` / `.json` ↔ 10-bajtowy format BCD Casio).
* **Archiwa i backup pamięci:** obsługa formatów `.cat` (FA-123 / Program-Link) oraz `.fxi`.
* **Add-iny Flash (`L:`–`Q:`):** odczyt, wgrywanie (`.cfx`/`.cdr`/`.lec`/`.exe`/`.bin`, w tym obrazy wielodyskowe 256 KiB), aktualizacja menu `INF1` + tablicy partycji `NOTE` + ikon `30×19`, przenoszenie `FMV1` oraz bezpieczne kasowanie `ADN1 0xFF`.
* **Dwa interfejsy:** szybkie **CLI** (`typer` + `rich`) oraz **GUI** (`PyQt6`, **EN / PL**).

---

## Szybki start (`uv`)

Wymagany system Windows 10/11 oraz Python `>= 3.11`. Jeśli nie masz jeszcze narzędzia [`uv`](https://docs.astral.sh/uv/), zainstaluj je:

```powershell
winget install --id=astral-sh.uv -e
```

Sklonuj repozytorium i uruchom aplikację:

```powershell
git clone https://github.com/kjkit/casio-algebra-fx2-link.git
cd casio-algebra-fx2-link

# 1. Zsynchronizuj środowisko i zależności (CLI + GUI + testy)
uv sync --extra all

# 2. Uruchom interfejs graficzny (lub po prostu .\start.bat w Windows)
uv run --extra all afx20 gui

# 3. Lub korzystaj z CLI:
uv run afx20 ports
uv run afx20 sniff --port COM5
uv run afx20 send-basic --port COM5 --input program.txt --name PROG1
uv run afx20 recv-basic --port COM5 --output program.cat
uv run afx20 backup --port COM5 --output backup.cat

# 4. Uruchom wszystkie testy kontraktowe
uv run --extra all pytest -v
```

<details>
<summary>Alternatywna instalacja przez standardowe <code>python -m venv</code> + <code>pip</code> (bez <code>uv</code>)</summary>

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

### Budowanie samodzielnych plików `.exe` (Windows)
```powershell
.\scripts\build_exe.ps1
```
Gotowe pliki wykonywalne pojawią się w katalogu `dist/` (`afx20-gui.exe` oraz `afx20.exe`).

> [!WARNING]
> **Bezpieczeństwo pamięci Flash (używasz na własną odpowiedzialność):**
> Wszelkie operacje na pamięci Flash kalkulatora (dyski użytkownika `L:`–`Q:` oraz rejestr `INF1`) wykonujesz **na własną odpowiedzialność**.
> Kalkulatory Casio Algebra FX mają wbudowane zabezpieczenie: po nieudanym lub przerwanym zapisie na dysku **kalkulator może automatycznie wyczyścić całą pamięć dysków użytkownika oraz wgrane programy**, pozostawiając nienaruszone wyłącznie fabryczne moduły wgrane domyślnie (`A:`–`K:`).
> Przed operacjami na pamięci Flash zawsze wykonaj kopię zapasową pamięci (`.cat`) oraz `INF1` (`Zrzut INF1 (Menu)`).

---

## Zrzuty ekranu i połączenie

```mermaid
flowchart LR
    PC["PC (Windows)\nafx20 CLI / PyQt6 GUI"]
    USB["Adapter USB-RS232\n(np. Digitus PL2303GT)"]
    SB87["Kabel Casio SB-87\nDTR=1, RTS=0 (zasilanie MAX232)\n38400 bps 8N2 | TX 1 B / 2 ms"]
    CALC["Casio Algebra FX 2.0 / PLUS\nJack 2.5 mm TRS (TXD, RXD, GND)\nLINK -> RECV / TRAN"]

    PC <-->|"USB"| USB
    USB <-->|"DB9 RS-232"| SB87
    SB87 <-->|"UART TTL (SYN / DC3 / CAS100)"| CALC
```

<p align="center">
  <img src="docs/images/connected_setup_clean.jpg" alt="Podłączony Casio Algebra FX 2.0 PLUS podczas transmisji przez SB-87 i Digitus USB-RS232" width="760" /><br />
  <em>Aktywne połączenie podczas transmisji: Casio Algebra FX 2.0 PLUS + kabel SB-87 + adapter USB-RS232 Digitus DA-70167.</em>
</p>

<p align="center">
  <img src="docs/images/gui_flash_manager.png" alt="afx20 PyQt6 GUI — Flash Add-In Manager" width="760" /><br />
  <em>Interfejs graficzny afx20 PyQt6 (Menedżer Flash Add-In).</em>
</p>

---

## Dokumentacja i specyfikacje (SDD)

* **[Instrukcja obsługi — GUI i CLI (USER_GUIDE.pl.md)](USER_GUIDE.pl.md)** | **[English Guide (USER_GUIDE.md)](USER_GUIDE.md)**

| Moduł | Polski | English |
| :--- | :--- | :--- |
| Architektura systemu | [specs/00-architecture.md](specs/00-architecture.md) | [specs/en/00-architecture.md](specs/en/00-architecture.md) |
| Warstwa transportowa i `sniff` | [specs/01-transport-protocol.md](specs/01-transport-protocol.md) | [specs/en/01-transport-protocol.md](specs/en/01-transport-protocol.md) |
| Enkoder/dekoder BCD | [specs/02-bcd-codec.md](specs/02-bcd-codec.md) | [specs/en/02-bcd-codec.md](specs/en/02-bcd-codec.md) |
| Tokenizator Casio BASIC | [specs/03-basic-tokens.md](specs/03-basic-tokens.md) | [specs/en/03-basic-tokens.md](specs/en/03-basic-tokens.md) |
| Formaty plików | [specs/04-file-formats.md](specs/04-file-formats.md) | [specs/en/04-file-formats.md](specs/en/04-file-formats.md) |
| Interfejs CLI | [specs/05-cli-interface.md](specs/05-cli-interface.md) | [specs/en/05-cli-interface.md](specs/en/05-cli-interface.md) |
| Interfejs GUI (PyQt6) | [specs/06-gui-interface.md](specs/06-gui-interface.md) | [specs/en/06-gui-interface.md](specs/en/06-gui-interface.md) |
| Menedżer Flash Add-In | [specs/07-flash-manager.md](specs/07-flash-manager.md) | [specs/en/07-flash-manager.md](specs/en/07-flash-manager.md) |
