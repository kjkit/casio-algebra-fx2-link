[English](USER_GUIDE.md) | **Polski**

# Instrukcja obsługi `afx20` (GUI i CLI)

Kompletny podręcznik obsługi aplikacji dla kalkulatorów **Casio Algebra FX 2.0** (`ZX945`, ROM `1.02`) oraz **Casio Algebra FX 2.0 PLUS** (`GY350`, ROM `1.03`) przez kabel **Casio SB-87** i adapter USB-RS232.

> [!WARNING]
> **Ostrzeżenie dotyczące pamięci Flash (używasz na własną odpowiedzialność):**
> Wszelkie operacje na pamięci Flash kalkulatora (dyski użytkownika `L:`–`Q:` oraz rejestr Menu Głównego `INF1`) wykonujesz **wyłącznie na własną odpowiedzialność**.
> Kalkulatory Casio Algebra FX posiadają wbudowane zabezpieczenie: w przypadku błędnego zapisu na dysku, przerwania transmisji w trakcie flashowania lub uszkodzenia struktury dysku, **kalkulator może automatycznie wyczyścić całą zawartość dysków użytkownika (`L:`–`Q:`) oraz wszystkie programy i dane w pamięci głównej**. Fabryczne moduły ROM wgrane domyślnie (`A:`–`K:`) pozostają nienaruszone.
> Przed modyfikacją Flasha zawsze wykonaj kopię zapasową pamięci (`.cat`) oraz `INF1` (`Zrzut INF1 (Menu)` / `flash-dump-inf1`) i zadbaj o sprawne baterie.

---

## 1. Podłączenie sprzętu i tryby kalkulatora

1. Podłącz adapter **USB-RS232** (np. Prolific PL2303GT) do PC, a wtyk jack 2.5 mm kabla **Casio SB-87** dociśnij do końca w gnieździe **LINK** kalkulatora.
2. Domyślne parametry UART (ustawiane automatycznie przez `afx20`):
   * **Prędkość:** `38400 bps`
   * **Ramka:** `8N2` (8 bitów danych, brak parzystości, 2 bity stopu)
   * **Zasilanie SB-87:** `DTR = True`, `RTS = False` (wymagana różnica potencjałów do zasilania elektroniki kabla SB-87)
3. Na kalkulatorze wejdź w **LINK**:
   * **Odbiór na kalkulatorze** (PC → Casio oraz wszystkie operacje Flash: `Skanuj` / `Wgraj` / `Odczytaj` / `Przenieś` / `Usuń`): naciśnij **`F2` (RECV)**.
   * **Wysyłka z kalkulatora** (Casio → PC dla programów BASIC, list, macierzy, backupów): naciśnij **`F1` (TRNS)**, wybierz pozycje i potwierdź `F1` (`YES`).

---

## 2. Interfejs graficzny GUI (`afx20-gui.exe` / `afx20 gui`)

Uruchom `dist\afx20-gui.exe`, `.\start.bat` lub `uv run --extra all afx20 gui`.

### Górny pasek połączenia
* **Port COM + Odśwież:** Automatycznie wykrywa porty `COM` w Windows i wyróżnia adaptery Prolific USB-RS232.
* **⚙ UART:** Zwijany panel zaawansowany (prędkość `9600` / `38400` / `115200`, bity stopu `1` / `2`, parzystość `N` / `E` / `O`, `DTR`, `RTS`).
* **Język (`EN` / `PL`):** Natychmiast przełącza język interfejsu między angielskim i polskim (zapisywany w `QSettings`).
* **Anuluj:** Bezpiecznie przerywa trwającą operację na porcie szeregowym.

### Zakładka 1: Transfer i Backup
* **Odbierz Backup (.cat / .fxi):** Uruchom na PC, a następnie wyślij dane z kalkulatora (`LINK → F1 TRNS`). Zapisuje do `.cat` (tekstowy hexdump zgodny z FA-123) lub `.fxi` (surowe ramki binarne).
* **Wyślij Backup (.cat / .fxi):** Przełącz kalkulator w `LINK → F2 RECV`, wskaż plik `.cat` lub `.fxi` i wyślij na kalkulator.

