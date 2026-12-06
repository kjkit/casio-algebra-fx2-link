# Specification 07: Flash Add-In Manager (`afx20.flash`)

**Status:** `Implemented`  
**Target Module:** `src/afx20/flash.py` (with extensions in `inf1.py`, `cfx.py`, `transport.py`, `cli.py`, `gui/app.py`)  
**Target Version:** `0.1.0`  
**Language:** [Polski](../07-flash-manager.md) | English

---

## 1. AFX 2.0 / 2.0 PLUS Flash Memory Architecture

* User Flash memory on **Casio Algebra FX 2.0 / 2.0 PLUS** (`ZX945` ROM `1.02`, `GY350` ROM `1.03`) is partitioned into **6 logical drives** of **128 KiB** each (`131072` B = `128 × 1024` B sectors):
  * `L:` ↔ `FR00` (read) / `FR01` (write)
  * `M:` ↔ `FR01` (read) / `FR02` (write)
  * `N:` ↔ `FR02` (read) / `FR03` (write)
  * `O:` ↔ `FR03` (read) / `FR04` (write)
  * `P:` ↔ `FR04` (read) / `FR05` (write)
  * `Q:` ↔ `FR05` (read) / `FR06` (write)
* The calculator has no built-in UI for managing individual Add-Ins — all reading, flashing, erasing, and moving is initiated from the PC while the calculator waits in **`LINK → F2 (RECV)`**.

---

## 2. CAS100 Flash Protocol (38 B Headers / 40 B Frames)

After CAS100 handshake (`SYN (0x16)` → `DC3 (0x13)` → `MDL1` exchange → `ACK` / `ACK`), 38-byte header bodies (`0x3A + 38 B + checksum`) are used:

| Header | Purpose | 38-Byte Structure |
| :--- | :--- | :--- |
| `REQ1` | Read data (`INF1`, `FR00`..`FR05`, `MSG1`) | `b"REQ1"` + `dt(4 B)` + `0xFF * 30` |
| `REQ2` | Read with offset and size (`FR00`..`FR06`) | `b"REQ2"` + `dt(4 B)` + `uint32_be(offset)` + `uint32_be(size)` + `0xFF * 22` |
| `ADN1` | Write Add-In / `INF1` data to segment | `b"ADN1"` + `dt(4 B)` + `>III(1024, sector_count, size)` + `0xFF * 18` |
| `FCL1` | Clear segment (NOTE: `FCL1 FR06` errors `0x22` on ZX945 ROM 1.02; use `ADN1 0xFF`) | `b"FCL1"` + `dt(4 B)` + `0xFF * 30` |
| `FMV1` | Move contents between drives/segments | `b"FMV1"` + `src(4 B)` + `dst.ljust(8, 0xFF)` + `0xFF * 22` |

* **Data sectors (1024 B):** sent as `<frame_start> + sector(1024 B) + checksum(1 B)`, where `<frame_start>` is `0x3A` (`FRAME_START`) or `0x3E` (`SEGMENT_FRAME_START`).
* **`MDL1` Parser:** extracts `model_id` (`[4:10]`), `baudrate` (`[10:16]`), `parity` (`[16:17]`), and `rom_version` (`[17:21]`).
* **Session End:** `END1` frame (`send_cas100_end()`).

---

## 3. API Contract (`src/afx20/flash.py`)

* `normalize_drive_letter(drive: str) -> str`: accepts `"L"`..`"Q"` (optional `:`) or `"FR00"`..`"FR05"` and returns uppercase `"L"`..`"Q"`, raising `FormatError` otherwise.
* `parse_mdl1(body: bytes) -> ModelInfo`: validates 38 bytes starting with `b"MDL1"` (else `ProtocolError`).
* `build_req1_body`, `build_req2_body`, `build_adn1_body`, `build_fcl1_body`, `build_fmv1_body`: deterministic 38-byte header builders.
* `inspect_addin_file(data: bytes, filename: str = "") -> AddInImageInfo`: detects format (`.cfx`, `.lec`, `.cdr`, `.exe` with `MZ` header, or `.bin`), 1024 B sector count, title, and whether size exceeds `131072` B.
* `parse_inf1_slots(raw_inf1: bytes) -> list[FlashDriveSlot]`: always returns 6 entries for `L:`–`Q:` (using `INF1 + 0x4906` `NOTE` partition table when present).
* `FlashManager(transport: SerialTransport)`:
  * `probe(on_progress=None, should_cancel=None, detect_spans=True) -> FlashInfo`
  * `read_drive(drive, size=131072, use_req2=False, frame_start=0x3A, on_progress=None, should_cancel=None) -> bytes`
  * `write_drive(drive, data, frame_start=0x3A, pad_to_drive=False, on_progress=None, should_cancel=None, update_menu=False, ...) -> int`
  * `erase_drive(drive, method="fill_ff", frame_start=0x3A, on_progress=None, should_cancel=None, update_menu=False, ..., drive_count=1) -> None`
  * `move_drive(src_drive, dst_drive, on_progress=None, update_menu=False, current_inf1=None, frame_start=0x3A) -> None`

---

## 4. CLI & GUI Interfaces

* **CLI (`afx20`):** `flash-info`, `flash-read`, `flash-write`, `flash-erase`, `flash-move`, `flash-dump-inf1`, `flash-pack` (plus backward-compatible `flash-addin`).
* **GUI (`Flash Add-In`):** tab before `Sniffer / Hex` with 6-drive table (`L:`–`Q:`), `FlashMemoryBar`, Drag & Drop, right-click context menu, safe `ADN1 0xFF` erase, `elapsed/ETA` progress bar, `Consolas` log, and confirmation dialogs.
