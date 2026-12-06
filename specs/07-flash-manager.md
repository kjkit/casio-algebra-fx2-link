# Specyfikacja 07: Menedżer Flash Add-In (`afx20.flash`)

**Status:** `Implemented`  
**Moduł docelowy:** `src/afx20/flash.py` (oraz rozszerzenia w `transport.py`, `cli.py`, `gui/app.py`)  
**Wersja docelowa:** `0.1.0`  
**Wersja językowa:** Polski | [English](en/07-flash-manager.md)

---

## 1. Architektura pamięci Flash AFX 2.0 / 2.0 PLUS

* Pamięć Flash użytkownika w kalkulatorach **Casio Algebra FX 2.0 / 2.0 PLUS** (seria `ZX945`, ROM `1.02` i pokrewne) jest podzielona na **6 logicznych dysków** o stałym rozmiarze **128 KiB** (`131072` B = `128 × 1024` B sektorów):
  * `L:` ↔ `FR00`
  * `M:` ↔ `FR01`
  * `N:` ↔ `FR02`
  * `O:` ↔ `FR03`
  * `P:` ↔ `FR04`
  * `Q:` ↔ `FR05`
* Kalkulator nie udostępnia w menu `SYSTEM` ani `LINK -> TRNS` funkcji zarządzania pojedynczymi Add-Inami — cały odczyt, wgrywanie, usuwanie i przenoszenie dysków Flash inicjowane jest z poziomu komputera PC, gdy kalkulator oczekuje w trybie **`LINK → F2 (RECV)`**.

---

## 2. Protokół CAS100 Flash (nagłówki 38 B / ramki 40 B)

Po nawiązaniu połączenia CAS100 (`SYN (0x16)` → `DC3 (0x13)` → wymiana `MDL1` → `ACK` / `ACK`) używane są 38-bajtowe ciała nagłówków (ramka `0x3A + 38 B + checksum`):

| Nagłówek | Cel | Struktura 38 bajtów |
| :--- | :--- | :--- |
| `REQ1` | Żądanie odczytu danych (`INF1`, `FR00`..`FR05`, `MSG1`) | `b"REQ1"` + `dt(4 B)` + `0xFF * 30` |
| `REQ2` | Żądanie odczytu z offsetem i rozmiarem (`FR00`..`FR05`) | `b"REQ2"` + `dt(4 B)` + `uint32_le(offset)` + `uint32_le(size)` + `0xFF * 22` |
| `ADN1` | Wysłanie danych / obrazu Add-Ina do segmentu | `b"ADN1"` + `dt(4 B)` + `uint32_le(size)` + `uint32_le(flags=0x80000000)` + `0xFF * 22` |
| `FCL1` | Wyczyszczenie / usunięcie segmentu (`FR00`..`FR05`) | `b"FCL1"` + `dt(4 B)` + `0xFF * 30` |
| `FMV1` | Przeniesienie zawartości między dyskami/segmentami | `b"FMV1"` + `src(4 B)` + `dst.ljust(8, 0xFF)` + `0xFF * 22` |

* **Sektory danych (1024 B):** przesyłane jako ramki `<frame_start> + sector(1024 B) + checksum(1 B)`, gdzie `<frame_start>` to domyślnie `0x3A` (`FRAME_START`) lub opcjonalnie `0x3E` (`SEGMENT_FRAME_START`).
* **Parser `MDL1`:** z 38-bajtowej odpowiedzi kalkulatora odczytuje `model_id` (`[4:10]`), `baudrate` (`[10:16]`), `parity` (`[16:17]`) oraz `rom_version` (`[17:21]`).
* **Zakończenie sesji:** ramka `END1` (`send_cas100_end()`).

---

## 3. Kontrakt API (`src/afx20/flash.py`)

* `normalize_drive_letter(drive: str) -> str`: akceptuje `"L"`..`"Q"` (opcjonalnie z `:`) lub `"FR00"`..`"FR05"` i zwraca wielką literę `"L"`..`"Q"`, w przeciwnym razie rzuca `FormatError`.
* `parse_mdl1(body: bytes) -> ModelInfo`: waliduje 38 bajtów zaczynających się od `b"MDL1"` (inaczej `ProtocolError`).
* `build_req1_body`, `build_req2_body`, `build_adn1_body`, `build_fcl1_body`, `build_fmv1_body`: deterministyczne budowanie 38-bajtowych nagłówków.
* `inspect_addin_file(data: bytes, filename: str = "") -> AddInImageInfo`: wykrywa format (`.cfx`, `.lec`, `.cdr`, `.exe` z nagłówkiem `MZ`, lub `.bin`), liczbę sektorów 1024 B, tytuł oraz czy obraz przekracza `131072` B.
* `parse_inf1_slots(raw_inf1: bytes) -> list[FlashDriveSlot]`: zwraca zawsze 6 wpisów dla dysków `L:`–`Q:`.
* `FlashManager(transport: SerialTransport)`:
  * `probe(on_progress=None, should_cancel=None) -> FlashInfo`
  * `read_drive(drive, size=131072, use_req2=False, frame_start=0x3A, on_progress=None, should_cancel=None) -> bytes`
  * `write_drive(drive, data, frame_start=0x3A, pad_to_drive=False, on_progress=None, should_cancel=None) -> int`
  * `erase_drive(drive, method="fcl1", frame_start=0x3A, on_progress=None, should_cancel=None) -> None`
  * `move_drive(src_drive, dst_drive, on_progress=None) -> None`

---

## 4. Interfejsy CLI i GUI

* **CLI (`afx20`):** `flash-info`, `flash-read`, `flash-write`, `flash-erase`, `flash-move` (plus zachowana kompatybilność wsteczna `flash-addin`).
* **GUI (`Flash Add-In`):** 5. zakładka przed `Sniffer / Hex` z tabelą 6 dysków (`L:`–`Q:`), wyborem dysku, trybu kasowania (`FCL1` / `0xFF`), bajtu startu ramki (`0x3A` / `0x3E`), opcją dopełnienia do 128 KB, paskiem postępu, logiem `Consolas` oraz oknami potwierdzenia przed operacjami zapisu/usuwania/przenoszenia.
