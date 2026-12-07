**English** | [Polski](USER_GUIDE.pl.md)

# afx20 User Guide (GUI & CLI)

Complete manual for **Casio Algebra FX 2.0** (`ZX945`, ROM `1.02`) and **Casio Algebra FX 2.0 PLUS** (`GY350`, ROM `1.03`) over the **Casio SB-87** cable and USB-RS232 adapter.

> [!WARNING]
> **Flash Memory Disclaimer (Use at Your Own Risk):**
> All operations on calculator Flash memory (user drives `L:`–`Q:` and Main Menu registry `INF1`) are performed **strictly at your own risk**.
> Casio Algebra FX calculators have a built-in safety mechanism: if a Flash write fails, is interrupted mid-transfer, or leaves a drive corrupted, **the calculator may automatically wipe all user Flash drives (`L:`–`Q:`) and all user programs/data in Main Memory**. Factory built-in ROM modules (`A:`–`K:`) remain intact.
> Always back up your Main Memory (`.cat`) and `INF1` (`Dump INF1 (Menu)` / `flash-dump-inf1`) before writing or erasing Flash drives, and ensure fresh batteries before long Flash transfers.

---

## 1. Hardware Setup & Calculator Modes

1. Connect your **USB-RS232 adapter** (e.g. Prolific PL2303GT) to the PC and the **Casio SB-87** 2.5 mm jack firmly into the calculator's **3-pin LINK port**.
2. Default UART settings (automatically configured by `afx20`):
   * **Baudrate:** `38400 bps`
   * **Framing:** `8N2` (8 data bits, No parity, 2 stop bits)
   * **SB-87 Power:** `DTR = True`, `RTS = False` (required voltage differential to power the SB-87 optocouplers)
3. On the calculator, open **LINK**:
   * **Receiving on calculator** (PC → Casio, plus all Flash `Scan` / `Install` / `Read` / `Move` / `Erase` operations): press **`F2` (RECV)**.
   * **Sending from calculator** (Casio → PC for BASIC, Lists, Matrices, Backups): press **`F1` (TRNS)**, choose item(s), and confirm with `F1` (`YES`).

---

## 2. Graphical User Interface (`afx20-gui.exe` / `afx20 gui`)

Launch `dist\afx20-gui.exe`, `.\start.bat`, or `uv run --extra all afx20 gui`.

### Top Connection Bar
* **COM Port + Refresh:** Automatically detects Windows `COM` ports and highlights Prolific USB-RS232 adapters.
* **⚙ UART:** Collapsible panel for Baudrate (`9600` / `38400` / `115200`), Stop bits (`1` / `2`), Parity (`N` / `E` / `O`), `DTR`, and `RTS`.
* **Language (`EN` / `PL`):** Switches the entire UI between English and Polish (saved automatically in `QSettings`).
* **Cancel:** Safely aborts the running serial operation.

### Tab 1: Transfer & Backup
* **Receive Backup (.cat / .fxi):** Start backup on PC, then send items from the calculator (`LINK → F1 TRNS`). Saves `.cat` (Casio FA-123 text hex) or `.fxi` (raw binary frames).
* **Send Backup (.cat / .fxi):** Put calculator in `LINK → F2 RECV`, select a `.cat` or `.fxi` file, and restore programs/data.

### Tab 2: BASIC Editor
* **Receive from Casio:** Put calculator in `LINK → F1 TRNS`, select a BASIC program, and receive it into the syntax-highlighted editor (`BasicHighlighter`).
* **Send to Casio:** Enter program name (max 8 ASCII chars), put calculator in `LINK → F2 RECV`, and upload.
* **Open .cat / .txt** & **Save .cat:** Opens `.cat` (auto-detokenizes and fills the program name) or `.txt` files; saves to `.cat` by default (or `.txt` if selected).

### Tab 3: Data (Lists & Matrices)
* Edit numeric tables (`List` or `Matrix`), **Import CSV** / **Export CSV**, and transfer directly to/from the calculator using 10-byte Casio BCD encoding.

### Tab 4: Flash Add-In (`L:`–`Q:`)
* Always put the calculator in **`LINK → F2 (RECV)`** before any Flash operation.
* **Scan Drives:** Reads `INF1` (Main Menu + `NOTE` partition table) and checks multi-drive BPBs (`REQ2 FR01`–`FR06`), updating the 6-drive table and the 768 KiB `FlashMemoryBar`.
* **Install Add-In:** Select target drive (`L:`–`Q:`) or drag & drop a `.cfx`, `.cdr`, `.lec`, `.exe` (16-bit DOS), or `.bin` file onto the table.
  * Multi-drive Add-Ins (e.g., 256 KiB `CAS2.CFX`) automatically occupy 2 consecutive drives.
  * Keep **Update Main Menu (INF1)** checked so the app appears in the calculator's Main Menu with its `.BMP` icon (or auto-generated `30×19` text icon) and sequential DOS drive letter in `NOTE`.
