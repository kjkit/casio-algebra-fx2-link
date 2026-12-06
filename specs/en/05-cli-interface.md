# Specification 05: Command-Line Interface (CLI)

**Status:** `Accepted`  
**Target Module:** `src/afx20/cli.py`  
**Contract Tests:** `tests/test_cli.py`  
**Language:** [Polski](../05-cli-interface.md) | English

---

## 1. `afx20` Command Reference

| Command | Main Options | Description |
| :--- | :--- | :--- |
| `version` | — | Print `afx20` package version. |
| `ports` | — | List Windows `COM` ports, highlighting Prolific PL2303 adapters. |
| `sniff` | `--port/-p`, `--baudrate/-b`, `--timeout`, `--output/-o` | Diagnostic mode: replies `DC3`/`ACK` and prints live hexdump. |
| `backup` | `--port/-p`, `--output/-o`, `--format (cat/fxi)`, `--baudrate/-b` | Receive object from calculator and save to `.cat` or `.fxi`. |
| `restore` | `--port/-p`, `--input/-i`, `--baudrate/-b` | Send objects from `.cat` or `.fxi` to calculator. |
| `send-basic` | `--port/-p`, `--input/-i`, `--name`, `--baudrate/-b` | Tokenize `.txt` file and send as BASIC program (`P1`). |
| `recv-basic` | `--port/-p`, `--output/-o`, `--baudrate/-b` | Receive BASIC program, detokenize, and save to `.txt`. |
| `send-data` | `--port/-p`, `--input/-i`, `--kind (list/matrix/var)`, `--name`, `--baudrate/-b` | Encode `.csv`/`.json` to 10-byte BCD and send to calculator. |
| `recv-data` | `--port/-p`, `--output/-o`, `--format (csv/json)`, `--baudrate/-b` | Receive list/matrix/var from calculator and save to `.csv`/`.json`. |
| `flash-addin` | `--port/-p`, `--input/-i`, `--baudrate/-b (default 38400)` | Split `.bin`/`.exe` into 1024 B (`0xFF`) blocks and flash to ROM. |
| `flash-info`, `flash-read`, `flash-write`, `flash-erase`, `flash-move`, `flash-dump-inf1`, `flash-pack` | `--port/-p`, `--drive/-d`, etc. | Full Flash Add-In drive management (`L:`–`Q:` & `INF1`). |
| `gui` | — | Launch `PyQt6` GUI (or report missing `gui` extra). |

## 2. Exit Codes
* `0` – operation succeeded (or `sniff` interrupted via `Ctrl+C`).
* `1` – transfer error, invalid file format, tokenization error, or missing input file.
* `2` – CLI argument syntax error (Typer).
