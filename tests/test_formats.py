"""Contract tests for afx20.formats and high-level transport helpers."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from afx20.exceptions import FormatError
from afx20.formats import (
    FLASH_PAD_BYTE,
    FLASH_SECTOR_SIZE,
    CasioObject,
    chunk_flash_image,
    read_cat,
    read_csv_list,
    read_csv_matrix,
    read_fxi,
    read_json_data,
    write_cat,
    write_csv_list,
    write_csv_matrix,
    write_fxi,
    write_json_data,
)
from afx20.transport import ACK, DC3, FRAME_START, SYN, HeaderPacket, SerialConfig, SerialTransport, calculate_checksum
from tests.test_transport import FakeSerialPort


def test_cat_roundtrip(tmp_path: Path) -> None:
    obj = CasioObject.from_raw(b"P1", "HELLO", b"\xF7\x18\x0D\xFF", param=b"\x00\x01")
    cat_path = tmp_path / "backup.cat"
    write_cat([obj], cat_path)
    loaded = read_cat(cat_path)
    assert len(loaded) == 1
    assert loaded[0].header == obj.header
    assert loaded[0].payload == obj.payload
    assert loaded[0].raw_data == b"\xF7\x18\x0D\xFF"


def test_fxi_roundtrip(tmp_path: Path) -> None:
    obj = CasioObject.from_raw(b"L1", "List 1", b"\x00" * 20)
    fxi_path = tmp_path / "backup.fxi"
    write_fxi([obj], fxi_path)
    loaded = read_fxi(fxi_path)
    assert loaded == [obj]


def test_cat_and_fxi_cas100_roundtrip(tmp_path: Path) -> None:
    from afx20.transport import Cas100Header

    payload = b"\x00" * 10 + b"\xF7\x18\x00"
    hdr = Cas100Header(data_size=len(payload), item_type=0x01, name="SERCE1")
    obj = CasioObject(header=hdr, payload=payload)

    cat_path = tmp_path / "cas100.cat"
    write_cat([obj], cat_path)
    assert read_cat(cat_path) == [obj]

    fxi_path = tmp_path / "cas100.fxi"
    write_fxi([obj], fxi_path)
    assert read_fxi(fxi_path) == [obj]


def test_cat_cas100_program_with_password_and_text_roundtrip(tmp_path: Path) -> None:
    from afx20.tokens import tokenize_basic
    from afx20.transport import CAS100_BASIC_EOF, Cas100Header

    prefix = b"KON\x00\x00\x00\x00\x00\x00\x00"
    code = 'Text 2,100,"GRA:"\nClrText'
    payload = prefix + tokenize_basic(code, append_eof=True, eof_byte=CAS100_BASIC_EOF)
    hdr = Cas100Header(data_size=len(payload), item_type=0x01, name="GRA---01")
    obj = CasioObject(header=hdr, payload=payload)

    cat_path = tmp_path / "prog.cat"
    write_cat([obj], cat_path)
    cat_text = cat_path.read_text(encoding="utf-8")

    assert "Data Type:PG" in cat_text
    assert "File Name:GRA---01" in cat_text
    assert "Password:KON" in cat_text
    assert 'Text 2,100,"GRA:"' in cat_text
    assert read_cat(cat_path) == [obj]


def test_csv_and_json_roundtrip(tmp_path: Path) -> None:
    mat = [[Decimal("1"), Decimal("-2.5")], [Decimal("3.14"), Decimal("0")]]
    mat_path = tmp_path / "mat.csv"
    write_csv_matrix(mat, mat_path)
    assert read_csv_matrix(mat_path) == mat

    lst = [Decimal("10"), Decimal("20.5"), Decimal("-3")]
    lst_path = tmp_path / "list.csv"
    write_csv_list(lst, lst_path)
    assert read_csv_list(lst_path) == lst

    json_path = tmp_path / "data.json"
    write_json_data({"kind": "list", "name": "List 1", "data": ["10", "20.5"]}, json_path)
    assert read_json_data(json_path)["name"] == "List 1"


def test_flash_chunking() -> None:
    with pytest.raises(FormatError):
        chunk_flash_image(b"")

    exact = b"\xAA" * (FLASH_SECTOR_SIZE * 2)
    sectors_exact = chunk_flash_image(exact)
    assert len(sectors_exact) == 2
    assert all(len(s) == FLASH_SECTOR_SIZE for s in sectors_exact)

    partial = b"\x55" * 10
    sectors_partial = chunk_flash_image(partial)
    assert len(sectors_partial) == 1
    assert len(sectors_partial[0]) == FLASH_SECTOR_SIZE
    assert sectors_partial[0][:10] == partial
    assert sectors_partial[0][10:] == bytes([FLASH_PAD_BYTE]) * (FLASH_SECTOR_SIZE - 10)


def test_transport_send_and_receive_object() -> None:
    obj = CasioObject.from_raw(b"P1", "PROG1", b"\xF7\x18\xFF")
    fake_tx = FakeSerialPort([bytes([DC3, ACK, ACK])])
    tr_tx = SerialTransport(
        SerialConfig(port="COM5"),
        port_factory=lambda _c: fake_tx,
        sleep_fn=lambda _s: None,
    )
    with tr_tx:
        tr_tx.send_object(obj.header, obj.payload)
    sent_stream = b"".join(fake_tx.tx_log)
    assert sent_stream.startswith(bytes([SYN]))
    assert obj.header.to_frame() in sent_stream

    data_frame = (
        bytes([FRAME_START])
        + obj.payload
        + bytes([calculate_checksum(obj.payload)])
    )
    fake_rx = FakeSerialPort([bytes([SYN]), obj.header.to_frame(), data_frame])
    tr_rx = SerialTransport(
        SerialConfig(port="COM5"),
        port_factory=lambda _c: fake_rx,
        sleep_fn=lambda _s: None,
    )
    with tr_rx:
        hdr, payload = tr_rx.receive_object()
    assert hdr == obj.header
    assert payload == obj.payload


def test_transport_flash_addin() -> None:
    sectors = chunk_flash_image(b"\x01\x02\x03")
    fake = FakeSerialPort([bytes([DC3, ACK])])
    progress_calls: list[tuple[int, int]] = []
    tr = SerialTransport(
        SerialConfig(port="COM5", baudrate=38400),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        tr.flash_addin(sectors, on_progress=lambda cur, tot, _m: progress_calls.append((cur, tot)))
    assert progress_calls == [(0, 1), (1, 1)]
