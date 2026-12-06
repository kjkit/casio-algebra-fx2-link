# Master Specification & System Architecture (`afx20`)

**Status:** `Accepted (Baseline)`  
**Target Version:** `0.1.0`  
**Target Platform:** Windows 10/11 (x64), Python `>=3.11` (`uv`)  
**Language:** [Polski](../00-architecture.md) | English

---

## 1. Project Goal & Design Principles

The goal of this project is to provide a universal, bidirectional Windows application (**CLI + GUI**) for communicating with **Casio Algebra FX 2.0** and **Casio Algebra FX 2.0 PLUS** calculators (NEC V30MX CPU, x86 Real Mode) over the original **Casio SB-87** cable (2.5 mm jack ↔ female DB9) and a **USB-RS232 adapter (e.g. Digitus Prolific PL2303GT)**.

### Core Principles:
1. **Shared Core for CLI and GUI:** All protocol logic, parsers, and file format handlers live in independent modules under `src/afx20/`. The CLI and GUI are thin presentation layers.
2. **Transfer Reliability:** Deterministic parasitic power control for the SB-87 cable (`DTR=True`, `RTS=False` + voltage stabilization delay), 1-byte/2 ms TX pacing, and full checksum + retransmission handling (`ACK`/`NAK`).
3. **Hardware-Free Testability:** The hardware layer is abstracted behind a `Protocol` (`SerialPortLike`), enabling full unit and contract testing via mocks in `pytest`.
4. **AFX 2.0 / 2.0 PLUS Compatibility:** Both models share the same hardware, UART protocol, frames, and BCD format; BASIC tokenization includes a lossless `\xXX` fallback for PLUS-specific ROM tokens.

---

## 2. Spec-Driven Development (SDD) Workflow

Each functional module follows a 5-stage cycle:
1. **Specification (`specs/NN-name.md`)** – define API contracts, data structures, file formats, edge cases, and acceptance criteria.
2. **Contract Tests (`tests/test_*.py`)** – write tests verifying the specification requirements.
3. **Implementation (`src/afx20/*.py`)** – implement code satisfying the specification.
4. **Verification** – run `uv run pytest` and (optionally) verify on physical calculator hardware.
5. **User Documentation (`README.md`)** – update user instructions after completing the stage.

---

## 3. Layered Architecture

```mermaid
flowchart TD
    subgraph UI ["Presentation Layer (UI)"]
        CLI["CLI: cli.py (Typer + Rich)"]
        GUI["GUI: gui/ (PyQt6 + QThread)"]
    end

    subgraph Core ["Application Core"]
        Transport["transport.py (Frames, Handshake, Sniff)"]
        BCD["bcd.py (10-byte BCD Codec)"]
        Tokens["tokens.py (BASIC Tokenizer / Detokenizer)"]
        Formats["formats.py (.cat, .fxi, .csv, .json, Flash .bin)"]
    end

    subgraph Hardware ["Hardware Layer"]
        Serial["pyserial (COMx / USB-RS232 PL2303GT)"]
    end

    CLI --> Transport
    CLI --> BCD
    CLI --> Tokens
    CLI --> Formats
    GUI --> Transport
    GUI --> BCD
    GUI --> Tokens
    GUI --> Formats
    Transport --> Serial
```

---

## 4. Concurrency & Cancellation Model

* The core (`transport.py` and parsers) is **synchronous and blocking**, enabling deterministic timeouts, retransmissions, and unit testing.
* Long-running operations in `transport.py` accept optional callbacks:
  * `on_progress(current: int, total: int, message: str)` – reports progress to CLI (`rich.progress`) or Qt signals in GUI.
  * `should_cancel: Callable[[], bool]` – cooperatively aborts waiting (e.g., in `sniff` mode or while waiting for `SYN` from the calculator).
* **GUI (`PyQt6`):** All serial I/O must run in a dedicated worker thread (`QThread`) so the UI event loop is never blocked.

---

## 5. Exception Hierarchy

All domain errors inherit from a shared base class `CasioError` (defined in `afx20/exceptions.py`):

* `CasioError(Exception)` – base application exception.
  * `TransportError(CasioError)` – physical/COM port errors (missing port, permissions, disconnect).
    * `HandshakeError(TransportError)` – `SYN`/`DC3` initialization failure.
    * `ChecksumError(TransportError)` – frame checksum mismatch after exhausting `max_retries`.
    * `TransferTimeoutError(TransportError)` – calculator response timeout.
    * `ProtocolError(TransportError)` – unexpected control byte, invalid header, or malformed frame.
  * `FormatError(CasioError)` – corrupted `.cat`, `.fxi`, `.csv`, `.json`, or invalid Flash Add-In image.
  * `TokenError(CasioError)` – unknown token or syntax error during Casio BASIC conversion.

---

## 6. Module Specification Registry

| Specification File | Target Module | Scope | Status |
| :--- | :--- | :--- | :--- |
| [01-transport-protocol.md](01-transport-protocol.md) | `transport.py` (+ `sniff`) | UART, DTR/RTS, `0x3A` frames, handshake, `sniff` | `Implemented` |
| [02-bcd-codec.md](02-bcd-codec.md) | `bcd.py` | 10-byte BCD encoder/decoder | `Implemented` |
| [03-basic-tokens.md](03-basic-tokens.md) | `tokens.py` | Token table, lexer, and BASIC detokenizer | `Implemented` |
| [04-file-formats.md](04-file-formats.md) | `formats.py` | `.cat`, `.fxi`, `.csv`, `.json`, 1024 B sectors | `Implemented` |
| [05-cli-interface.md](05-cli-interface.md) | `cli.py` | Full Typer + Rich commands | `Implemented` |
| [06-gui-interface.md](06-gui-interface.md) | `gui/` | PyQt6 window, tabs, `QThread` workers | `Implemented` |
| [07-flash-manager.md](07-flash-manager.md) | `flash.py` | Flash Add-In Manager (`L:`–`Q:`, `REQ1`/`ADN1`/`FCL1`/`FMV1`) | `Implemented` |
