"""Vector QPainter icon generators for afx20 (app, tabs, context menu) and Windows .ico export."""

from __future__ import annotations

import struct
from pathlib import Path

from PyQt6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap


def _render_app_pixmap(size: int) -> QPixmap:
    """Render the Casio Algebra FX 2.0 transmitter icon at the requested pixel size."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    s = size / 64.0
    p.scale(s, s)

    # Outer dark badge with Casio blue accent border
    p.setPen(QPen(QColor("#3574f0"), 2.4))
    p.setBrush(QColor("#1b202b"))
    p.drawRoundedRect(QRectF(4, 4, 56, 56), 12, 12)

    # Calculator body silhouette
    p.setPen(QPen(QColor("#4c566a"), 1.4))
    p.setBrush(QColor("#252a36"))
    p.drawRoundedRect(QRectF(14, 9, 36, 46), 5, 5)

    # Retro Casio green LCD screen
    p.setPen(QPen(QColor("#141820"), 1.2))
    p.setBrush(QColor("#8fb896"))
    p.drawRoundedRect(QRectF(18, 13, 28, 17), 2.5, 2.5)

    # Graph curve inside LCD
    p.setPen(QPen(QColor("#1a3322"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    path = QPainterPath(QPointF(20, 26))
    path.cubicTo(QPointF(25, 16), QPointF(33, 28), QPointF(44, 16))
    p.drawPath(path)

    # Keypad grid (3 rows x 4 cols, bottom-right EXE key highlighted in blue)
    p.setPen(Qt.PenStyle.NoPen)
    for row in range(3):
        for col in range(4):
            kx = 19 + col * 6.8
            ky = 34 + row * 6.0
            is_exe = row == 2 and col == 3
            p.setBrush(QColor("#3574f0") if is_exe else QColor("#434c5e"))
            p.drawRoundedRect(QRectF(kx, ky, 5.2, 4.2), 1.0, 1.0)

    # Link-transfer arrow badge (bottom-right)
    p.setPen(QPen(QColor("#1b202b"), 2.0))
    p.setBrush(QColor("#3574f0"))
    p.drawEllipse(QRectF(40, 40, 18, 18))

    p.setPen(QPen(QColor("#ffffff"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawLine(QPointF(44.5, 49.0), QPointF(53.5, 49.0))
    p.drawLine(QPointF(50.0, 45.5), QPointF(53.5, 49.0))
    p.drawLine(QPointF(50.0, 52.5), QPointF(53.5, 49.0))

    p.end()
    return pm


def app_icon() -> QIcon:
    """Return multi-resolution application QIcon."""
    icon = QIcon()
    for sz in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(_render_app_pixmap(sz))
    return icon


def tab_icon(kind: str) -> QIcon:
    """Return a crisp 20x20 vector QIcon for main QTabWidget tabs."""
    size = 20
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(size / 24.0, size / 24.0)

    if kind == "transfer":
        pen = QPen(QColor("#8ab4f8"), 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawLine(QPointF(4, 8), QPointF(19, 8))
        p.drawLine(QPointF(15, 4), QPointF(19, 8))
        p.drawLine(QPointF(15, 12), QPointF(19, 8))
        p.drawLine(QPointF(20, 16), QPointF(5, 16))
        p.drawLine(QPointF(9, 12), QPointF(5, 16))
        p.drawLine(QPointF(9, 20), QPointF(5, 16))
    elif kind == "basic":
        pen = QPen(QColor("#cf8e6d"), 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawLine(QPointF(8, 6), QPointF(3, 12))
        p.drawLine(QPointF(3, 12), QPointF(8, 18))
        p.drawLine(QPointF(16, 6), QPointF(21, 12))
        p.drawLine(QPointF(21, 12), QPointF(16, 18))
        p.drawLine(QPointF(13.5, 5), QPointF(10.5, 19))
    elif kind == "data":
        pen = QPen(QColor("#6aab73"), 1.8)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(3.5, 3.5, 17, 17), 2, 2)
        p.drawLine(QPointF(9.2, 3.5), QPointF(9.2, 20.5))
        p.drawLine(QPointF(14.8, 3.5), QPointF(14.8, 20.5))
        p.drawLine(QPointF(3.5, 9.2), QPointF(20.5, 9.2))
        p.drawLine(QPointF(3.5, 14.8), QPointF(20.5, 14.8))
    elif kind == "flash":
        p.setPen(QPen(QColor("#e5c07b"), 1.8))
        p.setBrush(QColor("#2c313c"))
        p.drawRoundedRect(QRectF(6, 6, 12, 12), 2, 2)
        for off in (9, 12, 15):
            p.drawLine(QPointF(off, 2.5), QPointF(off, 6))
            p.drawLine(QPointF(off, 18), QPointF(off, 21.5))
            p.drawLine(QPointF(2.5, off), QPointF(6, off))
            p.drawLine(QPointF(18, off), QPointF(21.5, off))
    elif kind == "sniff":
        pen = QPen(QColor("#56b6c2"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        path = QPainterPath(QPointF(2.5, 12))
        path.lineTo(QPointF(6.5, 12))
        path.lineTo(QPointF(9, 5))
        path.lineTo(QPointF(12.5, 19))
        path.lineTo(QPointF(15.5, 8))
        path.lineTo(QPointF(18, 12))
        path.lineTo(QPointF(21.5, 12))
        p.drawPath(path)

    p.end()
    return QIcon(pm)


def action_icon(kind: str) -> QIcon:
    """Return a crisp 16x16 vector QIcon for Flash context-menu actions."""
    size = 16
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(size / 24.0, size / 24.0)

    if kind == "install":
        p.setPen(QPen(QColor("#8ab4f8"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(QPointF(12, 16), QPointF(12, 4))
        p.drawLine(QPointF(7, 9), QPointF(12, 4))
        p.drawLine(QPointF(17, 9), QPointF(12, 4))
        p.drawLine(QPointF(4, 20), QPointF(20, 20))
    elif kind == "dump":
        p.setPen(QPen(QColor("#6aab73"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(QPointF(12, 4), QPointF(12, 16))
        p.drawLine(QPointF(7, 11), QPointF(12, 16))
        p.drawLine(QPointF(17, 11), QPointF(12, 16))
        p.drawLine(QPointF(4, 20), QPointF(20, 20))
    elif kind == "move":
        p.setPen(QPen(QColor("#e5c07b"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(QPointF(4, 12), QPointF(19, 12))
        p.drawLine(QPointF(13, 6), QPointF(19, 12))
        p.drawLine(QPointF(13, 18), QPointF(19, 12))
    elif kind == "erase":
        p.setPen(QPen(QColor("#e06c75"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(QPointF(4, 6), QPointF(20, 6))
        p.drawLine(QPointF(9, 6), QPointF(9, 3.5))
        p.drawLine(QPointF(15, 6), QPointF(15, 3.5))
        p.drawLine(QPointF(9, 3.5), QPointF(15, 3.5))
        p.drawRoundedRect(QRectF(6.5, 6, 11, 14.5), 1.5, 1.5)
        p.drawLine(QPointF(10, 10), QPointF(10, 17))
        p.drawLine(QPointF(14, 10), QPointF(14, 17))

    p.end()
    return QIcon(pm)


def export_app_ico(path: Path) -> None:
    """Export multi-resolution Windows .ico file (16, 32, 48, 256 px PNG-encoded)."""
    sizes = (16, 32, 48, 256)
    png_blobs: list[tuple[int, bytes]] = []
    for sz in sizes:
        img: QImage = _render_app_pixmap(sz).toImage()
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not img.save(buf, "PNG"):
            raise RuntimeError(f"Failed to encode PNG icon for size {sz}")
        png_blobs.append((sz, bytes(buf.data())))

    path.parent.mkdir(parents=True, exist_ok=True)
    header = struct.pack("<HHH", 0, 1, len(png_blobs))
    offset = 6 + 16 * len(png_blobs)
    entries = bytearray()
    payload = bytearray()
    for sz, blob in png_blobs:
        dim = 0 if sz >= 256 else sz
        entries.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset))
        payload.extend(blob)
        offset += len(blob)

    path.write_bytes(header + bytes(entries) + bytes(payload))
