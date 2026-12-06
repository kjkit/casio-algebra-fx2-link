"""Casio Algebra FX 2.0 / 2.0 PLUS BASIC tokenizer and detokenizer."""

from __future__ import annotations

from afx20.exceptions import TokenError
from afx20.transport import BASIC_EOF, CAS100_BASIC_EOF

TWO_BYTE_PREFIXES: frozenset[int] = frozenset({0x7F, 0xF7, 0xF9, 0xE5, 0xE6, 0xE7})

# Core 1-byte and 2-byte Casio BASIC token table (AFX 2.0 ROM 1.02)
TOKEN_TO_TEXT: dict[bytes, str] = {
    # 1-byte control & operators
    b"\x0C": "->",
    b"\x0D": "\n",
    b"\x0E": "->",
    b"\x10": "<=",
    b"\x11": "!=",
    b"\x12": ">=",
    b"\x13": "=>",
    b"\x89": "+",
    b"\x99": "-",
    b"\xA9": "*",
    b"\xB9": "/",
    b"\xA8": "^",
    b"\x87": "(-)",
    b"\x97": "Abs ",
    b"\xA6": "Int ",
    b"\xB6": "Frac ",
    b"\x86": "sqrt(",
    b"\x81": "sin ",
    b"\x82": "cos ",
    b"\x83": "tan ",
    b"\x85": "ln ",
    b"\x95": "log ",
    b"\xC0": "Ans",
    b"\xC1": "Ran#",
    b"\xD0": "Pi",
    b"\xD1": "Cls",
    b"\xE2": "Lbl ",
    b"\xE8": "Dsz ",
    b"\xE9": "Isz ",
    b"\xEC": "Goto ",
    b"\xED": "Prog ",
    # 2-byte 0xF7 control flow & I/O
    b"\xF7\x00": "If ",
    b"\xF7\x01": "Then ",
    b"\xF7\x02": "Else ",
    b"\xF7\x03": "IfEnd",
    b"\xF7\x04": "For ",
    b"\xF7\x05": "To ",
    b"\xF7\x06": "Step ",
    b"\xF7\x07": "Next",
    b"\xF7\x08": "While ",
    b"\xF7\x09": "WhileEnd",
    b"\xF7\x0A": "Do",
    b"\xF7\x0B": "LpWhile ",
    b"\xF7\x0C": "Return",
    b"\xF7\x0D": "Break",
    b"\xF7\x0E": "Stop",
    b"\xF7\x10": "Locate ",
    b"\xF7\x11": "Send(",
    b"\xF7\x12": "Receive(",
    b"\xF7\x18": "ClrText",
    b"\xF7\x19": "ClrGraph",
    b"\xF7\x1A": "ClrList ",
    b"\xF7\x20": "Menu ",
    b"\xF7\xA5": "Text ",
    b"\xF7\xA7": "F-Line ",
    b"\xF7\xC2": "AxesOn",
    b"\xF7\xD2": "AxesOff",
    # 2-byte 0xF9 matrix/vector
    b"\xF9\x1E": "ClrMat",
    # 2-byte 0x7F data & logic
    b"\x7F\x40": "Mat ",
    b"\x7F\x46": "Dim ",
    b"\x7F\x47": "Fill(",
    b"\x7F\x51": "List ",
    b"\x7F\x8F": "Getkey",
    b"\x7F\xB0": " And ",
    b"\x7F\xB1": " Or ",
    b"\x7F\xB3": "Not ",
}

TEXT_TO_TOKEN: dict[str, bytes] = {text: tok for tok, text in TOKEN_TO_TEXT.items()}
_SORTED_TEXT_KEYS: list[str] = sorted(TEXT_TO_TOKEN.keys(), key=len, reverse=True)


def tokenize_basic(
    source: str, append_eof: bool = True, eof_byte: int = CAS100_BASIC_EOF
) -> bytes:
    """Convert Casio BASIC source text into tokenized Casio bytes."""
    normalized = source.replace("\r\n", "\n").replace("\r", "\n")
    out = bytearray()
    i = 0
    n = len(normalized)
    in_string = False

    while i < n:
        ch = normalized[i]

        # Escape sequence \xXX for raw/unknown tokens (e.g. AFX 2.0 PLUS extensions)
        if ch == "\\" and i + 3 < n and normalized[i + 1] == "x":
            hex_part = normalized[i + 2 : i + 4]
            try:
                out.append(int(hex_part, 16))
                i += 4
                continue
            except ValueError as exc:
                raise TokenError(f"Invalid hex escape \\x{hex_part} at offset {i}") from exc

        if ch == '"':
            in_string = not in_string
            out.append(ord(ch))
            i += 1
            continue

        if in_string:
            if ch == "\n":
                in_string = False
                out.extend(TEXT_TO_TOKEN["\n"])
            elif ch == "-":
                out.append(0x99)
            else:
                out.extend(ch.encode("ascii", errors="replace"))
            i += 1
            continue

        matched = False
        for key in _SORTED_TEXT_KEYS:
            if normalized.startswith(key, i):
                out.extend(TEXT_TO_TOKEN[key])
                i += len(key)
                matched = True
                break

        if not matched:
            out.extend(ch.encode("ascii", errors="replace"))
            i += 1

    if append_eof:
        out.append(eof_byte)

    return bytes(out)


def detokenize_basic(data: bytes) -> str:
    """Convert tokenized Casio BASIC bytes into readable source text."""
    if data.endswith(bytes([BASIC_EOF])) or data.endswith(bytes([CAS100_BASIC_EOF])):
        data = data[:-1]

    parts: list[str] = []
    i = 0
    n = len(data)
    in_string = False

    while i < n:
        b = data[i]

        if b == ord('"'):
            in_string = not in_string
            parts.append('"')
            i += 1
            continue

        if in_string:
            if b == 0x0D:
                in_string = False
                parts.append("\n")
            elif b == 0x99:
                parts.append("-")
            elif 0x20 <= b <= 0x7E:
                parts.append(chr(b))
            else:
                parts.append(f"\\x{b:02X}")
            i += 1
            continue

        if b in TWO_BYTE_PREFIXES and i + 1 < n:
            pair = data[i : i + 2]
            if pair in TOKEN_TO_TEXT:
                parts.append(TOKEN_TO_TEXT[pair])
            else:
                parts.append(f"\\x{pair[0]:02X}\\x{pair[1]:02X}")
            i += 2
            continue

        single = data[i : i + 1]
        if single in TOKEN_TO_TEXT:
            parts.append(TOKEN_TO_TEXT[single])
        elif 0x20 <= b <= 0x7E:
            parts.append(chr(b))
        else:
            parts.append(f"\\x{b:02X}")
        i += 1

    return "".join(parts)
