"""CAS100 Flash Add-In manager for Casio Algebra FX 2.0 / 2.0 PLUS (drives L:-Q: / FR00-FR05)."""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, replace
from typing import Callable, Literal

from afx20.cfx import (
    DLRDISK_BOOT_HEADER,
    DLRDISK_MAX_EXE_SIZE,
    SZDD_MAGIC,
    AddInImageInfo,
    PreparedAddIn,
    _dlrdisk_fat12_layout,
    _extract_bmp_from_blob,
    build_dlrdisk_image,
    decompress_szdd,
    extract_bmp_from_dlrdisk,
    extract_exe_name_from_dlrdisk,
    inspect_addin_file,
    parse_dlrdisk_drive_count,
    prepare_addin_payload,
)
from afx20.exceptions import CasioError, FormatError, ProtocolError, TransferTimeoutError
from afx20.formats import FLASH_PAD_BYTE, FLASH_SECTOR_SIZE, chunk_flash_image
from afx20.inf1 import (
    DRIVE_TO_SEGMENT,
    DRIVE_TO_WRITE_SEGMENT,
    FLASH_DRIVE_LETTERS,
    FLASH_DRIVE_SIZE,
    INF1_ENTRY_SIZE,
    INF1_ICON_BMP_BYTES,
    INF1_ICON_HEIGHT,
    INF1_ICON_OFFSET,
    INF1_ICON_PAGE_SIZE,
    INF1_ICON_WIDTH,
    INF1_MENU_OFFSET,
    SEGMENT_TO_DRIVE,
    FlashDriveSlot,
    MenuEntry,
    add_or_replace_inf1_drive_entry,
    blit_inf1_icon,
    clear_inf1_icon,
    move_inf1_drive_entry,
    normalize_drive_letter,
    parse_inf1_menu_entries,
    parse_inf1_slots,
    remove_inf1_drive_entry,
    render_text_icon_30x19,
    serialize_menu_entry,
    update_inf1_menu,
)
from afx20.transport import (
    ACK,
    CAS100_HEADER_BODY_SIZE,
    FRAME_START,
    SEGMENT_FRAME_START,
    SerialTransport,
    calculate_checksum,
    format_hexdump,
)


@dataclass(frozen=True)
class ModelInfo:
    """Parsed CAS100 MDL1 calculator identification."""

    model_id: str
    baudrate: str
    parity: str
    rom_version: str
    raw_body: bytes


@dataclass(frozen=True)
class FlashInfo:
    """Combined calculator MDL1 and Flash slot probe result."""

    model: ModelInfo
    slots: list[FlashDriveSlot]
    raw_inf1: bytes


def parse_mdl1(body: bytes) -> ModelInfo:
    """Parse 38-byte CAS100 MDL1 header body."""
    if len(body) != CAS100_HEADER_BODY_SIZE or not body.startswith(b"MDL1"):
        raise ProtocolError(
            f"Oczekiwano 38-bajtowego nagłówka MDL1, otrzymano {len(body)} B ({body[:4]!r})"
        )
    model_id = body[4:10].split(b"\xFF", 1)[0].split(b"\x00", 1)[0].decode("ascii", errors="replace")
    baud_raw = body[10:16].decode("ascii", errors="replace").lstrip("0") or "0"
    parity = body[16:17].decode("ascii", errors="replace")
    rom_version = body[17:21].split(b"\xFF", 1)[0].split(b"\x00", 1)[0].decode("ascii", errors="replace")
    return ModelInfo(
        model_id=model_id,
        baudrate=baud_raw,
        parity=parity,
        rom_version=rom_version,
        raw_body=body,
    )


def _check_dt4(data_type: bytes) -> bytes:
    if len(data_type) != 4:
        raise ProtocolError(f"data_type must be 4 bytes, got {len(data_type)}")
    return data_type


def build_req1_body(data_type: bytes) -> bytes:
    """Build 38-byte CAS100 REQ1 header body."""
    return b"REQ1" + _check_dt4(data_type) + b"\xFF" * 30


