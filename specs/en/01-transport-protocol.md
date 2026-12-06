# Specification 01: Transport Layer, Serial Protocol & `sniff` Mode

**Status:** `Implemented (Hardware Verified on ZX945 ROM 1.02)`  
**Target Module:** `src/afx20/transport.py`  
**Contract Tests:** `tests/test_transport.py`  
**Architecture:** [00-architecture.md](00-architecture.md)  
**Language:** [Polski](../01-transport-protocol.md) | English

---

## 1. Physical Parameters & UART Configuration

* **Target Devices:** Casio Algebra FX 2.0 and Casio Algebra FX 2.0 PLUS.
* **Interface:** Windows Serial Port (`COMx`), USB-RS232 adapter (e.g. Digitus Prolific PL2303GT) + Casio SB-87 cable.
* **Baudrates:**
  * **`38400` bps** – default native **CAS100** mode for AFX 2.0 / 2.0 PLUS (`9600` bps for legacy CAS50; `115200` bps optional for Flash Add-Ins).
* **UART Framing:** **`8N2`** (`bytesize=8`, `parity="N"`, `stopbits=2`, configurable in GUI/CLI).
* **Flow Control:** completely disabled (`xonxoff=False`, `rtscts=False`, `dsrdtr=False`).

### CRITICAL: SB-87 Cable Power (DTR / RTS) & TX Pacing
The Casio SB-87 cable draws power from the voltage differential between RS-232 control lines:
1. By default on port open, the application sets **`dtr = True`**, **`rts = False`** (configurable via `SerialConfig` / GUI / CLI).
2. It then waits `stabilize_delay` (default `0.15` s, minimum `0.1` s) and calls `reset_input_buffer()` to discard the `0x00` glitch byte produced at power-on.
3. **TX Pacing (`PC -> Casio`):** Frames are transmitted via `_write_paced()` **1 byte every 2 ms** (`write_chunk_size=1`, `write_chunk_delay=0.002`) to avoid overflowing the UART RX buffer on the NEC V30MX CPU.

---

## 2. Protocol Constants (Casio Serial Protocol)

| Constant | Value | Meaning |
| :--- | :--- | :--- |
| `SYN` | `0x16` | Wakeup signal / sender transmission request |
| `DC3` | `0x13` | Receiver ready acknowledgment |
| `FRAME_START` | `0x3A` | Frame start marker (`:`) |
| `ACK` | `0x06` | Positive frame & checksum acknowledgment |
| `NAK` | `0x15` | Checksum error or packet rejection (retransmission request) |
| `BASIC_EOF` | `0xFF` | End-of-stream marker in legacy CAS50 BASIC program packets (`0x00` in CAS100) |

---

## 3. Checksum

The 1-byte checksum is computed **exclusively** over the frame payload (excluding the leading `0x3A` byte):

```python
def calculate_checksum(payload: bytes) -> int:
    return (0x100 - (sum(payload) & 0xFF)) & 0xFF

def verify_checksum(payload: bytes, expected: int) -> bool:
    return calculate_checksum(payload) == (expected & 0xFF)
```

---

## 4. Frame Structure

### 4.1. Generic Frame
Every protocol frame has the format:
```text
[0x3A (1 B)] + [payload (N B)] + [checksum (1 B)]
```

### 4.2. Header Frame (`HeaderPacket` — 52 bytes total for legacy CAS50)
The header `payload` (`header_body`) is exactly **50 bytes**:

| Offset in `header_body` | Size | Field | Description |
| :--- | :--- | :--- | :--- |
| `0..1` | 2 B | `data_type` | ASCII data type, e.g. `b"P1"` (Program), `b"L1"` (List), `b"M1"` (Matrix), `b"V1"` (Variable) |
| `2..9` | 8 B | `name` | Object name in ASCII (max 8 chars, `0x00`-padded) |
| `10..11` | 2 B | `param` | Reserved / dimension parameters (e.g. row/col count) |
| `12..13` | 2 B | `data_size` | Data size in bytes (`uint16` Big-Endian, `>H`) |
| `14..49` | 36 B | `reserved` | Zero-filled (`0x00`) |

Serialized header frame (`to_frame()`) length is `1 + 50 + 1 = 52` bytes (CAS100 uses 38-byte header bodies = 40-byte frames).

### 4.3. Data Packet
A legacy data packet `payload` begins with the 2-byte prefix `0x00\x00` followed by the payload data:
```text
[0x3A] + [0x00, 0x00] + [data (M B)] + [checksum (1 B)]
```
(For Flash Add-In blocks, each block is 1024 B padded with `0xFF`.)

---

## 5. Exchange Sequences & Error Policy

### 5.1. Sending (`PC -> Casio`)
1. PC sends `0x16` (`SYN`) and waits for `0x13` (`DC3`) within `timeout`. Timeout → `TransferTimeoutError`; any other byte → `HandshakeError`.
2. PC sends header frame and waits for response:
   * `0x06` (`ACK`) → proceed to step 3.
   * `0x15` (`NAK`) → retransmit frame (up to `max_retries`, default `3`). Exhausted → `ChecksumError`.
3. PC sends data frame and waits for `0x06` (`ACK`) with the same `NAK` / retransmission handling.

### 5.2. Receiving (`Casio -> PC`)
1. PC waits for `0x16` (`SYN`) from the calculator, then replies with `0x13` (`DC3`).
2. PC receives header frame:
   * Waits for start byte `0x3A`.
   * Reads `header_body` + 1-byte `checksum`.
   * Verifies checksum: valid → sends `0x06` (`ACK`); invalid → sends `0x15` (`NAK`) and retries (up to `max_retries`).
