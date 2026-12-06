# Specyfikacja główna i architektura systemu (`afx20`)

**Status:** `Accepted (Baseline)`  
**Wersja docelowa:** `0.1.0`  
**Platforma docelowa:** Windows 10/11 (x64), Python `>=3.11` (`uv`)  
**Wersja językowa:** Polski | [English](en/00-architecture.md)

---

## 1. Cel projektu i założenia

Celem projektu jest stworzenie uniwersalnej, dwukierunkowej aplikacji dla systemu Windows (**CLI + GUI**) do komunikacji z kalkulatorem **Casio Algebra FX 2.0** oraz **Casio Algebra FX 2.0 PLUS** (CPU NEC V30MX, x86 Real Mode) za pośrednictwem oryginalnego kabla **Casio SB-87** (jack 2.5 mm ↔ DB9 żeński) oraz adaptera **USB-RS232 Digitus (Prolific PL2303GT)**.

### Główne założenia:
1. **Wspólny rdzeń (`core`) dla CLI i GUI:** Cała logika protokołu, parsery oraz obsługa formatów plików znajdują się w niezależnych modułach `src/afx20/`. Interfejsy CLI i GUI są cienkimi warstwami prezentacji.
2. **Niezawodność transmisji:** Bezwzględne wymuszanie zasilania pasożytniczego kabla SB-87 (`DTR=True`, `RTS=True` + stabilizacja napięcia) oraz pełna obsługa sum kontrolnych i retransmisji (`ACK`/`NAK`).
3. **Testowalność bez fizycznego sprzętu:** Warstwa sprzętowa opiera się na interfejsie (`Protocol`), co pozwala testować całą logikę protokołu za pomocą mocków w `pytest`.
4. **Kompatybilność AFX 2.0 / 2.0 PLUS:** Oba modele dzielą sprzęt, protokół UART, ramki i format BCD; obsługa tokenów BASIC przewiduje bezpieczny fallback dla dodatkowych tokenów z ROM-u wersji PLUS.

---

## 2. Proces Spec-Driven Development (SDD)

Każdy moduł funkcjonalny przechodzi przez 5-etapowy cykl:
1. **Specyfikacja (`specs/NN-nazwa.md`)** – zdefiniowanie kontraktów API, struktur danych, formatów plików, przypadków brzegowych i kryteriów akceptacji.
2. **Testy kontraktowe (`tests/test_*.py`)** – zapisanie testów weryfikujących wymagania ze specyfikacji.
3. **Implementacja (`src/afx20/*.py`)** – napisanie kodu spełniającego specyfikację.
4. **Weryfikacja** – uruchomienie `uv run pytest` oraz (opcjonalnie) testów na fizycznym kalkulatorze.
5. **Dokumentacja użytkownika (`README.md`)** – aktualizacja instrukcji po zakończeniu etapu.

---

## 3. Architektura warstwowa

```mermaid
flowchart TD
    subgraph UI ["Warstwa Prezentacji (UI)"]
        CLI["CLI: cli.py (Typer + Rich)"]
        GUI["GUI: gui/ (PyQt6 + QThread)"]
    end

    subgraph Core ["Rdzeń Aplikacji (Core)"]
        Transport["transport.py (Ramki, Handshake, Sniff)"]
        BCD["bcd.py (10-bajtowy format BCD)"]
        Tokens["tokens.py (Tokenizer / Detokenizer BASIC)"]
        Formats["formats.py (.cat, .fxi, .csv, .json, Flash .bin)"]
    end

    subgraph Hardware ["Warstwa Sprzętowa"]
        Serial["pyserial (COMx / USB-RS232 PL2303GT)"]
    end

    CLI --> Transport
    CLI --> BCD
    CLI --> Tokens
    CLI --> Formats
    GUI --> Transport
    GUI --> BCD
    GUI --> Tokens
    GUI --> Formats
    Transport --> Serial
```

---

## 4. Model współbieżności i anulowania operacji

* Rdzeń (`transport.py` i parsery) jest **synchroniczny i blokujący** — ułatwia to deterministyczną obsługę czasów (`timeout`), retransmisji oraz testowanie jednostkowe.
* Długotrwałe operacje w `transport.py` przyjmują opcjonalne callbacki:
  * `on_progress(current: int, total: int, message: str)` – raportowanie postępu do paska w CLI (`rich.progress`) lub sygnału w GUI.
  * `should_cancel: Callable[[], bool]` – bezpieczne przerwanie oczekiwania (np. w trybie `sniff` lub podczas czekania na `SYN` z kalkulatora).
* **GUI (`PyQt6`):** Wszystkie operacje I/O na porcie szeregowym muszą być uruchamiane w dedykowanym wątku roboczym (`QThread`), aby nigdy nie blokować pętli zdarzeń interfejsu użytkownika.

---

## 5. Hierarchia wyjątków

Wszystkie błędy domenowe dziedziczą po wspólnej klasie bazowej `CasioError` (zdefiniowanej w `afx20/exceptions.py`):

* `CasioError(Exception)` – bazowy wyjątek aplikacji.
  * `TransportError(CasioError)` – błędy warstwy fizycznej/portu COM (brak portu, brak uprawnień, rozłączenie).
    * `HandshakeError(TransportError)` – niepowodzenie inicjalizacji `SYN`/`DC3`.
    * `ChecksumError(TransportError)` – niezgodność sumy kontrolnej ramki po wyczerpaniu limitu retransmisji.
    * `TransferTimeoutError(TransportError)` – przekroczenie czasu oczekiwania na odpowiedź kalkulatora.
    * `ProtocolError(TransportError)` – nieoczekiwany bajt sterujący, błędna struktura nagłówka lub ramki.
  * `FormatError(CasioError)` – uszkodzony plik `.cat`, `.fxi`, `.csv`, `.json` lub nieprawidłowy obraz Flash Add-in.
  * `TokenError(CasioError)` – nieznany token lub błąd składni podczas konwersji Casio BASIC.

---

## 6. Rejestr specyfikacji modułów

| Plik specyfikacji | Moduł docelowy | Zakres | Status |
| :--- | :--- | :--- | :--- |
| [01-transport-protocol.md](01-transport-protocol.md) | `transport.py` (+ `sniff`) | UART, DTR/RTS, ramki `0x3A`, handshake, `sniff` | `Implemented` |
| [02-bcd-codec.md](02-bcd-codec.md) | `bcd.py` | Enkoder/dekoder 10-bajtowego BCD | `Implemented` |
| [03-basic-tokens.md](03-basic-tokens.md) | `tokens.py` | Tabela tokenów, lexer i dekompilator BASIC | `Implemented` |
| [04-file-formats.md](04-file-formats.md) | `formats.py` | `.cat`, `.fxi`, `.csv`, `.json`, sektory 1024 B | `Implemented` |
| [05-cli-interface.md](05-cli-interface.md) | `cli.py` | Pełne komendy Typer + Rich | `Implemented` |
| [06-gui-interface.md](06-gui-interface.md) | `gui/` | Okno PyQt6, zakładki, wątki `QThread` | `Implemented` |
| [07-flash-manager.md](07-flash-manager.md) | `flash.py` | Menedżer Flash Add-In (`L:`–`Q:`, `REQ1`/`ADN1`/`FCL1`/`FMV1`) | `Implemented` |