def build_req2_body(
    data_type: bytes, offset: int = 0, size: int = FLASH_DRIVE_SIZE
) -> bytes:
    """Build 38-byte CAS100 REQ2 header body (Big-Endian offset & size)."""
    return b"REQ2" + _check_dt4(data_type) + struct.pack(">II", offset, size) + b"\xFF" * 22


def build_adn1_body(
    data_type: bytes, size: int, sector_size: int = FLASH_SECTOR_SIZE
) -> bytes:
    """Build 38-byte CAS100 ADN1 header body matching Casio add-in.exe (sector_size, count, size)."""
    sector_count = max(1, math.ceil(size / sector_size))
    return (
        b"ADN1"
        + _check_dt4(data_type)
        + struct.pack(">III", sector_size, sector_count, size)
        + b"\xFF" * 18
    )


def build_adn2_body(
    data_type: bytes, offset: int, size: int, total_size: int | None = None
) -> bytes:
    """Build 38-byte CAS100 ADN2 header body (3x Big-Endian uint32: offset, size, total)."""
    tot = size if total_size is None else total_size
    return b"ADN2" + _check_dt4(data_type) + struct.pack(">III", offset, size, tot) + b"\xFF" * 18


def build_fcl1_body(data_type: bytes) -> bytes:
    """Build 38-byte CAS100 FCL1 (Flash clear/erase) header body."""
    return b"FCL1" + _check_dt4(data_type) + b"\xFF" * 30


def build_fmv1_body(src_type: bytes, dst_type: bytes) -> bytes:
    """Build 38-byte CAS100 FMV1 (Flash move) header body."""
    src = _check_dt4(src_type)
    if len(dst_type) > 8:
        raise ProtocolError(f"dst_type too long: {len(dst_type)} > 8")
    dst = dst_type.ljust(8, b"\xFF")
    return b"FMV1" + src + dst + b"\xFF" * 22


def _parse_otp1_size(resp_hdr: bytes) -> int:
    """Parse payload size from OTP1 / OTP2 (Big-Endian) or ADN1 (LE/BE) header."""
    if len(resp_hdr) < 12:
        return 0
    if resp_hdr[:4] == b"OTP1":
        return struct.unpack(">I", resp_hdr[8:12])[0]
    if resp_hdr[:4] == b"OTP2" and len(resp_hdr) >= 16:
        return struct.unpack(">I", resp_hdr[12:16])[0]
    if resp_hdr[:4] == b"ADN1":
        if len(resp_hdr) >= 20 and resp_hdr[16:20] != b"\xFF\xFF\xFF\xFF":
            (tot_be,) = struct.unpack(">I", resp_hdr[16:20])
            if 0 < tot_be <= 786432:
                return tot_be
        (le_size,) = struct.unpack("<I", resp_hdr[8:12])
        if 0 < le_size <= 262144:
            return le_size
        (be_size,) = struct.unpack(">I", resp_hdr[8:12])
        if 0 < be_size <= 262144:
            return be_size
    return 0


