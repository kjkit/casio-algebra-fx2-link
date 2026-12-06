# Specification 04: File Format Handlers (`.cat`, `.fxi`, `.csv`, `.json`, Flash `.bin`)

**Status:** `Accepted`  
**Target Module:** `src/afx20/formats.py`  
**Contract Tests:** `tests/test_formats.py`  
**Architecture:** [00-architecture.md](00-architecture.md)  
**Language:** [Polski](../04-file-formats.md) | English

---

## 1. Casio Object Representation (`CasioObject`)

```python
DATA_PREFIX = b"\x00\x00"
FLASH_SECTOR_SIZE = 1024
FLASH_PAD_BYTE = 0xFF

@dataclass(frozen=True)
class CasioObject:
    header: HeaderPacket
    payload: bytes  # Data frame payload (starting with DATA_PREFIX 0x00\x00)

    @property
    def raw_data(self) -> bytes: ...  # payload[2:] if starting with DATA_PREFIX
```

---

## 2. Archive & Dump Formats

### 2.1. `.cat` Format (Casio FA-123 / Program-Link)
Textual hexadecimal dump (ASCII/UTF-8) structured as records:
```text
%Header Record
Format:TXT
Communication SW:0
Data Type:P1
Capacity:12
Name:PROG1
...
%Data Record
0000...
%End
```
* Each `%Header Record` section contains at least `Data Type`, `Name`, `Capacity` (or full `HeaderHex` for lossless `param`/`reserved` reconstruction).
* `%Data Record` contains `payload` bytes in uppercase hex.
* `%End` terminates an object. A `.cat` file may contain multiple objects.

### 2.2. `.fxi` Format (Raw Binary Frame Stream)
Binary sequence of protocol frames:
```text
[HeaderFrame (52 B)] + [DataFrame (1 + len(payload) + 1 B)] ...
```
* Every frame in `.fxi` starts with `0x3A` and ends with a 1-byte checksum.
* `parse_fxi` verifies checksums on both header and data frames; mismatch → `FormatError`.

### 2.3. `.csv` & `.json` Formats (Variables, Lists, Matrices)
* `.csv` for lists: single column or row of numeric values.
* `.csv` for matrices: rows × columns of numeric values.
* `.json`: structure `{"kind": "list"|"matrix"|"var", "name": "...", "data": ...}`.

### 2.4. Flash Add-In Images (`.bin` / `.exe`)
* `chunk_flash_image(data: bytes) -> list[bytes]` splits an image into **1024-byte** blocks.
* The final partial block is padded with `0xFF`. Empty buffer → `FormatError`.
