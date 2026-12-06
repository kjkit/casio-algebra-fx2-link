"""Contract tests for afx20.flash (specs/07-flash-manager.md)."""

from __future__ import annotations

import struct

import pytest

from afx20.exceptions import FormatError, ProtocolError
from afx20.flash import (
    FLASH_DRIVE_SIZE,
    FLASH_PAD_BYTE,
    FLASH_SECTOR_SIZE,
    FlashManager,
    MenuEntry,
    add_or_replace_inf1_drive_entry,
    blit_inf1_icon,
    build_adn1_body,
    build_adn2_body,
    build_dlrdisk_image,
    build_fcl1_body,
    build_fmv1_body,
    build_req1_body,
    build_req2_body,
    inspect_addin_file,
    normalize_drive_letter,
    parse_dlrdisk_drive_count,
    parse_inf1_menu_entries,
    parse_inf1_slots,
    parse_mdl1,
    prepare_addin_payload,
    remove_inf1_drive_entry,
    render_text_icon_30x19,
    serialize_menu_entry,
)
from afx20.inf1 import (
    INF1_NOTE_HEADER_OFFSET,
    INF1_NOTE_TABLE_OFFSET,
    NoteSlotEntry,
    compute_note_dos_drives,
    extract_inf1_icon,
    has_inf1_note_table,
    move_inf1_drive_entry,
    parse_inf1_note_table,
)
from afx20.transport import (
    ACK,
    DC3,
    DEFAULT_MDL1_BODY,
    END1_BODY,
    FRAME_START,
    SEGMENT_FRAME_START,
    SerialConfig,
    SerialTransport,
    calculate_checksum,
)
from tests.test_transport import FakeSerialPort


def _make_frame(body: bytes, frame_start: int = FRAME_START) -> bytes:
    return bytes([frame_start]) + body + bytes([calculate_checksum(body)])


def test_parse_mdl1_zx945_rom_102() -> None:
    info = parse_mdl1(DEFAULT_MDL1_BODY)
    assert info.model_id == "ZX945"
    assert info.baudrate == "38400"
    assert info.parity == "N"
    assert info.rom_version == "1.02"

    with pytest.raises(ProtocolError):
        parse_mdl1(b"BAD1" + b"\xFF" * 34)


def test_cas100_flash_header_builders_38_bytes() -> None:
    req1 = build_req1_body(b"INF1")
    assert len(req1) == 38
    assert req1[:8] == b"REQ1INF1"
    assert req1[8:] == b"\xFF" * 30

    req2 = build_req2_body(b"FR00", offset=0x040000, size=FLASH_DRIVE_SIZE)
    assert len(req2) == 38
    assert req2[:8] == b"REQ2FR00"
    assert struct.unpack(">II", req2[8:16]) == (0x040000, FLASH_DRIVE_SIZE)

    adn1 = build_adn1_body(b"INF1", size=FLASH_DRIVE_SIZE)
    assert len(adn1) == 38
    assert adn1 == bytes.fromhex(
        "41444E31494E4631000004000000008000020000FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF"
    )

    adn2 = build_adn2_body(b"FR00", offset=0x040000, size=2048)
    assert len(adn2) == 38
    assert adn2[:8] == b"ADN2FR00"
    assert struct.unpack(">III", adn2[8:20]) == (0x040000, 2048, 2048)

    fcl1 = build_fcl1_body(b"FR02")
    assert len(fcl1) == 38
    assert fcl1[:8] == b"FCL1FR02"

    fmv1 = build_fmv1_body(b"FR00", b"FR03")
    assert len(fmv1) == 38
    assert fmv1[:8] == b"FMV1FR00"
    assert fmv1[8:16] == b"FR03\xFF\xFF\xFF\xFF"


def test_normalize_drive_letter_and_inspect_addin() -> None:
    assert normalize_drive_letter("l") == "L"
    assert normalize_drive_letter("M:") == "M"
    assert normalize_drive_letter("fr05") == "Q"
    with pytest.raises(FormatError):
        normalize_drive_letter("A:")

    info = inspect_addin_file(b"MZTESTAPP\x00" + b"\x00" * 2040, "game.exe")
    assert info.format_kind == "EXE"
    assert info.size_bytes == 2050
    assert info.sector_count == 3
    assert info.title == "MZTESTAPP"
    assert info.exceeds_drive is False

    big = inspect_addin_file(b"\x01" * (FLASH_DRIVE_SIZE + 1), "big.cfx")
    assert big.format_kind == "CFX"
    assert big.exceeds_drive is True

    with pytest.raises(FormatError):
        inspect_addin_file(b"", "empty.bin")


def test_flash_manager_probe() -> None:
    mdl1_frame = _make_frame(DEFAULT_MDL1_BODY)
    inf_payload = b"TESTADDIN\x00" + b"\xFF" * 22
    inf_hdr = _make_frame(build_adn1_body(b"INF1", len(inf_payload)))
    inf_data = _make_frame(inf_payload)

    fake = FakeSerialPort([
        bytes([DC3]),
        mdl1_frame,
        bytes([ACK]),   # MDL1 confirm
        inf_hdr,        # Direct 0x3A response after REQ1 INF1 (no preceding ACK)
        inf_data,
    ])
    tr = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        info = FlashManager(tr).probe()

    assert info.model.model_id == "ZX945"
    assert info.model.rom_version == "1.02"
    assert len(info.slots) == 6
    assert info.slots[0].letter == "L"
    assert info.slots[0].name == "TESTADDIN"
    assert info.raw_inf1 == inf_payload
    assert bytes([ACK]) in fake.tx_log


