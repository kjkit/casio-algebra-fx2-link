# Specification 02: Casio 10-Byte BCD Format Encoder & Decoder

**Status:** `Accepted`  
**Target Module:** `src/afx20/bcd.py`  
**Contract Tests:** `tests/test_bcd.py`  
**Architecture:** [00-architecture.md](00-architecture.md)  
**Language:** [Polski](../02-bcd-codec.md) | English

---

## 1. Structure of a 10-Byte Casio BCD Number

Floating-point numbers in Casio Algebra FX 2.0 / 2.0 PLUS are encoded in a **10-byte BCD (Binary-Coded Decimal)** format with **14 significant mantissa digits** (normalized to `d0.d1d2...d13 × 10^exp`, where `1 <= d0 <= 9`):

| Byte | Field | Description |
| :--- | :--- | :--- |
| `0` | Exponent & mantissa sign | High nibble: `0x00` = positive/zero exponent, `0x50` = negative exponent. Low nibble: `0x00` = positive/zero mantissa, `0x05` = negative mantissa. |
| `1..7` | Mantissa (14 BCD digits) | 7 bytes, 2 packed BCD digits per byte (`high nibble` = first digit, `low nibble` = second digit). The first digit (`byte 1 high nibble`) sits before the decimal point. |
| `8` | Exponent (2 BCD digits) | For `exp >= 0`: `exp` in BCD (e.g. `12` → `0x12`). For `-99 <= exp < 0`: `100 + exp` in BCD (e.g. `-1` → `99` → `0x99`, `-5` → `95` → `0x95`). |
| `9` | Control byte | Always `0x00`. |

### Special Value `0`
* Zero (`0`, `0.0`, `-0.0`) is encoded as 10 zero bytes: `b"\x00" * 10`.

---

## 2. API Contract (`src/afx20/bcd.py`)

```python
BCD_SIZE = 10

def encode_bcd(value: int | float | Decimal | str) -> bytes: ...
def decode_bcd(data: bytes) -> Decimal: ...
def encode_list(values: Sequence[int | float | Decimal | str]) -> bytes: ...
def decode_list(data: bytes) -> list[Decimal]: ...
def encode_matrix(rows: Sequence[Sequence[int | float | Decimal | str]]) -> bytes: ...
def decode_matrix(data: bytes, rows: int, cols: int) -> list[list[Decimal]]: ...
```

### Validation & Errors (`FormatError`)
* `encode_bcd`:
  * `NaN`, `Infinity`, `-Infinity`, or unparseable strings → `FormatError`.
  * Exponent outside `-99 <= exp <= 99` → `FormatError`.
  * Rounding to 14 significant digits (`ROUND_HALF_UP`) with proper carry handling (e.g. `9.99999999999999` → `1.0000000000000 × 10^1`).
* `decode_bcd`:
  * Length other than 10 bytes → `FormatError`.
  * Invalid sign nibbles (other than `0x00`/`0x50` for exponent and `0x00`/`0x05` for mantissa) → `FormatError`.
  * Mantissa or exponent nibbles greater than `9` → `FormatError`.
* `encode_matrix` / `decode_matrix`:
  * Ragged matrix rows or mismatched buffer size (`len(data) != rows * cols * 10`) → `FormatError`.
