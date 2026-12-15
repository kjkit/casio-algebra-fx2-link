"""Typer CLI for afx20 (Casio Algebra FX 2.0 / 2.0 PLUS)."""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Optional

import typer
from rich.console import Console
from rich.progress import Progress
from rich.table import Table

from afx20 import __version__
from afx20.bcd import (
    decode_cas100_list,
    decode_cas100_matrix,
    encode_cas100_list,
    encode_cas100_matrix,
    normalize_cas100_data_name,
)
from afx20.exceptions import CasioError, FormatError
from afx20.flash import (
    FLASH_DRIVE_SIZE,
    FlashManager,
    build_dlrdisk_image,
    inspect_addin_file,
    normalize_drive_letter,
    prepare_addin_payload,
)
from afx20.formats import (
    CasioObject,
    chunk_flash_image,
    read_cat,
    read_csv_list,
    read_csv_matrix,
    read_fxi,
    read_json_data,
    write_cat,
    write_csv_list,
    write_csv_matrix,
    write_fxi,
    write_json_data,
)
from afx20.gui.i18n import tr_drive_name, tr_drive_status, translate_backend_msg
from afx20.tokens import detokenize_basic, tokenize_basic
from afx20.transport import (
    CAS100_BASIC_EOF,
    CAS100_PROGRAM_PREFIX,
    FRAME_START,
    SEGMENT_FRAME_START,
    Cas100Header,
    SerialConfig,
    SerialTransport,
    SniffEvent,
    format_hexdump,
)

