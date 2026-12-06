# Specyfikacja 02: Enkoder i dekoder 10-bajtowego formatu BCD Casio

**Status:** `Accepted`  
**Moduł docelowy:** `src/afx20/bcd.py`  
**Testy kontraktowe:** `tests/test_bcd.py`  
**Architektura:** [00-architecture.md](00-architecture.md)  
**Wersja językowa:** Polski | [English](en/02-bcd-codec.md)

---

## 1. Struktura 10-bajtowej liczby BCD Casio

Liczby zmiennoprzecinkowe w Casio Algebra FX 2.0 / 2.0 PLUS są kodowane w **10-bajtowym formacie BCD (Binary-Coded Decimal)** o precyzji **14 cyfr znaczących** mantysy (znormalizowanej do postaci `d0.d1d2...d13 × 10^exp`, gdzie `1 <= d0 <= 9`):

| Bajt | Pole | Opis |
| :--- | :--- | :--- |
| `0` | Znak wykładnika i mantysy | Starszy półbajt (`high nibble`): `0x00` = wykładnik dodatni/zero, `0x50` = wykładnik ujemny. Młodszy półbajt (`low nibble`): `0x00` = mantysa dodatnia/zero, `0x05` = mantysa ujemna. |
| `1..7` | Mantysa (14 cyfr BCD) | 7 bajtów, po 2 spakowane cyfry BCD na bajt (`high nibble` = pierwsza cyfra, `low nibble` = druga cyfra). Pierwsza cyfra (`bajt 1 high nibble`) stoi przed przecinkiem dziesiętnym. |
| `8` | Wykładnik (2 cyfry BCD) | Dla `exp >= 0`: `exp` w BCD (np. `12` → `0x12`). Dla `-99 <= exp < 0`: dopełnienie `100 + exp` w BCD (np. `-1` → `99` → `0x99`, `-5` → `95` → `0x95`). |
| `9` | Bajt kontrolny | Zawsze `0x00`. |

### Wartość specjalna `0`
* Zero (`0`, `0.0`, `-0.0`) jest kodowane jako 10 bajtów zerowych: `b"\x00" * 10`.

---

## 2. Kontrakt API (`src/afx20/bcd.py`)

```python
BCD_SIZE = 10

def encode_bcd(value: int | float | Decimal | str) -> bytes: ...
def decode_bcd(data: bytes) -> Decimal: ...
def encode_list(values: Sequence[int | float | Decimal | str]) -> bytes: ...
def decode_list(data: bytes) -> list[Decimal]: ...
def encode_matrix(rows: Sequence[Sequence[int | float | Decimal | str]]) -> bytes: ...
def decode_matrix(data: bytes, rows: int, cols: int) -> list[list[Decimal]]: ...
```

### Walidacja i błędy (`FormatError`)
* `encode_bcd`:
  * Wartości `NaN`, `Infinity`, `-Infinity` lub nieparsowalne napisy → `FormatError`.
  * Wykładnik poza zakresem `-99 <= exp <= 99` → `FormatError`.
  * Zaokrąglenie do 14 cyfr znaczących (`ROUND_HALF_UP`) z poprawną obsługą przeniesienia (np. `9.99999999999999` → `1.0000000000000 × 10^1`).
* `decode_bcd`:
  * Długość różna od 10 bajtów → `FormatError`.
  * Nieprawidłowe półbajty znaków (inne niż `0x00`/`0x50` dla wykładnika i `0x00`/`0x05` dla mantysy) → `FormatError`.
  * Półbajty mantysy lub wykładnika większe od `9` → `FormatError`.
* `encode_matrix` / `decode_matrix`:
  * Nierówne wiersze macierzy lub niezgodny rozmiar bufora (`len(data) != rows * cols * 10`) → `FormatError`.
