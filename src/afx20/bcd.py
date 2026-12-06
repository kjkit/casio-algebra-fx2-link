"""10-byte Casio BCD encoder/decoder for variables, lists, and matrices."""

from __future__ import annotations

import struct
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Sequence

from afx20.exceptions import FormatError

BCD_SIZE = 10
MANTISSA_DIGITS = 14
BCD9_SIZE = 9
BCD9_MANTISSA_DIGITS = 15
CAS100_LIST_HEADER_SIZE = 14
CAS100_MATRIX_HEADER_SIZE = 16


def _to_bcd_byte(high: int, low: int) -> int:
    return ((high & 0x0F) << 4) | (low & 0x0F)


def _from_bcd_byte(byte: int, label: str) -> tuple[int, int]:
    high = (byte >> 4) & 0x0F
    low = byte & 0x0F
    if high > 9 or low > 9:
        raise FormatError(f"Invalid BCD digit in {label}: 0x{byte:02X}")
    return high, low


def encode_bcd(value: int | float | Decimal | str) -> bytes:
    """Encode a number into Casio's 10-byte BCD format."""
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise FormatError(f"Cannot convert {value!r} to Decimal: {exc}") from exc

    if not dec.is_finite():
        raise FormatError(f"Non-finite value cannot be encoded as Casio BCD: {value!r}")

    if dec == 0:
        return b"\x00" * BCD_SIZE

    is_negative = dec.is_signed()
    abs_dec = abs(dec)

    # Normalize to 14 significant digits using adjusted exponent
    adj = abs_dec.adjusted()
    quant = Decimal(f"1e{adj - (MANTISSA_DIGITS - 1)}")
    rounded = abs_dec.quantize(quant, rounding=ROUND_HALF_UP)

    # Handle carry when rounding e.g. 9.99999999999999 -> 10.0000000000000
    exp = rounded.adjusted()
    if not (-99 <= exp <= 99):
        raise FormatError(f"Exponent {exp} out of Casio BCD range [-99, 99]")

    t = rounded.as_tuple()
    digits = list(t.digits)
    # Pad or trim to exactly 14 digits
    if len(digits) < MANTISSA_DIGITS:
        digits.extend([0] * (MANTISSA_DIGITS - len(digits)))
    else:
        digits = digits[:MANTISSA_DIGITS]

    exp_sign_nibble = 0x50 if exp < 0 else 0x00
    mant_sign_nibble = 0x05 if is_negative else 0x00
    byte0 = exp_sign_nibble | mant_sign_nibble

    mant_bytes = bytes(
        _to_bcd_byte(digits[i], digits[i + 1]) for i in range(0, MANTISSA_DIGITS, 2)
    )

    stored_exp = exp if exp >= 0 else 100 + exp
    exp_byte = _to_bcd_byte(stored_exp // 10, stored_exp % 10)

    return bytes([byte0]) + mant_bytes + bytes([exp_byte, 0x00])


def decode_bcd(data: bytes) -> Decimal:
    """Decode Casio's 10-byte BCD format into a Decimal."""
    if len(data) != BCD_SIZE:
        raise FormatError(f"Casio BCD must be {BCD_SIZE} bytes, got {len(data)}")

    if data == b"\x00" * BCD_SIZE:
        return Decimal(0)

    byte0 = data[0]
    exp_sign = byte0 & 0xF0
    mant_sign = byte0 & 0x0F
    if exp_sign not in (0x00, 0x50):
        raise FormatError(f"Invalid BCD exponent sign nibble: 0x{exp_sign:02X}")
    if mant_sign not in (0x00, 0x05):
        raise FormatError(f"Invalid BCD mantissa sign nibble: 0x{mant_sign:02X}")

    digits: list[int] = []
    for idx in range(1, 8):
        hi, lo = _from_bcd_byte(data[idx], f"mantissa byte {idx}")
        digits.extend((hi, lo))

    exp_hi, exp_lo = _from_bcd_byte(data[8], "exponent byte")
    stored_exp = exp_hi * 10 + exp_lo
    if exp_sign == 0x50:
        if stored_exp == 0:
            raise FormatError("Invalid negative BCD exponent 00")
        exp = stored_exp - 100
    else:
        exp = stored_exp

    if all(d == 0 for d in digits):
        return Decimal(0)

    sign_str = "-" if mant_sign == 0x05 else ""
    mant_str = f"{digits[0]}.{''.join(str(d) for d in digits[1:])}"
    return Decimal(f"{sign_str}{mant_str}e{exp}").normalize()


def encode_list(values: Sequence[int | float | Decimal | str]) -> bytes:
    """Encode a sequence of numbers as concatenated 10-byte BCD records."""
    return b"".join(encode_bcd(v) for v in values)


def decode_list(data: bytes) -> list[Decimal]:
    """Decode concatenated 10-byte BCD records into a list of Decimals."""
    if len(data) % BCD_SIZE != 0:
        raise FormatError(
            f"List BCD data length must be a multiple of {BCD_SIZE}, got {len(data)}"
        )
    return [decode_bcd(data[i : i + BCD_SIZE]) for i in range(0, len(data), BCD_SIZE)]


def encode_matrix(rows: Sequence[Sequence[int | float | Decimal | str]]) -> bytes:
    """Encode a 2D matrix (row-major) into concatenated 10-byte BCD records."""
    if not rows:
        return b""
    cols = len(rows[0])
    out = bytearray()
    for r_idx, row in enumerate(rows):
        if len(row) != cols:
            raise FormatError(
                f"Matrix row {r_idx} has {len(row)} columns, expected {cols}"
            )
        for val in row:
            out.extend(encode_bcd(val))
    return bytes(out)


def decode_matrix(data: bytes, rows: int, cols: int) -> list[list[Decimal]]:
    """Decode row-major 10-byte BCD records into a 2D list of Decimals."""
    if rows < 0 or cols < 0:
        raise FormatError(f"Invalid matrix dimensions: {rows}x{cols}")
    expected = rows * cols * BCD_SIZE
    if len(data) != expected:
        raise FormatError(
            f"Matrix BCD data length {len(data)} does not match {rows}x{cols} ({expected} bytes)"
        )
    flat = decode_list(data)
    return [flat[r * cols : (r + 1) * cols] for r in range(rows)]


def encode_bcd9(value: int | float | Decimal | str) -> bytes:
    """Encode a number into CAS100's 9-byte BCD format (15 significant digits)."""
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise FormatError(f"Cannot convert {value!r} to Decimal: {exc}") from exc

    if not dec.is_finite():
        raise FormatError(f"Non-finite value cannot be encoded as Casio BCD9: {value!r}")

    if dec == 0:
        return b"\x10" + b"\x00" * (BCD9_SIZE - 1)

    is_negative = dec.is_signed()
    abs_dec = abs(dec)

    adj = abs_dec.adjusted()
    quant = Decimal(f"1e{adj - (BCD9_MANTISSA_DIGITS - 1)}")
    rounded = abs_dec.quantize(quant, rounding=ROUND_HALF_UP)

    exp = rounded.adjusted()
    if not (-99 <= exp <= 99):
        raise FormatError(f"Exponent {exp} out of Casio BCD9 range [-99, 99]")

    t = rounded.as_tuple()
    digits = list(t.digits)
    if len(digits) < BCD9_MANTISSA_DIGITS:
        digits.extend([0] * (BCD9_MANTISSA_DIGITS - len(digits)))
    else:
        digits = digits[:BCD9_MANTISSA_DIGITS]

    nibble0 = (0x05 if is_negative else 0x00) + (0x01 if exp >= 0 else 0x00)
    stored_exp = exp if exp >= 0 else 100 + exp
    exp_hi, exp_lo = divmod(stored_exp, 10)

    nibbles = [nibble0, exp_hi, exp_lo, *digits]
    return bytes(_to_bcd_byte(nibbles[i], nibbles[i + 1]) for i in range(0, 18, 2))


def decode_bcd9(data: bytes) -> Decimal:
    """Decode CAS100's 9-byte BCD format into a Decimal."""
    if len(data) != BCD9_SIZE:
        raise FormatError(f"Casio BCD9 must be {BCD9_SIZE} bytes, got {len(data)}")

    nibbles: list[int] = []
    for b in data:
        nibbles.append((b >> 4) & 0x0F)
        nibbles.append(b & 0x0F)

    nibble0 = nibbles[0]
    if nibble0 not in (0x0, 0x1, 0x5, 0x6):
        raise FormatError(f"Invalid BCD9 sign nibble: 0x{nibble0:X}")
    for idx, nib in enumerate(nibbles[1:], start=1):
        if nib > 9:
            raise FormatError(f"Invalid BCD9 digit at nibble {idx}: 0x{nib:X}")

    exp_hi, exp_lo = nibbles[1], nibbles[2]
    digits = nibbles[3:]
    if all(d == 0 for d in digits):
        return Decimal(0)

    is_negative = nibble0 in (0x5, 0x6)
    exp_positive = nibble0 in (0x1, 0x6)
    stored_exp = exp_hi * 10 + exp_lo
    exp = stored_exp if exp_positive else stored_exp - 100

    sign_str = "-" if is_negative else ""
    mant_str = f"{digits[0]}.{''.join(str(d) for d in digits[1:])}"
    return Decimal(f"{sign_str}{mant_str}e{exp}").normalize()


def encode_cas100_list(values: Sequence[int | float | Decimal | str]) -> bytes:
    """Encode a list into a CAS100 item_type=0x05 payload (14-byte header + N*9 B BCD9)."""
    hdr = b"\x00" * 8 + struct.pack("<H", len(values)) + b"\x00" * 4
    return hdr + b"".join(encode_bcd9(v) for v in values)


def decode_cas100_list(payload: bytes) -> list[Decimal]:
    """Decode a CAS100 item_type=0x05 list payload into Decimals."""
    if len(payload) < CAS100_LIST_HEADER_SIZE:
        raise FormatError(f"CAS100 list payload too short: {len(payload)} B")
    (count,) = struct.unpack("<H", payload[8:10])
    body = payload[CAS100_LIST_HEADER_SIZE:]
    if len(body) != count * BCD9_SIZE:
        raise FormatError(
            f"CAS100 list payload size mismatch: expected {count * BCD9_SIZE} B, got {len(body)} B"
        )
    return [decode_bcd9(body[i : i + BCD9_SIZE]) for i in range(0, len(body), BCD9_SIZE)]


def encode_cas100_matrix(rows: Sequence[Sequence[int | float | Decimal | str]]) -> bytes:
    """Encode a 2D matrix into a CAS100 item_type=0x06 payload (16-byte header + R*C*9 B BCD9)."""
    if not rows:
        raise FormatError("Matrix cannot be empty")
    r_cnt = len(rows)
    c_cnt = len(rows[0])
    out = bytearray(b"\x00" * 8 + struct.pack("<HH", r_cnt, c_cnt) + b"\x00" * 4)
    for r_idx, row in enumerate(rows):
        if len(row) != c_cnt:
            raise FormatError(f"Matrix row {r_idx} has {len(row)} columns, expected {c_cnt}")
        for val in row:
            out.extend(encode_bcd9(val))
    return bytes(out)


def decode_cas100_matrix(payload: bytes) -> list[list[Decimal]]:
    """Decode a CAS100 item_type=0x06 matrix payload into a 2D list of Decimals."""
    if len(payload) < CAS100_MATRIX_HEADER_SIZE:
        raise FormatError(f"CAS100 matrix payload too short: {len(payload)} B")
    r_cnt, c_cnt = struct.unpack("<HH", payload[8:12])
    body = payload[CAS100_MATRIX_HEADER_SIZE:]
    expected = r_cnt * c_cnt * BCD9_SIZE
    if len(body) != expected:
        raise FormatError(
            f"CAS100 matrix payload size mismatch: expected {expected} B ({r_cnt}x{c_cnt}), got {len(body)} B"
        )
    flat = [decode_bcd9(body[i : i + BCD9_SIZE]) for i in range(0, len(body), BCD9_SIZE)]
    return [flat[r * c_cnt : (r + 1) * c_cnt] for r in range(r_cnt)]


def normalize_cas100_data_name(kind: str, name: str) -> str:
    """Normalize friendly names like 'List 1' -> '1LIST1' and 'Mat A' -> 'MAT_A'."""
    clean = name.strip().upper()
    if kind.lower() == "list":
        if clean.startswith("LIST"):
            suffix = clean[4:].strip() or "1"
            return f"1LIST{suffix}"[:8]
        if clean.isdigit():
            return f"1LIST{clean}"[:8]
        return (clean or "1LIST1")[:8]
    if kind.lower() == "matrix":
        if clean.startswith("MAT ") or clean.startswith("MAT_"):
            suffix = clean[4:].strip() or "A"
            return f"MAT_{suffix}"[:8]
        if len(clean) == 1 and clean.isalpha():
            return f"MAT_{clean}"[:8]
        return (clean or "MAT_A")[:8]
    return clean[:8]