def test_flash_manager_read_drive() -> None:
    mdl1_frame = _make_frame(DEFAULT_MDL1_BODY)
    adn_hdr = _make_frame(build_adn1_body(b"FR00", 2048))
    sec1 = b"\xAA" * FLASH_SECTOR_SIZE
    sec2 = b"\x55" * FLASH_SECTOR_SIZE
    fake = FakeSerialPort([
        bytes([DC3]),
        mdl1_frame,
        bytes([ACK]),
        adn_hdr,       # Direct 0x3A response after REQ1 FR00
        _make_frame(sec1),
        _make_frame(sec2),
        bytes([ACK]),  # END1 ack
    ])
    tr = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        data = FlashManager(tr).read_drive("L:", size=2048)

    assert data == sec1 + sec2
    sent = b"".join(fake.tx_log)
    assert _make_frame(build_req1_body(b"FR00")) in sent
    assert _make_frame(END1_BODY) in sent


def test_send_cas100_request_accepts_preceding_ack() -> None:
    req = build_req1_body(b"INF1")
    resp = build_adn1_body(b"INF1", 32)
    fake = FakeSerialPort([bytes([ACK]), _make_frame(resp)])
    tr = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        got = tr.send_cas100_request(req)
    assert got == resp


def test_flash_manager_probe_otp1_128k_all_ff() -> None:
    mdl1_frame = _make_frame(DEFAULT_MDL1_BODY)
    otp1_body = bytes.fromhex(
        "4F545031494E46310002000000000400FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF"
    )
    inf_payload = b"\xFF" * FLASH_DRIVE_SIZE
    fake = FakeSerialPort([
        bytes([DC3]),
        mdl1_frame,
        bytes([ACK]),
        _make_frame(otp1_body),
        _make_frame(inf_payload),
        bytes([ACK]),
    ])
    tr = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        info = FlashManager(tr).probe()
    assert len(info.raw_inf1) == FLASH_DRIVE_SIZE
    assert all(s.status == "Wolny (0xFF)" for s in info.slots)


def test_flash_manager_read_drive_otp1_single_frame() -> None:
    mdl1_frame = _make_frame(DEFAULT_MDL1_BODY)
    otp1_fr00 = b"OTP1FR00" + struct.pack(">II", 2048, 1024) + b"\xFF" * 22
    payload = b"\x12\x34" * 1024
    fake = FakeSerialPort([
        bytes([DC3]),
        mdl1_frame,
        bytes([ACK]),
        _make_frame(otp1_fr00),
        _make_frame(payload),
        bytes([ACK]),
    ])
    tr = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        got = FlashManager(tr).read_drive("L:", size=2048)
    assert got == payload


def test_parse_inf1_menu_entries_real_zx945_and_user_addin() -> None:
    def make_rec(idx: int, ver: str, exe: str, drive: str, bmp: str) -> bytes:
        rec = bytearray(66)
        rec[0] = idx
        rec[1] = 1
        rec[2 : 2 + len(ver)] = ver.encode("ascii")
        rec[0x07 : 0x07 + len(exe)] = exe.encode("ascii")
        rec[0x14 : 0x14 + len(drive)] = drive.encode("ascii")
        rec[0x21 : 0x21 + len(bmp)] = bmp.encode("ascii")
        return bytes(rec)

    buf = bytearray(b"\xFF" * (0x4000 + 66 * 6))
    records = (
        make_rec(0, "1.00", "RUNMAT.EXE", "D:\\", "RUNMAT.BMP")
        + make_rec(1, "1.00", "STAT.EXE", "I:\\", "STAT.BMP")
        + make_rec(2, "1.00", "GRAPH.EXE", "I:\\", "GRAPH.BMP")
        + make_rec(3, "1.00", "DYNA.EXE", "I:\\", "DYNA.BMP")
        + make_rec(4, "1.20", "GAME.EXE", "L:\\", "GAME.BMP")
    )
    buf[0x4000 : 0x4000 + len(records)] = records

    entries = parse_inf1_menu_entries(bytes(buf))
    assert len(entries) == 5
    assert entries[0].exe_name == "RUNMAT.EXE"
    assert entries[0].drive_path == "D:\\"
    assert entries[4].exe_name == "GAME.EXE"
    assert entries[4].drive_path == "L:\\"

    slots = parse_inf1_slots(bytes(buf))
    assert slots[0].letter == "L"
    assert slots[0].status == "Zajęty"
    assert "GAME.EXE" in slots[0].name
    assert all(s.status == "Wolny" for s in slots[1:])


def test_read_cas100_payload_or_raw_0x3e_segment_packet() -> None:
    payload = b"\x00\x01\x02\x03" + b"\xAB" * 512
    seg_frame = _make_frame(payload, frame_start=SEGMENT_FRAME_START)
    fake = FakeSerialPort([seg_frame])
    tr = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        framed, got = tr.read_cas100_payload_or_raw(512)
    assert framed is True
    assert got == payload
    assert fake.tx_log == [bytes([ACK])]


def test_read_cas100_payload_or_raw_0x3a_different_length() -> None:
    payload_1024 = b"\x42" * 1024
    frame_1024 = _make_frame(payload_1024, frame_start=FRAME_START)
    fake = FakeSerialPort([frame_1024])
    tr = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        framed, got = tr.read_cas100_payload_or_raw(512)
    assert framed is True
    assert got == payload_1024
    assert fake.tx_log == [bytes([ACK])]


