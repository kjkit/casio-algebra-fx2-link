"""Casio .cfx (SZDD) container unpacking and DLRDISK FAT12 image builder/inspector."""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path

from afx20.exceptions import FormatError
from afx20.formats import FLASH_PAD_BYTE, FLASH_SECTOR_SIZE
from afx20.inf1 import FLASH_DRIVE_SIZE, INF1_ICON_BMP_BYTES

DLRDISK_MAX_EXE_SIZE = 253 * 512  # 129,536 bytes (253 data clusters x 512 B)
DLRDISK_BOOT_HEADER = bytes.fromhex(
    "EB2890444C524449534B0000020101000110000001F8010000F001000000000000000000"
)
SZDD_MAGIC = b"SZDD\x88\xf0\x27\x33"


@dataclass(frozen=True)
class AddInImageInfo:
    """Metadata inspected from a local Add-In image file (.cfx, .lec, .cdr, .exe, .bin)."""

    filename: str
    format_kind: str
    size_bytes: int
    sector_count: int
    title: str
    exceeds_drive: bool


@dataclass(frozen=True)
class PreparedAddIn:
    """Normalized 128 KiB+ DLRDISK payload and menu metadata extracted from .cfx/.exe/.bin."""

    disk_image: bytes
    exe_name: str
    title: str
    version: str
    format_kind: str
    icon_bmp_76: bytes | None = None
    drive_count: int = 1


def inspect_addin_file(data: bytes, filename: str = "") -> AddInImageInfo:
    """Inspect a local Add-In image file and return format/size/sector metadata."""
    if not data:
        raise FormatError("Plik obrazu Add-In jest pusty.")
    ext = Path(filename).suffix.lower() if filename else ""
    if ext == ".cfx":
        fmt = "CFX"
    elif ext == ".lec":
        fmt = "LEC"
    elif ext == ".cdr":
        fmt = "CDR"
    elif ext == ".exe" or data.startswith(b"MZ"):
        fmt = "EXE"
    else:
        fmt = "BIN"

    title = ""
    head = data[:64]
    ascii_run = "".join(chr(b) if 32 <= b <= 126 else " " for b in head).strip()
    tokens = [tok for tok in ascii_run.split() if len(tok) >= 3]
    if tokens:
        title = tokens[0][:16]

    sector_count = (len(data) + FLASH_SECTOR_SIZE - 1) // FLASH_SECTOR_SIZE
    return AddInImageInfo(
        filename=Path(filename).name if filename else "",
        format_kind=fmt,
        size_bytes=len(data),
        sector_count=sector_count,
        title=title,
        exceeds_drive=len(data) > FLASH_DRIVE_SIZE,
    )


def _dlrdisk_fat12_layout(disk_image: bytes) -> tuple[int, int, int] | None:
    """Parse FAT12 BPB of a DLRDISK image and return (root_off, root_size, data_off)."""
    if len(disk_image) < 0x400 or disk_image[3:10] != b"DLRDISK":
        return None
    bps, _spc, rsv, nfats, rde, _totsec, _media, spf = struct.unpack_from(
        "<HBHBHHBH", disk_image, 11
    )
    if bps != 512 or rde == 0:
        return None
    root_off = (rsv + nfats * spf) * bps
    root_size = rde * 32
    data_off = root_off + root_size
    if root_off < 0x200 or data_off > len(disk_image):
        return None
    return root_off, root_size, data_off


