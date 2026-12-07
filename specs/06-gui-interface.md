# Specyfikacja 06: Interfejs graficzny GUI (PyQt6)

**Status:** `Accepted`  
**Moduł docelowy:** `src/afx20/gui/app.py`  
**Testy kontraktowe:** `tests/test_gui.py`  
**Wersja językowa:** Polski | [English](en/06-gui-interface.md)  

---

## 1. Układ głównego okna (`MainWindow`)

* **Pasek połączenia (góra okna):**
  * Wybór portu `COM` (`QComboBox`) z automatycznym wyróżnieniem adaptera **Prolific PL2303** + przycisk *Odśwież*.
  * Zwijany panel UART (`9600`, `38400`, `115200` bps, `8N2`, `DTR=True`, `RTS=False`).
  * Przełącznik języka **EN / PL** (zapisywany w `QSettings`) oraz przycisk *Anuluj* do przerwania bieżącej operacji w wątku roboczym.
* **5 zakładek (`QTabWidget`):**
  1. **Transfer i Backup:** Backup z Casio (`.cat`/`.fxi`), Przywracanie na Casio (`.cat`/`.fxi`), pasek postępu `QProgressBar` (z czasem `elapsed/ETA`) oraz log operacji.
  2. **Edytor BASIC:** Pole nazwy programu (max 8 znaków ASCII), edytor kodu z podświetlaniem składni `BasicHighlighter`, przyciski *Odbierz z Casio*, *Wyślij na Casio*, *Otwórz .cat / .txt*, *Zapisz .cat*.
  3. **Dane (Listy i Macierze):** Wybór typu (`List` / `Matrix`), nazwa obiektu, wymiary (wiersze × kolumny), tabela `QTableWidget`, przyciski *Importuj CSV*, *Eksportuj CSV*, *Odbierz z Casio*, *Wyślij na Casio*.
  4. **Flash Add-In (`L:`–`Q:`):** Tabela 6 dysków z `FlashMemoryBar` (768 KiB), Drag & Drop, menu PPM, `Skanuj dyski`, `Wgraj Add-In`, `Odczytaj dysk`, `Przenieś dysk`, bezpieczne `Usuń dysk` (`ADN1 0xFF`) oraz `Zrzut INF1 (Menu)`.
  5. **Sniffer / Hex:** Przyciski *Start Sniffer*, *Stop*, *Wyczyść*, *Zapisz log*, podgląd ramek `RX`/`TX`/`INFO` oraz hexdump na żywo.

## 2. Architektura wątków (`SerialWorker(QThread)`)
* Wszystkie operacje I/O (`SerialTransport`) wykonują się w klasie `SerialWorker(QThread)`.
* Komunikacja z UI wyłącznie przez sygnały Qt: `progress(int, int, str)`, `log(str)`, `sniff_event(object)`, `result_ready(object)`, `failed(str)`.
* Anulowanie operacji odbywa się kooperacyjnie przez flagę `cancel()` przekazaną jako `should_cancel` do `SerialTransport`.