def test_flash_manager_write_drive_3a_and_3e() -> None:
    for fstart in (FRAME_START, SEGMENT_FRAME_START):
        mdl1_frame = _make_frame(DEFAULT_MDL1_BODY)
        fake = FakeSerialPort([
            bytes([DC3]),
            mdl1_frame,
            bytes([ACK]),
            bytes([ACK]),  # ADN1 ack
            bytes([ACK]),  # sector 1 ack
            bytes([ACK]),  # END1 ack
        ])
        tr = SerialTransport(
            SerialConfig(port="COM5", write_chunk_size=0),
            port_factory=lambda _c: fake,
            sleep_fn=lambda _s: None,
        )
        with tr:
            count = FlashManager(tr).write_drive("M", b"\x11\x22\x33", frame_start=fstart)
        assert count == 1
        sent = b"".join(fake.tx_log)
        assert _make_frame(build_adn1_body(b"FR02", FLASH_SECTOR_SIZE)) in sent
        padded = b"\x11\x22\x33".ljust(FLASH_SECTOR_SIZE, bytes([FLASH_PAD_BYTE]))
        assert _make_frame(padded, frame_start=fstart) in sent


def test_flash_manager_erase_and_move_drive() -> None:
    mdl1_frame = _make_frame(DEFAULT_MDL1_BODY)
    fake_fcl = FakeSerialPort([
        bytes([DC3]), mdl1_frame, bytes([ACK]), bytes([ACK]), bytes([ACK])
    ])
    tr_fcl = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake_fcl,
        sleep_fn=lambda _s: None,
    )
    with tr_fcl:
        FlashManager(tr_fcl).erase_drive("N", method="fcl1")
    assert _make_frame(build_fcl1_body(b"FR03")) in b"".join(fake_fcl.tx_log)

    # fill_ff sends 128 sectors
    fake_ff = FakeSerialPort(
        [bytes([DC3]), mdl1_frame, bytes([ACK]), bytes([ACK])]
        + [bytes([ACK])] * 128
        + [bytes([ACK])]
    )
    tr_ff = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake_ff,
        sleep_fn=lambda _s: None,
    )
    with tr_ff:
        FlashManager(tr_ff).erase_drive("O", method="fill_ff")
    assert _make_frame(build_adn1_body(b"FR04", FLASH_DRIVE_SIZE)) in b"".join(fake_ff.tx_log)

    fake_mv = FakeSerialPort([
        bytes([DC3]), mdl1_frame, bytes([ACK]), bytes([ACK]), bytes([ACK])
    ])
    tr_mv = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake_mv,
        sleep_fn=lambda _s: None,
    )
    with tr_mv:
        FlashManager(tr_mv).move_drive("L", "Q")
    assert _make_frame(build_fmv1_body(b"FR01", b"FR06")) in b"".join(fake_mv.tx_log)


def test_inf1_menu_serialize_add_replace_and_remove() -> None:
    entry = MenuEntry(0, 1, "1.00", "RUNMAT.EXE", "D:\\", "RUNMAT.BMP")
    raw_rec = serialize_menu_entry(entry)
    assert len(raw_rec) == 66

    base = bytearray(b"\xFF" * FLASH_DRIVE_SIZE)
    base[0x4000 : 0x4000 + 66] = raw_rec

    added = add_or_replace_inf1_drive_entry(bytes(base), "L", "PHYSIUM.EXE", version="1.05")
    assert len(added) == FLASH_DRIVE_SIZE
    entries = parse_inf1_menu_entries(added)
    assert [e.exe_name for e in entries] == ["RUNMAT.EXE", "PHYSIUM.EXE"]
    assert entries[1].drive_path == "L:\\"
    assert entries[1].flags == 2
    assert entries[1].title == "PHYSIUM"
    assert entries[1].icon_name == "PHYSIUM.BMP"

    replaced = add_or_replace_inf1_drive_entry(added, "L", "NEWAPP.EXE", version="2.00")
    entries_rep = parse_inf1_menu_entries(replaced)
    assert [e.exe_name for e in entries_rep] == ["RUNMAT.EXE", "NEWAPP.EXE"]

    removed = remove_inf1_drive_entry(replaced, "L")
    assert len(removed) == FLASH_DRIVE_SIZE
    entries_rem = parse_inf1_menu_entries(removed)
    assert [e.exe_name for e in entries_rem] == ["RUNMAT.EXE"]


