"""Serial transport layer for Casio Algebra FX 2.0 / 2.0 PLUS via SB-87."""

from __future__ import annotations

import struct
import time
from dataclasses import dataclass
from typing import Callable, Literal, Protocol, Sequence

import serial
from serial.tools import list_ports as serial_list_ports

from afx20.exceptions import (
    ChecksumError,
    HandshakeError,
    ProtocolError,
    TransferTimeoutError,
    TransportError,
)

# Casio Serial Protocol constants
SYN = 0x16
DC3 = 0x13
FRAME_START = 0x3A
SEGMENT_FRAME_START = 0x3E
ACK = 0x06
NAK = 0x15
OVERWRITE_REQ = 0x21
BASIC_EOF = 0xFF

HEADER_BODY_SIZE = 50
HEADER_FRAME_SIZE = 52
CAS100_HEADER_BODY_SIZE = 38
CAS100_HEADER_FRAME_SIZE = 40
CAS100_PROGRAM_PREFIX = b"\x00" * 10
CAS100_BASIC_EOF = 0x00
DEFAULT_MDL1_BODY = bytes.fromhex(
    "4D444C315A58393435FF3033383430304E312E303200001000000004000000010007FFFFFFFF"
)
END1_BODY = b"END1" + b"\xFF" * 34
MIN_STABILIZE_DELAY = 0.1


def calculate_checksum(payload: bytes) -> int:
    """Compute 1-byte two's-complement checksum over payload (excluding 0x3A)."""
    return (0x100 - (sum(payload) & 0xFF)) & 0xFF


def verify_checksum(payload: bytes, expected: int) -> bool:
    """Verify 1-byte checksum against expected value."""
    return calculate_checksum(payload) == (expected & 0xFF)


def format_hexdump(data: bytes, width: int = 16) -> str:
    """Format bytes in Total Commander Lister-style fixed-width HEX | ASCII columns."""
    if not data:
        return ""
    half = width // 2
    lines: list[str] = []
    for offset in range(0, len(data), width):
        chunk = data[offset : offset + width]
        if half > 0:
            left_hex = " ".join(f"{b:02X}" for b in chunk[:half]).ljust(half * 3 - 1)
            right_hex = " ".join(f"{b:02X}" for b in chunk[half:]).ljust((width - half) * 3 - 1)
            hex_col = f"{left_hex} | {right_hex}"
        else:
            hex_col = " ".join(f"{b:02X}" for b in chunk).ljust(width * 3 - 1)
        ascii_col = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk).ljust(width)
        lines.append(f"{offset:04X}:  {hex_col}  |  {ascii_col}")
    return "\n".join(lines)


@dataclass(frozen=True)
class PortInfo:
    """Detected Windows COM port descriptor."""

    device: str
    description: str
    hwid: str
    is_prolific: bool


@dataclass(frozen=True)
class SerialConfig:
    """UART and SB-87 power-feed configuration."""

    port: str
    baudrate: int = 38400
    timeout: float = 5.0
    stabilize_delay: float = 0.15
    max_retries: int = 3
    dtr: bool = True
    rts: bool = False
    stopbits: int = 2
    parity: str = "N"
    write_chunk_size: int = 1
    write_chunk_delay: float = 0.002


CASIO_NAME_BYTE_TO_CHAR: dict[int, str] = {
    0x89: "+",
    0x99: "-",
    0xA9: "*",
    0xB9: "/",
}
CASIO_NAME_CHAR_TO_BYTE: dict[str, int] = {v: k for k, v in CASIO_NAME_BYTE_TO_CHAR.items()}


def decode_casio_name(raw: bytes) -> str:
    """Decode Casio 8-byte object name, mapping operator bytes (0x99='-', etc.) and escaping others."""
    trimmed = raw.split(b"\xFF", 1)[0].split(b"\x00", 1)[0]
    parts: list[str] = []
    for b in trimmed:
        if b in CASIO_NAME_BYTE_TO_CHAR:
            parts.append(CASIO_NAME_BYTE_TO_CHAR[b])
        elif 0x20 <= b <= 0x7E:
            parts.append(chr(b))
        else:
            parts.append(f"\\x{b:02X}")
    return "".join(parts)