### Zakładka 2: Edytor BASIC
* **Odbierz z Casio:** Włącz `LINK → F1 TRNS` na kalkulatorze, wybierz program BASIC i odbierz go do edytora z podświetlaniem składni (`BasicHighlighter`).
* **Wyślij na Casio:** Wpisz nazwę programu (max 8 znaków ASCII), ustaw `LINK → F2 RECV` i wyślij.
* **Otwórz .cat / .txt** i **Zapisz .cat:** Otwiera pliki `.cat` (z automatyczną detokenizacją i uzupełnieniem nazwy) lub `.txt`; domyślnie zapisuje jako `.cat` (lub `.txt` po zmianie filtra).

### Zakładka 3: Dane (Listy i Macierze)
* Edycja tabel liczbowych (`List` / `Matrix`), **Import CSV** / **Eksport CSV** oraz transfer w 10-bajtowym formacie BCD Casio.

### Zakładka 4: Flash Add-In (`L:`–`Q:`)
* Przed każdą operacją Flash ustaw kalkulator w trybie **`LINK → F2 (RECV)`**.
* **Skanuj dyski:** Odczytuje `INF1` (Menu Główne + tablica partycji `NOTE`) i sprawdza nagłówki BPB (`REQ2 FR01`–`FR06`), aktualizując tabelę 6 dysków oraz pasek zajętości `FlashMemoryBar` (768 KiB).
* **Wgraj Add-In:** Wybierz dysk (`L:`–`Q:`) albo przeciągnij plik `.cfx`, `.cdr`, `.lec`, `.exe` (16-bit DOS) lub `.bin` bezpośrednio na tabelę.
  * Aplikacje wielodyskowe (np. `CAS2.CFX` 256 KiB) automatycznie zajmują 2 kolejne dyski.
  * Zostaw zaznaczone **Aktualizuj Menu (INF1)**, aby aplikacja pojawiła się w Menu Głównym kalkulatora z ikoną `.BMP` (lub automatyczną ikoną `30×19`) oraz poprawną literą DOS w tablicy `NOTE`.
* **Odczytaj dysk:** Zrzuca zawartość dysku (128 KiB) do pliku `.bin`.
* **Przenieś dysk:** Przenosi zawartość dysku (`FMV1`) w inne miejsce i aktualizuje `INF1` / `NOTE`.
* **Usuń dysk:** Bezpiecznie nadpisuje dysk(i) bajtami `0xFF` (`ADN1`) i usuwa wpis z Menu Głównego oraz `NOTE`. *(Domyślnie używane jest wyłącznie bezpieczne `ADN1 0xFF`.)*
* **Zrzut INF1 (Menu):** Zapisuje 128 KiB kopię zapasową Menu Głównego, tablicy `NOTE` i ikon do `.bin`.
* **Menu PPM (prawy przycisk myszy):** Kliknij prawym przyciskiem na wybrany wiersz (`L:`–`Q:`), aby szybko wybrać **Wgraj**, **Odczytaj**, **Przenieś** lub **Usuń**.

### Zakładka 5: Sniffer / Hex
* **Start Sniffer:** Nasłuchuje na porcie `COM`, odpowiada `DC3`/`ACK` na `SYN`/ramki i wyświetla hexdump `RX`/`TX` na żywo.

---

## 3. Interfejs wiersza poleceń CLI (`afx20.exe` / `uv run afx20`)

Wpisz `afx20 --help` lub `afx20 <komenda> --help`, aby zobaczyć pełną listę parametrów.

### Ogólne i diagnostyka
| Komenda | Przykład | Opis |
| :--- | :--- | :--- |
| `version` | `afx20 version` | Wyświetla wersję `afx20`. |
| `ports` | `afx20 ports` | Lista portów `COM` w Windows (wyróżnia adaptery Prolific). |
| `gui` | `afx20 gui` | Uruchamia interfejs graficzny PyQt6. |
| `sniff` | `afx20 sniff -p COM5 -o sniff.log` | Nasłuch UART, odpowiedzi `DC3`/`ACK` i zapis logu hex. |