def test_flash_manager_read_inf1_and_auto_menu_write_erase() -> None:
    mdl1_frame = _make_frame(DEFAULT_MDL1_BODY)
    base_inf1 = bytearray(b"\xFF" * (0x4000 + 66 * 4))
    base_inf1[0x4000 : 0x4000 + 66] = serialize_menu_entry(
        MenuEntry(0, 1, "1.00", "RUNMAT.EXE", "D:\\", "RUNMAT.BMP")
    )
    otp1_inf1 = b"OTP1INF1" + struct.pack(">II", len(base_inf1), 1024) + b"\xFF" * 22

    # Test read_inf1
    fake_rd = FakeSerialPort([
        bytes([DC3]),
        mdl1_frame,
        bytes([ACK]),
        _make_frame(otp1_inf1),
        _make_frame(bytes(base_inf1)),
        bytes([ACK]),
    ])
    tr_rd = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake_rd,
        sleep_fn=lambda _s: None,
    )
    with tr_rd:
        got_inf1 = FlashManager(tr_rd).read_inf1()
    assert got_inf1 == bytes(base_inf1)

    # Test write_drive(..., update_menu=True, current_inf1=...) in a single session
    inf1_sectors = (len(base_inf1) + FLASH_SECTOR_SIZE - 1) // FLASH_SECTOR_SIZE
    fake_wr = FakeSerialPort(
        [bytes([DC3]), mdl1_frame, bytes([ACK]), bytes([ACK]), bytes([ACK]), bytes([ACK])]
        + [bytes([ACK])] * inf1_sectors
        + [bytes([ACK])]
    )
    tr_wr = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake_wr,
        sleep_fn=lambda _s: None,
    )
    with tr_wr:
        FlashManager(tr_wr).write_drive(
            "N",
            b"\xAA\xBB",
            update_menu=True,
            exe_name="TETRIS.EXE",
            current_inf1=bytes(base_inf1),
        )
    sent_wr = b"".join(fake_wr.tx_log)
    assert b"TETRIS.EXE" in sent_wr
    assert b"N:\\" in sent_wr
    assert sent_wr.count(b"END1") == 1

    # Test erase_drive(..., update_menu=True, current_inf1=...) in a single session
    fake_er = FakeSerialPort(
        [bytes([DC3]), mdl1_frame, bytes([ACK]), bytes([ACK]), bytes([ACK])]
        + [bytes([ACK])] * inf1_sectors
        + [bytes([ACK])]
    )
    tr_er = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake_er,
        sleep_fn=lambda _s: None,
    )
    with tr_er:
        FlashManager(tr_er).erase_drive("N", method="fcl1", update_menu=True, current_inf1=bytes(base_inf1))
    sent_er = b"".join(fake_er.tx_log)
    assert _make_frame(build_fcl1_body(b"FR03")) in sent_er
    assert sent_er.count(b"END1") == 1


def test_flash_manager_read_drive_768k_and_end1_0x0e() -> None:
    mdl1_frame = _make_frame(DEFAULT_MDL1_BODY)
    full_768k = b"".join(bytes([0x10 + i]) * FLASH_DRIVE_SIZE for i in range(6))
    otp1_hdr = b"OTP1FR00" + struct.pack(">II", len(full_768k), 1024) + b"\xFF" * 22
    fake = FakeSerialPort([
        bytes([DC3]),
        mdl1_frame,
        bytes([ACK]),
        _make_frame(otp1_hdr),
        _make_frame(full_768k),
        bytes([0x0E]),  # non-ACK control byte after END1
    ])
    tr = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        got_m = FlashManager(tr).read_drive("M:")
    assert len(got_m) == FLASH_DRIVE_SIZE
    assert got_m == bytes([0x11]) * FLASH_DRIVE_SIZE


def test_build_dlrdisk_image_fat12() -> None:
    exe = b"MZ" + b"\x90" * 1024  # 1026 bytes -> 3 clusters (clusters 2, 3, 4)
    img = build_dlrdisk_image(exe, exe_name="hello.exe")
    assert len(img) == FLASH_DRIVE_SIZE
    assert img[3:10] == b"DLRDISK"
    assert img[0x1FE:0x200] == b"\x55\xAA"
    assert img[0x200:0x203] == b"\xF8\xFF\xFF"
    # Cluster 2->3, Cluster 3->4, Cluster 4->FFF (cluster 5=000 -> FF 0F)
    assert img[0x203:0x208] == bytes.fromhex("034000FF0F")
    assert img[0x400:0x40B] == b"ROM-DISK   "
    assert img[0x420:0x42B] == b"HELLO   EXE"
    assert struct.unpack("<HI", img[0x420 + 26 : 0x420 + 32]) == (2, len(exe))
    assert img[0x600 : 0x600 + len(exe)] == exe

    with pytest.raises(FormatError):
        build_dlrdisk_image(b"")


def test_flash_manager_read_drive_req2_offset() -> None:
    mdl1_frame = _make_frame(DEFAULT_MDL1_BODY)
    otp2_hdr = bytes.fromhex(
        "4F54503246523030000400000002000000020000FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF"
    )
    payload = b"\x5A" * FLASH_DRIVE_SIZE
    fake = FakeSerialPort([
        bytes([DC3]),
        mdl1_frame,
        bytes([ACK]),
        _make_frame(otp2_hdr),
        _make_frame(payload),
        bytes([ACK]),
    ])
    tr = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        got = FlashManager(tr).read_drive("N:", use_req2=True)
    assert got == payload
    assert _make_frame(build_req2_body(b"FR00", 2 * FLASH_DRIVE_SIZE, FLASH_DRIVE_SIZE)) in b"".join(fake.tx_log)


def test_probe_write_headers_stops_on_ack() -> None:
    mdl1_frame = _make_frame(DEFAULT_MDL1_BODY)
    fake = FakeSerialPort([
        bytes([DC3]),
        mdl1_frame,
        bytes([ACK]),
        bytes([0x22]),
        bytes([ACK]),
    ])
    tr = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        results = FlashManager(tr).probe_write_headers()
    assert len(results) == 2
    assert results[0][1] == 0x22
    assert results[1][1] == ACK