class FlashManager:
    """High-level CAS100 Flash Add-In manager for Casio Algebra FX 2.0 / 2.0 PLUS."""

    def __init__(self, transport: SerialTransport) -> None:
        self.transport = transport

    def probe(
        self,
        on_progress: Callable[[int, int, str], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
        detect_spans: bool = True,
    ) -> FlashInfo:
        """Handshake with calculator, parse MDL1, and optionally query INF1."""
        log_fn = (lambda msg: on_progress(0, 2, msg)) if on_progress else None
        mdl1_body = self.transport.cas100_handshake_as_sender(
            on_log=log_fn, should_cancel=should_cancel
        )
        model = parse_mdl1(mdl1_body)
        if on_progress:
            on_progress(1, 2, f"Wykryto: {model.model_id} ROM {model.rom_version} ({model.baudrate} bps)")

        raw_inf1 = b""
        slots: list[FlashDriveSlot] = []
        try:
            resp_hdr = self.transport.send_cas100_request(
                build_req1_body(b"INF1"), on_log=log_fn, should_cancel=should_cancel
            )
            if on_progress:
                on_progress(1, 2, f"Odpowiedź INF1 ({resp_hdr[:8]!r}): {resp_hdr.hex().upper()}")
            inf_size = _parse_otp1_size(resp_hdr)
            if 0 < inf_size <= 262144:
                if on_progress:
                    on_progress(0, inf_size, f"Odbieranie INF1 ({inf_size} B)...")
                raw_inf1 = self.transport.receive_frame(
                    inf_size,
                    on_bytes=(
                        (lambda got, tot: on_progress(got, max(1, tot), ""))
                        if on_progress
                        else None
                    ),
                    should_cancel=should_cancel,
                    send_ack=False,
                )
                if on_progress:
                    if all(b == 0xFF for b in raw_inf1):
                        on_progress(
                            inf_size,
                            inf_size,
                            f"INF1 ({len(raw_inf1)} B): pusty (same 0xFF — brak zainstalowanych Add-Inów)",
                        )
                    else:
                        entries = parse_inf1_menu_entries(raw_inf1)
                        if entries:
                            rom_apps = [
                                f"{e.exe_name} ({e.drive_path})"
                                for e in entries
                                if not e.drive_path.upper().startswith(FLASH_DRIVE_LETTERS)
                            ]
                            user_apps = [
                                f"{e.exe_name} ({e.drive_path})"
                                for e in entries
                                if e.drive_path.upper().startswith(FLASH_DRIVE_LETTERS)
                            ]
                            on_progress(
                                inf_size,
                                inf_size,
                                f"INF1 ({len(raw_inf1)} B): wykryto {len(rom_apps)} aplikacji ROM ({', '.join(rom_apps)})",
                            )
                            if user_apps:
                                on_progress(
                                    inf_size,
                                    inf_size,
                                    f"Add-Iny użytkownika (L:-Q:): {', '.join(user_apps)}",
                                )
                            else:
                                on_progress(
                                    inf_size,
                                    inf_size,
                                    "Brak zainstalowanych Add-Inów na dyskach L:-Q:.",
                                )
                        else:
                            first_non_ff = next(
                                (i for i, b in enumerate(raw_inf1) if b != 0xFF), 0
                            )
                            snippet = raw_inf1[first_non_ff : first_non_ff + 256]
                            non_ff_count = sum(1 for b in raw_inf1 if b != 0xFF)
                            on_progress(
                                inf_size,
                                inf_size,
                                f"INF1 ({len(raw_inf1)} B, niepustych: {non_ff_count} B, od 0x{first_non_ff:04X}):\n"
                                f"{format_hexdump(snippet)}",
                            )
            slots = parse_inf1_slots(raw_inf1)
            if detect_spans and raw_inf1 and any(s.status == "Zajęty" for s in slots):
                self.transport._sleep(0.5)
                self.transport.drain_input()
                for idx, slot in enumerate(list(slots)):
                    if slot.status != "Zajęty" or slot.size_bytes > FLASH_DRIVE_SIZE:
                        continue
                    seg = DRIVE_TO_WRITE_SEGMENT[slot.letter]
                    try:
                        self.transport.send_cas100_request(
                            build_req2_body(seg, 0, 32),
                            on_log=log_fn,
                            should_cancel=should_cancel,
                        )
                        bpb_head = self.transport.receive_frame(
                            32,
                            should_cancel=should_cancel,
                            allowed_starts=(FRAME_START, SEGMENT_FRAME_START),
                            send_ack=False,
                        )
                        self.transport._sleep(0.5)
                    except (TransferTimeoutError, CasioError) as exc:
                        if on_progress:
                            on_progress(
                                2,
                                2,
                                f"Pominięto odczyt BPB {slot.letter}: ({exc})",
                            )
                        break
                    span = parse_dlrdisk_drive_count(bpb_head)
                    if span > 1:
                        slots[idx] = replace(slot, size_bytes=span * FLASH_DRIVE_SIZE)
                        for k in range(1, span):
                            if idx + k < len(slots) and slots[idx + k].status == "Wolny":
                                slots[idx + k] = replace(
                                    slots[idx + k],
                                    status=f"Zajęty (cz. {k + 1})",
                                    name=f"{slot.name} (z {slot.letter}:)",
                                    size_bytes=FLASH_DRIVE_SIZE,
                                )
                        if on_progress:
                            on_progress(
                                2,
                                2,
                                f"Wykryto aplikację wielodyskową: {slot.name} na {slot.letter}: ({span} dyski / {span * 128} KB)",
                            )
        except (TransferTimeoutError, CasioError) as exc:
            if on_progress:
                on_progress(1, 2, f"INF1 niedostępne ({exc}) — zachowano dane MDL1")
        finally:
            try:
                self.transport.send_cas100_end(on_log=log_fn)
            except CasioError:
                pass

        if not slots:
            slots = parse_inf1_slots(raw_inf1)
        if on_progress:
            on_progress(2, 2, "Odczyt informacji Flash zakończony.")
        return FlashInfo(model=model, slots=slots, raw_inf1=raw_inf1)

    def read_drive(
        self,
        drive: str,
        size: int = FLASH_DRIVE_SIZE,
        use_req2: bool = False,
        frame_start: int = FRAME_START,
        on_progress: Callable[[int, int, str], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> bytes:
        """Read a 128 KiB Flash drive (L:-Q:) from the calculator."""
        letter = normalize_drive_letter(drive)
        drive_idx = FLASH_DRIVE_LETTERS.index(letter)
        total_sectors = max(1, math.ceil(size / FLASH_SECTOR_SIZE))
        log_fn = (lambda msg: on_progress(0, total_sectors, msg)) if on_progress else None

        self.transport.cas100_handshake_as_sender(
            on_log=log_fn, should_cancel=should_cancel
        )
        req_body = (
            build_req2_body(b"FR00", drive_idx * FLASH_DRIVE_SIZE, size)
            if use_req2
            else build_req1_body(b"FR00")
        )
        if on_progress:
            mode_name = "REQ2" if use_req2 else "REQ1"
            on_progress(0, total_sectors, f"Żądanie odczytu dysku {letter}: ({mode_name} FR00)...")
        resp_hdr = self.transport.send_cas100_request(
            req_body, on_log=log_fn, should_cancel=should_cancel
        )
        if on_progress:
            on_progress(0, total_sectors, f"Nagłówek odpowiedzi: {resp_hdr[:8]!r}")

        if resp_hdr[:4] in (b"OTP1", b"OTP2"):
            be_size = _parse_otp1_size(resp_hdr) or size
            if on_progress:
                on_progress(0, be_size, f"Odbieranie {letter}: ({be_size} B)...")
            data = self.transport.receive_frame(
                be_size,
                on_bytes=(
                    (lambda got, tot: on_progress(got, max(1, tot), ""))
                    if on_progress
                    else None
                ),
                should_cancel=should_cancel,
                frame_start=frame_start,
            )
            self.transport.send_cas100_end(on_log=log_fn)
            full_user_flash_size = FLASH_DRIVE_SIZE * len(FLASH_DRIVE_LETTERS)
            if be_size == full_user_flash_size and size == FLASH_DRIVE_SIZE:
                drive_idx = FLASH_DRIVE_LETTERS.index(letter)
                start = drive_idx * FLASH_DRIVE_SIZE
                if on_progress:
                    on_progress(
                        be_size,
                        be_size,
                        f"Wyodrębniono dysk {letter}: (offset 0x{start:06X}, {FLASH_DRIVE_SIZE} B).",
                    )
                return data[start : start + FLASH_DRIVE_SIZE]
            return data[:size]

        buf = bytearray()
        for idx in range(1, total_sectors + 1):
            if should_cancel and should_cancel():
                raise TransferTimeoutError("Odczyt dysku Flash anulowany")
            sector = self.transport.receive_frame(
                FLASH_SECTOR_SIZE,
                should_cancel=should_cancel,
                frame_start=frame_start,
            )
            buf.extend(sector)
            if on_progress:
                on_progress(idx, total_sectors, f"Odebrano sektor {idx}/{total_sectors} ({letter}:)")

        self.transport.send_cas100_end(on_log=log_fn)
        return bytes(buf)[:size]

    def _read_inf1_in_session(
        self,
        on_progress: Callable[[int, int, str], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> bytes:
        log_fn = (lambda msg: on_progress(0, 1, msg)) if on_progress else None
        resp_hdr = self.transport.send_cas100_request(
            build_req1_body(b"INF1"), on_log=log_fn, should_cancel=should_cancel
        )
        inf_size = _parse_otp1_size(resp_hdr) or FLASH_DRIVE_SIZE
        if on_progress:
            on_progress(0, inf_size, f"Odbieranie INF1 ({inf_size} B)...")
        raw_inf1 = self.transport.receive_frame(
            inf_size,
            on_bytes=(
                (lambda got, tot: on_progress(got, max(1, tot), ""))
                if on_progress
                else None
            ),
            should_cancel=should_cancel,
            send_ack=False,
        )
        self.transport._sleep(0.5)
        self.transport.drain_input()
        return raw_inf1

    def read_inf1(
        self,
        on_progress: Callable[[int, int, str], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> bytes:
        """Read full INF1 Flash registry block from calculator."""
        log_fn = (lambda msg: on_progress(0, 1, msg)) if on_progress else None
        self.transport.cas100_handshake_as_sender(
            on_log=log_fn, should_cancel=should_cancel
        )
        raw_inf1 = self._read_inf1_in_session(
            on_progress=on_progress, should_cancel=should_cancel
        )
        self.transport.send_cas100_end(on_log=log_fn)
        return raw_inf1

    def _write_inf1_in_session(
        self,
        raw_inf1: bytes,
        frame_start: int = FRAME_START,
        on_progress: Callable[[int, int, str], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> int:
        if not raw_inf1:
            raise FormatError("Brak danych INF1 do zapisania.")
        sectors = chunk_flash_image(raw_inf1)
        total = len(sectors)
        log_fn = (lambda msg: on_progress(0, total, msg)) if on_progress else None
        total_bytes = total * FLASH_SECTOR_SIZE
        if on_progress:
            on_progress(0, total, f"Wysyłanie nagłówka ADN1 INF1 ({total_bytes} B) — oczekiwanie na skasowanie sektora Flash i ACK (do 15 s)...")
        self.transport._sleep(0.02)
        self.transport.send_frame(build_adn1_body(b"INF1", total_bytes), on_log=log_fn)
        for idx, sector in enumerate(sectors, start=1):
            if should_cancel and should_cancel():
                raise TransferTimeoutError("Zapis INF1 anulowany")
            self.transport._sleep(0.02)
            self.transport.send_frame(sector, frame_start=frame_start)
            if on_progress:
                on_progress(idx, total, f"Wysłano sektor INF1 {idx}/{total}")
        return total

    def write_inf1(
        self,
        raw_inf1: bytes,
        frame_start: int = FRAME_START,
        on_progress: Callable[[int, int, str], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> int:
        """Write updated INF1 Flash registry block to calculator."""
        if not raw_inf1:
            raise FormatError("Brak danych INF1 do zapisania.")
        sectors = chunk_flash_image(raw_inf1)
        total = len(sectors)
        log_fn = (lambda msg: on_progress(0, total, msg)) if on_progress else None
        self.transport.cas100_handshake_as_sender(
            on_log=log_fn, should_cancel=should_cancel
        )
        self._write_inf1_in_session(
            raw_inf1,
            frame_start=frame_start,
            on_progress=on_progress,
            should_cancel=should_cancel,
        )
        self.transport.send_cas100_end(on_log=log_fn)
        return total

    def write_drive(
        self,
        drive: str,
        data: bytes,
        frame_start: int = FRAME_START,
        pad_to_drive: bool = False,
        on_progress: Callable[[int, int, str], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
        update_menu: bool = False,
        exe_name: str = "",
        version: str = "1.00",
        icon_name: str = "",
        current_inf1: bytes | None = None,
        icon_bmp_76: bytes | None = None,
    ) -> int:
        """Write an Add-In image (128 KiB or multi-drive) to Flash drives (L:-Q:) in 1024-byte sectors."""
        letter = normalize_drive_letter(drive)
        if not data:
            raise FormatError("Brak danych do zapisania na dysk Flash.")

        drive_chunks: list[bytes] = []
        for pos in range(0, len(data), FLASH_DRIVE_SIZE):
            chunk = data[pos : pos + FLASH_DRIVE_SIZE]
            if pad_to_drive or len(data) > FLASH_DRIVE_SIZE:
                chunk = chunk.ljust(FLASH_DRIVE_SIZE, bytes([FLASH_PAD_BYTE]))
            drive_chunks.append(chunk)

        start_idx = FLASH_DRIVE_LETTERS.index(letter)
        if start_idx + len(drive_chunks) > len(FLASH_DRIVE_LETTERS):
            avail = len(FLASH_DRIVE_LETTERS) - start_idx
            raise FormatError(
                f"Obraz wymaga {len(drive_chunks)} kolejnych dysków, a od {letter}: dostępne są tylko {avail}."
            )

        total_sectors = sum(len(chunk_flash_image(c)) for c in drive_chunks)
        log_fn = (lambda msg: on_progress(0, total_sectors, msg)) if on_progress else None

        self.transport.cas100_handshake_as_sender(
            on_log=log_fn, should_cancel=should_cancel
        )
        base_inf1: bytes | None = None
        if update_menu and exe_name:
            base_inf1 = (
                current_inf1
                if current_inf1 is not None
                else self._read_inf1_in_session(
                    on_progress=on_progress, should_cancel=should_cancel
                )
            )

        sent_so_far = 0
        for offset_idx, chunk in enumerate(drive_chunks):
            cur_letter = FLASH_DRIVE_LETTERS[start_idx + offset_idx]
            cur_seg = DRIVE_TO_WRITE_SEGMENT[cur_letter]
            sectors = chunk_flash_image(chunk)
            chunk_bytes = len(sectors) * FLASH_SECTOR_SIZE
            if offset_idx > 0:
                self.transport._sleep(0.02)
            if on_progress:
                on_progress(
                    sent_so_far,
                    total_sectors,
                    f"Wysyłanie nagłówka ADN1 {cur_seg.decode('ascii')} dla {cur_letter}: ({len(sectors)} sek., {chunk_bytes} B) — oczekiwanie na skasowanie sektora Flash i ACK (do 15 s)...",
                )
            self.transport.send_frame(build_adn1_body(cur_seg, chunk_bytes), on_log=log_fn)

            for idx, sector in enumerate(sectors, start=1):
                if should_cancel and should_cancel():
                    raise TransferTimeoutError("Zapis dysku Flash anulowany")
                self.transport._sleep(0.02)
                self.transport.send_frame(
                    sector,
                    frame_start=frame_start,
                    on_log=log_fn if (offset_idx == 0 and idx == 1) else None,
                )
                sent_so_far += 1
                if on_progress:
                    on_progress(
                        sent_so_far,
                        total_sectors,
                        f"Wysłano sektor {idx}/{len(sectors)} ({cur_letter}:)",
                    )

        if update_menu and exe_name and base_inf1 is not None:
            bmp_76 = icon_bmp_76 if icon_bmp_76 is not None else extract_bmp_from_dlrdisk(data)
            updated_inf1 = add_or_replace_inf1_drive_entry(
                base_inf1,
                letter,
                exe_name,
                version=version,
                icon_name=icon_name,
                icon_bmp_76=bmp_76,
                drive_count=len(drive_chunks),
            )
            self._write_inf1_in_session(
                updated_inf1,
                frame_start=frame_start,
                on_progress=on_progress,
                should_cancel=should_cancel,
            )
        self.transport.send_cas100_end(on_log=log_fn)
        return total_sectors

    def erase_drive(
        self,
        drive: str,
        method: Literal["fcl1", "fill_ff"] = "fill_ff",
        frame_start: int = FRAME_START,
        on_progress: Callable[[int, int, str], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
        update_menu: bool = False,
        current_inf1: bytes | None = None,
        drive_count: int = 1,
    ) -> None:
        """Erase one or more consecutive Flash drives (L:-Q:) using FCL1 or 0xFF overwrite."""
        letter = normalize_drive_letter(drive)
        start_idx = FLASH_DRIVE_LETTERS.index(letter)
        count = max(1, drive_count)
        if start_idx + count > len(FLASH_DRIVE_LETTERS):
            avail = len(FLASH_DRIVE_LETTERS) - start_idx
            raise FormatError(
                f"Czyszczenie wymaga {count} kolejnych dysków, a od {letter}: dostępne są tylko {avail}."
            )
        log_fn = (lambda msg: on_progress(0, 1, msg)) if on_progress else None
        self.transport.cas100_handshake_as_sender(
            on_log=log_fn, should_cancel=should_cancel
        )
        base_inf1: bytes | None = None
        if update_menu:
            base_inf1 = (
                current_inf1
                if current_inf1 is not None
                else self._read_inf1_in_session(
                    on_progress=on_progress, should_cancel=should_cancel
                )
            )

        if method == "fill_ff":
            ff_chunk = bytes([FLASH_PAD_BYTE]) * FLASH_DRIVE_SIZE
            sectors_per_drive = chunk_flash_image(ff_chunk)
            total_sectors = len(sectors_per_drive) * count
            sent_so_far = 0
            for offset_idx in range(count):
                cur_letter = FLASH_DRIVE_LETTERS[start_idx + offset_idx]
                cur_seg = DRIVE_TO_WRITE_SEGMENT[cur_letter]
                chunk_bytes = len(sectors_per_drive) * FLASH_SECTOR_SIZE
                if offset_idx > 0:
                    self.transport._sleep(0.02)
                if on_progress:
                    on_progress(
                        sent_so_far,
                        total_sectors,
                        f"Wysyłanie nagłówka ADN1 {cur_seg.decode('ascii')} dla {cur_letter}: ({len(sectors_per_drive)} sek., {chunk_bytes} B) — oczekiwanie na skasowanie sektora Flash i ACK (do 15 s)...",
                    )
                self.transport.send_frame(build_adn1_body(cur_seg, chunk_bytes), on_log=log_fn)
                for idx, sector in enumerate(sectors_per_drive, start=1):
                    if should_cancel and should_cancel():
                        raise TransferTimeoutError("Zapis dysku Flash anulowany")
                    self.transport._sleep(0.02)
                    self.transport.send_frame(
                        sector,
                        frame_start=frame_start,
                        on_log=log_fn if (offset_idx == 0 and idx == 1) else None,
                    )
                    sent_so_far += 1
                    if on_progress:
                        on_progress(
                            sent_so_far,
                            total_sectors,
                            f"Wysłano sektor {idx}/{len(sectors_per_drive)} ({cur_letter}:)",
                        )
        else:
            for offset_idx in range(count):
                cur_letter = FLASH_DRIVE_LETTERS[start_idx + offset_idx]
                cur_seg = DRIVE_TO_WRITE_SEGMENT[cur_letter]
                if on_progress:
                    on_progress(0, 1, f"Czyszczenie dysku {cur_letter}: ({cur_seg.decode('ascii')}) przez FCL1...")
                self.transport.send_frame(build_fcl1_body(cur_seg), on_log=log_fn)
                if on_progress:
                    on_progress(1, 1, f"Wyczyszczono dysk {cur_letter}:.")

        if update_menu and base_inf1 is not None:
            updated_inf1 = remove_inf1_drive_entry(base_inf1, letter, drive_count=count)
            self._write_inf1_in_session(
                updated_inf1,
                frame_start=frame_start,
                on_progress=on_progress,
                should_cancel=should_cancel,
            )
        self.transport.send_cas100_end(on_log=log_fn)

    def move_drive(
        self,
        src_drive: str,
        dst_drive: str,
        on_progress: Callable[[int, int, str], None] | None = None,
        update_menu: bool = False,
        current_inf1: bytes | None = None,
        frame_start: int = FRAME_START,
        should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        """Move Flash drive content from src_drive to dst_drive via FMV1."""
        src = normalize_drive_letter(src_drive)
        dst = normalize_drive_letter(dst_drive)
        if src == dst:
            raise FormatError("Dysk źródłowy i docelowy muszą być różne.")
        src_seg = DRIVE_TO_WRITE_SEGMENT[src]
        dst_seg = DRIVE_TO_WRITE_SEGMENT[dst]
        log_fn = (lambda msg: on_progress(0, 1, msg)) if on_progress else None

        self.transport.cas100_handshake_as_sender(
            on_log=log_fn, should_cancel=should_cancel
        )
        base_inf1: bytes | None = None
        if update_menu:
            base_inf1 = (
                current_inf1
                if current_inf1 is not None
                else self._read_inf1_in_session(on_progress=on_progress)
            )
        if on_progress:
            on_progress(0, 1, f"Przenoszenie dysku {src}: -> {dst}:...")
        self.transport.send_frame(build_fmv1_body(src_seg, dst_seg), on_log=log_fn)
        if update_menu and base_inf1 is not None:
            updated_inf1 = move_inf1_drive_entry(base_inf1, src, dst)
            self._write_inf1_in_session(
                updated_inf1,
                frame_start=frame_start,
                on_progress=on_progress,
            )
        self.transport.send_cas100_end(on_log=log_fn)
        if on_progress:
            on_progress(1, 1, f"Przeniesiono dysk {src}: -> {dst}:.")

    def probe_write_headers(
        self,
        start_index: int = 0,
        on_progress: Callable[[int, int, str], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> list[tuple[str, int | None]]:
        """Dry-run probe of 40-byte write headers without sending any Flash data."""
        candidates = WRITE_HEADER_CANDIDATES[start_index:]
        total = max(1, len(candidates))
        log_fn = (lambda msg: on_progress(0, total, msg)) if on_progress else None
        self.transport.cas100_handshake_as_sender(
            on_log=log_fn, should_cancel=should_cancel
        )
        port = self.transport._require_port()
        results: list[tuple[str, int | None]] = []

        for offset_idx, (label, body) in enumerate(candidates):
            idx = start_index + offset_idx
            frame = bytes([FRAME_START]) + body + bytes([calculate_checksum(body)])
            self.transport._write_paced(port, frame)
            reply = port.read(1)
            if not reply:
                if on_progress:
                    on_progress(offset_idx + 1, total, f"[{idx}] {label} -> TIMEOUT")
                results.append((label, None))
                break
            code = reply[0]
            results.append((label, code))
            if on_progress:
                on_progress(offset_idx + 1, total, f"[{idx}] {label} -> RX=0x{code:02X}")
            if code == ACK:
                if on_progress:
                    on_progress(
                        offset_idx + 1,
                        total,
                        "ZAAKCEPTOWANO (0x06 ACK)! Przerywam bez zapisu danych (dry-run).",
                    )
                break
        return results


WRITE_HEADER_CANDIDATES: tuple[tuple[str, bytes], ...] = (
    ("ADN1FR02 (1024, 128, 128K)", build_adn1_body(b"FR02", FLASH_DRIVE_SIZE)),
    ("ADN1FR00 (1024, 128, 128K)", build_adn1_body(b"FR00", FLASH_DRIVE_SIZE)),
    ("ADN1INF1 (1024, 128, 128K)", build_adn1_body(b"INF1", FLASH_DRIVE_SIZE)),
    ("ADN2INF1 (off=0, 64K)", b"ADN2INF1" + struct.pack(">II", 0, 0x10000) + b"\xFF" * 22),
    ("ADN1FR00 BE(off=N, 128K, 128K)", b"ADN1FR00" + struct.pack(">III", 0x00040000, 0x00020000, 0x00020000) + b"\xFF" * 18),
    ("ADN1FR00 BE(768K, 1024)", b"ADN1FR00" + struct.pack(">II", 0x000C0000, 0x00000400) + b"\xFF" * 22),
    ("ADN2FR00 BE(off=N, 128K, 1024)", b"ADN2FR00" + struct.pack(">III", 0x00040000, 0x00020000, 0x00000400) + b"\xFF" * 18),
    ("OTP2FR00 BE(off=N, 128K, 128K)", b"OTP2FR00" + struct.pack(">III", 0x00040000, 0x00020000, 0x00020000) + b"\xFF" * 18),
)