def encode_casio_name(name: str, length: int = 8, pad_byte: int = 0xFF) -> bytes:
    """Encode object name back into fixed-length Casio bytes, preserving operator bytes & \\xXX."""
    out = bytearray()
    i = 0
    n = len(name)
    while i < n and len(out) < length:
        if name[i] == "\\" and i + 3 < n and name[i + 1] == "x":
            try:
                out.append(int(name[i + 2 : i + 4], 16))
                i += 4
                continue
            except ValueError:
                pass
        ch = name[i]
        if ch in CASIO_NAME_CHAR_TO_BYTE:
            out.append(CASIO_NAME_CHAR_TO_BYTE[ch])
        else:
            out.extend(ch.encode("ascii", errors="replace")[:1])
        i += 1
    return bytes(out[:length]).ljust(length, bytes([pad_byte]))


@dataclass(frozen=True)
class HeaderPacket:
    """50-byte Casio header body (52-byte frame with 0x3A and checksum)."""

    data_type: bytes
    name: str
    param: bytes = b"\x00\x00"
    data_size: int = 0

    def to_body(self) -> bytes:
        if len(self.data_type) != 2:
            raise ProtocolError(f"data_type must be 2 bytes, got {len(self.data_type)}")
        if len(self.param) != 2:
            raise ProtocolError(f"param must be 2 bytes, got {len(self.param)}")
        if not (0 <= self.data_size <= 0xFFFF):
            raise ProtocolError(f"data_size out of uint16 range: {self.data_size}")

        name_bytes = encode_casio_name(self.name, length=8, pad_byte=0x00)
        size_bytes = struct.pack(">H", self.data_size)
        reserved = b"\x00" * 36
        return self.data_type + name_bytes + self.param + size_bytes + reserved

    def to_frame(self) -> bytes:
        body = self.to_body()
        return bytes([FRAME_START]) + body + bytes([calculate_checksum(body)])

    @classmethod
    def from_body(cls, body: bytes) -> "HeaderPacket":
        if len(body) != HEADER_BODY_SIZE:
            raise ProtocolError(
                f"Header body must be {HEADER_BODY_SIZE} bytes, got {len(body)}"
            )
        data_type = body[0:2]
        name = decode_casio_name(body[2:10])
        param = body[10:12]
        (data_size,) = struct.unpack(">H", body[12:14])
        return cls(data_type=data_type, name=name, param=param, data_size=data_size)

    @classmethod
    def from_frame(cls, frame: bytes) -> "HeaderPacket":
        if len(frame) != HEADER_FRAME_SIZE:
            raise ProtocolError(
                f"Header frame must be {HEADER_FRAME_SIZE} bytes, got {len(frame)}"
            )
        if frame[0] != FRAME_START:
            raise ProtocolError(f"Expected frame start 0x3A, got 0x{frame[0]:02X}")
        body = frame[1:-1]
        checksum = frame[-1]
        if not verify_checksum(body, checksum):
            raise ChecksumError(
                f"Header checksum mismatch: expected 0x{calculate_checksum(body):02X}, got 0x{checksum:02X}"
            )
        return cls.from_body(body)


@dataclass(frozen=True)
class Cas100Header:
    """38-byte CAS100 header body (40-byte frame with 0x3A and checksum)."""

    header_type: bytes = b"MCS1"
    data_size: int = 0
    item_type: int = 0x01
    name: str = ""
    extra: bytes = b"\xFF" * 20

    def to_body(self) -> bytes:
        if len(self.header_type) != 4:
            raise ProtocolError(f"header_type must be 4 bytes, got {len(self.header_type)}")
        if not (0 <= self.data_size <= 0xFFFFFFFF):
            raise ProtocolError(f"data_size out of uint32 range: {self.data_size}")

        if self.header_type == b"BKU1":
            block_type = self.name.encode("ascii", errors="replace")[:4].ljust(4, b"\xFF")
            extra_26 = self.extra[:26].ljust(26, b"\xFF")
            return b"BKU1" + block_type + struct.pack(">I", self.data_size) + extra_26

        if len(self.extra) != 20:
            raise ProtocolError(f"extra must be 20 bytes, got {len(self.extra)}")
        name_bytes = encode_casio_name(self.name, length=8, pad_byte=0xFF)
        return (
            self.header_type
            + b"\x00"
            + struct.pack(">I", self.data_size)
            + bytes([self.item_type])
            + name_bytes
            + self.extra
        )

    def to_frame(self) -> bytes:
        body = self.to_body()
        return bytes([FRAME_START]) + body + bytes([calculate_checksum(body)])

    @classmethod
    def from_body(cls, body: bytes) -> "Cas100Header":
        if len(body) != CAS100_HEADER_BODY_SIZE:
            raise ProtocolError(
                f"CAS100 header body must be {CAS100_HEADER_BODY_SIZE} bytes, got {len(body)}"
            )
        header_type = body[0:4]
        if header_type == b"BKU1":
            name = body[4:8].split(b"\xFF", 1)[0].split(b"\x00", 1)[0].decode("ascii", errors="replace")
            (data_size,) = struct.unpack(">I", body[8:12])
            return cls(
                header_type=header_type,
                data_size=data_size,
                item_type=0x00,
                name=name,
                extra=body[12:38],
            )
        (data_size,) = struct.unpack(">I", body[5:9])
        item_type = body[9]
        name = decode_casio_name(body[10:18])
        extra = body[18:38]
        return cls(
            header_type=header_type,
            data_size=data_size,
            item_type=item_type,
            name=name,
            extra=extra,
        )

    @classmethod
    def from_frame(cls, frame: bytes) -> "Cas100Header":
        if len(frame) != CAS100_HEADER_FRAME_SIZE:
            raise ProtocolError(
                f"CAS100 header frame must be {CAS100_HEADER_FRAME_SIZE} bytes, got {len(frame)}"
            )
        if frame[0] != FRAME_START:
            raise ProtocolError(f"Expected frame start 0x3A, got 0x{frame[0]:02X}")
        body = frame[1:-1]
        checksum = frame[-1]
        if not verify_checksum(body, checksum):
            raise ChecksumError(
                f"CAS100 header checksum mismatch: expected 0x{calculate_checksum(body):02X}, got 0x{checksum:02X}"
            )
        return cls.from_body(body)