def test_render_and_blit_inf1_icon_exact_layout() -> None:
    bmp_76 = render_text_icon_30x19("PHYSIUM")
    assert len(bmp_76) == 76
    assert any(b != 0x00 for b in bmp_76)
    assert any(b != 0xFF for b in bmp_76)

    buf = bytearray(b"\xFF" * FLASH_DRIVE_SIZE)
    for idx in range(14):
        rec = serialize_menu_entry(
            MenuEntry(idx, 1, "1.00", f"APP{idx}.EXE", "D:\\", f"APP{idx}.BMP")
        )
        buf[0x4000 + idx * 66 : 0x4000 + (idx + 1) * 66] = rec
    # Seed page 0 and page 1 with non-FF data so scroll/blit behavior can be checked
    buf[0x6000:0x6400] = b"\x00" * 0x400
    buf[0x6400:0x6800] = b"\x00" * 0x400
    buf[0x6400 + 0x39] = 0xAA  # scrolled header byte for page 2

    updated = add_or_replace_inf1_drive_entry(bytes(buf), "L", "PHYSIUM.EXE")
    entries = parse_inf1_menu_entries(updated)
    assert len(entries) == 15
    assert entries[14].flags == 2
    assert entries[14].title == "PHYSIUM"
    # index=14 -> page=1, col=2 -> pixels at 0x6500..0x6613
    assert any(b != 0x00 for b in updated[0x6500:0x6614])

    # index=16 -> page=2 (0x6800..0x6BFF), col=0 -> scrolls page 1 into page 2 and blits col 0
    page2 = blit_inf1_icon(updated, 16, bmp_76)
    assert page2[0x6800 + 0x39] == 0xAA
    assert any(b != 0x00 for b in page2[0x6B00:0x6BD4])


def test_prepare_addin_payload_cfx_exe_and_bin() -> None:
    bmp_pixels = render_text_icon_30x19("CAS2")
    bmp_header = b"BM" + struct.pack("<IHHI", 62 + len(bmp_pixels), 0, 0, 62)
    dib_header = struct.pack("<IiiHHIIiiII", 40, 30, 19, 1, 1, 0, len(bmp_pixels), 0, 0, 2, 2)
    palette = b"\x00\x00\x00\x00\xFF\xFF\xFF\x00"
    full_bmp = bmp_header + dib_header + palette + bmp_pixels
    assert len(full_bmp) == 0x3E + 76

    disk_img = build_dlrdisk_image(b"MZ" + b"\x90" * 64, exe_name="CAS2.EXE")
    cfx_blob = b"CASIO\x001.05\x00" + full_bmp + b"\x00" * 16 + disk_img

    prep_cfx = prepare_addin_payload(cfx_blob, "CAS2.cfx")
    assert prep_cfx.format_kind == "CFX"
    assert prep_cfx.exe_name == "CAS2.EXE"
    assert prep_cfx.version == "1.05"
    assert prep_cfx.title == "CAS2"
    assert len(prep_cfx.disk_image) == FLASH_DRIVE_SIZE
    assert prep_cfx.disk_image == disk_img
    assert prep_cfx.icon_bmp_76 == bmp_pixels

    # Also test SZDD-compressed .cfx with BMP icon in tail after DLRDISK
    tail_cfx = b"CASIO\x00" + b"\x00" * 16 + disk_img + b"CAS2\x00" + full_bmp
    szdd = bytearray(b"SZDD\x88\xf0\x27\x33A\x00" + struct.pack("<I", len(tail_cfx)))
    for i in range(0, len(tail_cfx), 8):
        szdd.append(0xFF)
        szdd.extend(tail_cfx[i : i + 8])
    prep_szdd = prepare_addin_payload(bytes(szdd), "CAS2_PACKED.cfx")
    assert prep_szdd.format_kind == "CFX"
    assert prep_szdd.exe_name == "CAS2.EXE"
    assert prep_szdd.disk_image == disk_img
    assert prep_szdd.icon_bmp_76 == bmp_pixels

    prep_exe = prepare_addin_payload(b"MZ" + b"\x00" * 128, "mygame.exe")
    assert prep_exe.format_kind == "EXE"
    assert prep_exe.exe_name == "MYGAME.EXE"
    assert prep_exe.disk_image[3:10] == b"DLRDISK"
    assert len(prep_exe.disk_image) == FLASH_DRIVE_SIZE

    with pytest.raises(FormatError):
        prepare_addin_payload(b"NOT_A_VALID_CFX", "broken.cfx")