_CLI_TEXTS: dict[str, dict[str, str]] = {
    "en": {
        "app_help": "Universal CLI for Casio Algebra FX 2.0 / 2.0 PLUS via SB-87 / RS-232.",
        "opt_lang": "CLI language: en (default) or pl (also via AFX20_LANG).",
        "opt_port": "COM port (e.g. COM5).",
        "opt_baud": "UART baudrate (bps).",
        "opt_baud_flash": "UART baudrate (38400 or 115200).",
        "cmd_version": "Show afx20 version.",
        "cmd_ports": "List available Windows COM ports and highlight Prolific USB-RS232 adapters.",
        "cmd_sniff": "Listen on COM port, respond to Casio SYN/frames, and print live hexdump.",
        "cmd_backup": "Receive object from calculator (LINK -> TRAN) and save as .cat or .fxi.",
        "cmd_restore": "Send objects from .cat or .fxi file to calculator (LINK -> RECV).",
        "cmd_send_basic": "Tokenize a .txt file and send it as a Casio BASIC program.",
        "cmd_recv_basic": "Receive a Casio BASIC program and save as .cat (or detokenized .txt).",
        "cmd_send_data": "Encode CSV/JSON numeric data to 10-byte Casio BCD and send to calculator.",
        "cmd_recv_data": "Receive list or matrix from calculator and save to .csv or .json.",
        "cmd_flash_addin": "Flash Add-In image to calculator Flash ROM (LINK -> RECV).",
        "cmd_flash_info": "Probe calculator MDL1 / Flash INF1 info (LINK -> F2 RECV).",
        "cmd_flash_read": "Read a 128 KiB Flash drive (L:-Q:) to a local .bin file.",
        "cmd_flash_write": "Write an Add-In image to a Flash drive (L:-Q:) via CAS100 ADN1.",
        "cmd_flash_erase": "Erase a single Flash drive (L:-Q:) via FCL1 or 0xFF overwrite.",
        "cmd_flash_dump_inf1": "Dump the 128 KiB INF1 Main Menu registry block to a local .bin file.",
        "cmd_flash_pack": "Pack a 16-bit DOS .EXE into a 128 KiB Casio AFX 2.0 DLRDISK (.bin) image.",
        "cmd_flash_test_hdr": "Dry-run test of CAS100 write headers (no Flash data written).",
        "cmd_flash_move": "Move Flash drive content between slots (L:-Q:) via FMV1.",
        "cmd_gui": "Launch the PyQt6 graphical user interface.",
        "opt_timeout": "Read timeout in seconds.",
        "opt_dtr": "DTR line state (SB-87 power).",
        "opt_rts": "RTS line state (SB-87 power).",
        "opt_stopbits": "Stop bits: 1 or 2.",
        "opt_parity": "Parity: N, E or O.",
        "opt_sniff_out": "Optional hexdump log output file.",
        "opt_backup_out": "Output file (.cat or .fxi).",
        "opt_backup_fmt": "File format (inferred from extension by default).",
        "opt_restore_in": "Input file (.cat or .fxi).",
        "opt_basic_in": "BASIC text file (.txt).",
        "opt_basic_name": "Program name (max 8 chars).",
        "opt_basic_out": "Output file (.cat or .txt, default .cat).",
        "opt_data_in": "Input file (.csv or .json).",
        "opt_data_kind": "Data kind.",
        "opt_data_name": "Object name (e.g. List 1, Mat A, A).",
        "opt_data_out": "Output file (.csv or .json).",
        "opt_data_fmt": "Output format (inferred from extension by default).",
        "opt_addin_in": "Add-In image (.cfx, .lec, .cdr, .bin, .exe).",
        "opt_drive_target": "Target Flash drive (L-Q or FR00-FR05).",
        "opt_protocol": "Transfer protocol: cas100 or legacy.",
        "opt_drive_src": "Source drive (L-Q or FR00-FR05).",
        "opt_bin_out": "Output file (.bin).",
        "opt_req2": "Use REQ2 header instead of REQ1.",
        "opt_frame_byte": "Sector start byte: 3A or 3E.",
        "opt_pad_drive": "Pad image with 0xFF to 128 KiB.",
        "opt_update_menu": "Update Main Menu entry (INF1).",
        "opt_exe_name": ".EXE name in Main Menu (inferred from filename by default).",
        "opt_drive_erase": "Drive to erase (L-Q or FR00-FR05).",
        "opt_erase_method": "Method: fill_ff (safe ADN1) or fcl1 (WARNING: wipes Storage!).",
        "opt_erase_menu": "Remove entry from Main Menu (INF1).",
        "opt_yes": "Skip confirmation prompt.",
        "opt_inf1_out": "Target INF1 backup file (.bin).",
        "opt_pack_in": "16-bit DOS .EXE file.",
        "opt_pack_out": "Output 128 KiB image (.bin).",
        "opt_pack_name": "8.3 filename inside FAT12 image.",
        "opt_hdr_start": "Candidate start index (0..7).",
        "opt_move_src": "Source drive (L-Q).",
        "opt_move_dst": "Target drive (L-Q).",
        "no_ports": "[yellow]No COM serial ports detected.[/yellow]",
        "ports_title": "Available Serial Ports (COM)",
        "col_port": "Port",
        "col_desc": "Description",
        "col_hwid": "HWID",
        "col_adapter": "SB-87 Adapter",
        "sniff_start": "[bold]Starting sniffer on {port} ({baudrate} bps)...[/bold] Press [cyan]Ctrl+C[/cyan] to stop.",
        "sniff_stopped": "\n[yellow]Sniffer stopped by user.[/yellow]",
        "tx_error": "[bold red]Transmission error:[/bold red] {exc}",
        "error_prefix": "[bold red]Error:[/bold red] {exc}",
        "bad_backup_fmt": "[bold red]Only .cat or .fxi backup formats are supported.[/bold red]",
        "wait_backup": "[bold]Waiting for calculator transmission on {port}...[/bold]",
        "no_obj": "No object received.",
        "saved_summary": "[green]Saved {summary} to {output}.[/green]",
        "file_missing": "[bold red]File does not exist:[/bold red] {path}",
        "unknown_ext": "Unknown file extension: {ext}",
        "sent_obj": "[green]Sent {name} ({size} B).[/green]",
        "sent_basic": "[green]Sent BASIC program {name} ({size} B).[/green]",
        "wait_basic": "[bold]Waiting for BASIC program on {port}...[/bold]",
        "no_prog": "No program received.",
        "saved_prog": "[green]Saved program {name} to {output}.[/green]",
        "sent_data": "[green]Sent {kind} {name} ({size} B).[/green]",
        "bad_data_fmt": "[bold red]Supported output formats are .csv or .json.[/bold red]",
        "wait_data": "[bold]Waiting for numeric data on {port}...[/bold]",
        "no_data": "No data received.",
        "saved_data": "[green]Saved {name} to {output}.[/green]",
        "flashing_task": "Flashing Add-In...",
        "flashed_ok": "[green]Successfully flashed {sectors} sectors ({name}).[/green]",
        "drives_title": "Flash Add-In Drives (L:-Q:)",
        "col_drive": "Drive",
        "col_segment": "Segment",
        "col_status": "Status",
        "col_name": "Name",
        "reading_drive": "Reading drive {letter}:...",
        "saved_drive": "[green]Saved {size} B from drive {letter}: to {output}.[/green]",
        "writing_drive": "Writing {fmt} to {letter}:...",
        "wrote_drive": "[green]Flashed {sectors} sectors ({fmt} -> {exe}) to drive {letter}:.[/green]",
        "confirm_erase": "Are you sure you want to erase Flash drive {letter}:?",
        "erased_drive": "[green]Erased drive {letter}: (method: {method}).[/green]",
        "reading_inf1": "Reading INF1...",
        "saved_inf1": "[green]Saved INF1 backup ({size} B) to {output}.[/green]",
        "packed_ok": "[green]Packed {in_name} ({in_size} B) -> {output} ({out_size} B).[/green]",
        "hdr_table_title": "Flash Write Header Test (dry-run)",
        "col_hdr": "Header",
        "col_reply": "Reply",
        "moved_drive": "[green]Moved drive {src}: -> {dst}:.[/green]",
        "no_pyqt6": "[bold red]PyQt6 is not installed.[/bold red] Run: [cyan]uv sync --extra all[/cyan]",
    },
    "pl": {
        "app_help": "Uniwersalne CLI dla Casio Algebra FX 2.0 / 2.0 PLUS przez SB-87 / RS-232.",
        "opt_lang": "Język CLI: en (domyślny) lub pl (także przez AFX20_LANG).",
        "opt_port": "Port COM (np. COM5).",
        "opt_baud": "Prędkość UART (bps).",
        "opt_baud_flash": "Prędkość UART (38400 lub 115200).",
        "cmd_version": "Pokaż wersję afx20.",
        "cmd_ports": "Wylistuj dostępne porty COM w Windows i wyróżnij adaptery Prolific USB-RS232.",
        "cmd_sniff": "Nasłuchuj na porcie COM, odpowiadaj na SYN/ramki Casio i wypisuj hexdump na żywo.",
        "cmd_backup": "Odbierz obiekt z kalkulatora (LINK -> TRAN) i zapisz jako .cat lub .fxi.",
        "cmd_restore": "Wyślij obiekty z pliku .cat lub .fxi na kalkulator (LINK -> RECV).",
        "cmd_send_basic": "Stokenizuj plik .txt i wyślij jako program Casio BASIC.",
        "cmd_recv_basic": "Odbierz program Casio BASIC i zapisz jako .cat (lub zdetokenizowany .txt).",
        "cmd_send_data": "Zakoduj dane liczbowe CSV/JSON do 10-bajtowego BCD Casio i wyślij na kalkulator.",
        "cmd_recv_data": "Odbierz listę lub macierz z kalkulatora i zapisz do .csv lub .json.",
        "cmd_flash_addin": "Wgraj obraz Add-In do pamięci Flash kalkulatora (LINK -> RECV).",
        "cmd_flash_info": "Odczytaj model MDL1 i informacje Flash INF1 (LINK -> F2 RECV).",
        "cmd_flash_read": "Odczytaj 128 KiB dysk Flash (L:-Q:) do lokalnego pliku .bin.",
        "cmd_flash_write": "Wgraj obraz Add-In na dysk Flash (L:-Q:) przez CAS100 ADN1.",
        "cmd_flash_erase": "Wyczyść pojedynczy dysk Flash (L:-Q:) przez FCL1 lub nadpisanie 0xFF.",
        "cmd_flash_dump_inf1": "Zrzuć 128 KiB blok Menu Głównego INF1 do lokalnego pliku .bin.",
        "cmd_flash_pack": "Spakuj 16-bitowy DOS .EXE do obrazu 128 KiB Casio AFX 2.0 DLRDISK (.bin).",
        "cmd_flash_test_hdr": "Test nagłówków zapisu CAS100 bez zapisu danych Flash (dry-run).",
        "cmd_flash_move": "Przenieś zawartość dysku Flash między slotami (L:-Q:) przez FMV1.",
        "cmd_gui": "Uruchom interfejs graficzny PyQt6.",
        "opt_timeout": "Timeout odczytu w sekundach.",
        "opt_dtr": "Stan linii DTR (zasilanie SB-87).",
        "opt_rts": "Stan linii RTS (zasilanie SB-87).",
        "opt_stopbits": "Bity stopu: 1 lub 2.",
        "opt_parity": "Parzystość: N, E lub O.",
        "opt_sniff_out": "Opcjonalny plik zapisu logu hexdump.",
        "opt_backup_out": "Plik docelowy (.cat lub .fxi).",
        "opt_backup_fmt": "Format pliku (domyślnie z rozszerzenia).",
        "opt_restore_in": "Plik źródłowy (.cat lub .fxi).",
        "opt_basic_in": "Plik tekstowy BASIC (.txt).",
        "opt_basic_name": "Nazwa programu (max 8 znaków).",
        "opt_basic_out": "Plik docelowy (.cat lub .txt, domyślnie .cat).",
        "opt_data_in": "Plik źródłowy (.csv lub .json).",
        "opt_data_kind": "Typ danych.",
        "opt_data_name": "Nazwa obiektu (np. List 1, Mat A, A).",
        "opt_data_out": "Plik docelowy (.csv lub .json).",
        "opt_data_fmt": "Format wyjściowy (domyślnie z rozszerzenia).",
        "opt_addin_in": "Obraz Add-In (.cfx, .lec, .cdr, .bin, .exe).",
        "opt_drive_target": "Dysk docelowy Flash (L-Q lub FR00-FR05).",
        "opt_protocol": "Protokół transmisji: cas100 lub legacy.",
        "opt_drive_src": "Dysk źródłowy (L-Q lub FR00-FR05).",
        "opt_bin_out": "Plik docelowy (.bin).",
        "opt_req2": "Użyj nagłówka REQ2 zamiast REQ1.",
        "opt_frame_byte": "Bajt startu sektora: 3A lub 3E.",
        "opt_pad_drive": "Dopełnij obraz 0xFF do 128 KiB.",
        "opt_update_menu": "Zaktualizuj wpis w Menu Głównym (INF1).",
        "opt_exe_name": "Nazwa .EXE w Menu Głównym (domyślnie z nazwy pliku).",
        "opt_drive_erase": "Dysk do wyczyszczenia (L-Q lub FR00-FR05).",
        "opt_erase_method": "Metoda: fill_ff (bezpieczne ADN1) lub fcl1 (UWAGA: czyści Storage!).",
        "opt_erase_menu": "Usuń wpis z Menu Głównego (INF1).",
        "opt_yes": "Pomiń pytanie o potwierdzenie.",
        "opt_inf1_out": "Plik docelowy kopii INF1 (.bin).",
        "opt_pack_in": "Plik 16-bit DOS .EXE.",
        "opt_pack_out": "Wyjściowy obraz 128 KiB (.bin).",
        "opt_pack_name": "Nazwa pliku 8.3 w obrazie FAT12.",
        "opt_hdr_start": "Indeks startowy kandydata (0..7).",
        "opt_move_src": "Dysk źródłowy (L-Q).",
        "opt_move_dst": "Dysk docelowy (L-Q).",
        "no_ports": "[yellow]Nie wykryto żadnych portów szeregowych COM.[/yellow]",
        "ports_title": "Dostępne porty szeregowe (COM)",
        "col_port": "Port",
        "col_desc": "Opis",
        "col_hwid": "HWID",
        "col_adapter": "Adapter SB-87",
        "sniff_start": "[bold]Uruchamiam sniffer na {port} ({baudrate} bps)...[/bold] Naciśnij [cyan]Ctrl+C[/cyan], aby zakończyć.",
        "sniff_stopped": "\n[yellow]Sniffer zatrzymany przez użytkownika.[/yellow]",
        "tx_error": "[bold red]Błąd transmisji:[/bold red] {exc}",
        "error_prefix": "[bold red]Błąd:[/bold red] {exc}",
        "bad_backup_fmt": "[bold red]Obsługiwane formaty backupu to wyłącznie .cat lub .fxi.[/bold red]",
        "wait_backup": "[bold]Oczekiwanie na transmisję z kalkulatora na {port}...[/bold]",
        "no_obj": "Nie odebrano żadnego obiektu.",
        "saved_summary": "[green]Zapisano {summary} do {output}.[/green]",
        "file_missing": "[bold red]Plik nie istnieje:[/bold red] {path}",
        "unknown_ext": "Nieznane rozszerzenie pliku: {ext}",
        "sent_obj": "[green]Wysłano {name} ({size} B).[/green]",
        "sent_basic": "[green]Wysłano program BASIC {name} ({size} B).[/green]",
        "wait_basic": "[bold]Oczekiwanie na program BASIC na {port}...[/bold]",
        "no_prog": "Nie odebrano żadnego programu.",
        "saved_prog": "[green]Zapisano program {name} do {output}.[/green]",
        "sent_data": "[green]Wysłano {kind} {name} ({size} B).[/green]",
        "bad_data_fmt": "[bold red]Obsługiwane formaty wyjściowe to .csv lub .json.[/bold red]",
        "wait_data": "[bold]Oczekiwanie na dane liczbowe na {port}...[/bold]",
        "no_data": "Nie odebrano żadnych danych.",
        "saved_data": "[green]Zapisano {name} do {output}.[/green]",
        "flashing_task": "Wgrywanie Add-In...",
        "flashed_ok": "[green]Pomyślnie wgrano {sectors} sektorów ({name}).[/green]",
        "drives_title": "Dyski Flash Add-In (L:-Q:)",
        "col_drive": "Dysk",
        "col_segment": "Segment",
        "col_status": "Status",
        "col_name": "Nazwa",
        "reading_drive": "Odczyt dysku {letter}:...",
        "saved_drive": "[green]Zapisano {size} B z dysku {letter}: do {output}.[/green]",
        "writing_drive": "Zapis {fmt} na {letter}:...",
        "wrote_drive": "[green]Wgrano {sectors} sektorów ({fmt} -> {exe}) na dysk {letter}:.[/green]",
        "confirm_erase": "Czy na pewno wyczyścić dysk Flash {letter}:?",
        "erased_drive": "[green]Wyczyszczono dysk {letter}: (metoda: {method}).[/green]",
        "reading_inf1": "Odczyt INF1...",
        "saved_inf1": "[green]Zapisano kopię INF1 ({size} B) do {output}.[/green]",
        "packed_ok": "[green]Spakowano {in_name} ({in_size} B) -> {output} ({out_size} B).[/green]",
        "hdr_table_title": "Test nagłówków zapisu Flash (dry-run)",
        "col_hdr": "Nagłówek",
        "col_reply": "Odpowiedź",
        "moved_drive": "[green]Przeniesiono dysk {src}: -> {dst}:.[/green]",
        "no_pyqt6": "[bold red]Brak zainstalowanego pakietu PyQt6.[/bold red] Uruchom: [cyan]uv sync --extra all[/cyan]",
    },
}


