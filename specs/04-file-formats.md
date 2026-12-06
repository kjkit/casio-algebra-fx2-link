# Specyfikacja 04: Obsługa formatów plików (`.cat`, `.fxi`, `.csv`, `.json`, Flash `.bin`)

**Status:** `Accepted`  
**Moduł docelowy:** `src/afx20/formats.py`  
**Testy kontraktowe:** `tests/test_formats.py`  
**Architektura:** [00-architecture.md](00-architecture.md)  
**Wersja językowa:** Polski | [English](en/04-file-formats.md)

---

## 1. Reprezentacja obiektu Casio (`CasioObject`)

```python
DATA_PREFIX = b"\x00\x00"
FLASH_SECTOR_SIZE = 1024
FLASH_PAD_BYTE = 0xFF

@dataclass(frozen=True)
class CasioObject:
    header: HeaderPacket
    payload: bytes  # Ładunek ramki danych (rozpoczynający się od DATA_PREFIX 0x00\x00)

    @property
    def raw_data(self) -> bytes: ...  # payload[2:] jeśli zaczyna się od DATA_PREFIX
```

---

## 2. Formaty archiwów i zrzutów

### 2.1. Format `.cat` (Casio FA-123 / Program-Link)
Tekstowy zapis szesnastkowy (ASCII/UTF-8) złożony z rekordów:
```text
%Header Record
Format:TXT
Communication SW:0
Data Type:P1
Capacity:12
Name:PROG1
...
%Data Record
0000...
%End
```
* Każda sekcja `%Header Record` zawiera co najmniej `Data Type`, `Name`, `Capacity` (lub pełne `HeaderHex` dla bezstratnego odtworzenia pól `param`/`reserved`).
* Sekcja `%Data Record` zawiera bajty `payload` zapisane w postaci szesnastkowej (uppercase hex).
* Sekcja `%End` kończy obiekt. Plik `.cat` może zawierać wiele obiektów.

### 2.2. Format `.fxi` (Surowy zrzut binarny ramek)
Binarna sekwencja ramek protokołu:
```text
[HeaderFrame (52 B)] + [DataFrame (1 + len(payload) + 1 B)] ...
```
* Każda ramka w pliku `.fxi` zaczyna się od `0x3A` i kończy 1-bajtową sumą kontrolną.
* `parse_fxi` weryfikuje sumy kontrolne obu ramek (nagłówka i danych); niezgodność → `FormatError`.

### 2.3. Formaty `.csv` i `.json` (Zmienne, Listy, Macierze)
* `.csv` dla list: pojedyncza kolumna lub wiersz wartości liczbowych.
* `.csv` dla macierzy: wiersze × kolumny wartości liczbowych.
* `.json`: struktura `{"kind": "list"|"matrix"|"var", "name": "...", "data": ...}`.

### 2.4. Obrazy Flash Add-In (`.bin` / `.exe`)
* `chunk_flash_image(data: bytes) -> list[bytes]` dzieli obraz na bloki po **1024 bajty**.
* Ostatni niepełny blok jest dopełniany bajtami `0xFF`. Pusty bufor → `FormatError`.