def test_multi_drive_256k_cfx_prepare_and_write() -> None:
    bmp_pixels = render_text_icon_30x19("CAS2")
    bmp_header = b"BM" + struct.pack("<IHHI", 62 + len(bmp_pixels), 0, 0, 62)
    dib_header = struct.pack("<IiiHHIIiiII", 40, 30, 19, 1, 1, 0, len(bmp_pixels), 0, 0, 2, 2)
    full_bmp = bmp_header + dib_header + b"\x00\x00\x00\x00\xFF\xFF\xFF\x00" + bmp_pixels

    disk_256k = bytearray(b"\xFF" * (2 * FLASH_DRIVE_SIZE))
    boot = bytearray(512)
    boot[0:10] = b"\xEB\x28\x90DLRDISK"
    struct.pack_into("<HBHBHHBH", boot, 11, 512, 1, 1, 1, 16, 452, 0xF8, 2)
    disk_256k[0:512] = boot
    # Root directory at 0x600 (since spf=2 -> (1 + 1*2)*512 = 0x600)
    entry = bytearray(32)
    entry[0:8] = b"CAS2    "
    entry[8:11] = b"EXE"
    struct.pack_into("<HI", entry, 26, 2, 228889)
    disk_256k[0x600:0x620] = entry
    disk_256k[FLASH_DRIVE_SIZE : FLASH_DRIVE_SIZE + 16] = b"PART2_DATA_BYTES"

    hdr = bytearray(0x280)
    struct.pack_into(">II", hdr, 0x1C, 0x280, 0x40280)
    cfx_blob = bytes(hdr) + bytes(disk_256k) + b"CAS2\x00" + full_bmp

    prep = prepare_addin_payload(cfx_blob, "CAS2.CFX")
    assert prep.format_kind == "CFX"
    assert prep.drive_count == 2
    assert len(prep.disk_image) == 2 * FLASH_DRIVE_SIZE
    assert prep.exe_name == "CAS2.EXE"
    assert prep.icon_bmp_76 == bmp_pixels

    mdl1_frame = _make_frame(DEFAULT_MDL1_BODY)
    fake = FakeSerialPort(
        [bytes([DC3]), mdl1_frame, bytes([ACK])]
        + [bytes([ACK])] * (1 + 128)  # ADN1 FR02 + 128 sectors
        + [bytes([ACK])] * (1 + 128)  # ADN1 FR03 + 128 sectors
        + [bytes([ACK])]  # single END1
    )
    tr = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        sent_sec = FlashManager(tr).write_drive("M", prep.disk_image)
    assert sent_sec == 256
    sent = b"".join(fake.tx_log)
    assert _make_frame(build_adn1_body(b"FR02", FLASH_DRIVE_SIZE)) in sent
    assert _make_frame(build_adn1_body(b"FR03", FLASH_DRIVE_SIZE)) in sent
    assert sent.count(b"END1") == 1

    with pytest.raises(FormatError):
        FlashManager(tr).write_drive("Q", prep.disk_image)


def test_flash_manager_probe_detects_multi_drive_span() -> None:
    inf1 = bytearray(b"\xFF" * FLASH_DRIVE_SIZE)
    for idx in range(14):
        rec = serialize_menu_entry(
            MenuEntry(idx, 1, "1.00", f"ROM{idx}.EXE", "D:\\", f"ROM{idx}.BMP")
        )
        inf1[0x4000 + idx * 66 : 0x4000 + (idx + 1) * 66] = rec
    inf1[0x4000 + 14 * 66 : 0x4000 + 15 * 66] = serialize_menu_entry(
        MenuEntry(14, 2, "1.01", "CAS2.EXE", "M:\\", "CAS2.BMP", "CAS2")
    )

    bpb_head = bytearray(32)
    bpb_head[0:10] = b"\xEB\x28\x90DLRDISK"
    struct.pack_into("<HBHBHHBH", bpb_head, 11, 512, 1, 1, 1, 16, 452, 0xF8, 2)
    assert parse_dlrdisk_drive_count(bytes(bpb_head)) == 2

    mdl1_frame = _make_frame(DEFAULT_MDL1_BODY)
    otp1_inf1 = b"OTP1INF1" + struct.pack(">II", FLASH_DRIVE_SIZE, 1024) + b"\xFF" * 22
    otp2_bpb = b"OTP2FR00" + struct.pack(">II", FLASH_DRIVE_SIZE, 32) + b"\xFF" * 22

    fake = FakeSerialPort([
        bytes([DC3]),
        mdl1_frame,
        bytes([ACK]),
        _make_frame(otp1_inf1),
        _make_frame(bytes(inf1)),
        _make_frame(otp2_bpb),
        _make_frame(bytes(bpb_head), frame_start=SEGMENT_FRAME_START),
        bytes([ACK]),
    ])
    tr = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        info = FlashManager(tr).probe()

    assert info.slots[1].letter == "M"
    assert info.slots[1].status == "Zajęty"
    assert info.slots[1].size_bytes == 2 * FLASH_DRIVE_SIZE
    assert info.slots[2].letter == "N"
    assert info.slots[2].status == "Zajęty (cz. 2)"
    assert "CAS2.EXE" in info.slots[2].name
    assert "(z M:)" in info.slots[2].name
    assert _make_frame(build_req2_body(b"FR02", 0, 32)) in b"".join(fake.tx_log)


def test_remove_inf1_clears_icon_and_multi_erase_move() -> None:
    buf = bytearray(b"\xFF" * FLASH_DRIVE_SIZE)
    for idx in range(14):
        rec = serialize_menu_entry(
            MenuEntry(idx, 1, "1.00", f"ROM{idx}.EXE", "D:\\", f"ROM{idx}.BMP")
        )
        buf[0x4000 + idx * 66 : 0x4000 + (idx + 1) * 66] = rec
    buf[0x6000:0x6400] = b"\x00" * 0x400
    buf[0x6400:0x6800] = b"\x00" * 0x400

    with_icon = add_or_replace_inf1_drive_entry(bytes(buf), "L", "PHYSIUM.EXE")
    assert any(b != 0x00 for b in with_icon[0x6500:0x6614])
    cleared = remove_inf1_drive_entry(with_icon, "L")
    assert all(b == 0x00 for b in cleared[0x6500:0x6614])

    mdl1_frame = _make_frame(DEFAULT_MDL1_BODY)
    fake_er = FakeSerialPort(
        [bytes([DC3]), mdl1_frame, bytes([ACK])]
        + [bytes([ACK])] * (1 + 128)
        + [bytes([ACK])] * (1 + 128)
        + [bytes([ACK])]
    )
    tr_er = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake_er,
        sleep_fn=lambda _s: None,
    )
    with tr_er:
        FlashManager(tr_er).erase_drive("M", method="fill_ff", drive_count=2)
    sent_er = b"".join(fake_er.tx_log)
    assert _make_frame(build_adn1_body(b"FR02", FLASH_DRIVE_SIZE)) in sent_er
    assert _make_frame(build_adn1_body(b"FR03", FLASH_DRIVE_SIZE)) in sent_er
    assert sent_er.count(b"END1") == 1

    inf1_sectors = (len(with_icon) + FLASH_SECTOR_SIZE - 1) // FLASH_SECTOR_SIZE
    fake_mv = FakeSerialPort(
        [bytes([DC3]), mdl1_frame, bytes([ACK]), bytes([ACK]), bytes([ACK])]
        + [bytes([ACK])] * inf1_sectors
        + [bytes([ACK])]
    )
    tr_mv = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake_mv,
        sleep_fn=lambda _s: None,
    )
    with tr_mv:
        FlashManager(tr_mv).move_drive("L", "O", update_menu=True, current_inf1=with_icon)
    sent_mv = b"".join(fake_mv.tx_log)
    assert _make_frame(build_fmv1_body(b"FR01", b"FR04")) in sent_mv
    assert b"M:\\" in sent_mv
    assert sent_mv.count(b"END1") == 1