def parse_dlrdisk_drive_count(bpb_head: bytes) -> int:
    """Return number of 128 KiB Flash drives required by a DLRDISK boot sector/BPB."""
    if len(bpb_head) < 24 or bpb_head[3:10] != b"DLRDISK":
        return 1
    bps, _spc, _rsv, _nfats, _rde, totsec = struct.unpack_from("<HBHBHH", bpb_head, 11)
    if bps != 512 or totsec == 0:
        return 1
    return max(1, (totsec * bps + FLASH_DRIVE_SIZE - 1) // FLASH_DRIVE_SIZE)


def extract_bmp_from_dlrdisk(disk_image: bytes) -> bytes | None:
    """Extract 76-byte 30x19 1-bpp pixel block from the first .BMP file in a DLRDISK FAT12 image."""
    layout = _dlrdisk_fat12_layout(disk_image)
    if layout is None:
        return None
    root_off, root_size, data_area_off = layout
    for off in range(root_off, root_off + root_size, 32):
        entry = disk_image[off : off + 32]
        if entry[0] in (0x00, 0xE5, 0xFF):
            continue
        if entry[8:11] != b"BMP":
            continue
        first_cluster = struct.unpack_from("<H", entry, 26)[0]
        file_size = struct.unpack_from("<I", entry, 28)[0]
        if first_cluster < 2 or file_size < 0x3E + INF1_ICON_BMP_BYTES:
            continue
        data_off = data_area_off + (first_cluster - 2) * 512
        if data_off + 0x3E + INF1_ICON_BMP_BYTES > len(disk_image):
            continue
        bmp = disk_image[data_off : data_off + file_size]
        if bmp[:2] == b"BM":
            return bmp[0x3E : 0x3E + INF1_ICON_BMP_BYTES]
    return None


def extract_exe_name_from_dlrdisk(disk_image: bytes) -> str | None:
    """Extract the first .EXE filename from a DLRDISK FAT12 root directory."""
    layout = _dlrdisk_fat12_layout(disk_image)
    if layout is None:
        return None
    root_off, root_size, _data_off = layout
    for off in range(root_off, root_off + root_size, 32):
        entry = disk_image[off : off + 32]
        if entry[0] in (0x00, 0xE5, 0xFF):
            continue
        if entry[8:11] != b"EXE":
            continue
        name = entry[0:8].decode("ascii", errors="ignore").strip()
        if name:
            return f"{name}.EXE"
    return None


def _extract_bmp_from_blob(blob: bytes) -> bytes | None:
    """Scan a binary blob for a 1-bpp monochrome Windows BMP and return its 76-byte pixel block."""
    pos = 0
    while True:
        idx = blob.find(b"BM", pos)
        if idx < 0:
            return None
        if idx + 0x3E + INF1_ICON_BMP_BYTES <= len(blob):
            bpp = struct.unpack_from("<H", blob, idx + 28)[0]
            if bpp == 1:
                return blob[idx + 0x3E : idx + 0x3E + INF1_ICON_BMP_BYTES]
        pos = idx + 2


def decompress_szdd(data: bytes) -> bytes:
    """Decompress a Microsoft SZDD (LZSS) stream commonly used in Casio .cfx packages."""
    if len(data) < 14 or data[:8] != SZDD_MAGIC or data[8:9] != b"A":
        raise FormatError("Nieprawidłowy nagłówek kompresji SZDD.")
    uncompressed_size = struct.unpack_from("<I", data, 10)[0]
    window = bytearray(b" " * 4096)
    pos = 4096 - 16
    out = bytearray()
    i = 14
    n = len(data)
    while i < n and len(out) < uncompressed_size:
        flags = data[i]
        i += 1
        for bit in range(8):
            if i >= n or len(out) >= uncompressed_size:
                break
            if flags & (1 << bit):
                b = data[i]
                i += 1
                out.append(b)
                window[pos] = b
                pos = (pos + 1) & 0xFFF
            else:
                if i + 1 >= n:
                    break
                lo = data[i]
                hi = data[i + 1]
                i += 2
                offset = lo | ((hi & 0xF0) << 4)
                length = (hi & 0x0F) + 3
                for _ in range(length):
                    b = window[offset]
                    out.append(b)
                    window[pos] = b
                    offset = (offset + 1) & 0xFFF
                    pos = (pos + 1) & 0xFFF
                    if len(out) >= uncompressed_size:
                        break
    return bytes(out)


def prepare_addin_payload(data: bytes, filename: str = "") -> PreparedAddIn:
    """Normalize .cfx container, raw .exe, or .bin/.cdr/.lec into a Flash-ready DLRDISK image."""
    if not data:
        raise FormatError("Plik obrazu Add-In jest pusty.")
    if data.startswith(SZDD_MAGIC):
        data = decompress_szdd(data)
    ext = Path(filename).suffix.lower() if filename else ""
    fallback_stem = (Path(filename).stem[:8].upper() if filename else "") or "ADDIN"

    disk_off = data.find(b"\xEB\x28\x90DLRDISK")
    if disk_off < 0:
        sig = data.find(b"DLRDISK")
        if sig >= 3:
            disk_off = sig - 3

    if disk_off > 0:
        header = data[:disk_off]
        end_off = min(len(data), disk_off + FLASH_DRIVE_SIZE)
        if disk_off >= 0x24:
            tail_ptr = struct.unpack_from(">I", data, 0x20)[0]
            if disk_off < tail_ptr <= len(data) and (tail_ptr - disk_off) % FLASH_DRIVE_SIZE == 0:
                end_off = tail_ptr
        disk_region = data[disk_off:end_off]
        tail = data[end_off:]
        chunks: list[bytes] = []
        for pos in range(0, len(disk_region), FLASH_DRIVE_SIZE):
            chunk = disk_region[pos : pos + FLASH_DRIVE_SIZE]
            chunks.append(chunk.ljust(FLASH_DRIVE_SIZE, bytes([FLASH_PAD_BYTE])))
        while len(chunks) > 1 and all(b == FLASH_PAD_BYTE for b in chunks[-1]):
            chunks.pop()
        if not chunks:
            chunks = [bytes([FLASH_PAD_BYTE]) * FLASH_DRIVE_SIZE]
        disk_image = b"".join(chunks)
        exe_name = extract_exe_name_from_dlrdisk(disk_image) or f"{fallback_stem}.EXE"
        icon_bmp_76 = (
            _extract_bmp_from_blob(tail)
            or _extract_bmp_from_blob(header)
            or extract_bmp_from_dlrdisk(disk_image)
        )
        ver_match = re.search(rb"\b(\d\.\d{2})\b", header)
        version = ver_match.group(1).decode("ascii") if ver_match else "1.00"
        title = Path(exe_name).stem[:19].upper()
        return PreparedAddIn(
            disk_image=disk_image,
            exe_name=exe_name,
            title=title,
            version=version,
            format_kind="CFX",
            icon_bmp_76=icon_bmp_76,
            drive_count=len(chunks),
        )

    if ext == ".cfx":
        raise FormatError("Plik .cfx nie zawiera obrazu dysku DLRDISK.")

    if ext == ".exe" or data.startswith(b"MZ"):
        exe_name = f"{fallback_stem}.EXE"
        disk_image = build_dlrdisk_image(data, exe_name=exe_name)
        return PreparedAddIn(
            disk_image=disk_image,
            exe_name=exe_name,
            title=fallback_stem,
            version="1.00",
            format_kind="EXE",
            icon_bmp_76=None,
            drive_count=1,
        )

    exe_name = extract_exe_name_from_dlrdisk(data) or f"{fallback_stem}.EXE"
    icon_bmp_76 = extract_bmp_from_dlrdisk(data)
    fmt = ext.lstrip(".").upper() or "BIN"
    drive_count = max(1, (len(data) + FLASH_DRIVE_SIZE - 1) // FLASH_DRIVE_SIZE)
    return PreparedAddIn(
        disk_image=data,
        exe_name=exe_name,
        title=Path(exe_name).stem[:19].upper(),
        version="1.00",
        format_kind=fmt,
        icon_bmp_76=icon_bmp_76,
        drive_count=drive_count,
    )


def build_dlrdisk_image(exe_data: bytes, exe_name: str = "HELLO.EXE") -> bytes:
    """Wrap a 16-bit DOS .EXE into a 128 KiB Casio AFX 2.0 FAT12 DLRDISK image."""
    if not exe_data:
        raise FormatError("Plik .EXE jest pusty.")
    if len(exe_data) > DLRDISK_MAX_EXE_SIZE:
        raise FormatError(
            f"Plik .EXE ({len(exe_data)} B) przekracza limit dysku DLRDISK ({DLRDISK_MAX_EXE_SIZE} B)."
        )

    p = Path(exe_name.strip() or "HELLO.EXE")
    stem = (p.stem.upper() or "HELLO")[:8].ljust(8, " ")
    ext = (p.suffix.lstrip(".").upper() or "EXE")[:3].ljust(3, " ")

    img = bytearray(b"\xFF" * FLASH_DRIVE_SIZE)

    # Sector 0 (0x0000..0x01FF): DLRDISK FAT12 boot sector
    img[0 : len(DLRDISK_BOOT_HEADER)] = DLRDISK_BOOT_HEADER
    img[0x1FE:0x200] = b"\x55\xAA"

    # Sector 1 (0x0200..0x03FF): 512-byte FAT12 allocation table
    fat = bytearray(512)
    fat[0:3] = b"\xF8\xFF\xFF"
    num_clusters = max(1, (len(exe_data) + 511) // 512)
    for idx in range(num_clusters):
        cluster = 2 + idx
        val = 0xFFF if idx == num_clusters - 1 else cluster + 1
        boff = (cluster * 3) // 2
        if cluster % 2 == 0:
            fat[boff] = val & 0xFF
            fat[boff + 1] = (fat[boff + 1] & 0xF0) | ((val >> 8) & 0x0F)
        else:
            fat[boff] = (fat[boff] & 0x0F) | ((val & 0x0F) << 4)
            fat[boff + 1] = (val >> 4) & 0xFF
    img[0x200:0x400] = fat

    # Sector 2 (0x0400..0x05FF): 512-byte Root Directory (16 entries x 32 B)
    root_dir = bytearray(512)
    root_dir[0:11] = b"ROM-DISK   "
    root_dir[11] = 0x08  # Volume Label
    root_dir[32:40] = stem.encode("ascii", errors="replace")
    root_dir[40:43] = ext.encode("ascii", errors="replace")
    root_dir[43] = 0x20  # Archive
    root_dir[32 + 26 : 32 + 32] = struct.pack("<HI", 2, len(exe_data))
    img[0x400:0x600] = root_dir

    # Sectors 3..255 (0x0600..0x1FFFF): file data padded with 0xFF
    img[0x600 : 0x600 + len(exe_data)] = exe_data
    return bytes(img)