@dataclass(frozen=True)
class SniffEvent:
    """Single diagnostic event emitted by SerialTransport.sniff()."""

    timestamp: float
    direction: Literal["RX", "TX", "INFO"]
    raw_bytes: bytes
    note: str = ""
    checksum_ok: bool | None = None


class SerialPortLike(Protocol):
    """Minimal serial port interface for dependency injection and testing."""

    dtr: bool
    rts: bool
    timeout: float | None

    @property
    def is_open(self) -> bool: ...

    def read(self, size: int = 1) -> bytes: ...

    def write(self, data: bytes) -> int | None: ...

    def flush(self) -> None: ...

    def close(self) -> None: ...


def _default_port_factory(config: SerialConfig) -> SerialPortLike:
    parity_map = {
        "N": serial.PARITY_NONE,
        "E": serial.PARITY_EVEN,
        "O": serial.PARITY_ODD,
    }
    stopbits_val = serial.STOPBITS_TWO if config.stopbits == 2 else serial.STOPBITS_ONE
    parity_val = parity_map.get(config.parity.upper(), serial.PARITY_NONE)
    try:
        return serial.Serial(
            port=config.port,
            baudrate=config.baudrate,
            bytesize=serial.EIGHTBITS,
            parity=parity_val,
            stopbits=stopbits_val,
            timeout=config.timeout,
            xonxoff=False,
            rtscts=False,
            dsrdtr=False,
        )
    except serial.SerialException as exc:
        raise TransportError(f"Cannot open serial port {config.port}: {exc}") from exc