def _make_inf1_with_note() -> bytes:
    buf = bytearray(b"\xFF" * FLASH_DRIVE_SIZE)
    for idx in range(14):
        rec = serialize_menu_entry(
            MenuEntry(idx, 1, "1.00", f"ROM{idx}.EXE", "D:\\", f"ROM{idx}.BMP")
        )
        buf[0x4000 + idx * 66 : 0x4000 + (idx + 1) * 66] = rec
    buf[INF1_NOTE_HEADER_OFFSET : INF1_NOTE_HEADER_OFFSET + 32] = (
        b"\xFF\xFFNOTE\x4C\x06" + b"\x00" * 24
    )
    buf[INF1_NOTE_TABLE_OFFSET : INF1_NOTE_TABLE_OFFSET + 6 * 16] = b"\x00" * (6 * 16)
    buf[0x6000:0x6C00] = b"\x00" * 0xC00
    return bytes(buf)


def test_note_table_sequential_dos_drives_and_multidrive() -> None:
    base = _make_inf1_with_note()
    assert has_inf1_note_table(base)

    # 1. Install 2-drive CAS2 on L: (FR01+FR02 -> DOS L:\)
    inf1 = add_or_replace_inf1_drive_entry(base, "L", "CAS2.EXE", version="1.01", drive_count=2)
    note = parse_inf1_note_table(inf1)
    assert note is not None
    assert note[0] == NoteSlotEntry(0, True, "CAS2", 0xA2)
    assert note[1] == NoteSlotEntry(1, True, "CAS2", 0xA2)
    assert not note[2].occupied
    assert compute_note_dos_drives(note) == {0: "L", 1: "L"}

    # 2. Install 1-drive PHYSIUM on physical N: (FR03 -> DOS M:\!)
    inf1 = add_or_replace_inf1_drive_entry(inf1, "N", "PHYSIUM.EXE", version="1.00", drive_count=1)
    note = parse_inf1_note_table(inf1)
    assert note is not None
    assert note[2] == NoteSlotEntry(2, True, "PHYSIUM", 0xA4)
    assert compute_note_dos_drives(note) == {0: "L", 1: "L", 2: "M"}

    # 3. Install second 2-drive app on physical O: (FR04+FR05 -> DOS N:\!)
    inf1 = add_or_replace_inf1_drive_entry(inf1, "O", "APP2.EXE", version="1.00", drive_count=2)
    note = parse_inf1_note_table(inf1)
    assert note is not None
    assert compute_note_dos_drives(note) == {0: "L", 1: "L", 2: "M", 3: "N", 4: "N"}

    user_entries = [e for e in parse_inf1_menu_entries(inf1) if e.flags == 2]
    assert [(e.exe_name, e.drive_path) for e in user_entries] == [
        ("CAS2.EXE", "L:\\"),
        ("PHYSIUM.EXE", "M:\\"),
        ("APP2.EXE", "N:\\"),
    ]

    slots = parse_inf1_slots(inf1)
    assert slots[0].status == "Zajęty"
    assert slots[0].size_bytes == 2 * FLASH_DRIVE_SIZE
    assert slots[1].status == "Zajęty (cz. 2)"
    assert "(z L:)" in slots[1].name
    assert slots[2].status == "Zajęty"
    assert "[DOS M:]" in slots[2].name
    assert slots[3].status == "Zajęty"
    assert "[DOS N:]" in slots[3].name
    assert slots[4].status == "Zajęty (cz. 2)"
    assert "(z O:)" in slots[4].name

    # 4. Remove 2-drive CAS2 on L: -> frees FR01+FR02; remaining seg_id 0xA4/0xA5 map to M:\ and N:\
    after_rm = remove_inf1_drive_entry(inf1, "L", drive_count=2)
    note_rm = parse_inf1_note_table(after_rm)
    assert note_rm is not None
    assert not note_rm[0].occupied and not note_rm[1].occupied
    user_rm = [e for e in parse_inf1_menu_entries(after_rm) if e.flags == 2]
    assert [(e.exe_name, e.drive_path) for e in user_rm] == [
        ("PHYSIUM.EXE", "M:\\"),
        ("APP2.EXE", "N:\\"),
    ]