* **Read Drive:** Dumps a 128 KiB drive image to `.bin`.
* **Move Drive:** Moves a 128 KiB drive (`FMV1`) to another slot and updates `INF1` / `NOTE`.
* **Erase Drive:** Safely overwrites the drive(s) with `0xFF` (`ADN1`) and removes its Main Menu & `NOTE` entries. *(Avoid `FCL1` on individual drives — `afx20` uses safe `ADN1 0xFF` by default.)*
* **Dump INF1 (Menu):** Saves a 128 KiB backup of the Main Menu, `NOTE` table, and icons to `.bin`.
* **Right-Click Context Menu:** Right-click any drive row (`L:`–`Q:`) for quick **Install**, **Read**, **Move**, or **Erase**.

### Tab 5: Sniffer / Hex
* **Start Sniffer:** Listens on the `COM` port, replies `DC3`/`ACK` to `SYN`/frames, and displays live `RX`/`TX` hex dumps for protocol debugging.

---

## 3. Command-Line Interface (`afx20.exe` / `uv run afx20`)

Run `afx20 --help` or `afx20 <command> --help` for full option details.

### General & Diagnostics
| Command | Example | Description |
| :--- | :--- | :--- |
| `version` | `afx20 version` | Print installed `afx20` version. |
| `ports` | `afx20 ports` | List Windows `COM` ports (highlights Prolific adapters). |
| `gui` | `afx20 gui` | Launch the PyQt6 GUI. |
| `sniff` | `afx20 sniff -p COM5 -o sniff.log` | Listen on UART, respond `DC3`/`ACK`, and log live hex frames. |

### Backup, BASIC & Data
| Command | Example | Description |
| :--- | :--- | :--- |
| `backup` | `afx20 backup -p COM5 -o backup.cat` | Receive objects (`LINK → F1`) and save as `.cat` or `.fxi`. |
| `restore` | `afx20 restore -p COM5 -i backup.cat` | Send `.cat` or `.fxi` objects to calculator (`LINK → F2`). |
| `send-basic` | `afx20 send-basic -p COM5 -i prog.txt -n MYPROG` | Tokenize `.txt` and upload BASIC program (`LINK → F2`). |
| `recv-basic` | `afx20 recv-basic -p COM5 -o prog.cat` | Receive BASIC program (`LINK → F1`) and save as `.cat` (or `.txt` if `-o prog.txt`). |
| `send-data` | `afx20 send-data -p COM5 -i mat.csv -k matrix -n MAT_A` | Encode `.csv`/`.json` to 10-byte BCD and send (`list`/`matrix`/`var`). |
| `recv-data` | `afx20 recv-data -p COM5 -o list1.csv` | Receive list/matrix/var (`LINK → F1`) and save as `.csv` or `.json`. |

### Flash Add-In Management (`LINK → F2 RECV`)
| Command | Example | Description |
| :--- | :--- | :--- |
| `flash-info` | `afx20 flash-info -p COM5` | Read `MDL1`, `INF1`, `NOTE`, and drive occupancy (`L:`–`Q:`). |
| `flash-dump-inf1` | `afx20 flash-dump-inf1 -p COM5 -o inf1_backup.bin` | Back up the 128 KiB `INF1` registry & icons. |
| `flash-read` | `afx20 flash-read -p COM5 -d L -o drive_L.bin` | Read a 128 KiB Flash drive (`L`–`Q`). |
| `flash-write` | `afx20 flash-write -p COM5 -d L -i CAS2.CFX --update-menu` | Flash `.cfx`/`.cdr`/`.lec`/`.exe`/`.bin` and update `INF1`/`NOTE`. |
| `flash-erase` | `afx20 flash-erase -p COM5 -d N --method fill_ff --update-menu` | Safely erase drive (`ADN1 0xFF`) and remove from `INF1`/`NOTE`. |
| `flash-move` | `afx20 flash-move -p COM5 --src O --dst P --update-menu` | Move drive (`FMV1`) and update `INF1`/`NOTE`. |
| `flash-pack` | `afx20 flash-pack -i HELLO.EXE -o HELLO.bin` | Pack a 16-bit DOS `.EXE` into a 128 KiB FAT12 `DLRDISK` image. |

---

## 4. Troubleshooting

* **Calculator does not respond / Timeout:**
  * Verify the calculator is in the right `LINK` mode (`F2 RECV` when PC sends/scans Flash; `F1 TRNS` when calculator sends).
  * Confirm the 2.5 mm plug is pushed all the way into the calculator (it requires a firm click).
  * Ensure `DTR=True` and `RTS=False` (`38400 bps`, `8N2`).
* **Calculator freezes after DOS error (`Abort, Retry, Fail?` / `Not Ready`):**
  * Press the recessed **`P` (RESET)** button on the back of the calculator with a paperclip to restart DOS cleanly without erasing Flash drives.
  * Re-scan drives in `afx20` and verify there are no empty gaps between occupied drives (`L:`–`Q:`) and that `NOTE` is up to date.
* **Windows SmartScreen ("Unknown publisher") on `.exe`:**
  * Release binaries are unsigned; click **More info → Run anyway**, or verify integrity against `SHA256SUMS.txt` from the GitHub Release.
