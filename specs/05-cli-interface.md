# Specyfikacja 05: Interfejs linii poleceń (CLI)

**Status:** `Accepted`  
**Moduł docelowy:** `src/afx20/cli.py`  
**Testy kontraktowe:** `tests/test_cli.py`  
**Wersja językowa:** Polski | [English](en/05-cli-interface.md)  

---

## 1. Lista komend `afx20`

| Komenda | Główne opcje | Opis |
| :--- | :--- | :--- |
| `version` | — | Wyświetla wersję pakietu `afx20`. |
| `ports` | — | Lista portów `COM` w Windows z oznaczeniem adaptera Prolific PL2303. |
| `sniff` | `--port/-p`, `--baudrate/-b`, `--timeout`, `--output/-o` | Tryb diagnostyczny: odpowiada `DC3`/`ACK` i wypisuje hexdump na żywo. |
| `backup` | `--port/-p`, `--output/-o`, `--format (cat/fxi)`, `--baudrate/-b` | Odbiera obiekt z kalkulatora i zapisuje do pliku `.cat` lub `.fxi`. |
| `restore` | `--port/-p`, `--input/-i`, `--baudrate/-b` | Wysyła obiekty z pliku `.cat` lub `.fxi` do kalkulatora. |
| `send-basic` | `--port/-p`, `--input/-i`, `--name`, `--baudrate/-b` | Tokenizuje plik `.txt` i wysyła jako program BASIC (`P1`). |
| `recv-basic` | `--port/-p`, `--output/-o`, `--baudrate/-b` | Odbiera program BASIC z kalkulatora, detokenizuje i zapisuje do `.txt`. |
| `send-data` | `--port/-p`, `--input/-i`, `--kind (list/matrix/var)`, `--name`, `--baudrate/-b` | Koduje dane z `.csv`/`.json` do 10-bajtowego BCD i wysyła na kalkulator. |
| `recv-data` | `--port/-p`, `--output/-o`, `--format (csv/json)`, `--baudrate/-b` | Odbiera listę/macierz/zmienną z kalkulatora i zapisuje do `.csv` lub `.json`. |
| `flash-addin` | `--port/-p`, `--input/-i`, `--baudrate/-b (domyślnie 38400)` | Dzieli obraz `.bin`/`.exe` na bloki 1024 B (`0xFF`) i wgrywa do Flash ROM. |
| `gui` | — | Uruchamia interfejs graficzny `PyQt6` (lub informuje o braku pakietu `gui`). |

## 2. Kody wyjścia
* `0` – operacja zakończona sukcesem (lub przerwanie `sniff` przez `Ctrl+C`).
* `1` – błąd transmisji, nieprawidłowy format pliku, błąd tokenizacji lub brakujący plik wejściowy.
* `2` – błąd składni argumentów CLI (Typer).
