# Specyfikacja 03: Tokenizator i dekompilator Casio BASIC

**Status:** `Accepted`  
**Moduł docelowy:** `src/afx20/tokens.py`  
**Testy kontraktowe:** `tests/test_tokens.py`  
**Architektura:** [00-architecture.md](00-architecture.md)  
**Wersja językowa:** Polski | [English](en/03-basic-tokens.md)

---

## 1. Zasady kodowania Casio BASIC

W pamięci kalkulatorów Casio Algebra FX 2.0 / 2.0 PLUS słowa kluczowe i operatory nie są zapisywane jako zwykły tekst ASCII, lecz jako **1-bajtowe** lub **2-bajtowe tokeny** (prefiksy wielobajtowe: `0x7F`, `0xF7`, `0xF9`, `0xE5`, `0xE6`, `0xE7`), a strumień programu kończy się bajtem `0xFF` (`BASIC_EOF`).

### Reguły konwersji:
1. **Tokenizacja (`PC -> Casio`, `tokenize_basic`):**
   * Normalizacja końców linii `\r\n` → `\n`.
   * Ciągi tekstowe w cudzysłowach `"..."` są zachowywane jako surowe znaki ASCII (bez zamiany słów kluczowych na tokeny wewnątrz napisów).
   * Dopasowanie słownika metodą **najdłuższego dopasowania (longest-match-first)**, aby np. `IfEnd` nie zostało podzielone na `If ` + `End`.
   * Obsługa sekwencji ucieczki `\xXX` (np. `\xF7\x4A`) umożliwiająca bezstratne zakodowanie nieznanych tokenów (np. specyficznych dla AFX 2.0 PLUS).
   * Opcjonalne dopisanie znacznika końca `0xFF` (`append_eof=True`).
2. **Detokenizacja (`Casio -> PC`, `detokenize_basic`):**
   * Usunięcie końcowego bajtu `0xFF`.
   * Rozpoznawanie prefiksów 2-bajtowych (`0x7F`, `0xF7`, `0xF9`, `0xE5`, `0xE6`, `0xE7`) oraz tokenów 1-bajtowych.
   * Drukowalne znaki ASCII (`0x20..0x7E`) w tym litery i cyfry są przepisywane bezpośrednio.
   * Nieznane bajty/tokeny są zapisywane jako `\xXX` (lub `\xP1\xP2` dla nieznanych tokenów 2-bajtowych), co gwarantuje brak utraty danych przy edycji programów z AFX 2.0 PLUS.

---

## 2. Kontrakt API (`src/afx20/tokens.py`)

```python
TWO_BYTE_PREFIXES: frozenset[int]
TOKEN_TO_TEXT: dict[bytes, str]
TEXT_TO_TOKEN: dict[str, bytes]

def tokenize_basic(source: str, append_eof: bool = True) -> bytes: ...
def detokenize_basic(data: bytes) -> str: ...
```
