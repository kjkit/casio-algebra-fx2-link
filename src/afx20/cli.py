"""Typer CLI for afx20 (Casio Algebra FX 2.0 / 2.0 PLUS)."""

from __future__ import annotations

import struct
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional

import typer
from rich.console import Console
from rich.progress import Progress
from rich.table import Table

from afx20 import __version__
from afx20.bcd import (
    decode_bcd,
    decode_cas100_list,
    decode_cas100_matrix,
    encode_bcd,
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

app = typer.Typer(
    name="afx20",
    help="Universal CLI for Casio Algebra FX 2.0 / 2.0 PLUS via SB-87 / RS-232.",
    no_args_is_help=True,
)
console = Console()


@app.command()
def version() -> None:
    """Show afx20 version."""
    console.print(f"afx20 {__version__}")


@app.command()
def ports() -> None:
    """List available Windows COM ports and highlight Prolific USB-RS232 adapters."""
    detected = SerialTransport.list_ports()
    if not detected:
        console.print("[yellow]Nie wykryto żadnych portów szeregowych COM.[/yellow]")
        return

    table = Table(title="Dostępne porty szeregowe (COM)")
    table.add_column("Port", style="bold cyan")
    table.add_column("Opis")
    table.add_column("HWID", style="dim")
    table.add_column("Adapter SB-87", justify="center")

    for p in detected:
        badge = "[bold green]Prolific PL2303[/bold green]" if p.is_prolific else "-"
        table.add_row(p.device, p.description, p.hwid, badge)

    console.print(table)


@app.command()
def sniff(
    port: str = typer.Option(..., "--port", "-p", help="Port COM (np. COM5)."),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help="Prędkość UART (bps)."),
    timeout: float = typer.Option(0.5, "--timeout", help="Timeout odczytu w sekundach."),
    dtr: bool = typer.Option(True, "--dtr/--no-dtr", help="Stan linii DTR (zasilanie SB-87)."),
    rts: bool = typer.Option(False, "--rts/--no-rts", help="Stan linii RTS (zasilanie SB-87)."),
    stopbits: int = typer.Option(2, "--stopbits", help="Bity stopu: 1 lub 2."),
    parity: str = typer.Option("N", "--parity", help="Parzystość: N, E lub O."),
    output: Optional[Path] = typer.Option(
        None, "--output", "-o", help="Opcjonalny plik zapisu logu hexdump."
    ),
) -> None:
    """Listen on COM port, respond to Casio SYN/frames, and print live hexdump."""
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

    console.print(
        f"[bold]Uruchamiam sniffer na {port} ({baudrate} bps)...[/bold] "
        "Naciśnij [cyan]Ctrl+C[/cyan], aby zakończyć."
    )
    try:
        with SerialTransport(config) as transport:
            transport.sniff(on_event=handle_event)
    except KeyboardInterrupt:
        console.print("\n[yellow]Sniffer zatrzymany przez użytkownika.[/yellow]")
    except CasioError as exc:
        console.print(f"[bold red]Błąd transmisji:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc
    finally:
        if log_file is not None:
            log_file.close()


@app.command()
def backup(
    port: str = typer.Option(..., "--port", "-p", help="Port COM (np. COM5)."),
    output: Path = typer.Option(..., "--output", "-o", help="Plik docelowy (.cat lub .fxi)."),
    fmt: Optional[Literal["cat", "fxi"]] = typer.Option(
        None, "--format", "-f", help="Format pliku (domyślnie z rozszerzenia)."
    ),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help="Prędkość UART (bps)."),
) -> None:
    """Receive object from calculator (LINK -> TRAN) and save as .cat or .fxi."""
    chosen = fmt or output.suffix.lstrip(".").lower()
    if chosen not in ("cat", "fxi"):
        console.print("[bold red]Obsługiwane formaty backupu to wyłącznie .cat lub .fxi.[/bold red]")
        raise typer.Exit(code=1)

    console.print(f"[bold]Oczekiwanie na transmisję z kalkulatora na {port}...[/bold]")
    try:
        with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
            received = tr.receive_cas100_objects()
        if not received:
            raise FormatError("Nie odebrano żadnego obiektu.")
        objs = [CasioObject(header=h, payload=p) for h, p in received]
        if chosen == "cat":
            write_cat(objs, output)
        else:
            write_fxi(objs, output)
        summary = ", ".join(f"{o.header.name!r} ({o.header.data_size} B)" for o in objs)
        console.print(f"[green]Zapisano {summary} do {output}.[/green]")
    except CasioError as exc:
        console.print(f"[bold red]Błąd:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command()
def restore(
    port: str = typer.Option(..., "--port", "-p", help="Port COM (np. COM5)."),
    input_path: Path = typer.Option(..., "--input", "-i", help="Plik źródłowy (.cat lub .fxi)."),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help="Prędkość UART (bps)."),
) -> None:
    """Send objects from .cat or .fxi file to calculator (LINK -> RECV)."""
    if not input_path.exists():
        console.print(f"[bold red]Plik nie istnieje:[/bold red] {input_path}")
        raise typer.Exit(code=1)

    ext = input_path.suffix.lstrip(".").lower()
    try:
        if ext == "cat":
            objects = read_cat(input_path)
        elif ext == "fxi":
            objects = read_fxi(input_path)
        else:
            raise FormatError(f"Nieznane rozszerzenie pliku: {input_path.suffix}")

        with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
            if objects and isinstance(objects[0].header, Cas100Header):
                tr.send_cas100_objects([(o.header, o.payload) for o in objects])
            else:
                for obj in objects:
                    tr.send_object(obj.header, obj.payload)
        for obj in objects:
            console.print(f"[green]Wysłano {obj.header.name!r} ({obj.header.data_size} B).[/green]")
    except CasioError as exc:
        console.print(f"[bold red]Błąd:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command("send-basic")
def send_basic(
    port: str = typer.Option(..., "--port", "-p", help="Port COM (np. COM5)."),
    input_path: Path = typer.Option(..., "--input", "-i", help="Plik tekstowy BASIC (.txt)."),
    name: Optional[str] = typer.Option(None, "--name", "-n", help="Nazwa programu (max 8 znaków)."),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help="Prędkość UART (bps)."),
) -> None:
    """Tokenize a .txt file and send it as a Casio BASIC program."""
    if not input_path.exists():
        console.print(f"[bold red]Plik nie istnieje:[/bold red] {input_path}")
        raise typer.Exit(code=1)

    prog_name = (name or input_path.stem)[:8].upper()
    try:
        source = input_path.read_text(encoding="utf-8")
        tokenized = tokenize_basic(source, append_eof=True, eof_byte=CAS100_BASIC_EOF)
        payload = CAS100_PROGRAM_PREFIX + tokenized
        hdr = Cas100Header(data_size=len(payload), item_type=0x01, name=prog_name)
        with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
            tr.send_cas100_objects([(hdr, payload)])
        console.print(f"[green]Wysłano program BASIC {prog_name!r} ({len(payload)} B).[/green]")
    except CasioError as exc:
        console.print(f"[bold red]Błąd:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command("recv-basic")
def recv_basic(
    port: str = typer.Option(..., "--port", "-p", help="Port COM (np. COM5)."),
    output: Path = typer.Option(..., "--output", "-o", help="Plik docelowy (.cat lub .txt, domyślnie .cat)."),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help="Prędkość UART (bps)."),
) -> None:
    """Receive a Casio BASIC program and save as .cat (or detokenized .txt)."""
    console.print(f"[bold]Oczekiwanie na program BASIC na {port}...[/bold]")
    try:
        with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
            objects = tr.receive_cas100_objects()
        if not objects:
            raise FormatError("Nie odebrano żadnego programu.")
        header, payload = objects[0]
        if output.suffix.lower() == ".txt":
            raw_code = payload[len(CAS100_PROGRAM_PREFIX) :] if len(payload) >= len(CAS100_PROGRAM_PREFIX) else payload
            output.write_text(detokenize_basic(raw_code), encoding="utf-8")
        else:
            write_cat([CasioObject(header=header, payload=payload)], output)
        console.print(f"[green]Zapisano program {header.name!r} do {output}.[/green]")
    except CasioError as exc:
        console.print(f"[bold red]Błąd:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command("send-data")
def send_data(
    port: str = typer.Option(..., "--port", "-p", help="Port COM (np. COM5)."),
    input_path: Path = typer.Option(..., "--input", "-i", help="Plik źródłowy (.csv lub .json)."),
    kind: Literal["list", "matrix", "var"] = typer.Option(..., "--kind", "-k", help="Typ danych."),
    name: Optional[str] = typer.Option(None, "--name", "-n", help="Nazwa obiektu (np. List 1, Mat A, A)."),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help="Prędkość UART (bps)."),
) -> None:
    """Encode CSV/JSON numeric data to 10-byte Casio BCD and send to calculator."""
    if not input_path.exists():
        console.print(f"[bold red]Plik nie istnieje:[/bold red] {input_path}")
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
        console.print(f"[green]Wysłano {kind} {obj_name!r} ({len(payload)} B).[/green]")
    except CasioError as exc:
        console.print(f"[bold red]Błąd:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command("recv-data")
def recv_data(
    port: str = typer.Option(..., "--port", "-p", help="Port COM (np. COM5)."),
    output: Path = typer.Option(..., "--output", "-o", help="Plik docelowy (.csv lub .json)."),
    fmt: Optional[Literal["csv", "json"]] = typer.Option(
        None, "--format", "-f", help="Format wyjściowy (domyślnie z rozszerzenia)."
    ),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help="Prędkość UART (bps)."),
) -> None:
    """Receive list or matrix from calculator and save to .csv or .json."""
    chosen = fmt or output.suffix.lstrip(".").lower()
    if chosen not in ("csv", "json"):
        console.print("[bold red]Obsługiwane formaty wyjściowe to .csv lub .json.[/bold red]")
        raise typer.Exit(code=1)

    console.print(f"[bold]Oczekiwanie na dane liczbowe na {port}...[/bold]")
    try:
        with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
            objects = tr.receive_cas100_objects()
        if not objects:
            raise FormatError("Nie odebrano żadnych danych.")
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

        console.print(f"[green]Zapisano {header.name!r} do {output}.[/green]")
    except CasioError as exc:
        console.print(f"[bold red]Błąd:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command("flash-addin")
def flash_addin(
    port: str = typer.Option(..., "--port", "-p", help="Port COM (np. COM5)."),
    input_path: Path = typer.Option(..., "--input", "-i", help="Obraz Add-In (.cfx, .lec, .cdr, .bin, .exe)."),
    drive: str = typer.Option("L", "--drive", "-d", help="Dysk docelowy Flash (L-Q lub FR00-FR05)."),
    protocol: Literal["cas100", "legacy"] = typer.Option(
        "cas100", "--protocol", help="Protokół transmisji: cas100 lub legacy."
    ),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help="Prędkość UART (38400 lub 115200)."),
) -> None:
    """Flash Add-In image to calculator Flash ROM (LINK -> RECV)."""
    if not input_path.exists():
        console.print(f"[bold red]Plik nie istnieje:[/bold red] {input_path}")
        raise typer.Exit(code=1)

    try:
        raw = input_path.read_bytes()
        sectors = chunk_flash_image(raw)
        with Progress() as progress:
            task = progress.add_task("Wgrywanie Add-In...", total=len(sectors))
            with SerialTransport(SerialConfig(port=port, baudrate=baudrate, timeout=15.0)) as tr:
                cb = lambda cur, tot, desc: progress.update(task, total=max(1, tot), completed=cur, description=desc)
                if protocol == "legacy":
                    tr.flash_addin(sectors, on_progress=cb)
                else:
                    FlashManager(tr).write_drive(drive, raw, on_progress=cb)
        console.print(f"[green]Pomyślnie wgrano {len(sectors)} sektorów ({input_path.name}).[/green]")
    except CasioError as exc:
        console.print(f"[bold red]Błąd:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command("flash-info")
def flash_info(
    port: str = typer.Option(..., "--port", "-p", help="Port COM (np. COM5)."),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help="Prędkość UART (bps)."),
) -> None:
    """Probe calculator MDL1 / Flash INF1 info (LINK -> F2 RECV)."""
    try:
        with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
            info = FlashManager(tr).probe()
        console.print(
            f"[bold cyan]Model:[/bold cyan] {info.model.model_id}  "
            f"[bold cyan]ROM:[/bold cyan] {info.model.rom_version}  "
            f"[bold cyan]UART:[/bold cyan] {info.model.baudrate} {info.model.parity}"
        )
        table = Table(title="Dyski Flash Add-In (L:-Q:)")
        table.add_column("Dysk", style="bold cyan")
        table.add_column("Segment")
        table.add_column("Status")
        table.add_column("Nazwa")
        for slot in info.slots:
            table.add_row(f"{slot.letter}:", slot.segment, slot.status, slot.name or "-")
        console.print(table)
    except CasioError as exc:
        console.print(f"[bold red]Błąd:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command("flash-read")
def flash_read(
    port: str = typer.Option(..., "--port", "-p", help="Port COM (np. COM5)."),
    drive: str = typer.Option("L", "--drive", "-d", help="Dysk źródłowy (L-Q lub FR00-FR05)."),
    output: Path = typer.Option(..., "--output", "-o", help="Plik docelowy (.bin)."),
    use_req2: bool = typer.Option(False, "--use-req2", help="Użyj nagłówka REQ2 zamiast REQ1."),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help="Prędkość UART (bps)."),
) -> None:
    """Read a 128 KiB Flash drive (L:-Q:) to a local .bin file."""
    try:
        letter = normalize_drive_letter(drive)
        with Progress() as progress:
            task = progress.add_task(f"Odczyt dysku {letter}:...", total=128)
            with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
                data = FlashManager(tr).read_drive(
                    letter,
                    size=FLASH_DRIVE_SIZE,
                    use_req2=use_req2,
                    on_progress=lambda cur, tot, desc: progress.update(
                        task, total=max(1, tot), completed=cur, description=desc
                    ),
                )
        output.write_bytes(data)
        console.print(f"[green]Zapisano {len(data)} B z dysku {letter}: do {output}.[/green]")
    except CasioError as exc:
        console.print(f"[bold red]Błąd:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command("flash-write")
def flash_write(
    port: str = typer.Option(..., "--port", "-p", help="Port COM (np. COM5)."),
    drive: str = typer.Option("L", "--drive", "-d", help="Dysk docelowy (L-Q lub FR00-FR05)."),
    input_path: Path = typer.Option(..., "--input", "-i", help="Plik Add-In (.cfx, .lec, .cdr, .bin, .exe)."),
    frame_byte: Literal["3A", "3E"] = typer.Option("3A", "--frame-byte", help="Bajt startu sektora: 3A lub 3E."),
    pad_drive: bool = typer.Option(False, "--pad-drive", help="Dopełnij obraz 0xFF do 128 KiB."),
    update_menu: bool = typer.Option(False, "--update-menu", help="Zaktualizuj wpis w Menu Głównym (INF1)."),
    exe_name: Optional[str] = typer.Option(None, "--exe-name", help="Nazwa .EXE w Menu Głównym (domyślnie z nazwy pliku)."),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help="Prędkość UART (bps)."),
) -> None:
    """Write an Add-In image to a Flash drive (L:-Q:) via CAS100 ADN1."""
    if not input_path.exists():
        console.print(f"[bold red]Plik nie istnieje:[/bold red] {input_path}")
        raise typer.Exit(code=1)

    try:
        raw = input_path.read_bytes()
        prepared = prepare_addin_payload(raw, input_path.name)
        info = inspect_addin_file(prepared.disk_image, input_path.name)
        letter = normalize_drive_letter(drive)
        fstart = SEGMENT_FRAME_START if frame_byte == "3E" else FRAME_START
        resolved_exe = exe_name or prepared.exe_name
        with Progress() as progress:
            task = progress.add_task(f"Zapis {prepared.format_kind} na {letter}:...", total=info.sector_count)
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
                        task, total=max(1, tot), completed=cur, description=desc
                    ),
                )
        console.print(f"[green]Wgrano {sent_sectors} sektorów ({prepared.format_kind} -> {resolved_exe}) na dysk {letter}:.[/green]")
    except CasioError as exc:
        console.print(f"[bold red]Błąd:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command("flash-erase")
def flash_erase(
    port: str = typer.Option(..., "--port", "-p", help="Port COM (np. COM5)."),
    drive: str = typer.Option(..., "--drive", "-d", help="Dysk do wyczyszczenia (L-Q lub FR00-FR05)."),
    method: Literal["fcl1", "fill_ff"] = typer.Option("fill_ff", "--method", help="Metoda: fill_ff (bezpieczne ADN1) lub fcl1 (UWAGA: czyści Storage!)."),
    update_menu: bool = typer.Option(False, "--update-menu", help="Usuń wpis z Menu Głównego (INF1)."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Pomiń pytanie o potwierdzenie."),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help="Prędkość UART (bps)."),
) -> None:
    """Erase a single Flash drive (L:-Q:) via FCL1 or 0xFF overwrite."""
    try:
        letter = normalize_drive_letter(drive)
        if not yes:
            typer.confirm(f"Czy na pewno wyczyścić dysk Flash {letter}:?", abort=True)
        with SerialTransport(SerialConfig(port=port, baudrate=baudrate, timeout=15.0)) as tr:
            FlashManager(tr).erase_drive(letter, method=method, update_menu=update_menu)
        console.print(f"[green]Wyczyszczono dysk {letter}: (metoda: {method}).[/green]")
    except CasioError as exc:
        console.print(f"[bold red]Błąd:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command("flash-dump-inf1")
def flash_dump_inf1(
    port: str = typer.Option(..., "--port", "-p", help="Port COM (np. COM5)."),
    output: Path = typer.Option(..., "--output", "-o", help="Plik docelowy kopii INF1 (.bin)."),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help="Prędkość UART (bps)."),
) -> None:
    """Dump the 128 KiB INF1 Main Menu registry block to a local .bin file."""
    try:
        with Progress() as progress:
            task = progress.add_task("Odczyt INF1...", total=FLASH_DRIVE_SIZE)
            with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
                data = FlashManager(tr).read_inf1(
                    on_progress=lambda cur, tot, desc: progress.update(
                        task, total=max(1, tot), completed=cur, description=desc
                    ),
                )
        output.write_bytes(data)
        console.print(f"[green]Zapisano kopię INF1 ({len(data)} B) do {output}.[/green]")
    except CasioError as exc:
        console.print(f"[bold red]Błąd:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command("flash-pack")
def flash_pack(
    input_path: Path = typer.Option(..., "--input", "-i", help="Plik 16-bit DOS .EXE."),
    output: Path = typer.Option(..., "--output", "-o", help="Wyjściowy obraz 128 KiB (.bin)."),
    name: Optional[str] = typer.Option(None, "--name", "-n", help="Nazwa pliku 8.3 w obrazie FAT12."),
) -> None:
    """Pack a 16-bit DOS .EXE into a 128 KiB Casio AFX 2.0 DLRDISK (.bin) image."""
    if not input_path.exists():
        console.print(f"[bold red]Plik nie istnieje:[/bold red] {input_path}")
        raise typer.Exit(code=1)
    try:
        exe_bytes = input_path.read_bytes()
        img = build_dlrdisk_image(exe_bytes, exe_name=name or input_path.name)
        output.write_bytes(img)
        console.print(
            f"[green]Spakowano {input_path.name} ({len(exe_bytes)} B) -> {output} ({len(img)} B).[/green]"
        )
    except CasioError as exc:
        console.print(f"[bold red]Błąd:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command("flash-test-write-hdr")
def flash_test_write_hdr(
    port: str = typer.Option(..., "--port", "-p", help="Port COM (np. COM5)."),
    start: int = typer.Option(0, "--start", "-s", help="Indeks startowy kandydata (0..7)."),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help="Prędkość UART (bps)."),
) -> None:
    """Dry-run test of CAS100 write headers (no Flash data written)."""
    try:
        with SerialTransport(SerialConfig(port=port, baudrate=baudrate, timeout=15.0)) as tr:
            results = FlashManager(tr).probe_write_headers(start_index=start)
        table = Table(title="Test nagłówków zapisu Flash (dry-run)")
        table.add_column("Nagłówek")
        table.add_column("Odpowiedź", justify="center")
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
        console.print(f"[bold red]Błąd:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command("flash-move")
def flash_move(
    port: str = typer.Option(..., "--port", "-p", help="Port COM (np. COM5)."),
    src: str = typer.Option(..., "--src", help="Dysk źródłowy (L-Q)."),
    dst: str = typer.Option(..., "--dst", help="Dysk docelowy (L-Q)."),
    baudrate: int = typer.Option(38400, "--baudrate", "-b", help="Prędkość UART (bps)."),
) -> None:
    """Move Flash drive content between slots (L:-Q:) via FMV1."""
    try:
        src_l = normalize_drive_letter(src)
        dst_l = normalize_drive_letter(dst)
        with SerialTransport(SerialConfig(port=port, baudrate=baudrate)) as tr:
            FlashManager(tr).move_drive(src_l, dst_l)
        console.print(f"[green]Przeniesiono dysk {src_l}: -> {dst_l}:.[/green]")
    except CasioError as exc:
        console.print(f"[bold red]Błąd:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command()
def gui() -> None:
    """Launch the PyQt6 graphical user interface."""
    try:
        from afx20.gui.app import main as gui_main
    except ImportError as exc:
        console.print(
            "[bold red]Brak zainstalowanego pakietu PyQt6.[/bold red] "
            "Uruchom: [cyan]uv sync --extra all[/cyan]"
        )
        raise typer.Exit(code=1) from exc
    gui_main()