def _detect_initial_lang() -> str:
    argv = sys.argv[1:]
    for idx, arg in enumerate(argv):
        if arg in ("--lang", "-l") and idx + 1 < len(argv):
            val = argv[idx + 1].lower()
            if val in ("en", "pl"):
                return val
        elif arg.startswith("--lang="):
            val = arg.split("=", 1)[1].lower()
            if val in ("en", "pl"):
                return val
    env_lang = os.environ.get("AFX20_LANG", "en").lower()
    return env_lang if env_lang in ("en", "pl") else "en"


_CLI_LANG: str = _detect_initial_lang()


def _c(key: str, **kwargs: Any) -> str:
    table = _CLI_TEXTS.get(_CLI_LANG, _CLI_TEXTS["en"])
    tmpl = table.get(key) or _CLI_TEXTS["en"].get(key) or key
    return tmpl.format(**kwargs) if kwargs else tmpl


app = typer.Typer(
    name="afx20",
    help=_c("app_help"),
    no_args_is_help=True,
)
console = Console()


@app.callback()
def _main_callback(
    lang: Literal["en", "pl"] = typer.Option(
        _CLI_LANG,
        "--lang",
        "-l",
        envvar="AFX20_LANG",
        help=_c("opt_lang"),
    ),
) -> None:
    """Configure global CLI options."""
    global _CLI_LANG
    _CLI_LANG = lang


