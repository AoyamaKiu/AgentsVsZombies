"""Convert 24-bit BI_RGB incident captures without external codecs."""

from pathlib import Path
import struct
import zlib


def _chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))


def bmp_to_png(data: bytes) -> bytes:
    if len(data) < 54 or data[:2] != b"BM":
        raise ValueError("Invalid BMP header")
    offset, header, width, height, planes, bits, compression = struct.unpack_from("<IIiiHHI", data, 10)
    if header < 40 or offset < 14 + header or width <= 0 or height == 0:
        raise ValueError("Invalid BMP dimensions or offset")
    if (planes, bits, compression) != (1, 24, 0):
        raise ValueError("Expected 24-bit uncompressed BMP")
    stride = (width * 3 + 3) & ~3
    if offset + stride * abs(height) > len(data):
        raise ValueError("Truncated BMP pixels")
    rows = range(abs(height))
    raw = bytearray()
    for i in reversed(rows) if height > 0 else rows:
        start = offset + stride * i
        row = bytearray(data[start:start + width * 3])
        row[0::3], row[2::3] = row[2::3], row[0::3]
        raw.append(0)  # PNG filter None
        raw.extend(row)
    assert len(raw) == abs(height) * (1 + width * 3)
    ihdr = struct.pack(">IIBBBBB", width, abs(height), 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(raw)) + _chunk(b"IEND", b""))


def convert_bmp_to_png(source: Path, destination: Path | None = None) -> Path:
    source = Path(source)
    target = Path(destination) if destination else source.with_suffix(".png")
    target.write_bytes(bmp_to_png(source.read_bytes()))
    return target