class SerialTransport:
    """Low-level Casio SB-87 serial transport with DTR/RTS power management."""

    def __init__(
        self,
        config: SerialConfig,
        port_factory: Callable[[SerialConfig], SerialPortLike] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self._port_factory = port_factory or _default_port_factory
        self._sleep = sleep_fn
        self._port: SerialPortLike | None = None
        self._cancelled = False

    def abort(self) -> None:
        """Abort any blocking serial read/write immediately."""
        self._cancelled = True
        port = self._port
        if port is not None:
            for fn_name in ("cancel_read", "cancel_write"):
                fn = getattr(port, fn_name, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:  # noqa: BLE001
                        pass

    def _check_cancelled(self, should_cancel: Callable[[], bool] | None = None) -> None:
        if self._cancelled or (should_cancel is not None and should_cancel()):
            raise TransferTimeoutError("Operation cancelled")

    def __enter__(self) -> "SerialTransport":
        self.open()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    @staticmethod
    def list_ports() -> list[PortInfo]:
        """List available serial ports, flagging Prolific PL2303 adapters."""
        ports: list[PortInfo] = []
        for p in serial_list_ports.comports():
            desc = p.description or ""
            hwid = p.hwid or ""
            combined = f"{desc} {hwid}".upper()
            is_prolific = "PROLIFIC" in combined or "067B" in combined
            ports.append(
                PortInfo(
                    device=p.device,
                    description=desc,
                    hwid=hwid,
                    is_prolific=is_prolific,
                )
            )
        return ports

    def open(self) -> None:
        """Open COM port and assert DTR=True, RTS=True to power SB-87 MAX232."""
        self._check_cancelled()
        if self._port is not None and self._port.is_open:
            return
        port = self._port_factory(self.config)
        self._port = port
        # SB-87 draws parasitic power from DTR and RTS
        port.dtr = self.config.dtr
        port.rts = self.config.rts
        self._sleep(max(self.config.stabilize_delay, MIN_STABILIZE_DELAY))
        self._check_cancelled()
        reset_fn = getattr(port, "reset_input_buffer", None)
        if callable(reset_fn):
            reset_fn()

    def close(self) -> None:
        """Safely close serial port if open."""
        if self._port is not None:
            try:
                if self._port.is_open:
                    self._port.close()
            finally:
                self._port = None

    def _require_port(self) -> SerialPortLike:
        if self._port is None or not self._port.is_open:
            raise TransportError("Serial port is not open")
        return self._port

    def _read_exact(
        self,
        port: SerialPortLike,
        size: int,
        on_bytes: Callable[[int, int], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> bytes:
        chunks = bytearray()
        while len(chunks) < size:
            if should_cancel and should_cancel():
                raise TransferTimeoutError("Receive cancelled")
            to_read = min(512, size - len(chunks))
            chunk = port.read(to_read)
            if not chunk:
                raise TransferTimeoutError(
                    f"Timed out reading {size} bytes (got {len(chunks)})"
                )
            chunks.extend(chunk)
            if on_bytes:
                on_bytes(len(chunks), size)
        return bytes(chunks)

    def handshake_as_sender(
        self, should_cancel: Callable[[], bool] | None = None
    ) -> None:
        """Send SYN (0x16) and wait for DC3 (0x13)."""
        port = self._require_port()
        self._check_cancelled(should_cancel)
        port.write(bytes([SYN]))
        port.flush()
        reply = port.read(1)
        self._check_cancelled(should_cancel)
        if not reply:
            raise TransferTimeoutError(
                "Timed out waiting for DC3 (0x13) after SYN — "
                "calculator not connected, powered off, or not in LINK -> RECV mode"
            )
        if reply[0] == SYN:
            raise HandshakeError(
                "Received echoed SYN (0x16) instead of DC3 (0x13) — "
                "check SB-87 cable or TX/RX loopback"
            )
        if reply[0] != DC3:
            raise HandshakeError(
                f"Expected DC3 (0x13) after SYN, got 0x{reply[0]:02X}"
            )

    def handshake_as_receiver(
        self, should_cancel: Callable[[], bool] | None = None
    ) -> None:
        """Wait for SYN (0x16) from calculator, then reply with DC3 (0x13)."""
        port = self._require_port()
        while True:
            self._check_cancelled(should_cancel)
            byte = port.read(1)
            self._check_cancelled(should_cancel)
            if not byte:
                continue
            if byte[0] == SYN:
                port.write(bytes([DC3]))
                port.flush()
                return
            raise HandshakeError(
                f"Expected SYN (0x16) from calculator, got 0x{byte[0]:02X}"
            )

    def _write_paced(self, port: SerialPortLike, data: bytes) -> None:
        chunk_size = self.config.write_chunk_size
        if chunk_size <= 0 or len(data) <= chunk_size:
            port.write(data)
            port.flush()
            return
        for offset in range(0, len(data), chunk_size):
            port.write(data[offset : offset + chunk_size])
            port.flush()
            if offset + chunk_size < len(data) and self.config.write_chunk_delay > 0:
                self._sleep(self.config.write_chunk_delay)

    def send_frame(
        self,
        payload: bytes,
        allow_overwrite: bool = True,
        on_log: Callable[[str], None] | None = None,
        frame_start: int = FRAME_START,
    ) -> None:
        """Send <frame_start> + payload + checksum frame with NAK retry and 0x21 overwrite handling."""
        port = self._require_port()
        frame = bytes([frame_start]) + payload + bytes([calculate_checksum(payload)])

        for _attempt in range(self.config.max_retries):
            if on_log:
                on_log(
                    f"TX frame ({len(frame)} B, head={frame[:6].hex().upper()}.., chk=0x{frame[-1]:02X})"
                )
            self._write_paced(port, frame)
            reply = port.read(1)
            if not reply:
                raise TransferTimeoutError("Timed out waiting for ACK/NAK after frame")
            if on_log:
                on_log(f"RX reply=0x{reply[0]:02X}")
            if reply[0] == ACK:
                return
            if reply[0] == OVERWRITE_REQ:
                if not allow_overwrite:
                    port.write(bytes([NAK]))
                    port.flush()
                    raise ProtocolError("Overwrite rejected by configuration")
                port.write(bytes([ACK]))
                port.flush()
                confirm = port.read(1)
                if on_log:
                    c_hex = f"0x{confirm[0]:02X}" if confirm else "TIMEOUT"
                    on_log(f"RX 0x21 (Overwrite?) -> TX 0x06 -> RX {c_hex}")
                if not confirm:
                    raise TransferTimeoutError("Timed out waiting for ACK after overwrite confirmation")
                if confirm[0] == ACK:
                    return
                if confirm[0] == NAK:
                    continue
                raise ProtocolError(
                    f"Unexpected byte after overwrite confirmation: 0x{confirm[0]:02X}"
                )
            if reply[0] == NAK:
                continue
            raise ProtocolError(
                f"Unexpected control byte after frame: 0x{reply[0]:02X}"
            )

        raise ChecksumError(
            f"Frame rejected with NAK {self.config.max_retries} times"
        )

    def _wait_for_frame_start(
        self,
        port: SerialPortLike,
        should_cancel: Callable[[], bool] | None = None,
        wait_for_start: float | None = None,
    ) -> bytes:
        if wait_for_start is None or wait_for_start <= 0:
            return port.read(1)
        deadline = time.monotonic() + wait_for_start
        while True:
            if should_cancel and should_cancel():
                raise TransferTimeoutError("Receive cancelled")
            start = port.read(1)
            if start:
                return start
            if time.monotonic() >= deadline:
                return b""

    def drain_input(self) -> None:
        """Discard any stale bytes sitting in the serial RX buffer."""
        if self._port is not None and hasattr(self._port, "reset_input_buffer"):
            self._port.reset_input_buffer()

    def receive_frame(
        self,
        payload_length: int,
        on_bytes: Callable[[int, int], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
        wait_for_start: float | None = None,
        frame_start: int = FRAME_START,
        allowed_starts: tuple[int, ...] | None = None,
        send_ack: bool = True,
    ) -> bytes:
        """Receive <frame_start> + payload + checksum frame, sending ACK or NAK."""
        port = self._require_port()
        valid_starts = allowed_starts if allowed_starts is not None else (frame_start,)

        for _attempt in range(self.config.max_retries):
            if should_cancel and should_cancel():
                raise TransferTimeoutError("Receive cancelled")
            start = self._wait_for_frame_start(
                port, should_cancel=should_cancel, wait_for_start=wait_for_start
            )
            if not start:
                raise TransferTimeoutError(f"Timed out waiting for frame start (0x{frame_start:02X})")
            if start[0] not in valid_starts:
                raise ProtocolError(
                    f"Expected frame start 0x{frame_start:02X}, got 0x{start[0]:02X}"
                )

            payload = self._read_exact(
                port, payload_length, on_bytes=on_bytes, should_cancel=should_cancel
            )
            checksum_bytes = self._read_exact(port, 1)
            if verify_checksum(payload, checksum_bytes[0]):
                if send_ack:
                    port.write(bytes([ACK]))
                    port.flush()
                return payload

            port.write(bytes([NAK]))
            port.flush()

        raise ChecksumError(
            f"Received invalid checksum {self.config.max_retries} times"
        )

    def send_object(self, header: HeaderPacket, data_payload: bytes) -> None:
        """Execute full sender session: SYN/DC3 -> HeaderPacket -> Data frame."""
        self.handshake_as_sender()
        self.send_frame(header.to_body())
        self.send_frame(data_payload)

    def receive_object(
        self, should_cancel: Callable[[], bool] | None = None
    ) -> tuple[HeaderPacket, bytes]:
        """Execute full receiver session: SYN/DC3 -> HeaderPacket -> Data frame."""
        self.handshake_as_receiver(should_cancel=should_cancel)
        header_body = self.receive_frame(HEADER_BODY_SIZE)
        header = HeaderPacket.from_body(header_body)
        # Data packet payload starts with 2-byte prefix (0x00\x00) + data_size bytes
        data_payload = self.receive_frame(header.data_size + 2)
        return header, data_payload

    def _read_cas100_frame_no_ack(
        self,
        payload_length: int,
        should_cancel: Callable[[], bool] | None = None,
        wait_for_start: float | None = None,
    ) -> bytes:
        port = self._require_port()
        start = self._wait_for_frame_start(
            port, should_cancel=should_cancel, wait_for_start=wait_for_start
        )
        if not start:
            raise TransferTimeoutError("Timed out waiting for CAS100 frame start (0x3A)")
        if start[0] != FRAME_START:
            raise ProtocolError(f"Expected frame start 0x3A, got 0x{start[0]:02X}")
        payload = self._read_exact(port, payload_length, should_cancel=should_cancel)
        chk = self._read_exact(port, 1, should_cancel=should_cancel)[0]
        if not verify_checksum(payload, chk):
            raise ChecksumError("CAS100 frame checksum mismatch")
        return payload

    def receive_cas100_objects(
        self,
        should_cancel: Callable[[], bool] | None = None,
        on_progress: Callable[[int, int, str], None] | None = None,
        password_wait: float = 60.0,
    ) -> list[tuple[Cas100Header, bytes]]:
        """Execute native CAS100 receiver session (SYN/DC3 -> MDL1 -> MCS1/BKU1+Data -> END1)."""
        port = self._require_port()
        self.handshake_as_receiver(should_cancel=should_cancel)

        # CAS100 MDL1 exchange (wait up to password_wait in case user enters password on Casio)
        mdl1_body = self._read_cas100_frame_no_ack(
            CAS100_HEADER_BODY_SIZE,
            should_cancel=should_cancel,
            wait_for_start=password_wait,
        )
        if not mdl1_body.startswith(b"MDL1"):
            raise ProtocolError(f"Expected CAS100 MDL1 frame, got {mdl1_body[:4]!r}")
        mdl1_frame = bytes([FRAME_START]) + mdl1_body + bytes([calculate_checksum(mdl1_body)])
        port.write(mdl1_frame)
        port.flush()
        ack = port.read(1)
        if not ack:
            raise TransferTimeoutError("Timed out waiting for ACK after MDL1")
        if ack[0] != ACK:
            raise ProtocolError(f"Expected ACK after MDL1, got 0x{ack[0]:02X}")
        port.write(bytes([ACK]))
        port.flush()

        objects: list[tuple[Cas100Header, bytes]] = []
        while True:
            hdr_body = self.receive_frame(
                CAS100_HEADER_BODY_SIZE,
                should_cancel=should_cancel,
                wait_for_start=password_wait,
            )
            if hdr_body.startswith(b"END1"):
                break
            hdr = Cas100Header.from_body(hdr_body)
            htype = hdr.header_type.decode("ascii", errors="replace")
            if on_progress:
                on_progress(
                    0,
                    max(1, hdr.data_size),
                    f"Odbieranie {htype} {hdr.name!r} ({hdr.data_size} B)...",
                )
            byte_cb = (
                (lambda got, tot: on_progress(got, max(1, tot), ""))
                if on_progress
                else None
            )
            payload = self.receive_frame(
                hdr.data_size, on_bytes=byte_cb, should_cancel=should_cancel
            )
            objects.append((hdr, payload))
            if on_progress:
                on_progress(
                    hdr.data_size,
                    max(1, hdr.data_size),
                    f"Odebrano {htype} {hdr.name!r} ({hdr.data_size} B)",
                )
        return objects

    def cas100_handshake_as_sender(
        self,
        on_log: Callable[[str], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> bytes:
        """Execute CAS100 sender handshake (SYN/DC3 + MDL1 exchange) and return calculator MDL1 body."""
        port = self._require_port()
        self.handshake_as_sender(should_cancel=should_cancel)
        if on_log:
            on_log("Handshake SYN/DC3 OK")

        self._sleep(0.1)
        self._check_cancelled(should_cancel)
        mdl1_frame = bytes([FRAME_START]) + DEFAULT_MDL1_BODY + bytes([calculate_checksum(DEFAULT_MDL1_BODY)])
        port.write(mdl1_frame)
        port.flush()
        resp_mdl1 = self._read_cas100_frame_no_ack(CAS100_HEADER_BODY_SIZE)
        self._check_cancelled(should_cancel)
        port.write(bytes([ACK]))
        port.flush()
        ack = port.read(1)
        self._check_cancelled(should_cancel)
        if not ack:
            raise TransferTimeoutError("Timed out waiting for ACK after MDL1")
        if ack[0] != ACK:
            raise ProtocolError(f"Expected ACK after MDL1, got 0x{ack[0]:02X}")
        if on_log:
            on_log(f"MDL1 OK (RX=0x{ack[0]:02X})")
        return resp_mdl1

    def send_cas100_end(self, on_log: Callable[[str], None] | None = None) -> None:
        """Send CAS100 END1 session termination frame."""
        self._sleep(0.02)
        if on_log:
            on_log("Wysyłanie END1...")
        try:
            self.send_frame(END1_BODY)
        except (TransferTimeoutError, ProtocolError) as exc:
            if on_log:
                on_log(f"END1 wysłany ({exc})")

    def send_cas100_request(
        self,
        req_body: bytes,
        on_log: Callable[[str], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> bytes:
        """Send a CAS100 request frame (REQ1/REQ2) and read the 38-byte response header."""
        port = self._require_port()
        self._check_cancelled(should_cancel)
        frame = bytes([FRAME_START]) + req_body + bytes([calculate_checksum(req_body)])
        if on_log:
            on_log(
                f"TX req ({len(frame)} B, head={frame[:9].hex().upper()}.., chk=0x{frame[-1]:02X})"
            )
        self._write_paced(port, frame)

        first = port.read(1)
        self._check_cancelled(should_cancel)
        if not first:
            raise TransferTimeoutError("Timed out waiting for response after CAS100 request")

        if first[0] == ACK:
            if on_log:
                on_log("RX ACK -> reading response header...")
            return self.receive_frame(CAS100_HEADER_BODY_SIZE, should_cancel=should_cancel)

        if first[0] == FRAME_START:
            resp_body = self._read_exact(
                port, CAS100_HEADER_BODY_SIZE, should_cancel=should_cancel
            )
            chk = self._read_exact(port, 1, should_cancel=should_cancel)[0]
            if not verify_checksum(resp_body, chk):
                port.write(bytes([NAK]))
                port.flush()
                raise ChecksumError("CAS100 request response checksum mismatch")
            port.write(bytes([ACK]))
            port.flush()
            if on_log:
                on_log(f"RX hdr ({resp_body[:8]!r}): {resp_body.hex().upper()}")
            return resp_body

        raise ProtocolError(
            f"Unexpected control byte after CAS100 request: 0x{first[0]:02X}"
        )

    def read_cas100_payload_or_raw(
        self,
        expected_size: int,
        should_cancel: Callable[[], bool] | None = None,
        inter_byte_timeout: float = 0.25,
    ) -> tuple[bool, bytes]:
        """Read a CAS100 frame (0x3A/0x3E) or raw bytes dynamically until silence."""
        port = self._require_port()
        first = port.read(1)
        if not first:
            raise TransferTimeoutError("Timed out waiting for CAS100 payload")

        buf = bytearray(first)
        orig_timeout = port.timeout
        try:
            port.timeout = min(orig_timeout or inter_byte_timeout, inter_byte_timeout)
            limit = max(expected_size + 64, 4096)
            while len(buf) < limit:
                if should_cancel and should_cancel():
                    break
                chunk = port.read(min(512, limit - len(buf)))
                if not chunk:
                    break
                buf.extend(chunk)
        finally:
            port.timeout = orig_timeout

        if (
            first[0] in (FRAME_START, SEGMENT_FRAME_START)
            and len(buf) >= 3
            and verify_checksum(bytes(buf[1:-1]), buf[-1])
        ):
            port.write(bytes([ACK]))
            port.flush()
            return True, bytes(buf[1:-1])

        return False, bytes(buf)

    def send_cas100_objects(
        self,
        objects: Sequence[tuple[Cas100Header, bytes]],
        on_progress: Callable[[int, int, str], None] | None = None,
    ) -> None:
        """Execute native CAS100 sender session (SYN/DC3 -> MDL1 -> MCS1+Data -> END1)."""
        total = max(1, len(objects))
        self.cas100_handshake_as_sender(
            on_log=(lambda msg: on_progress(0, total, msg)) if on_progress else None
        )

        for idx, (hdr, payload) in enumerate(objects, start=1):
            log_cb = (lambda m, i=idx: on_progress(i - 1, total, m)) if on_progress else None
            self._sleep(0.02)
            if on_progress:
                on_progress(idx - 1, total, f"Wysyłanie nagłówka {hdr.name!r}...")
            self.send_frame(hdr.to_body(), on_log=log_cb)
            self._sleep(0.02)
            if on_progress:
                on_progress(idx - 1, total, f"Wysyłanie danych {hdr.name!r} ({len(payload)} B)...")
            self.send_frame(payload, on_log=log_cb)
            if on_progress:
                on_progress(idx, total, f"Wysłano {hdr.name!r}")

        self.send_cas100_end(
            on_log=(lambda msg: on_progress(total, total, msg)) if on_progress else None
        )

    def flash_addin(
        self,
        sectors: list[bytes],
        on_progress: Callable[[int, int, str], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        """Flash 1024-byte Add-In sectors to calculator ROM."""
        if not sectors:
            raise ProtocolError("No flash sectors provided")
        self.handshake_as_sender()
        total = len(sectors)
        for idx, sector in enumerate(sectors, start=1):
            if should_cancel and should_cancel():
                raise TransferTimeoutError("Flash Add-In cancelled")
            if on_progress:
                on_progress(idx - 1, total, f"Wysyłanie sektora {idx}/{total}...")
            self.send_frame(sector)
            if on_progress:
                on_progress(idx, total, f"Wysłano sektor {idx}/{total}")

    def sniff(
        self,
        on_event: Callable[[SniffEvent], None],
        should_cancel: Callable[[], bool] | None = None,
        inter_byte_timeout: float = 0.15,
    ) -> None:
        """Diagnostic listener: responds DC3 to SYN and ACK to 0x3A frames, logging all traffic."""
        port = self._require_port()
        on_event(
            SniffEvent(
                timestamp=time.time(),
                direction="INFO",
                raw_bytes=b"",
                note=(
                    f"Listening on {self.config.port} @ {self.config.baudrate} bps "
                    f"8{self.config.parity}{self.config.stopbits} "
                    f"(DTR={port.dtr}, RTS={port.rts})"
                ),
            )
        )

        awaiting_mdl1_ack = False

        while True:
            if should_cancel and should_cancel():
                break

            first = port.read(1)
            if not first:
                continue

            b0 = first[0]
            if b0 == SYN:
                on_event(
                    SniffEvent(
                        timestamp=time.time(),
                        direction="RX",
                        raw_bytes=first,
                        note="SYN (0x16)",
                    )
                )
                dc3 = bytes([DC3])
                port.write(dc3)
                port.flush()
                on_event(
                    SniffEvent(
                        timestamp=time.time(),
                        direction="TX",
                        raw_bytes=dc3,
                        note="DC3 (0x13)",
                    )
                )
            elif b0 == FRAME_START:
                buf = bytearray()
                prev_timeout = port.timeout
                try:
                    port.timeout = inter_byte_timeout
                    while len(buf) < 4096:
                        nxt = port.read(1)
                        if not nxt:
                            break
                        buf.extend(nxt)
                finally:
                    port.timeout = prev_timeout

                raw_frame = bytes([FRAME_START]) + bytes(buf)
                checksum_ok: bool | None = None
                note = f"Frame ({len(raw_frame)} B)"
                payload = b""
                if len(buf) >= 2:
                    payload = bytes(buf[:-1])
                    checksum = buf[-1]
                    checksum_ok = verify_checksum(payload, checksum)
                    if payload.startswith(b"MDL1"):
                        model = payload[4:9].decode("ascii", "replace")
                        note = f"CAS100 MDL1 ({model})"
                    elif payload.startswith(b"END1"):
                        note = "CAS100 END1 (session end)"
                    elif len(payload) == HEADER_BODY_SIZE:
                        try:
                            hdr = HeaderPacket.from_body(payload)
                            note = (
                                f"Header type={hdr.data_type.decode('ascii', 'replace')!r} "
                                f"name={hdr.name!r} data_size={hdr.data_size}"
                            )
                        except ProtocolError:
                            pass

                on_event(
                    SniffEvent(
                        timestamp=time.time(),
                        direction="RX",
                        raw_bytes=raw_frame,
                        note=note,
                        checksum_ok=checksum_ok,
                    )
                )
                if payload.startswith(b"MDL1"):
                    port.write(raw_frame)
                    port.flush()
                    awaiting_mdl1_ack = True
                    on_event(
                        SniffEvent(
                            timestamp=time.time(),
                            direction="TX",
                            raw_bytes=raw_frame,
                            note="CAS100 MDL1 response",
                        )
                    )
                else:
                    ack = bytes([ACK])
                    port.write(ack)
                    port.flush()
                    on_event(
                        SniffEvent(
                            timestamp=time.time(),
                            direction="TX",
                            raw_bytes=ack,
                            note="ACK (0x06)",
                        )
                    )
            elif b0 == ACK:
                on_event(
                    SniffEvent(
                        timestamp=time.time(),
                        direction="RX",
                        raw_bytes=first,
                        note="ACK (0x06)",
                    )
                )
                if awaiting_mdl1_ack:
                    ack = bytes([ACK])
                    port.write(ack)
                    port.flush()
                    awaiting_mdl1_ack = False
                    on_event(
                        SniffEvent(
                            timestamp=time.time(),
                            direction="TX",
                            raw_bytes=ack,
                            note="ACK (0x06) [MDL1 confirmed]",
                        )
                    )
            else:
                on_event(
                    SniffEvent(
                        timestamp=time.time(),
                        direction="RX",
                        raw_bytes=first,
                        note=f"Byte 0x{b0:02X}",
                    )
                )