@app.command(help=_c("cmd_version"))
def version() -> None:
    console.print(f"afx20 {__version__}")


@app.command(help=_c("cmd_ports"))
def ports() -> None:
    detected = SerialTransport.list_ports()
    if not detected:
        console.print(_c("no_ports"))
        return

    table = Table(title=_c("ports_title"))
    table.add_column(_c("col_port"), style="bold cyan")
    table.add_column(_c("col_desc"))
    table.add_column(_c("col_hwid"), style="dim")
    table.add_column(_c("col_adapter"), justify="center")

    for p in detected:
        badge = "[bold green]Prolific PL2303[/bold green]" if p.is_prolific else "-"
        table.add_row(p.device, p.description, p.hwid, badge)

    console.print(table)


@app.command(help=_c("cmd_sniff"))
def sniff(
    port: str = typer.Option(..., "--port", "-p", help=_c("opt_port")),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help=_c("opt_baud")),
    timeout: float = typer.Option(0.5, "--timeout", help=_c("opt_timeout")),
    dtr: bool = typer.Option(True, "--dtr/--no-dtr", help=_c("opt_dtr")),
    rts: bool = typer.Option(False, "--rts/--no-rts", help=_c("opt_rts")),
    stopbits: int = typer.Option(2, "--stopbits", help=_c("opt_stopbits")),
    parity: str = typer.Option("N", "--parity", help=_c("opt_parity")),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help=_c("opt_sniff_out")),
) -> None:
    config = SerialConfig(
        port=port,
        baudrate=baudrate,
        timeout=timeout,
        dtr=dtr,
        rts=rts,
        stopbits=stopbits,
        parity=parity,
    )
    log_file = output.open("a", encoding="utf-8") if output else None

    def handle_event(event: SniffEvent) -> None:
        ts = datetime.fromtimestamp(event.timestamp).strftime("%H:%M:%S.%f")[:-3]
        chk_str = ""
        if event.checksum_ok is True:
            chk_str = " [CHK: OK]"
        elif event.checksum_ok is False:
            chk_str = " [CHK: BAD]"

        header_line = f"[{ts}] {event.direction:<4} {event.note}{chk_str}"
        if event.direction == "RX":
            console.print(f"[bold green]{header_line}[/bold green]")
        elif event.direction == "TX":
            console.print(f"[bold cyan]{header_line}[/bold cyan]")
        else:
            console.print(f"[yellow]{header_line}[/yellow]")

        dump = format_hexdump(event.raw_bytes)
        if dump:
            console.print(dump, markup=False)

        if log_file is not None:
            log_file.write(header_line + "\n")
            if dump:
                log_file.write(dump + "\n")
            log_file.flush()

    console.print(_c("sniff_start", port=port, baudrate=baudrate))
    try:
        with SerialTransport(config) as transport:
            transport.sniff(on_event=handle_event)
    except KeyboardInterrupt:
        console.print(_c("sniff_stopped"))
    except CasioError as exc:
        console.print(_c("tx_error", exc=exc))
        raise typer.Exit(code=1) from exc
    finally:
        if log_file is not None:
            log_file.close()


