# Specyfikacja 01: Warstwa transportowa, protokół szeregowy i tryb `sniff`

**Status:** `Implemented (Hardware Verified on ZX945 ROM 1.02)`  
**Moduł docelowy:** `src/afx20/transport.py`  
**Testy kontraktowe:** `tests/test_transport.py`  
**Architektura:** [00-architecture.md](00-architecture.md)  
**Wersja językowa:** Polski | [English](en/01-transport-protocol.md)

---

## 1. Parametry fizyczne i konfiguracja UART

* **Urządzenia docelowe:** Casio Algebra FX 2.0 oraz Casio Algebra FX 2.0 PLUS.
* **Interfejs:** Port szeregowy Windows (`COMx`), adapter USB-RS232 (np. Digitus Prolific PL2303GT) + kabel Casio SB-87.
* **Prędkości transmisji (`baudrate`):**
  * **`38400` bps** – domyślny tryb natywny **CAS100** dla AFX 2.0 / 2.0 PLUS (`9600` bps dla legacy CAS50; `115200` bps opcjonalnie dla Flash Add-in).
* **Parametry ramki UART:** **`8N2`** (`bytesize=8`, `parity="N"`, `stopbits=2`, konfigurowalne w GUI/CLI).
* **Kontrola przepływu:** całkowicie wyłączona (`xonxoff=False`, `rtscts=False`, `dsrdtr=False`).

### KRYTYCZNE: Zasilanie kabla SB-87 (DTR / RTS) i taktowanie TX
Kabel Casio SB-87 pobiera zasilanie z różnicy potencjałów między liniami sterującymi RS-232:
1. Domyślnie po otwarciu portu aplikacja ustawia **`dtr = True`**, **`rts = False`** (konfigurowalne w `SerialConfig` / GUI / CLI).
2. Następnie odczekuje `stabilize_delay` (domyślnie `0.15` s, minimum `0.1` s) i wywołuje `reset_input_buffer()`, aby odrzucić bajt `0x00` powstający przy włączeniu zasilania.
3. **Taktowanie wysyłki (`PC -> Casio`):** Ramki są wysyłane przez `_write_paced()` po **1 bajcie co 2 ms** (`write_chunk_size=1`, `write_chunk_delay=0.002`), aby nie przepełnić bufora odbiorczego UART w CPU NEC V30MX.

---

## 2. Stałe protokołu (Casio Serial Protocol)

| Stała | Wartość | Nazwa / Znaczenie |
| :--- | :--- | :--- |
| `SYN` | `0x16` | Sygnał wybudzenia / żądanie rozpoczęcia transmisji przez nadawcę |
| `DC3` | `0x13` | Potwierdzenie gotowości odbiornika do przyjęcia pakietów |
| `FRAME_START` | `0x3A` | Znacznik początku ramki (`:`) |
| `ACK` | `0x06` | Potwierdzenie poprawnego odebrania ramki i zgodności sumy kontrolnej |
| `NAK` | `0x15` | Błąd sumy kontrolnej lub odrzucenie pakietu (żądanie retransmisji) |
| `BASIC_EOF` | `0xFF` | Znacznik końca strumienia bajtów w pakietach programów BASIC |

---

## 3. Suma kontrolna (Checksum)

Suma kontrolna ma długość 1 bajtu i jest obliczana **wyłącznie** z ładunku ramki (`payload`, bez początkowego bajtu `0x3A`):

```python
def calculate_checksum(payload: bytes) -> int:
    return (0x100 - (sum(payload) & 0xFF)) & 0xFF

def verify_checksum(payload: bytes, expected: int) -> bool:
    return calculate_checksum(payload) == (expected & 0xFF)
```

---

## 4. Struktura ramek

### 4.1. Ramka ogólna
Każda ramka protokołu ma format:
```text
[0x3A (1 B)] + [payload (N B)] + [checksum (1 B)]
```

### 4.2. Ramka nagłówka (`HeaderPacket` — 52 bajty łącznie)
`payload` nagłówka (`header_body`) ma dokładnie **50 bajtów**:

