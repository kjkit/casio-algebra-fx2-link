"""Casio Algebra FX 2.0 INF1 Main Menu registry (0x4000) & 30x19 LCD icons (0x6000)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Sequence

from afx20.exceptions import FormatError

FLASH_DRIVE_LETTERS: tuple[str, ...] = ("L", "M", "N", "O", "P", "Q")
DRIVE_TO_SEGMENT: dict[str, bytes] = {
    "L": b"FR00",
    "M": b"FR01",
    "N": b"FR02",
    "O": b"FR03",
    "P": b"FR04",
    "Q": b"FR05",
}
SEGMENT_TO_DRIVE: dict[bytes, str] = {v: k for k, v in DRIVE_TO_SEGMENT.items()}
DRIVE_TO_WRITE_SEGMENT: dict[str, bytes] = {
    "L": b"FR01",
    "M": b"FR02",
    "N": b"FR03",
    "O": b"FR04",
    "P": b"FR05",
    "Q": b"FR06",
}
FLASH_DRIVE_SIZE = 128 * 1024  # 131,072 bytes (128 x 1024 B sectors)
INF1_MENU_OFFSET = 0x4000
INF1_ENTRY_SIZE = 66  # 0x42 bytes per Main Menu icon/app record
INF1_ICON_OFFSET = 0x6000
INF1_ICON_PAGE_SIZE = 0x400
INF1_ICON_WIDTH = 30
INF1_ICON_HEIGHT = 19
INF1_ICON_BMP_BYTES = 76  # 19 rows x 4-byte DWORD-aligned 1-bpp monochrome BMP data
INF1_NOTE_HEADER_OFFSET = 0x4906
INF1_NOTE_TABLE_OFFSET = 0x4926
INF1_NOTE_ENTRY_SIZE = 16
INF1_NOTE_TOTAL_SLOTS = 14
INF1_NOTE_SEG_ID_BASE = 0xA2
INF1_NOTE_MAGIC = b"NOTE"


@dataclass(frozen=True)
class NoteSlotEntry:
    """Single 16-byte Flash partition record from INF1 + 0x4926 (FR01-FR06)."""

    slot_index: int
    occupied: bool
    name: str
    seg_id: int


@dataclass(frozen=True)
class MenuEntry:
    """Single 66-byte Main Menu application record from INF1 @ 0x4000."""

    index: int
    flags: int
    version: str
    exe_name: str
    drive_path: str
    icon_name: str
    title: str = ""


@dataclass(frozen=True)
class FlashDriveSlot:
    """Logical 128 KiB Flash drive descriptor (L:-Q:)."""

    letter: str
    segment: str
    status: str
    name: str
    size_bytes: int


def normalize_drive_letter(drive: str) -> str:
    """Normalize drive ('L', 'L:', 'FR00') to canonical single letter 'L'..'Q'."""
    cleaned = drive.strip().upper().rstrip(":")
    if cleaned in DRIVE_TO_SEGMENT:
        return cleaned
    seg_bytes = cleaned.encode("ascii", errors="ignore")
    if seg_bytes in SEGMENT_TO_DRIVE:
        return SEGMENT_TO_DRIVE[seg_bytes]
    raise FormatError(
        f"Nieznany dysk Flash: {drive!r}. Dozwolone: L-Q lub FR00-FR05."
    )


def _cstr(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].split(b"\xFF", 1)[0].decode("ascii", errors="replace").strip()


def parse_inf1_menu_entries(raw_inf1: bytes) -> list[MenuEntry]:
    """Parse 66-byte (0x42) Main Menu application records starting at INF1 + 0x4000."""
    if len(raw_inf1) < INF1_MENU_OFFSET + INF1_ENTRY_SIZE:
        return []
    entries: list[MenuEntry] = []
    max_entries = min(64, (len(raw_inf1) - INF1_MENU_OFFSET) // INF1_ENTRY_SIZE)
    for i in range(max_entries):
        off = INF1_MENU_OFFSET + i * INF1_ENTRY_SIZE
        rec = raw_inf1[off : off + INF1_ENTRY_SIZE]
        if rec[0] == 0xFF or rec[1] in (0x00, 0xFF):
            break
        exe_name = _cstr(rec[0x07:0x14])
        if not exe_name:
            break
        entries.append(
            MenuEntry(
                index=rec[0],
                flags=rec[1],
                version=_cstr(rec[0x02:0x07]),
                exe_name=exe_name,
                drive_path=_cstr(rec[0x14:0x21]),
                icon_name=_cstr(rec[0x21:0x2E]),
                title=_cstr(rec[0x2E:0x42]),
            )
        )
    return entries


def serialize_menu_entry(entry: MenuEntry) -> bytes:
    """Serialize a MenuEntry into an exact 66-byte (0x42) INF1 record."""
    rec = bytearray(INF1_ENTRY_SIZE)
    rec[0] = entry.index & 0xFF
    rec[1] = entry.flags & 0xFF
    ver = entry.version.encode("ascii", errors="replace")[:4]
    exe = entry.exe_name.encode("ascii", errors="replace")[:12]
    drv = entry.drive_path.encode("ascii", errors="replace")[:12]
    ico = entry.icon_name.encode("ascii", errors="replace")[:12]
    ttl = entry.title.encode("ascii", errors="replace")[:19]
    rec[0x02 : 0x02 + len(ver)] = ver
    rec[0x07 : 0x07 + len(exe)] = exe
    rec[0x14 : 0x14 + len(drv)] = drv
    rec[0x21 : 0x21 + len(ico)] = ico
    rec[0x2E : 0x2E + len(ttl)] = ttl
    return bytes(rec)


def update_inf1_menu(raw_inf1: bytes, entries: Sequence[MenuEntry]) -> bytes:
    """Replace the INF1 Main Menu registry at 0x4000 with serialized entries, preserving length."""
    if len(raw_inf1) < INF1_MENU_OFFSET + INF1_ENTRY_SIZE:
        raise FormatError("Bufor INF1 jest za krótki, aby zaktualizować tablicę Menu.")
    old_entries = parse_inf1_menu_entries(raw_inf1)
    clear_count = max(len(old_entries), len(entries)) + 1
    max_end = INF1_NOTE_HEADER_OFFSET if has_inf1_note_table(raw_inf1) else len(raw_inf1)
    clear_end = min(max_end, INF1_MENU_OFFSET + clear_count * INF1_ENTRY_SIZE)
    if INF1_MENU_OFFSET + len(entries) * INF1_ENTRY_SIZE > max_end:
        raise FormatError("Zbyt wiele wpisów Menu dla bufora INF1.")
    buf = bytearray(raw_inf1)
    if clear_end > INF1_MENU_OFFSET:
        buf[INF1_MENU_OFFSET:clear_end] = b"\xFF" * (clear_end - INF1_MENU_OFFSET)
    for idx, entry in enumerate(entries):
        rec = serialize_menu_entry(replace(entry, index=idx))
        off = INF1_MENU_OFFSET + idx * INF1_ENTRY_SIZE
        buf[off : off + INF1_ENTRY_SIZE] = rec
    return bytes(buf)


_MINI_FONT_3X5: dict[str, tuple[str, ...]] = {
    "A": ("010", "101", "111", "101", "101"),
    "B": ("110", "101", "110", "101", "110"),
    "C": ("011", "100", "100", "100", "011"),
    "D": ("110", "101", "101", "101", "110"),
    "E": ("111", "100", "110", "100", "111"),
    "F": ("111", "100", "110", "100", "100"),
    "G": ("011", "100", "101", "101", "011"),
    "H": ("101", "101", "111", "101", "101"),
    "I": ("111", "010", "010", "010", "111"),
    "J": ("001", "001", "001", "101", "010"),
    "K": ("101", "101", "110", "101", "101"),
    "L": ("100", "100", "100", "100", "111"),
    "M": ("101", "111", "111", "101", "101"),
    "N": ("101", "111", "111", "111", "101"),
    "O": ("010", "101", "101", "101", "010"),
    "P": ("110", "101", "110", "100", "100"),
    "Q": ("010", "101", "101", "111", "011"),
    "R": ("110", "101", "110", "101", "101"),
    "S": ("011", "100", "010", "001", "110"),
    "T": ("111", "010", "010", "010", "010"),
    "U": ("101", "101", "101", "101", "111"),
    "V": ("101", "101", "101", "101", "010"),
    "W": ("101", "101", "111", "111", "101"),
    "X": ("101", "101", "010", "101", "101"),
    "Y": ("101", "101", "010", "010", "010"),
    "Z": ("111", "001", "010", "100", "111"),
    "0": ("111", "101", "101", "101", "111"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("110", "001", "010", "100", "111"),
    "3": ("110", "001", "010", "001", "110"),
    "4": ("101", "101", "111", "001", "001"),
    "5": ("111", "100", "110", "001", "110"),
    "6": ("011", "100", "111", "101", "111"),
    "7": ("111", "001", "010", "010", "010"),
    "8": ("111", "101", "111", "101", "111"),
    "9": ("111", "101", "111", "001", "110"),
    " ": ("000", "000", "000", "000", "000"),
    ".": ("000", "000", "000", "000", "010"),
    "-": ("000", "000", "111", "000", "000"),
    "_": ("000", "000", "000", "000", "111"),
}


def render_text_icon_30x19(label: str) -> bytes:
    """Render a framed 30x19 monochrome 1-bpp BMP pixel block (76 B, 1=white, 0=black)."""
    grid = [[1] * INF1_ICON_WIDTH for _ in range(INF1_ICON_HEIGHT)]
    for x in range(1, INF1_ICON_WIDTH - 1):
        grid[0][x] = 0
        grid[INF1_ICON_HEIGHT - 1][x] = 0
    for y in range(1, INF1_ICON_HEIGHT - 1):
        grid[y][0] = 0
        grid[y][INF1_ICON_WIDTH - 1] = 0

    clean = "".join(c if c in _MINI_FONT_3X5 else " " for c in (label or "ADDIN").upper())[:12].strip() or "ADDIN"
    lines = [clean[:6]] if len(clean) <= 6 else [clean[:6], clean[6:12]]
    total_h = len(lines) * 5 + (len(lines) - 1) * 2
    y_start = (INF1_ICON_HEIGHT - total_h) // 2

    for li, text_line in enumerate(lines):
        line_w = len(text_line) * 4 - 1
        x_start = (INF1_ICON_WIDTH - line_w) // 2
        y0 = y_start + li * 7
        for ci, ch in enumerate(text_line):
            glyph = _MINI_FONT_3X5.get(ch, _MINI_FONT_3X5[" "])
            gx0 = x_start + ci * 4
            for gy, row in enumerate(glyph):
                for gx, bit in enumerate(row):
                    if bit == "1":
                        px, py = gx0 + gx, y0 + gy
                        if 1 <= px < INF1_ICON_WIDTH - 1 and 1 <= py < INF1_ICON_HEIGHT - 1:
                            grid[py][px] = 0

    out = bytearray(INF1_ICON_BMP_BYTES)
    for y in range(INF1_ICON_HEIGHT):
        bmp_row = INF1_ICON_HEIGHT - 1 - y
        for x in range(INF1_ICON_WIDTH):
            if grid[y][x]:
                out[bmp_row * 4 + (x >> 3)] |= 0x80 >> (x & 7)
    return bytes(out)


def blit_inf1_icon(raw_inf1: bytes, index: int, bmp_76: bytes) -> bytes:
    """Blit a 76-byte 30x19 1-bpp icon into INF1 + 0x6000 using Casio AFX 2.0 LCD strip layout."""
    if index < 8 or len(bmp_76) != INF1_ICON_BMP_BYTES:
        return raw_inf1
    page = (index - 8) // 4
    col = index & 3
    ebp_off = INF1_ICON_OFFSET + page * INF1_ICON_PAGE_SIZE
    if len(raw_inf1) < ebp_off + INF1_ICON_PAGE_SIZE:
        return raw_inf1

    buf = bytearray(raw_inf1)
    if col == 0 and page >= 1:
        cur_page = buf[ebp_off : ebp_off + INF1_ICON_PAGE_SIZE]
        if all(b == 0xFF for b in cur_page) or all(b == 0x00 for b in cur_page):
            prev_off = ebp_off - INF1_ICON_PAGE_SIZE
            for c in range(0, INF1_ICON_PAGE_SIZE, 0x40):
                for r in range(0x39, 0x40):
                    buf[ebp_off + c + r] = buf[prev_off + c + r]
                for r in range(0x26):
                    buf[ebp_off + c + r + 0x13] = buf[prev_off + c + r]
                for r in range(0x13):
                    buf[ebp_off + c + r] = 0x00

    s10 = col + 8
    row_group = s10 // 4
    for y in range(INF1_ICON_HEIGHT):
        ecx = (19 * row_group + y + 7) ^ 0x3F
        src_row = (INF1_ICON_HEIGHT - 1 - y) * 4
        for x in range(INF1_ICON_WIDTH):
            is_white = bool(bmp_76[src_row + (x >> 3)] & (0x80 >> (x & 7)))
            edi = ((col * 30 + x) ^ 0x78) & 0xFFF8
            byte_off = ebp_off + edi * 8 + ecx
            mask = 1 << ((~(x - 2 * s10)) & 7)
            if is_white:
                buf[byte_off] &= (~mask) & 0xFF
            else:
                buf[byte_off] |= mask
    return bytes(buf)


def clear_inf1_icon(raw_inf1: bytes, index: int) -> bytes:
    """Clear a 30x19 icon slot in INF1 + 0x6000 to white/empty."""
    return blit_inf1_icon(raw_inf1, index, b"\xFF" * INF1_ICON_BMP_BYTES)


def extract_inf1_icon(raw_inf1: bytes, index: int) -> bytes | None:
    """Extract a 76-byte 30x19 1-bpp icon from INF1 + 0x6000 (inverse of blit_inf1_icon)."""
    if index < 8:
        return None
    page = (index - 8) // 4
    col = index & 3
    ebp_off = INF1_ICON_OFFSET + page * INF1_ICON_PAGE_SIZE
    if len(raw_inf1) < ebp_off + INF1_ICON_PAGE_SIZE:
        return None

    s10 = col + 8
    row_group = s10 // 4
    out = bytearray(INF1_ICON_BMP_BYTES)
    for y in range(INF1_ICON_HEIGHT):
        ecx = (19 * row_group + y + 7) ^ 0x3F
        dst_row = (INF1_ICON_HEIGHT - 1 - y) * 4
        for x in range(INF1_ICON_WIDTH):
            edi = ((col * 30 + x) ^ 0x78) & 0xFFF8
            byte_off = ebp_off + edi * 8 + ecx
            mask = 1 << ((~(x - 2 * s10)) & 7)
            if (raw_inf1[byte_off] & mask) == 0:
                out[dst_row + (x >> 3)] |= 0x80 >> (x & 7)
    return bytes(out)


def _sync_shifted_icons(
    old_inf1: bytes,
    updated_inf1: bytes,
    moved_pairs: Sequence[tuple[int, int]],
    old_count: int,
    new_count: int,
) -> bytes:
    """Move 30x19 icons in INF1 + 0x6000 when menu entries shift indices, and clear trailing slots."""
    extracted: list[tuple[int, bytes]] = []
    for old_idx, new_idx in moved_pairs:
        if old_idx != new_idx and old_idx >= 8:
            bmp = extract_inf1_icon(old_inf1, old_idx)
            if bmp is not None:
                extracted.append((new_idx, bmp))
    buf = updated_inf1
    for new_idx, bmp in extracted:
        buf = blit_inf1_icon(buf, new_idx, bmp)
    for idx in range(new_count, old_count):
        buf = clear_inf1_icon(buf, idx)
    return buf


def has_inf1_note_table(raw_inf1: bytes) -> bool:
    """Return True if raw_inf1 contains the Casio NOTE Flash partition table at 0x4906."""
    min_len = INF1_NOTE_TABLE_OFFSET + len(FLASH_DRIVE_LETTERS) * INF1_NOTE_ENTRY_SIZE
    if len(raw_inf1) < min_len:
        return False
    return raw_inf1[INF1_NOTE_HEADER_OFFSET + 2 : INF1_NOTE_HEADER_OFFSET + 6] == INF1_NOTE_MAGIC


def _note_start_letter(raw_inf1: bytes) -> str:
    """Read start drive letter from INF1 NOTE header (fallback 'L')."""
    if len(raw_inf1) <= INF1_NOTE_HEADER_OFFSET + 6:
        return "L"
    b = raw_inf1[INF1_NOTE_HEADER_OFFSET + 6]
    return chr(b) if 0x41 <= b <= 0x5A else "L"


def parse_inf1_note_table(raw_inf1: bytes) -> list[NoteSlotEntry] | None:
    """Parse 6x 16-byte Flash partition records at INF1 + 0x4926, or None if NOTE is absent."""
    if not has_inf1_note_table(raw_inf1):
        return None
    entries: list[NoteSlotEntry] = []
    for idx in range(len(FLASH_DRIVE_LETTERS)):
        off = INF1_NOTE_TABLE_OFFSET + idx * INF1_NOTE_ENTRY_SIZE
        rec = raw_inf1[off : off + INF1_NOTE_ENTRY_SIZE]
        occupied = rec[0] == 0x01
        name = _cstr(rec[1:9]) if occupied else ""
        seg_id = rec[12] if occupied else 0
        entries.append(
            NoteSlotEntry(
                slot_index=idx,
                occupied=occupied,
                name=name,
                seg_id=seg_id,
            )
        )
    return entries


def serialize_note_entry(entry: NoteSlotEntry) -> bytes:
    """Serialize a NoteSlotEntry into an exact 16-byte INF1 + 0x4926 record."""
    rec = bytearray(INF1_NOTE_ENTRY_SIZE)
    if not entry.occupied:
        return bytes(rec)
    rec[0] = 0x01
    raw_name = entry.name.encode("ascii", errors="replace")[:8]
    rec[1 : 1 + len(raw_name)] = raw_name
    rec[9] = 0x01
    rec[10] = 0x10
    rec[11] = 0x00
    rec[12] = entry.seg_id & 0xFF
    rec[13] = entry.seg_id & 0xFF
    return bytes(rec)


def write_inf1_note_table(raw_inf1: bytes, note_entries: Sequence[NoteSlotEntry]) -> bytes:
    """Write 6 NoteSlotEntry records into INF1 + 0x4926, preserving length."""
    if not has_inf1_note_table(raw_inf1):
        raise FormatError("Bufor INF1 nie zawiera tablicy partycji NOTE.")
    buf = bytearray(raw_inf1)
    for idx in range(len(FLASH_DRIVE_LETTERS)):
        entry = (
            note_entries[idx]
            if idx < len(note_entries)
            else NoteSlotEntry(slot_index=idx, occupied=False, name="", seg_id=0)
        )
        off = INF1_NOTE_TABLE_OFFSET + idx * INF1_NOTE_ENTRY_SIZE
        buf[off : off + INF1_NOTE_ENTRY_SIZE] = serialize_note_entry(entry)
    return bytes(buf)


def compute_note_dos_drives(
    note_entries: Sequence[NoteSlotEntry],
    start_letter: str = "L",
) -> dict[int, str]:
    """Compute physical slot_index -> DOS drive letter ('L'..) matching Casio add-in.exe."""
    cur = ord(start_letter.upper()[:1] or "L")
    prev_seg = INF1_NOTE_SEG_ID_BASE
    slot_to_dos: dict[int, str] = {}
    for entry in note_entries:
        if not entry.occupied:
            continue
        if entry.seg_id != prev_seg:
            cur += 1
            prev_seg = entry.seg_id
        slot_to_dos[entry.slot_index] = chr(cur)
    return slot_to_dos


def _dos_to_owner_slot_map(
    note_entries: Sequence[NoteSlotEntry],
    dos_map: dict[int, str],
) -> dict[str, int]:
    """Map each DOS drive letter to the first physical slot_index that owns it."""
    dos_to_owner: dict[str, int] = {}
    for entry in note_entries:
        if entry.occupied and entry.slot_index in dos_map:
            dos_to_owner.setdefault(dos_map[entry.slot_index], entry.slot_index)
    return dos_to_owner


def _tag_entries_with_owner_slot(
    entries: Sequence[MenuEntry],
    dos_to_owner: dict[str, int],
) -> list[tuple[MenuEntry, int | None]]:
    """Pair each MenuEntry with its physical owner slot_index (or None for ROM apps A:-K:)."""
    tagged: list[tuple[MenuEntry, int | None]] = []
    for entry in entries:
        drv = entry.drive_path.strip().upper()
        if len(drv) >= 2 and drv[1] == ":" and drv[0] in FLASH_DRIVE_LETTERS:
            owner = dos_to_owner.get(drv[0], FLASH_DRIVE_LETTERS.index(drv[0]))
            tagged.append((entry, owner))
        else:
            tagged.append((entry, None))
    return tagged


def init_inf1_note_table(raw_inf1: bytes) -> bytes:
    """Initialize Casio NOTE header & partition table at 0x4906..0x4A06 when wiped to 0xFF."""
    note_end = INF1_NOTE_TABLE_OFFSET + INF1_NOTE_TOTAL_SLOTS * INF1_NOTE_ENTRY_SIZE
    if len(raw_inf1) < note_end:
        raise FormatError("Bufor INF1 jest za krótki dla tablicy partycji NOTE.")
    if has_inf1_note_table(raw_inf1):
        return raw_inf1

    entries = parse_inf1_menu_entries(raw_inf1)
    rom_count = sum(1 for e in entries if e.flags == 1) or 14

    buf = bytearray(raw_inf1)
    buf[INF1_NOTE_HEADER_OFFSET : INF1_NOTE_HEADER_OFFSET + 32] = (
        b"\xFF\xFFNOTE\x4C\x06\x12\x00\x00\x00"
        + bytes([rom_count & 0xFF])
        + b"\x00" * 19
    )
    buf[INF1_NOTE_TABLE_OFFSET:note_end] = b"\x00" * (
        INF1_NOTE_TOTAL_SLOTS * INF1_NOTE_ENTRY_SIZE
    )

    note_slots = [
        NoteSlotEntry(slot_index=i, occupied=False, name="", seg_id=0)
        for i in range(len(FLASH_DRIVE_LETTERS))
    ]
    for entry in entries:
        if entry.flags == 1:
            continue
        drv = entry.drive_path.strip().upper()
        if len(drv) >= 2 and drv[1] == ":" and drv[0] in FLASH_DRIVE_LETTERS:
            idx = FLASH_DRIVE_LETTERS.index(drv[0])
            stem = Path(entry.exe_name).stem[:8].upper() or "ADDIN"
            note_slots[idx] = NoteSlotEntry(
                slot_index=idx,
                occupied=True,
                name=stem,
                seg_id=INF1_NOTE_SEG_ID_BASE + idx,
            )
    return write_inf1_note_table(bytes(buf), note_slots)


def add_or_replace_inf1_drive_entry(
    raw_inf1: bytes,
    drive: str,
    exe_name: str,
    version: str = "1.00",
    icon_name: str = "",
    icon_bmp_76: bytes | None = None,
    drive_count: int = 1,
) -> bytes:
    """Add or replace a Main Menu entry for user drive L:-Q:, preserving ROM entries (A:-K:)."""
    letter = normalize_drive_letter(drive)
    clean_exe = Path(exe_name).name.upper()[:12]
    stem = Path(clean_exe).stem[:8].upper() or "ADDIN"
    clean_icon = (icon_name or f"{stem}.BMP").upper()[:12]

    old_note = parse_inf1_note_table(raw_inf1)
    note_end = INF1_NOTE_TABLE_OFFSET + INF1_NOTE_TOTAL_SLOTS * INF1_NOTE_ENTRY_SIZE
    if (
        old_note is None
        and len(raw_inf1) >= note_end
        and all(b == 0xFF for b in raw_inf1[INF1_NOTE_HEADER_OFFSET:note_end])
        and any(e.flags == 1 for e in parse_inf1_menu_entries(raw_inf1))
    ):
        raw_inf1 = init_inf1_note_table(raw_inf1)
        old_note = parse_inf1_note_table(raw_inf1)

    if old_note is None:
        prefix = f"{letter}:"
        entries = parse_inf1_menu_entries(raw_inf1)
        kept: list[MenuEntry] = []
        moved_pairs: list[tuple[int, int]] = []
        for old_idx, entry in enumerate(entries):
            if entry.drive_path.strip().upper().startswith(prefix):
                continue
            moved_pairs.append((old_idx, len(kept)))
            kept.append(entry)
        kept.append(
            MenuEntry(
                index=len(kept),
                flags=2,
                version=version,
                exe_name=clean_exe,
                drive_path=f"{letter}:\\",
                icon_name=clean_icon,
                title=stem,
            )
        )
        updated = update_inf1_menu(raw_inf1, kept)
        updated = _sync_shifted_icons(
            raw_inf1, updated, moved_pairs, len(entries), len(kept)
        )
        entry_idx = len(kept) - 1
        bmp_data = (
            icon_bmp_76
            if (icon_bmp_76 is not None and len(icon_bmp_76) == INF1_ICON_BMP_BYTES)
            else render_text_icon_30x19(stem)
        )
        return blit_inf1_icon(updated, entry_idx, bmp_data)

    start_ltr = _note_start_letter(raw_inf1)
    old_dos_map = compute_note_dos_drives(old_note, start_ltr)
    old_dos_to_owner = _dos_to_owner_slot_map(old_note, old_dos_map)
    entries = parse_inf1_menu_entries(raw_inf1)
    tagged = _tag_entries_with_owner_slot(entries, old_dos_to_owner)

    start_idx = FLASH_DRIVE_LETTERS.index(letter)
    end_idx = min(len(FLASH_DRIVE_LETTERS), start_idx + max(1, drive_count))
    target_slots = set(range(start_idx, end_idx))

    new_note = list(old_note)
    for slot_idx in target_slots:
        new_note[slot_idx] = NoteSlotEntry(
            slot_index=slot_idx,
            occupied=True,
            name=stem[:8],
            seg_id=INF1_NOTE_SEG_ID_BASE + start_idx,
        )

    new_dos_map = compute_note_dos_drives(new_note, start_ltr)
    kept: list[MenuEntry] = []
    moved_pairs: list[tuple[int, int]] = []
    for old_idx, (entry, owner_slot) in enumerate(tagged):
        if owner_slot is None:
            moved_pairs.append((old_idx, len(kept)))
            kept.append(entry)
        elif owner_slot in target_slots:
            continue
        elif owner_slot in new_dos_map:
            moved_pairs.append((old_idx, len(kept)))
            kept.append(replace(entry, drive_path=f"{new_dos_map[owner_slot]}:\\"))
        else:
            moved_pairs.append((old_idx, len(kept)))
            kept.append(entry)

    new_dos_letter = new_dos_map.get(start_idx, letter)
    kept.append(
        MenuEntry(
            index=len(kept),
            flags=2,
            version=version,
            exe_name=clean_exe,
            drive_path=f"{new_dos_letter}:\\",
            icon_name=clean_icon,
            title=stem,
        )
    )
    updated = write_inf1_note_table(raw_inf1, new_note)
    updated = update_inf1_menu(updated, kept)
    updated = _sync_shifted_icons(
        raw_inf1, updated, moved_pairs, len(entries), len(kept)
    )
    entry_idx = len(kept) - 1
    bmp_data = (
        icon_bmp_76
        if (icon_bmp_76 is not None and len(icon_bmp_76) == INF1_ICON_BMP_BYTES)
        else render_text_icon_30x19(stem)
    )
    return blit_inf1_icon(updated, entry_idx, bmp_data)


def remove_inf1_drive_entry(
    raw_inf1: bytes,
    drive: str,
    drive_count: int = 1,
) -> bytes:
    """Remove Main Menu entries for user drive L:-Q:, preserving ROM entries (A:-K:)."""
    letter = normalize_drive_letter(drive)
    old_note = parse_inf1_note_table(raw_inf1)
    if old_note is None:
        prefix = f"{letter}:"
        entries = parse_inf1_menu_entries(raw_inf1)
        kept: list[MenuEntry] = []
        moved_pairs: list[tuple[int, int]] = []
        for old_idx, entry in enumerate(entries):
            if entry.drive_path.strip().upper().startswith(prefix):
                continue
            moved_pairs.append((old_idx, len(kept)))
            kept.append(entry)
        updated = update_inf1_menu(raw_inf1, kept)
        return _sync_shifted_icons(
            raw_inf1, updated, moved_pairs, len(entries), len(kept)
        )

    start_ltr = _note_start_letter(raw_inf1)
    old_dos_map = compute_note_dos_drives(old_note, start_ltr)
    old_dos_to_owner = _dos_to_owner_slot_map(old_note, old_dos_map)
    entries = parse_inf1_menu_entries(raw_inf1)
    tagged = _tag_entries_with_owner_slot(entries, old_dos_to_owner)

    start_idx = FLASH_DRIVE_LETTERS.index(letter)
    end_idx = min(len(FLASH_DRIVE_LETTERS), start_idx + max(1, drive_count))
    target_slots = set(range(start_idx, end_idx))
    if old_note[start_idx].occupied:
        owner_seg = old_note[start_idx].seg_id
        for n in old_note:
            if n.occupied and n.seg_id == owner_seg:
                target_slots.add(n.slot_index)

    new_note = list(old_note)
    for slot_idx in target_slots:
        new_note[slot_idx] = NoteSlotEntry(
            slot_index=slot_idx, occupied=False, name="", seg_id=0
        )

    new_dos_map = compute_note_dos_drives(new_note, start_ltr)
    kept: list[MenuEntry] = []
    moved_pairs: list[tuple[int, int]] = []
    for old_idx, (entry, owner_slot) in enumerate(tagged):
        if owner_slot is None:
            moved_pairs.append((old_idx, len(kept)))
            kept.append(entry)
        elif owner_slot in target_slots:
            continue
        elif owner_slot in new_dos_map:
            moved_pairs.append((old_idx, len(kept)))
            kept.append(replace(entry, drive_path=f"{new_dos_map[owner_slot]}:\\"))
        else:
            moved_pairs.append((old_idx, len(kept)))
            kept.append(entry)

    updated = write_inf1_note_table(raw_inf1, new_note)
    updated = update_inf1_menu(updated, kept)
    return _sync_shifted_icons(
        raw_inf1, updated, moved_pairs, len(entries), len(kept)
    )


def move_inf1_drive_entry(raw_inf1: bytes, src_drive: str, dst_drive: str) -> bytes:
    """Update INF1 Menu and NOTE partition table when moving a drive from src_drive to dst_drive."""
    src = normalize_drive_letter(src_drive)
    dst = normalize_drive_letter(dst_drive)
    old_note = parse_inf1_note_table(raw_inf1)
    if old_note is None:
        entries = parse_inf1_menu_entries(raw_inf1)
        src_prefix = f"{src}:"
        rebound = [
            replace(e, drive_path=f"{dst}:\\")
            if e.drive_path.strip().upper().startswith(src_prefix)
            else e
            for e in entries
        ]
        return update_inf1_menu(raw_inf1, rebound)

    start_ltr = _note_start_letter(raw_inf1)
    old_dos_map = compute_note_dos_drives(old_note, start_ltr)
    old_dos_to_owner = _dos_to_owner_slot_map(old_note, old_dos_map)
    entries = parse_inf1_menu_entries(raw_inf1)
    tagged = _tag_entries_with_owner_slot(entries, old_dos_to_owner)

    src_idx = FLASH_DRIVE_LETTERS.index(src)
    dst_idx = FLASH_DRIVE_LETTERS.index(dst)
    new_note = list(old_note)
    src_entry = old_note[src_idx]
    new_note[dst_idx] = NoteSlotEntry(
        slot_index=dst_idx,
        occupied=src_entry.occupied,
        name=src_entry.name,
        seg_id=(INF1_NOTE_SEG_ID_BASE + dst_idx) if src_entry.occupied else 0,
    )
    new_note[src_idx] = NoteSlotEntry(
        slot_index=src_idx, occupied=False, name="", seg_id=0
    )

    new_dos_map = compute_note_dos_drives(new_note, start_ltr)
    rebound: list[MenuEntry] = []
    for entry, owner_slot in tagged:
        if owner_slot is None:
            rebound.append(entry)
        else:
            mapped_slot = dst_idx if owner_slot == src_idx else owner_slot
            if mapped_slot in new_dos_map:
                rebound.append(replace(entry, drive_path=f"{new_dos_map[mapped_slot]}:\\"))
            else:
                rebound.append(entry)

    updated = write_inf1_note_table(raw_inf1, new_note)
    return update_inf1_menu(updated, rebound)


def parse_inf1_slots(raw_inf1: bytes) -> list[FlashDriveSlot]:
    """Parse INF1 payload into 6 FlashDriveSlot entries (L:-Q:)."""
    entries = parse_inf1_menu_entries(raw_inf1)
    note = parse_inf1_note_table(raw_inf1)
    if note is not None:
        start_ltr = _note_start_letter(raw_inf1)
        dos_map = compute_note_dos_drives(note, start_ltr)
        by_dos_drive: dict[str, list[MenuEntry]] = {
            letter: [] for letter in FLASH_DRIVE_LETTERS
        }
        for entry in entries:
            drive_upper = entry.drive_path.strip().upper()
            if len(drive_upper) >= 2 and drive_upper[1] == ":" and drive_upper[0] in by_dos_drive:
                by_dos_drive[drive_upper[0]].append(entry)

        slots: list[FlashDriveSlot] = []
        for idx, letter in enumerate(FLASH_DRIVE_LETTERS):
            seg = DRIVE_TO_SEGMENT[letter].decode("ascii")
            n_entry = note[idx]
            if not n_entry.occupied:
                slots.append(
                    FlashDriveSlot(
                        letter=letter,
                        segment=seg,
                        status="Wolny",
                        name="",
                        size_bytes=0,
                    )
                )
                continue

            group = [
                n.slot_index
                for n in note
                if n.occupied and n.seg_id == n_entry.seg_id
            ]
            owner_idx = group[0] if group else idx
            owner_letter = FLASH_DRIVE_LETTERS[owner_idx]
            dos_letter = dos_map.get(idx, owner_letter)
            matched = by_dos_drive.get(dos_letter, [])
            if matched:
                base_name = ", ".join(
                    f"{m.exe_name} (v{m.version})" if m.version else m.exe_name
                    for m in matched
                )
            else:
                base_name = n_entry.name or f"ADDIN_{letter}"

            if idx == owner_idx:
                display_name = (
                    f"{base_name} [DOS {dos_letter}:]"
                    if dos_letter != letter
                    else base_name
                )
                slots.append(
                    FlashDriveSlot(
                        letter=letter,
                        segment=seg,
                        status="Zajęty",
                        name=display_name,
                        size_bytes=max(1, len(group)) * FLASH_DRIVE_SIZE,
                    )
                )
            else:
                part = group.index(idx) + 1 if idx in group else 2
                slots.append(
                    FlashDriveSlot(
                        letter=letter,
                        segment=seg,
                        status=f"Zajęty (cz. {part})",
                        name=f"{base_name} (z {owner_letter}:)",
                        size_bytes=FLASH_DRIVE_SIZE,
                    )
                )
        return slots

    if entries:
        by_drive: dict[str, list[MenuEntry]] = {letter: [] for letter in FLASH_DRIVE_LETTERS}
        for entry in entries:
            drive_upper = entry.drive_path.strip().upper()
            if len(drive_upper) >= 2 and drive_upper[1] == ":" and drive_upper[0] in by_drive:
                by_drive[drive_upper[0]].append(entry)
        slots: list[FlashDriveSlot] = []
        for letter in FLASH_DRIVE_LETTERS:
            seg = DRIVE_TO_SEGMENT[letter].decode("ascii")
            matched = by_drive[letter]
            if matched:
                names = ", ".join(
                    f"{m.exe_name} (v{m.version})" if m.version else m.exe_name
                    for m in matched
                )
                slots.append(
                    FlashDriveSlot(
                        letter=letter,
                        segment=seg,
                        status="Zajęty",
                        name=names,
                        size_bytes=FLASH_DRIVE_SIZE,
                    )
                )
            else:
                slots.append(
                    FlashDriveSlot(
                        letter=letter,
                        segment=seg,
                        status="Wolny",
                        name="",
                        size_bytes=0,
                    )
                )
        return slots

    slots = []
    if not raw_inf1:
        default_status = "Nieznany (brak danych INF1)"
        has_data = False
    elif all(b == 0xFF for b in raw_inf1):
        default_status = "Wolny (0xFF)"
        has_data = False
    else:
        default_status = "Odczytano INF1"
        has_data = True

    for idx, letter in enumerate(FLASH_DRIVE_LETTERS):
        seg = DRIVE_TO_SEGMENT[letter].decode("ascii")
        name = ""
        size_bytes = 0
        status = default_status
        if has_data:
            block_start = idx * 16
            if block_start + 16 <= len(raw_inf1):
                chunk = raw_inf1[block_start : block_start + 16]
                if any(b not in (0x00, 0xFF) for b in chunk):
                    printable = "".join(chr(b) if 32 <= b <= 126 else "" for b in chunk).strip()
                    if printable:
                        name = printable[:12]
                        status = "Zajęty"
        slots.append(
            FlashDriveSlot(
                letter=letter,
                segment=seg,
                status=status,
                name=name,
                size_bytes=size_bytes,
            )
        )
    return slots
