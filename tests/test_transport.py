"""Contract tests for afx20.transport and diagnostic CLI (specs/01-transport-protocol.md)."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from afx20.cli import app
from afx20.exceptions import ChecksumError, HandshakeError, TransferTimeoutError
from afx20.transport import (
    ACK,
    DC3,
    FRAME_START,
    NAK,
    SYN,
    HeaderPacket,
    SerialConfig,
    SerialTransport,
    SniffEvent,
    calculate_checksum,
    verify_checksum,
)


class FakeSerialPort:
    """In-memory mock implementing SerialPortLike."""

    def __init__(self, rx_chunks: list[bytes] | None = None) -> None:
        self.dtr = False
        self.rts = False
        self.timeout: float | None = 1.0
        self._is_open = True
        self._rx = bytearray(b"".join(rx_chunks or []))
        self.tx_log: list[bytes] = []
        self.events: list[str] = []

    @property
    def is_open(self) -> bool:
        return self._is_open

    def feed(self, data: bytes) -> None:
        self._rx.extend(data)

    def read(self, size: int = 1) -> bytes:
        if not self._rx:
            return b""
        take = min(size, len(self._rx))
        out = bytes(self._rx[:take])
        del self._rx[:take]
        return out

    def write(self, data: bytes) -> int:
        self.tx_log.append(bytes(data))
        self.events.append("write")
        return len(data)

    def flush(self) -> None:
        self.events.append("flush")

    def close(self) -> None:
        self._is_open = False


def test_open_sets_dtr_rts_and_waits() -> None:
    fake = FakeSerialPort()
    sleep_calls: list[float] = []

    def fake_sleep(seconds: float) -> None:
        assert fake.dtr is True
        assert fake.rts is False
        sleep_calls.append(seconds)

    cfg = SerialConfig(port="COM5", stabilize_delay=0.15)
    tr = SerialTransport(cfg, port_factory=lambda _c: fake, sleep_fn=fake_sleep)
    tr.open()

    assert fake.dtr is True
    assert fake.rts is False
    assert sleep_calls == [0.15]
    tr.close()
    assert fake.is_open is False


def test_open_respects_custom_dtr_rts() -> None:
    fake = FakeSerialPort()
    cfg = SerialConfig(port="COM5", dtr=True, rts=False, stopbits=2, parity="E")
    tr = SerialTransport(cfg, port_factory=lambda _c: fake, sleep_fn=lambda _s: None)
    with tr:
        assert fake.dtr is True
        assert fake.rts is False


def test_checksum_calculation_and_verification() -> None:
    assert calculate_checksum(b"\x00") == 0x00
    assert calculate_checksum(b"\x01") == 0xFF
    assert calculate_checksum(b"\xAA\x55") == 0x01
    assert verify_checksum(b"\xAA\x55", 0x01) is True
    assert verify_checksum(b"\xAA\x55", 0x02) is False


def test_header_packet_roundtrip_52_bytes() -> None:
    hdr = HeaderPacket(data_type=b"P1", name="PROG1", param=b"\x00\x01", data_size=258)
    frame = hdr.to_frame()

    assert len(frame) == 52
    assert frame[0] == FRAME_START
    assert verify_checksum(frame[1:-1], frame[-1]) is True

    decoded = HeaderPacket.from_frame(frame)
    assert decoded.data_type == b"P1"
    assert decoded.name == "PROG1"
    assert decoded.param == b"\x00\x01"
    assert decoded.data_size == 258


def test_handshake_sender_success_and_timeout() -> None:
    fake_ok = FakeSerialPort([bytes([DC3])])
    tr_ok = SerialTransport(
        SerialConfig(port="COM5"), port_factory=lambda _c: fake_ok, sleep_fn=lambda _s: None
    )
    with tr_ok:
        tr_ok.handshake_as_sender()
    assert fake_ok.tx_log == [bytes([SYN])]

    fake_timeout = FakeSerialPort([])
    tr_to = SerialTransport(
        SerialConfig(port="COM5"), port_factory=lambda _c: fake_timeout, sleep_fn=lambda _s: None
    )
    with tr_to:
        with pytest.raises(TransferTimeoutError):
            tr_to.handshake_as_sender()

    fake_bad = FakeSerialPort([bytes([NAK])])
    tr_bad = SerialTransport(
        SerialConfig(port="COM5"), port_factory=lambda _c: fake_bad, sleep_fn=lambda _s: None
    )
    with tr_bad:
        with pytest.raises(HandshakeError):
            tr_bad.handshake_as_sender()


def test_handshake_receiver_success_and_cancel() -> None:
    fake_ok = FakeSerialPort([bytes([SYN])])
    tr_ok = SerialTransport(
        SerialConfig(port="COM5"), port_factory=lambda _c: fake_ok, sleep_fn=lambda _s: None
    )
    with tr_ok:
        tr_ok.handshake_as_receiver()
    assert fake_ok.tx_log == [bytes([DC3])]

    fake_cancel = FakeSerialPort([])
    tr_cancel = SerialTransport(
        SerialConfig(port="COM5"), port_factory=lambda _c: fake_cancel, sleep_fn=lambda _s: None
    )
    with tr_cancel:
        with pytest.raises(TransferTimeoutError):
            tr_cancel.handshake_as_receiver(should_cancel=lambda: True)


def test_send_frame_retries_on_nak() -> None:
    fake = FakeSerialPort([bytes([NAK, ACK])])
    tr = SerialTransport(
        SerialConfig(port="COM5", max_retries=3, write_chunk_size=0),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        tr.send_frame(b"\x00\x00Hello")
    assert len(fake.tx_log) == 2
    assert fake.tx_log[0] == fake.tx_log[1]

    fake_fail = FakeSerialPort([bytes([NAK, NAK, NAK])])
    tr_fail = SerialTransport(
        SerialConfig(port="COM5", max_retries=3),
        port_factory=lambda _c: fake_fail,
        sleep_fn=lambda _s: None,
    )
    with tr_fail:
        with pytest.raises(ChecksumError):
            tr_fail.send_frame(b"\x00\x00Hello")


def test_receive_frame_sends_ack_or_nak() -> None:
    payload = b"\x00\x00Test"
    good_chk = calculate_checksum(payload)
    bad_chk = (good_chk + 1) & 0xFF
    bad_frame = bytes([FRAME_START]) + payload + bytes([bad_chk])
    good_frame = bytes([FRAME_START]) + payload + bytes([good_chk])

    fake = FakeSerialPort([bad_frame, good_frame])
    tr = SerialTransport(
        SerialConfig(port="COM5", max_retries=3),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        received = tr.receive_frame(len(payload))
    assert received == payload
    assert fake.tx_log == [bytes([NAK]), bytes([ACK])]


def test_sniff_responds_to_syn_and_frames() -> None:
    hdr_frame = HeaderPacket(data_type=b"P1", name="TEST", data_size=12).to_frame()
    fake = FakeSerialPort([bytes([SYN]), hdr_frame])
    events: list[SniffEvent] = []

    def stop_when_drained() -> bool:
        return len(fake._rx) == 0 and len(events) >= 5

    tr = SerialTransport(
        SerialConfig(port="COM5"),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        tr.sniff(on_event=events.append, should_cancel=stop_when_drained)

    assert fake.tx_log == [bytes([DC3]), bytes([ACK])]
    rx_frames = [e for e in events if e.direction == "RX" and len(e.raw_bytes) == 52]
    assert len(rx_frames) == 1
    assert rx_frames[0].checksum_ok is True
    assert "TEST" in rx_frames[0].note


def test_sniff_cas100_mdl1_handshake() -> None:
    mdl1_frame = bytes.fromhex(
        "3A4D444C315A58393435FF3033383430304E312E303200001000000004000000010007FFFFFFFF49"
    )
    fake = FakeSerialPort([bytes([SYN])])
    events: list[SniffEvent] = []

    def handle_event(ev: SniffEvent) -> None:
        events.append(ev)
        if ev.direction == "TX" and ev.raw_bytes == bytes([DC3]):
            fake.feed(mdl1_frame)
        elif ev.direction == "TX" and "MDL1" in ev.note:
            fake.feed(bytes([ACK]))

    def stop_when_drained() -> bool:
        return len(fake._rx) == 0 and len(events) >= 7

    tr = SerialTransport(
        SerialConfig(port="COM5"),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        tr.sniff(on_event=handle_event, should_cancel=stop_when_drained)

    assert fake.tx_log == [bytes([DC3]), mdl1_frame, bytes([ACK])]


def test_cas100_header_serce1_exact_roundtrip() -> None:
    from afx20.transport import Cas100Header

    raw = bytes.fromhex(
        "3A4D435331000000014701534552434531FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF16"
    )
    hdr = Cas100Header.from_frame(raw)
    assert hdr.header_type == b"MCS1"
    assert hdr.data_size == 327
    assert hdr.item_type == 0x01
    assert hdr.name == "SERCE1"
    assert hdr.to_frame() == raw


def test_receive_and_send_cas100_objects() -> None:
    from afx20.transport import Cas100Header, DEFAULT_MDL1_BODY, END1_BODY, calculate_checksum

    mdl1_frame = bytes([FRAME_START]) + DEFAULT_MDL1_BODY + bytes([calculate_checksum(DEFAULT_MDL1_BODY)])
    end1_frame = bytes([FRAME_START]) + END1_BODY + bytes([calculate_checksum(END1_BODY)])
    payload = b"\x00" * 10 + b"\xF7\x18\x00"
    hdr = Cas100Header(data_size=len(payload), item_type=0x01, name="PROG1")
    data_frame = bytes([FRAME_START]) + payload + bytes([calculate_checksum(payload)])

    # Receiver test
    fake_rx = FakeSerialPort([bytes([SYN]), mdl1_frame, bytes([ACK]), hdr.to_frame(), data_frame, end1_frame])
    tr_rx = SerialTransport(SerialConfig(port="COM5"), port_factory=lambda _c: fake_rx, sleep_fn=lambda _s: None)
    with tr_rx:
        objs = tr_rx.receive_cas100_objects()
    assert objs == [(hdr, payload)]

    # Sender test
    fake_tx = FakeSerialPort([bytes([DC3]), mdl1_frame, bytes([ACK]), bytes([ACK]), bytes([ACK]), bytes([ACK])])
    tr_tx = SerialTransport(SerialConfig(port="COM5"), port_factory=lambda _c: fake_tx, sleep_fn=lambda _s: None)
    with tr_tx:
        tr_tx.send_cas100_objects([(hdr, payload)])
    assert fake_tx.tx_log[0] == bytes([SYN])
    assert b"".join(fake_tx.tx_log).endswith(end1_frame)


def test_format_hexdump_fixed_width_columns() -> None:
    from afx20.transport import format_hexdump

    dump_1 = format_hexdump(b"\x16")
    dump_40 = format_hexdump(b"A" * 40)
    lines = [dump_1, *dump_40.splitlines()]
    assert all(len(line) == len(lines[0]) for line in lines)
    assert len(lines[0]) == 77
    assert " | " in lines[0]
    assert "  |  " in lines[0]


def test_send_frame_handles_overwrite_0x21() -> None:
    from afx20.transport import OVERWRITE_REQ

    fake = FakeSerialPort([bytes([OVERWRITE_REQ, ACK])])
    tr = SerialTransport(
        SerialConfig(port="COM5"),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        tr.send_frame(b"\x00\x00Data")
    assert fake.tx_log[-1] == bytes([ACK])


def test_send_frame_paces_large_payload() -> None:
    fake = FakeSerialPort([bytes([ACK])])
    sleeps: list[float] = []
    cfg = SerialConfig(
        port="COM5",
        stabilize_delay=0.1,
        write_chunk_size=32,
        write_chunk_delay=0.02,
    )
    tr = SerialTransport(cfg, port_factory=lambda _c: fake, sleep_fn=sleeps.append)
    with tr:
        sleeps.clear()
        tr.send_frame(b"A" * 100)  # 102-byte frame -> 32 + 32 + 32 + 6 = 4 chunks, 3 sleeps

    assert len(fake.tx_log) == 4
    assert sleeps == [0.02, 0.02, 0.02]


def test_cas100_bku1_header_roundtrip() -> None:
    from afx20.transport import Cas100Header

    hdr = Cas100Header(header_type=b"BKU1", data_size=224, item_type=0x00, name="RAMC", extra=b"\xFF" * 26)
    frame = hdr.to_frame()
    assert len(frame) == 40
    decoded = Cas100Header.from_frame(frame)
    assert decoded.header_type == b"BKU1"
    assert decoded.name == "RAMC"
    assert decoded.data_size == 224
    assert decoded.to_frame() == frame


def test_receive_frame_wait_for_start_handles_password_delay() -> None:
    payload = b"\x00\x00OK"
    frame = bytes([FRAME_START]) + payload + bytes([calculate_checksum(payload)])
    fake = FakeSerialPort([])
    reads = {"count": 0}
    orig_read = fake.read

    def delayed_read(size: int = 1) -> bytes:
        reads["count"] += 1
        if reads["count"] == 3:
            fake.feed(frame)
        return orig_read(size)

    fake.read = delayed_read  # type: ignore[method-assign]
    tr = SerialTransport(
        SerialConfig(port="COM5"),
        port_factory=lambda _c: fake,
        sleep_fn=lambda _s: None,
    )
    with tr:
        received = tr.receive_frame(len(payload), wait_for_start=5.0)
    assert received == payload


def test_cas100_name_with_casio_minus_0x99_roundtrip() -> None:
    from afx20.transport import Cas100Header

    raw_body = bytes.fromhex(
        "4D43533100000002E601434F4E5499993031FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF"
    )
    hdr = Cas100Header.from_body(raw_body)
    assert hdr.name == "CONT--01"
    assert hdr.to_body() == raw_body


def test_cli_help_and_ports() -> None:
    runner = CliRunner()
    res_help = runner.invoke(app, ["--help"])
    assert res_help.exit_code == 0
    assert "sniff" in res_help.output
    assert "ports" in res_help.output

    res_ports = runner.invoke(app, ["ports"])
    assert res_ports.exit_code == 0
