"""File format readers/writers (.cat, .fxi, .csv, .json, Flash .bin) for afx20."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from typing import Any, Sequence

from afx20.exceptions import FormatError
from afx20.tokens import detokenize_basic, tokenize_basic
from afx20.transport import (
    CAS100_BASIC_EOF,
    CAS100_HEADER_BODY_SIZE,
    CAS100_HEADER_FRAME_SIZE,
    CAS100_PROGRAM_PREFIX,
    FRAME_START,
    HEADER_BODY_SIZE,
    HEADER_FRAME_SIZE,
    Cas100Header,
    HeaderPacket,
    calculate_checksum,
    decode_casio_name,
    encode_casio_name,
    verify_checksum,
)

DATA_PREFIX = b"\x00\x00"
FLASH_SECTOR_SIZE = 1024
FLASH_PAD_BYTE = 0xFF


@dataclass(frozen=True)
class CasioObject:
    """Pair of Casio header (HeaderPacket or Cas100Header) and data frame payload."""

    header: HeaderPacket | Cas100Header
    payload: bytes

    @property
    def raw_data(self) -> bytes:
        if self.payload.startswith(DATA_PREFIX):
            return self.payload[len(DATA_PREFIX) :]
        return self.payload

    @classmethod
    def from_raw(
        cls,
        data_type: bytes,
        name: str,
        raw_data: bytes,
        param: bytes = b"\x00\x00",
    ) -> "CasioObject":
        header = HeaderPacket(
            data_type=data_type,
            name=name,
            param=param,
            data_size=len(raw_data),
        )
        return cls(header=header, payload=DATA_PREFIX + raw_data)


def serialize_cat(objects: Sequence[CasioObject]) -> str:
    """Serialize Casio objects to FA-123 / Program-Link .cat text format."""
    blocks: list[str] = []
    for obj in objects:
        if (
            isinstance(obj.header, Cas100Header)
            and obj.header.header_type == b"MCS1"
            and obj.header.item_type == 0x01
            and len(obj.payload) >= len(CAS100_PROGRAM_PREFIX)
        ):
            password = decode_casio_name(obj.payload[:8])
            code_text = detokenize_basic(obj.payload[len(CAS100_PROGRAM_PREFIX) :])
            lines = [
                "%Header Record",
                "Format:TXT",
                "Communication SW:0",
                "Data Type:PG",
                f"Capacity:{obj.header.data_size}",
                f"File Name:{obj.header.name}",
                f"Password:{password}",
                f"HeaderHex:{obj.header.to_body().hex().upper()}",
                "%Data Record",
                code_text,
                "%End",
            ]
            blocks.append("\n".join(lines))
            continue

        if isinstance(obj.header, Cas100Header):
            dtype = obj.header.header_type.decode("ascii", errors="replace")
        else:
            dtype = obj.header.data_type.decode("ascii", errors="replace")
        hex_payload = obj.payload.hex().upper()
        lines = [
            "%Header Record",
            "Format:TXT",
            "Communication SW:0",
            f"Data Type:{dtype}",
            f"Capacity:{obj.header.data_size}",
            f"Name:{obj.header.name}",
            f"HeaderHex:{obj.header.to_body().hex().upper()}",
            "%Data Record",
        ]
        for i in range(0, len(hex_payload), 64):
            lines.append(hex_payload[i : i + 64])
        lines.append("%End")
        blocks.append("\n".join(lines))
    return "\n".join(blocks) + ("\n" if blocks else "")


def parse_cat(text: str) -> list[CasioObject]:
    """Parse FA-123 / Program-Link .cat text format into CasioObject list."""
    objects: list[CasioObject] = []
    state: str | None = None
    meta: dict[str, str] = {}
    data_lines: list[str] = []

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if state != "data" and not stripped:
            continue
        if stripped == "%Header Record":
            state = "header"
            meta = {}
            data_lines = []
            continue
        if stripped == "%Data Record":
            if state != "header":
                raise FormatError("Unexpected %Data Record outside header block")
            state = "data"
            continue
        if stripped == "%End":
            if state != "data":
                raise FormatError("Unexpected %End outside data block")

            is_pg_text = meta.get("Data Type") == "PG"
            if is_pg_text:
                prefix = encode_casio_name(meta.get("Password", ""), length=8, pad_byte=0x00) + b"\x00\x00"
                payload = prefix + tokenize_basic(
                    "\n".join(data_lines), append_eof=True, eof_byte=CAS100_BASIC_EOF
                )
            else:
                payload = bytes.fromhex("".join(data_lines))

            if "HeaderHex" in meta:
                hdr_bytes = bytes.fromhex(meta["HeaderHex"])
                if len(hdr_bytes) == CAS100_HEADER_BODY_SIZE:
                    header: HeaderPacket | Cas100Header = Cas100Header.from_body(hdr_bytes)
                    if is_pg_text:
                        header = replace(header, data_size=len(payload))
                else:
                    header = HeaderPacket.from_body(hdr_bytes)
            elif is_pg_text:
                header = Cas100Header(
                    data_size=len(payload),
                    item_type=0x01,
                    name=meta.get("File Name") or meta.get("Name", "NONAME"),
                )
            else:
                dtype = meta.get("Data Type", "P1").encode("ascii", errors="replace")[:2].ljust(2, b" ")
                name = meta.get("Name", "NONAME")
                capacity = int(meta.get("Capacity", max(0, len(payload) - 2)))
                header = HeaderPacket(data_type=dtype, name=name, data_size=capacity)

            objects.append(CasioObject(header=header, payload=payload))
            state = None
            continue

        if state == "header":
            if ":" in stripped:
                k, v = stripped.split(":", 1)
                meta[k.strip()] = v.strip()
        elif state == "data":
            if meta.get("Data Type") == "PG":
                data_lines.append(raw_line)
            elif stripped:
                data_lines.append(stripped)

    if state is not None:
        raise FormatError("Unterminated record in .cat file (missing %End)")
    return objects


def write_cat(objects: Sequence[CasioObject], path: Path) -> None:
    path.write_text(serialize_cat(objects), encoding="utf-8")


def read_cat(path: Path) -> list[CasioObject]:
    try:
        return parse_cat(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise FormatError(f"Invalid hex data in .cat file {path}: {exc}") from exc


def serialize_fxi(objects: Sequence[CasioObject]) -> bytes:
    """Serialize Casio objects into raw binary .fxi frame stream."""
    out = bytearray()
    for obj in objects:
        out.extend(obj.header.to_frame())
        out.append(FRAME_START)
        out.extend(obj.payload)
        out.append(calculate_checksum(obj.payload))
    return bytes(out)


def parse_fxi(data: bytes) -> list[CasioObject]:
    """Parse raw binary .fxi frame stream into CasioObject list."""
    objects: list[CasioObject] = []
    pos = 0
    n = len(data)
    while pos < n:
        if pos + CAS100_HEADER_FRAME_SIZE <= n and data[pos + 1 : pos + 5] in (b"MCS1", b"BKU1"):
            header_frame = data[pos : pos + CAS100_HEADER_FRAME_SIZE]
            try:
                header: HeaderPacket | Cas100Header = Cas100Header.from_frame(header_frame)
            except Exception as exc:
                raise FormatError(f"Invalid CAS100 header frame in .fxi: {exc}") from exc
            pos += CAS100_HEADER_FRAME_SIZE
            expected_payload_len = header.data_size
        else:
            if pos + HEADER_FRAME_SIZE > n:
                raise FormatError("Truncated header frame in .fxi file")
            header_frame = data[pos : pos + HEADER_FRAME_SIZE]
            try:
                header = HeaderPacket.from_frame(header_frame)
            except Exception as exc:
                raise FormatError(f"Invalid header frame in .fxi: {exc}") from exc
            pos += HEADER_FRAME_SIZE
            expected_payload_len = header.data_size + len(DATA_PREFIX)

        data_frame_len = 1 + expected_payload_len + 1
        if pos + data_frame_len > n:
            raise FormatError("Truncated data frame in .fxi file")
        if data[pos] != FRAME_START:
            raise FormatError(f"Expected 0x3A at offset {pos}, got 0x{data[pos]:02X}")
        payload = data[pos + 1 : pos + 1 + expected_payload_len]
        checksum = data[pos + 1 + expected_payload_len]
        if not verify_checksum(payload, checksum):
            raise FormatError(f"Data frame checksum mismatch at offset {pos}")
        pos += data_frame_len
        objects.append(CasioObject(header=header, payload=payload))
    return objects


def write_fxi(objects: Sequence[CasioObject], path: Path) -> None:
    path.write_bytes(serialize_fxi(objects))


def read_fxi(path: Path) -> list[CasioObject]:
    return parse_fxi(path.read_bytes())


def read_csv_matrix(path: Path) -> list[list[Decimal]]:
    """Read a numeric 2D matrix from a CSV file."""
    rows: list[list[Decimal]] = []
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        for row in reader:
            if not row or all(cell.strip() == "" for cell in row):
                continue
            try:
                rows.append([Decimal(cell.strip()) for cell in row])
            except Exception as exc:
                raise FormatError(f"Invalid numeric cell in CSV {path}: {exc}") from exc
    if not rows:
        raise FormatError(f"CSV file {path} contains no numeric data")
    return rows


def write_csv_matrix(matrix: Sequence[Sequence[Decimal | int | float]], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        for row in matrix:
            writer.writerow([str(v) for v in row])


def read_csv_list(path: Path) -> list[Decimal]:
    """Read a numeric 1D list from a CSV file (single row or single column)."""
    matrix = read_csv_matrix(path)
    if len(matrix) == 1:
        return matrix[0]
    return [cell for row in matrix for cell in row]


def write_csv_list(values: Sequence[Decimal | int | float], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        for val in values:
            writer.writerow([str(val)])


def write_json_data(data: dict[str, Any], path: Path) -> None:
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def read_json_data(path: Path) -> dict[str, Any]:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise FormatError(f"Invalid JSON file {path}: {exc}") from exc
    if not isinstance(loaded, dict):
        raise FormatError(f"Expected JSON object in {path}")
    return loaded


def chunk_flash_image(data: bytes) -> list[bytes]:
    """Split Flash Add-In binary into 1024-byte sectors padded with 0xFF."""
    if not data:
        raise FormatError("Flash Add-In binary is empty")
    sectors: list[bytes] = []
    for offset in range(0, len(data), FLASH_SECTOR_SIZE):
        chunk = data[offset : offset + FLASH_SECTOR_SIZE]
        if len(chunk) < FLASH_SECTOR_SIZE:
            chunk = chunk.ljust(FLASH_SECTOR_SIZE, bytes([FLASH_PAD_BYTE]))
        sectors.append(chunk)
    return sectors