@app.command(help=_c("cmd_backup"))
def backup(
    port: str = typer.Option(..., "--port", "-p", help=_c("opt_port")),
    output: Path = typer.Option(..., "--output", "-o", help=_c("opt_backup_out")),
    fmt: Optional[Literal["cat", "fxi"]] = typer.Option(None, "--format", "-f", help=_c("opt_backup_fmt")),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help=_c("opt_baud")),
) -> None:
    chosen = fmt or output.suffix.lstrip(".").lower()
    if chosen not in ("cat", "fxi"):
        console.print(_c("bad_backup_fmt"))
        raise typer.Exit(code=1)

    console.print(_c("wait_backup", port=port))
    try:
        with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
            received = tr.receive_cas100_objects()
        if not received:
            raise FormatError(_c("no_obj"))
        objs = [CasioObject(header=h, payload=p) for h, p in received]
        if chosen == "cat":
            write_cat(objs, output)
        else:
            write_fxi(objs, output)
        summary = ", ".join(f"{o.header.name!r} ({o.header.data_size} B)" for o in objs)
        console.print(_c("saved_summary", summary=summary, output=output))
    except CasioError as exc:
        console.print(_c("error_prefix", exc=exc))
        raise typer.Exit(code=1) from exc


@app.command(help=_c("cmd_restore"))
def restore(
    port: str = typer.Option(..., "--port", "-p", help=_c("opt_port")),
    input_path: Path = typer.Option(..., "--input", "-i", help=_c("opt_restore_in")),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help=_c("opt_baud")),
) -> None:
    if not input_path.exists():
        console.print(_c("file_missing", path=input_path))
        raise typer.Exit(code=1)

    ext = input_path.suffix.lstrip(".").lower()
    try:
        if ext == "cat":
            objects = read_cat(input_path)
        elif ext == "fxi":
            objects = read_fxi(input_path)
        else:
            raise FormatError(_c("unknown_ext", ext=input_path.suffix))

        with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
            if objects and isinstance(objects[0].header, Cas100Header):
                tr.send_cas100_objects([(o.header, o.payload) for o in objects])
            else:
                for obj in objects:
                    tr.send_object(obj.header, obj.payload)
        for obj in objects:
            console.print(_c("sent_obj", name=repr(obj.header.name), size=obj.header.data_size))
    except CasioError as exc:
        console.print(_c("error_prefix", exc=exc))
        raise typer.Exit(code=1) from exc


@app.command("send-basic", help=_c("cmd_send_basic"))
def send_basic(
    port: str = typer.Option(..., "--port", "-p", help=_c("opt_port")),
    input_path: Path = typer.Option(..., "--input", "-i", help=_c("opt_basic_in")),
    name: Optional[str] = typer.Option(None, "--name", "-n", help=_c("opt_basic_name")),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help=_c("opt_baud")),
) -> None:
    if not input_path.exists():
        console.print(_c("file_missing", path=input_path))
        raise typer.Exit(code=1)

    prog_name = (name or input_path.stem)[:8].upper()
    try:
        source = input_path.read_text(encoding="utf-8")
        tokenized = tokenize_basic(source, append_eof=True, eof_byte=CAS100_BASIC_EOF)
        payload = CAS100_PROGRAM_PREFIX + tokenized
        hdr = Cas100Header(data_size=len(payload), item_type=0x01, name=prog_name)
        with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
            tr.send_cas100_objects([(hdr, payload)])
        console.print(_c("sent_basic", name=repr(prog_name), size=len(payload)))
    except CasioError as exc:
        console.print(_c("error_prefix", exc=exc))
        raise typer.Exit(code=1) from exc