def test_note_move_inf1_drive_entry() -> None:
    base = _make_inf1_with_note()
    inf1 = add_or_replace_inf1_drive_entry(base, "L", "CAS2.EXE", drive_count=2)
    inf1 = add_or_replace_inf1_drive_entry(inf1, "N", "PHYSIUM.EXE", drive_count=1)
    moved = move_inf1_drive_entry(inf1, "N", "P")
    note = parse_inf1_note_table(moved)
    assert note is not None
    assert not note[2].occupied
    assert note[4] == NoteSlotEntry(4, True, "PHYSIUM", 0xA6)
    user_entries = [e for e in parse_inf1_menu_entries(moved) if e.flags == 2]
    assert [(e.exe_name, e.drive_path) for e in user_entries] == [
        ("CAS2.EXE", "L:\\"),
        ("PHYSIUM.EXE", "M:\\"),
    ]


def test_write_drive_updates_note_table_for_multidrive() -> None:
    inf1 = _make_inf1_with_note()
    img_256k = build_dlrdisk_image(b"MZ" + b"\x00" * 1024, "CAS2.EXE") + (
        b"\x00" * FLASH_DRIVE_SIZE
    )
    assert len(img_256k) == 2 * FLASH_DRIVE_SIZE
    inf1_sectors = (len(inf1) + FLASH_SECTOR_SIZE - 1) // FLASH_SECTOR_SIZE

    mdl1_frame = _make_frame(DEFAULT_MDL1_BODY)
    fake = FakeSerialPort(
        [bytes([DC3]), mdl1_frame, bytes([ACK])]
        + [bytes([ACK])] * (1 + 128)
        + [bytes([ACK])] * (1 + 128)
        + [bytes([ACK])] * (1 + inf1_sectors)
        + [bytes([ACK])]
    )
    tr = SerialTransport(
        SerialConfig(port="COM5", write_chunk_size=0),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        FlashManager(tr).write_drive(
            "L",
            img_256k,
            update_menu=True,
            exe_name="CAS2.EXE",
            version="1.01",
            current_inf1=inf1,
        )
    sent = b"".join(fake.tx_log)
    assert b"CAS2\x00\x00\x00\x00\x01\x10\x00\xa2\xa2\x00\x00" in sent


def test_init_note_table_recovers_wiped_inf1() -> None:
    buf = bytearray(b"\xFF" * FLASH_DRIVE_SIZE)
    for idx in range(14):
        buf[0x4000 + idx * 66 : 0x4000 + (idx + 1) * 66] = serialize_menu_entry(
            MenuEntry(idx, 1, "1.00", f"ROM{idx}.EXE", "D:\\", f"ROM{idx}.BMP")
        )
    buf[0x4000 + 14 * 66 : 0x4000 + 15 * 66] = serialize_menu_entry(
        MenuEntry(14, 2, "1.00", "PHYSIUM.EXE", "N:\\", "PHYSIUM.BMP", "PHYSIUM")
    )
    buf[0x4000 + 15 * 66 : 0x4000 + 16 * 66] = serialize_menu_entry(
        MenuEntry(15, 2, "1.00", "CAS2.EXE", "L:\\", "CAS2.BMP", "CAS2")
    )
    buf[0x6000:0x6C00] = b"\x00" * 0xC00
    assert not has_inf1_note_table(bytes(buf))

    recovered = add_or_replace_inf1_drive_entry(
        bytes(buf), "L", "CAS2.EXE", version="1.00", drive_count=2
    )
    assert has_inf1_note_table(recovered)
    note = parse_inf1_note_table(recovered)
    assert note is not None
    assert note[0] == NoteSlotEntry(0, True, "CAS2", 0xA2)
    assert note[1] == NoteSlotEntry(1, True, "CAS2", 0xA2)
    assert note[2] == NoteSlotEntry(2, True, "PHYSIUM", 0xA4)
    user_entries = [e for e in parse_inf1_menu_entries(recovered) if e.flags == 2]
    assert [(e.exe_name, e.drive_path) for e in user_entries] == [
        ("PHYSIUM.EXE", "M:\\"),
        ("CAS2.EXE", "L:\\"),
    ]


def test_inf1_icons_shift_with_entries_on_replace_and_remove() -> None:
    base = _make_inf1_with_note()
    cas_icon = render_text_icon_30x19("CAS2")
    phys_icon = render_text_icon_30x19("PHYSIUM")

    inf1 = add_or_replace_inf1_drive_entry(
        base, "L", "CAS2.EXE", drive_count=2, icon_bmp_76=cas_icon
    )
    inf1 = add_or_replace_inf1_drive_entry(
        inf1, "N", "PHYSIUM.EXE", drive_count=1, icon_bmp_76=phys_icon
    )
    assert extract_inf1_icon(inf1, 14) == cas_icon
    assert extract_inf1_icon(inf1, 15) == phys_icon

    # Replacing CAS2 shifts PHYSIUM to index 14 and puts CAS2 at index 15
    replaced = add_or_replace_inf1_drive_entry(
        inf1, "L", "CAS2.EXE", drive_count=2, icon_bmp_76=cas_icon
    )
    assert extract_inf1_icon(replaced, 14) == phys_icon
    assert extract_inf1_icon(replaced, 15) == cas_icon

    # Removing PHYSIUM shifts CAS2 back to index 14 and clears index 15
    removed = remove_inf1_drive_entry(replaced, "N", drive_count=1)
    assert extract_inf1_icon(removed, 14) == cas_icon
    assert extract_inf1_icon(removed, 15) == b"\xFF\xFF\xFF\xFC" * 19
