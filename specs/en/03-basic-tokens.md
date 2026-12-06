# Specification 03: Casio BASIC Tokenizer & Detokenizer

**Status:** `Accepted`  
**Target Module:** `src/afx20/tokens.py`  
**Contract Tests:** `tests/test_tokens.py`  
**Architecture:** [00-architecture.md](00-architecture.md)  
**Language:** [Polski](../03-basic-tokens.md) | English

---

## 1. Casio BASIC Encoding Rules

In Casio Algebra FX 2.0 / 2.0 PLUS memory, keywords and operators are stored not as plain ASCII text, but as **1-byte** or **2-byte tokens** (multi-byte prefixes: `0x7F`, `0xF7`, `0xF9`, `0xE5`, `0xE6`, `0xE7`), terminated by `0xFF` (`BASIC_EOF`, or `0x00` in CAS100).

### Conversion Rules:
1. **Tokenization (`PC -> Casio`, `tokenize_basic`):**
   * Normalize line endings `\r\n` → `\n`.
   * Quoted string literals `"..."` are preserved as raw ASCII characters (keywords inside strings are not tokenized).
   * Dictionary matching uses **longest-match-first**, so e.g. `IfEnd` is not split into `If ` + `End`.
   * Supports `\xXX` escape sequences (e.g. `\xF7\x4A`) for lossless encoding of unknown tokens (e.g. AFX 2.0 PLUS extensions).
   * Optional trailing `0xFF` (`append_eof=True`).
2. **Detokenization (`Casio -> PC`, `detokenize_basic`):**
   * Strips trailing `0xFF` (or `0x00`).
   * Recognizes 2-byte prefixes (`0x7F`, `0xF7`, `0xF9`, `0xE5`, `0xE6`, `0xE7`) and 1-byte tokens.
   * Printable ASCII characters (`0x20..0x7E`), including letters and digits, are emitted directly.
   * Unknown bytes/tokens are formatted as `\xXX` (or `\xP1\xP2` for unknown 2-byte tokens), ensuring lossless roundtrip editing for AFX 2.0 PLUS programs.

---

## 2. API Contract (`src/afx20/tokens.py`)

```python
TWO_BYTE_PREFIXES: frozenset[int]
TOKEN_TO_TEXT: dict[bytes, str]
TEXT_TO_TOKEN: dict[str, bytes]

def tokenize_basic(source: str, append_eof: bool = True) -> bytes: ...
def detokenize_basic(data: bytes) -> str: ...
```