@app.command("recv-basic", help=_c("cmd_recv_basic"))
def recv_basic(
    port: str = typer.Option(..., "--port", "-p", help=_c("opt_port")),
    output: Path = typer.Option(..., "--output", "-o", help=_c("opt_basic_out")),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help=_c("opt_baud")),
) -> None:
    console.print(_c("wait_basic", port=port))
    try:
        with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
            objects = tr.receive_cas100_objects()
        if not objects:
            raise FormatError(_c("no_prog"))
        header, payload = objects[0]
        if output.suffix.lower() == ".txt":
            raw_code = payload[len(CAS100_PROGRAM_PREFIX) :] if len(payload) >= len(CAS100_PROGRAM_PREFIX) else payload
            output.write_text(detokenize_basic(raw_code), encoding="utf-8")
        else:
            write_cat([CasioObject(header=header, payload=payload)], output)
        console.print(_c("saved_prog", name=repr(header.name), output=output))
    except CasioError as exc:
        console.print(_c("error_prefix", exc=exc))
        raise typer.Exit(code=1) from exc


@app.command("send-data", help=_c("cmd_send_data"))
def send_data(
    port: str = typer.Option(..., "--port", "-p", help=_c("opt_port")),
    input_path: Path = typer.Option(..., "--input", "-i", help=_c("opt_data_in")),
    kind: Literal["list", "matrix", "var"] = typer.Option(..., "--kind", "-k", help=_c("opt_data_kind")),
    name: Optional[str] = typer.Option(None, "--name", "-n", help=_c("opt_data_name")),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help=_c("opt_baud")),
) -> None:
    if not input_path.exists():
        console.print(_c("file_missing", path=input_path))
        raise typer.Exit(code=1)

    try:
        ext = input_path.suffix.lower()
        if kind == "list":
            values = read_json_data(input_path)["data"] if ext == ".json" else read_csv_list(input_path)
            payload = encode_cas100_list(values)
            obj_name = normalize_cas100_data_name("list", name or "1LIST1")
            hdr = Cas100Header(data_size=len(payload), item_type=0x05, name=obj_name)
        elif kind == "matrix":
            rows = read_json_data(input_path)["data"] if ext == ".json" else read_csv_matrix(input_path)
            payload = encode_cas100_matrix(rows)
            obj_name = normalize_cas100_data_name("matrix", name or "MAT_A")
            hdr = Cas100Header(data_size=len(payload), item_type=0x06, name=obj_name)
        else:
            val = read_json_data(input_path)["data"] if ext == ".json" else read_csv_list(input_path)[0]
            payload = encode_cas100_list([val])
            obj_name = normalize_cas100_data_name("list", name or "1LIST1")
            hdr = Cas100Header(data_size=len(payload), item_type=0x05, name=obj_name)

        with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
            tr.send_cas100_objects([(hdr, payload)])
        console.print(_c("sent_data", kind=kind, name=repr(obj_name), size=len(payload)))
    except CasioError as exc:
        console.print(_c("error_prefix", exc=exc))
        raise typer.Exit(code=1) from exc


@app.command("recv-data", help=_c("cmd_recv_data"))
def recv_data(
    port: str = typer.Option(..., "--port", "-p", help=_c("opt_port")),
    output: Path = typer.Option(..., "--output", "-o", help=_c("opt_data_out")),
    fmt: Optional[Literal["csv", "json"]] = typer.Option(None, "--format", "-f", help=_c("opt_data_fmt")),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help=_c("opt_baud")),
) -> None:
    chosen = fmt or output.suffix.lstrip(".").lower()
    if chosen not in ("csv", "json"):
        console.print(_c("bad_data_fmt"))
        raise typer.Exit(code=1)

    console.print(_c("wait_data", port=port))
    try:
        with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
            objects = tr.receive_cas100_objects()
        if not objects:
            raise FormatError(_c("no_data"))
        header, payload = objects[0]

        if header.item_type == 0x06:
            matrix = decode_cas100_matrix(payload)
            if chosen == "csv":
                write_csv_matrix(matrix, output)
            else:
                write_json_data(
                    {"kind": "matrix", "name": header.name, "data": [[str(x) for x in row] for row in matrix]},
                    output,
                )
        else:
            values = decode_cas100_list(payload)
            if chosen == "csv":
                write_csv_list(values, output)
            else:
                write_json_data(
                    {"kind": "list", "name": header.name, "data": [str(x) for x in values]},
                    output,
                )

        console.print(_c("saved_data", name=repr(header.name), output=output))
    except CasioError as exc:
        console.print(_c("error_prefix", exc=exc))
        raise typer.Exit(code=1) from exc