| Offset w `header_body` | Rozmiar | Pole | Opis |
| :--- | :--- | :--- | :--- |
| `0..1` | 2 B | `data_type` | Typ danych ASCII, np. `b"P1"` (Program), `b"L1"` (Lista), `b"M1"` (Macierz), `b"V1"` (Zmienna) |
| `2..9` | 8 B | `name` | Nazwa obiektu w ASCII (max 8 znaków, dopełniona bajtami `0x00`) |
| `10..11` | 2 B | `param` | Zarezerwowane / parametry wymiarów (np. liczba wierszy/kolumn) |
| `12..13` | 2 B | `data_size` | Rozmiar danych w bajtach (`uint16` Big-Endian, `>H`) |
| `14..49` | 36 B | `reserved` | Wypełnienie zerami (`0x00`) |

Cała ramka nagłówka po serializacji (`to_frame()`) ma długość `1 + 50 + 1 = 52` bajty.

### 4.3. Ramka danych (`Data Packet`)
`payload` pakietu danych rozpoczyna się od 2-bajtowego prefiksu `0x00\x00`, po którym następuje właściwy ładunek danych:
```text
[0x3A] + [0x00, 0x00] + [właściwe dane (M B)] + [checksum (1 B)]
```
(Dla bloków Flash Add-in długość bloku wynosi 1024 B dopełnione `0xFF`.)

---

## 5. Sekwencje wymiany i polityka błędów

### 5.1. Nadawanie (`PC -> Casio`)
1. PC wysyła `0x16` (`SYN`) i oczekuje na `0x13` (`DC3`) w czasie `timeout`. Brak odpowiedzi → `TransferTimeoutError`; inny bajt → `HandshakeError`.
2. PC wysyła ramkę nagłówka (52 B) i oczekuje na odpowiedź:
   * `0x06` (`ACK`) → przejście do kroku 3.
   * `0x15` (`NAK`) → ponowne wysłanie ramki (maksymalnie `max_retries`, domyślnie `3`). Po wyczerpaniu prób → `ChecksumError`.
3. PC wysyła ramkę danych i oczekuje na `0x06` (`ACK`) z analogiczną obsługą `NAK` i retransmisji.

### 5.2. Odbiór (`Casio -> PC`)
1. PC oczekuje na bajt `0x16` (`SYN`) z kalkulatora. Po odebraniu odsyła `0x13` (`DC3`).
2. PC odbiera ramkę nagłówka:
   * Oczekuje na bajt startowy `0x3A`.
   * Odbiera 50 bajtów `header_body` + 1 bajt `checksum`.
   * Weryfikuje sumę kontrolną: jeśli poprawna → wysyła `0x06` (`ACK`); jeśli błędna → wysyła `0x15` (`NAK`) i ponawia próbę (max `max_retries`).
3. PC odbiera ramkę danych (na podstawie długości lub do końca strumienia / zgodnie z typem pakietu), weryfikuje sumę kontrolną i odsyła `0x06` (`ACK`) lub `0x15` (`NAK`).

---

## 6. Kontrakt API (`src/afx20/transport.py`)