3. PC receives data frame, verifies checksum, and replies with `0x06` (`ACK`) or `0x15` (`NAK`).

---

## 6. API Contract (`src/afx20/transport.py`)

### 6.1. Data Structures
```python
@dataclass(frozen=True)
class PortInfo:
    device: str          # e.g. "COM5"
    description: str     # Windows device description
    hwid: str            # USB VID/PID hardware ID
    is_prolific: bool    # True if Prolific (PL2303) adapter detected

@dataclass(frozen=True)
class SerialConfig:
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

@dataclass(frozen=True)
class HeaderPacket:
    data_type: bytes     # 2 ASCII bytes, e.g. b"P1"
    name: str            # up to 8 ASCII chars
    param: bytes = b"\x00\x00"  # 2 bytes
    data_size: int = 0   # uint16 (0..65535)

    def to_body(self) -> bytes: ...
    def to_frame(self) -> bytes: ...  # 52 bytes: 0x3A + body + checksum
    @classmethod
    def from_body(cls, body: bytes) -> "HeaderPacket": ...
    @classmethod
    def from_frame(cls, frame: bytes) -> "HeaderPacket": ...

@dataclass(frozen=True)
class SniffEvent:
    timestamp: float
    direction: Literal["RX", "TX", "INFO"]
    raw_bytes: bytes
    note: str = ""
    checksum_ok: bool | None = None
```

### 6.2. Port Injection Interface (`SerialPortLike`)
Enables full unit testing without physical COM hardware:
```python
class SerialPortLike(Protocol):
    dtr: bool
    rts: bool
    timeout: float | None
    @property
    def is_open(self) -> bool: ...
    def read(self, size: int = 1) -> bytes: ...
    def write(self, data: bytes) -> int | None: ...
    def flush(self) -> None: ...
    def close(self) -> None: ...
```

### 6.3. `SerialTransport` Class
* Constructor: `SerialTransport(config: SerialConfig, port_factory: Callable[[SerialConfig], SerialPortLike] | None = None, sleep_fn: Callable[[float], None] = time.sleep)`
* Supports context manager (`with SerialTransport(config) as tr:`).
* Public methods:
  * `@staticmethod list_ports() -> list[PortInfo]`
  * `open() -> None` – opens port, sets `dtr`/`rts`, waits `max(stabilize_delay, 0.1)`.
  * `close() -> None` – closes port (idempotent).
  * `handshake_as_sender() -> None` – sends `SYN`, awaits `DC3`.
  * `handshake_as_receiver(should_cancel: Callable[[], bool] | None = None) -> None` – awaits `SYN`, sends `DC3`.
  * `send_frame(payload: bytes) -> None` – sends `0x3A + payload + checksum`, handles `ACK`/`NAK` up to `max_retries`.
  * `receive_frame(payload_length: int) -> bytes` – receives `0x3A`, `payload`, and `checksum`, verifies and replies `ACK`/`NAK`.
  * `sniff(on_event: Callable[[SniffEvent], None], should_cancel: Callable[[], bool] | None = None, inter_byte_timeout: float = 0.15) -> None` – diagnostic mode (Section 7).

---

## 7. `sniff` Diagnostic Mode Contract

`sniff` mode verifies physical connectivity and captures exact bytes sent by a Casio Algebra FX 2.0 / 2.0 PLUS unit:
1. Opens port with configured `DTR`/`RTS` and waits `stabilize_delay`.
2. Loops until `should_cancel()` or `KeyboardInterrupt`:
   * On `0x16` (`SYN`) → emits `RX` (`0x16`), sends `0x13` (`DC3`), emits `TX` (`0x13`).
   * On `0x3A` (`:`) → temporarily sets `port.timeout = inter_byte_timeout`, reads remaining frame bytes (max 4096 B), verifies checksum on last byte, emits `RX` with `checksum_ok` (and decoded header info for 52 B / 40 B frames), then sends `0x06` (`ACK`) and emits `TX` (`0x06`).
   * Any other unexpected byte is logged as `RX` without blocking the loop.

---

## 8. Acceptance Criteria & Test Matrix (`tests/test_transport.py`)

1. `test_open_sets_dtr_rts_and_waits` – verifies open → `dtr`/`rts` → delay `>= stabilize_delay`.
2. `test_checksum_calculation_and_verification` – known checksum vectors (including `0x00` and `0xFF`).
3. `test_header_packet_roundtrip_52_bytes` – `HeaderPacket` serialization produces 52 bytes with valid checksum and Big-Endian `data_size`.
4. `test_handshake_sender_success_and_timeout` – `SYN` → `DC3` OK and `TransferTimeoutError` / `HandshakeError` on missing/unexpected reply.
5. `test_handshake_receiver_success_and_cancel` – `SYN` → `DC3` and cancellation via `should_cancel`.
6. `test_send_frame_retries_on_nak` – retries on `NAK`, succeeds on `ACK`, raises `ChecksumError` after `max_retries`.
7. `test_receive_frame_sends_ack_or_nak` – valid checksum → `ACK`; bad checksum → `NAK` + retry.
8. `test_sniff_responds_to_syn_and_frames` – simulates Casio session (`SYN` + 52 B header) and verifies `DC3` + `ACK` responses and `SniffEvent` output.