@app.command("flash-addin", help=_c("cmd_flash_addin"))
def flash_addin(
    port: str = typer.Option(..., "--port", "-p", help=_c("opt_port")),
    input_path: Path = typer.Option(..., "--input", "-i", help=_c("opt_addin_in")),
    drive: str = typer.Option("L", "--drive", "-d", help=_c("opt_drive_target")),
    protocol: Literal["cas100", "legacy"] = typer.Option("cas100", "--protocol", help=_c("opt_protocol")),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help=_c("opt_baud_flash")),
) -> None:
    if not input_path.exists():
        console.print(_c("file_missing", path=input_path))
        raise typer.Exit(code=1)

    try:
        raw = input_path.read_bytes()
        sectors = chunk_flash_image(raw)
        with Progress() as progress:
            task = progress.add_task(_c("flashing_task"), total=len(sectors))
            with SerialTransport(SerialConfig(port=port, baudrate=baudrate, timeout=15.0)) as tr:
                cb = lambda cur, tot, desc: progress.update(
                    task,
                    total=max(1, tot),
                    completed=cur,
                    description=translate_backend_msg(_CLI_LANG, desc),
                )
                if protocol == "legacy":
                    tr.flash_addin(sectors, on_progress=cb)
                else:
                    FlashManager(tr).write_drive(drive, raw, on_progress=cb)
        console.print(_c("flashed_ok", sectors=len(sectors), name=input_path.name))
    except CasioError as exc:
        console.print(_c("error_prefix", exc=exc))
        raise typer.Exit(code=1) from exc


@app.command("flash-info", help=_c("cmd_flash_info"))
def flash_info(
    port: str = typer.Option(..., "--port", "-p", help=_c("opt_port")),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help=_c("opt_baud")),
) -> None:
    try:
        with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
            info = FlashManager(tr).probe()
        console.print(
            f"[bold cyan]Model:[/bold cyan] {info.model.model_id}  "
            f"[bold cyan]ROM:[/bold cyan] {info.model.rom_version}  "
            f"[bold cyan]UART:[/bold cyan] {info.model.baudrate} {info.model.parity}"
        )
        table = Table(title=_c("drives_title"))
        table.add_column(_c("col_drive"), style="bold cyan")
        table.add_column(_c("col_segment"))
        table.add_column(_c("col_status"))
        table.add_column(_c("col_name"))
        for slot in info.slots:
            table.add_row(
                f"{slot.letter}:",
                slot.segment,
                tr_drive_status(_CLI_LANG, slot.status),
                tr_drive_name(_CLI_LANG, slot.name or "-"),
            )
        console.print(table)
    except CasioError as exc:
        console.print(_c("error_prefix", exc=exc))
        raise typer.Exit(code=1) from exc


@app.command("flash-read", help=_c("cmd_flash_read"))
def flash_read(
    port: str = typer.Option(..., "--port", "-p", help=_c("opt_port")),
    drive: str = typer.Option("L", "--drive", "-d", help=_c("opt_drive_src")),
    output: Path = typer.Option(..., "--output", "-o", help=_c("opt_bin_out")),
    use_req2: bool = typer.Option(False, "--use-req2", help=_c("opt_req2")),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help=_c("opt_baud")),
) -> None:
    try:
        letter = normalize_drive_letter(drive)
        with Progress() as progress:
            task = progress.add_task(_c("reading_drive", letter=letter), total=128)
            with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
                data = FlashManager(tr).read_drive(
                    letter,
                    size=FLASH_DRIVE_SIZE,
                    use_req2=use_req2,
                    on_progress=lambda cur, tot, desc: progress.update(
                        task,
                        total=max(1, tot),
                        completed=cur,
                        description=translate_backend_msg(_CLI_LANG, desc),
                    ),
                )
        output.write_bytes(data)
        console.print(_c("saved_drive", size=len(data), letter=letter, output=output))
    except CasioError as exc:
        console.print(_c("error_prefix", exc=exc))
        raise typer.Exit(code=1) from exc


@app.command("flash-write", help=_c("cmd_flash_write"))
def flash_write(
    port: str = typer.Option(..., "--port", "-p", help=_c("opt_port")),
    drive: str = typer.Option("L", "--drive", "-d", help=_c("opt_drive_target")),
    input_path: Path = typer.Option(..., "--input", "-i", help=_c("opt_addin_in")),
    frame_byte: Literal["3A", "3E"] = typer.Option("3A", "--frame-byte", help=_c("opt_frame_byte")),
    pad_drive: bool = typer.Option(False, "--pad-drive", help=_c("opt_pad_drive")),
    update_menu: bool = typer.Option(False, "--update-menu", help=_c("opt_update_menu")),
    exe_name: Optional[str] = typer.Option(None, "--exe-name", help=_c("opt_exe_name")),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help=_c("opt_baud")),
) -> None:
    if not input_path.exists():
        console.print(_c("file_missing", path=input_path))
        raise typer.Exit(code=1)

    try:
        raw = input_path.read_bytes()
        prepared = prepare_addin_payload(raw, input_path.name)
        info = inspect_addin_file(prepared.disk_image, input_path.name)
        letter = normalize_drive_letter(drive)
        fstart = SEGMENT_FRAME_START if frame_byte == "3E" else FRAME_START
        resolved_exe = exe_name or prepared.exe_name
        with Progress() as progress:
            task = progress.add_task(
                _c("writing_drive", fmt=prepared.format_kind, letter=letter),
                total=info.sector_count,
            )
            with SerialTransport(SerialConfig(port=port, baudrate=baudrate, timeout=15.0)) as tr:
                sent_sectors = FlashManager(tr).write_drive(
                    letter,
                    prepared.disk_image,
                    frame_start=fstart,
                    pad_to_drive=pad_drive,
                    update_menu=update_menu,
                    exe_name=resolved_exe,
                    version=prepared.version,
                    icon_bmp_76=prepared.icon_bmp_76,
                    on_progress=lambda cur, tot, desc: progress.update(
                        task,
                        total=max(1, tot),
                        completed=cur,
                        description=translate_backend_msg(_CLI_LANG, desc),
                    ),
                )
        console.print(
            _c(
                "wrote_drive",
                sectors=sent_sectors,
                fmt=prepared.format_kind,
                exe=resolved_exe,
                letter=letter,
            )
        )
    except CasioError as exc:
        console.print(_c("error_prefix", exc=exc))
        raise typer.Exit(code=1) from exc