### 6.1. Struktury danych i protokół portu
```python
@dataclass(frozen=True)
class PortInfo:
    device: str          # np. "COM5"
    description: str     # opis urządzenia z Windows
    hwid: str            # identyfikator sprzętowy USB VID/PID
    is_prolific: bool    # True jeśli wykryto adapter Prolific (PL2303)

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
    data_type: bytes     # 2 bajty ASCII, np. b"P1"
    name: str            # do 8 znaków ASCII
    param: bytes = b"\x00\x00"  # 2 bajty
    data_size: int = 0   # uint16 (0..65535)

    def to_body(self) -> bytes: ...
    def to_frame(self) -> bytes: ...  # 52 bajty: 0x3A + body + checksum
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

### 6.2. Interfejs wstrzykiwania portu (`SerialPortLike`)
Aby umożliwić pełne testy jednostkowe bez fizycznego portu COM:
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

### 6.3. Klasa `SerialTransport`
* Konstruktor: `SerialTransport(config: SerialConfig, port_factory: Callable[[SerialConfig], SerialPortLike] | None = None, sleep_fn: Callable[[float], None] = time.sleep)`
* Wspiera context manager (`with SerialTransport(config) as tr:`).
* Metody publiczne:
  * `@staticmethod list_ports() -> list[PortInfo]`
  * `open() -> None` – otwiera port, ustawia `dtr=True`, `rts=True`, czeka `max(stabilize_delay, 0.1)`.
  * `close() -> None` – zamyka port (bezpieczne wielokrotne wywołanie).
  * `handshake_as_sender() -> None` – wysyła `SYN`, oczekuje `DC3`.
  * `handshake_as_receiver(should_cancel: Callable[[], bool] | None = None) -> None` – czeka na `SYN`, wysyła `DC3`.
  * `send_frame(payload: bytes) -> None` – wysyła `0x3A + payload + checksum`, obsługuje `ACK`/`NAK` do `max_retries`.
  * `receive_frame(payload_length: int) -> bytes` – odbiera `0x3A`, `payload` o zadanej długości i `checksum`, weryfikuje sumę i odsyła `ACK`/`NAK`.
  * `sniff(on_event: Callable[[SniffEvent], None], should_cancel: Callable[[], bool] | None = None, inter_byte_timeout: float = 0.15) -> None` – tryb diagnostyczny opisany w sekcji 7.

---

## 7. Kontrakt trybu diagnostycznego `sniff`

Tryb `sniff` służy do weryfikacji fizycznego połączenia i przechwycenia dokładnych bajtów wysyłanych przez konkretny egzemplarz ROM-u Casio Algebra FX 2.0 / 2.0 PLUS:
1. Otwiera port z `DTR=True`, `RTS=True` i odczekuje `stabilize_delay`.
2. W pętli (do momentu `should_cancel()` lub `KeyboardInterrupt`):
   * Jeśli odebrano `0x16` (`SYN`) → emituje zdarzenie `RX` (`0x16`), odsyła `0x13` (`DC3`) i emituje zdarzenie `TX` (`0x13`).
   * Jeśli odebrano `0x3A` (`:`) → tymczasowo ustawia `port.timeout = inter_byte_timeout`, odczytuje pozostałe bajty ramki (max 4096 B), weryfikuje sumę kontrolną na ostatnim bajcie, emituje zdarzenie `RX` z `checksum_ok` (oraz zdekodowaną informacją o nagłówku dla ramek 52 B), a następnie wysyła `0x06` (`ACK`) i emituje zdarzenie `TX` (`0x06`).
   * Każdy inny nieoczekiwany bajt loguje jako zdarzenie `RX` bez blokowania pętli.

---

## 8. Kryteria akceptacji i macierz testów (`tests/test_transport.py`)

Implementacja `transport.py` jest uznana za ukończoną, gdy przechodzą wszystkie poniższe testy kontraktowe (na mockowanym `SerialPortLike`):
1. `test_open_sets_dtr_rts_and_waits` – weryfikuje kolejność: otwarcie → `dtr=True`, `rts=True` → opóźnienie `>= stabilize_delay`.
2. `test_checksum_calculation_and_verification` – znane wektory testowe sumy kontrolnej (w tym przypadek sumy `0x00` i `0xFF`).
3. `test_header_packet_roundtrip_52_bytes` – serializacja `HeaderPacket` daje dokładnie 52 bajty z poprawną sumą kontrolną i Big-Endian `data_size`.
4. `test_handshake_sender_success_and_timeout` – `SYN` → `DC3` OK oraz `TransferTimeoutError` / `HandshakeError` przy braku odpowiedzi.
5. `test_handshake_receiver_success_and_cancel` – odbiór `SYN` → wysyłka `DC3` oraz przerwanie przez `should_cancel`.
6. `test_send_frame_retries_on_nak` – po otrzymaniu `NAK` następuje retransmisja; po `ACK` kończy sukcesem; po przekroczeniu `max_retries` rzuca `ChecksumError`.
7. `test_receive_frame_sends_ack_or_nak` – poprawna suma → `ACK`; zła suma → `NAK` i ponowienie.
8. `test_sniff_responds_to_syn_and_frames` – symulacja sesji Casio (wysłanie `SYN`, potem 52-bajtowego nagłówka) i weryfikacja, że `sniff` odesłał `DC3` oraz `ACK` i zaraportował poprawne `SniffEvent`.