### Backup, BASIC i Dane
| Komenda | Przykład | Opis |
| :--- | :--- | :--- |
| `backup` | `afx20 backup -p COM5 -o backup.cat` | Odbiera obiekty (`LINK → F1`) i zapisuje do `.cat` lub `.fxi`. |
| `restore` | `afx20 restore -p COM5 -i backup.cat` | Wysyła obiekty `.cat` lub `.fxi` na kalkulator (`LINK → F2`). |
| `send-basic` | `afx20 send-basic -p COM5 -i prog.txt -n MYPROG` | Tokenizuje `.txt` i wysyła program BASIC (`LINK → F2`). |
| `recv-basic` | `afx20 recv-basic -p COM5 -o prog.cat` | Odbiera program BASIC (`LINK → F1`) i zapisuje do `.cat` (lub `.txt` przy `-o prog.txt`). |
| `send-data` | `afx20 send-data -p COM5 -i mat.csv -k matrix -n MAT_A` | Koduje `.csv`/`.json` do 10 B BCD i wysyła (`list`/`matrix`/`var`). |
| `recv-data` | `afx20 recv-data -p COM5 -o list1.csv` | Odbiera listę/macierz/zmienną (`LINK → F1`) i zapisuje do `.csv`/`.json`. |

### Zarządzanie pamięcią Flash Add-In (`LINK → F2 RECV`)
| Komenda | Przykład | Opis |
| :--- | :--- | :--- |
| `flash-info` | `afx20 flash-info -p COM5` | Odczytuje `MDL1`, `INF1`, `NOTE` oraz stan dysków `L:`–`Q:`. |
| `flash-dump-inf1` | `afx20 flash-dump-inf1 -p COM5 -o inf1_backup.bin` | Tworzy kopię zapasową `INF1` (128 KiB). |
| `flash-read` | `afx20 flash-read -p COM5 -d L -o drive_L.bin` | Odczytuje obraz dysku Flash (128 KiB) do `.bin`. |
| `flash-write` | `afx20 flash-write -p COM5 -d L -i CAS2.CFX --update-menu` | Wgrywa `.cfx`/`.cdr`/`.lec`/`.exe`/`.bin` i aktualizuje `INF1`/`NOTE`. |
| `flash-erase` | `afx20 flash-erase -p COM5 -d N --method fill_ff --update-menu` | Bezpiecznie czyści dysk (`ADN1 0xFF`) i usuwa wpis z `INF1`/`NOTE`. |
| `flash-move` | `afx20 flash-move -p COM5 --src O --dst P --update-menu` | Przenosi zawartość dysku (`FMV1`) i aktualizuje `INF1`/`NOTE`. |
| `flash-pack` | `afx20 flash-pack -i HELLO.EXE -o HELLO.bin` | Pakuje 16-bitowy plik DOS `.EXE` do obrazu 128 KiB FAT12 `DLRDISK`. |

---

## 4. Rozwiązywanie problemów

* **Brak odpowiedzi / Timeout:**
  * Upewnij się, że kalkulator jest we właściwym trybie `LINK` (`F2 RECV` przy wysyłce z PC / skanowaniu Flasha; `F1 TRNS` przy wysyłce z kalkulatora).
  * Sprawdź, czy wtyk 2.5 mm jest wciśnięty do oporu.
  * Sprawdź ustawienia portu: `DTR=True`, `RTS=False`, `38400 bps`, `8N2`.
* **Zawieszenie menu po błędzie DOS (`Abort, Retry, Fail?` / `Not Ready`):**
  * Naciśnij ukryty przycisk **`P` (RESET)** z tyłu kalkulatora (np. spinaczem), aby zrestartować DOS bez kasowania pamięci Flash.
  * Zrób `Skanuj dyski` w `afx20` i upewnij się, że między zajętymi dyskami nie ma pustych luk oraz że tablica `NOTE` jest aktualna.
* **Komunikat Windows SmartScreen („Nieznany wydawca”) przy `.exe`:**
  * Pliki `.exe` z Release nie są podpisane płatnym certyfikatem Code Signing — kliknij **Więcej informacji → Uruchom mimo to** albo zweryfikuj sumę kontrolną w `SHA256SUMS.txt` z GitHub Release.