@app.command("flash-erase", help=_c("cmd_flash_erase"))
def flash_erase(
    port: str = typer.Option(..., "--port", "-p", help=_c("opt_port")),
    drive: str = typer.Option(..., "--drive", "-d", help=_c("opt_drive_erase")),
    method: Literal["fcl1", "fill_ff"] = typer.Option("fill_ff", "--method", help=_c("opt_erase_method")),
    update_menu: bool = typer.Option(False, "--update-menu", help=_c("opt_erase_menu")),
    yes: bool = typer.Option(False, "--yes", "-y", help=_c("opt_yes")),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help=_c("opt_baud")),
) -> None:
    try:
        letter = normalize_drive_letter(drive)
        if not yes:
            typer.confirm(_c("confirm_erase", letter=letter), abort=True)
        with SerialTransport(SerialConfig(port=port, baudrate=baudrate, timeout=15.0)) as tr:
            FlashManager(tr).erase_drive(letter, method=method, update_menu=update_menu)
        console.print(_c("erased_drive", letter=letter, method=method))
    except CasioError as exc:
        console.print(_c("error_prefix", exc=exc))
        raise typer.Exit(code=1) from exc


@app.command("flash-dump-inf1", help=_c("cmd_flash_dump_inf1"))
def flash_dump_inf1(
    port: str = typer.Option(..., "--port", "-p", help=_c("opt_port")),
    output: Path = typer.Option(..., "--output", "-o", help=_c("opt_inf1_out")),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help=_c("opt_baud")),
) -> None:
    try:
        with Progress() as progress:
            task = progress.add_task(_c("reading_inf1"), total=FLASH_DRIVE_SIZE)
            with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
                data = FlashManager(tr).read_inf1(
                    on_progress=lambda cur, tot, desc: progress.update(
                        task,
                        total=max(1, tot),
                        completed=cur,
                        description=translate_backend_msg(_CLI_LANG, desc),
                    ),
                )
        output.write_bytes(data)
        console.print(_c("saved_inf1", size=len(data), output=output))
    except CasioError as exc:
        console.print(_c("error_prefix", exc=exc))
        raise typer.Exit(code=1) from exc


@app.command("flash-pack", help=_c("cmd_flash_pack"))
def flash_pack(
    input_path: Path = typer.Option(..., "--input", "-i", help=_c("opt_pack_in")),
    output: Path = typer.Option(..., "--output", "-o", help=_c("opt_pack_out")),
    name: Optional[str] = typer.Option(None, "--name", "-n", help=_c("opt_pack_name")),
) -> None:
    if not input_path.exists():
        console.print(_c("file_missing", path=input_path))
        raise typer.Exit(code=1)
    try:
        exe_bytes = input_path.read_bytes()
        img = build_dlrdisk_image(exe_bytes, exe_name=name or input_path.name)
        output.write_bytes(img)
        console.print(
            _c(
                "packed_ok",
                in_name=input_path.name,
                in_size=len(exe_bytes),
                output=output,
                out_size=len(img),
            )
        )
    except CasioError as exc:
        console.print(_c("error_prefix", exc=exc))
        raise typer.Exit(code=1) from exc


@app.command("flash-test-write-hdr", help=_c("cmd_flash_test_hdr"))
def flash_test_write_hdr(
    port: str = typer.Option(..., "--port", "-p", help=_c("opt_port")),
    start: int = typer.Option(0, "--start", "-s", help=_c("opt_hdr_start")),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help=_c("opt_baud")),
) -> None:
    try:
        with SerialTransport(SerialConfig(port=port, baudrate=baudrate, timeout=15.0)) as tr:
            results = FlashManager(tr).probe_write_headers(start_index=start)
        table = Table(title=_c("hdr_table_title"))
        table.add_column(_c("col_hdr"))
        table.add_column(_c("col_reply"), justify="center")
        for label, code in results:
            if code is None:
                rep = "[yellow]TIMEOUT[/yellow]"
            elif code == 0x06:
                rep = "[bold green]0x06 ACK[/bold green]"
            else:
                rep = f"[red]0x{code:02X}[/red]"
            table.add_row(label, rep)
        console.print(table)
    except CasioError as exc:
        console.print(_c("error_prefix", exc=exc))
        raise typer.Exit(code=1) from exc


@app.command("flash-move", help=_c("cmd_flash_move"))
def flash_move(
    port: str = typer.Option(..., "--port", "-p", help=_c("opt_port")),
    src: str = typer.Option(..., "--src", help=_c("opt_move_src")),
    dst: str = typer.Option(..., "--dst", help=_c("opt_move_dst")),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help=_c("opt_baud")),
) -> None:
    try:
        src_l = normalize_drive_letter(src)
        dst_l = normalize_drive_letter(dst)
        with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
            FlashManager(tr).move_drive(src_l, dst_l)
        console.print(_c("moved_drive", src=src_l, dst=dst_l))
    except CasioError as exc:
        console.print(_c("error_prefix", exc=exc))
        raise typer.Exit(code=1) from exc


@app.command(help=_c("cmd_gui"))
def gui() -> None:
    try:
        from afx20.gui.app import main as gui_main
    except ImportError as exc:
        console.print(_c("no_pyqt6"))
        raise typer.Exit(code=1) from exc
    gui_main()
