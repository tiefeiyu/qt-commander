"""Read a PE image's import table without loading it.

Two callers need this: ``target`` to identify the toolchain that built an
executable, and ``artifacts``/``dependencies`` to work out which DLLs an
injection library still needs.  Nothing here imports a third-party package,
and only the header, the section table and the import directory are read, so a
65 MB Qt DLL costs a handful of small reads instead of a full copy.
"""
from __future__ import annotations

import struct
from pathlib import Path

PE32 = 0x10B
PE32_PLUS = 0x20B

_MAX_SECTIONS = 96
_MAX_DESCRIPTORS = 4096
_MAX_NAME = 512


def imports(path: str | Path) -> list[str]:
    """Return the lowercased base names of a PE file's direct imports.

    A file that is not a PE image -- including the ``MZ`` placeholders some
    tests use -- yields an empty list rather than an exception: callers treat
    "no readable imports" as "nothing known", never as "no dependencies".
    """
    try:
        with open(path, "rb") as stream:
            return _imports(stream)
    except (OSError, ValueError, struct.error):
        return []


def _read(stream, offset: int, size: int) -> bytes | None:
    if offset < 0 or size <= 0:
        return None
    try:
        stream.seek(offset)
        data = stream.read(size)
    except (OSError, ValueError):
        return None
    return data if len(data) == size else None


def _read_up_to(stream, offset: int, size: int) -> bytes:
    if offset < 0 or size <= 0:
        return b""
    try:
        stream.seek(offset)
        return stream.read(size) or b""
    except (OSError, ValueError):
        return b""


def _sections(stream, table_offset: int, count: int) -> list[tuple[int, int, int, int]]:
    """Return ``(virtual_address, virtual_size, raw_offset, raw_size)`` rows."""
    raw = _read_up_to(stream, table_offset, min(count, _MAX_SECTIONS) * 40)
    rows: list[tuple[int, int, int, int]] = []
    for index in range(len(raw) // 40):
        base = index * 40
        virtual_size, virtual_address = struct.unpack_from("<II", raw, base + 8)
        raw_size, raw_offset = struct.unpack_from("<II", raw, base + 16)
        rows.append((virtual_address, virtual_size, raw_offset, raw_size))
    return rows


def _imports(stream) -> list[str]:
    head = _read(stream, 0, 0x40)
    if head is None or head[:2] != b"MZ":
        return []
    pe_offset = struct.unpack_from("<I", head, 0x3C)[0]
    coff = _read(stream, pe_offset, 24)
    if coff is None or coff[:4] != b"PE\0\0":
        return []
    section_count = struct.unpack_from("<H", coff, 6)[0]
    optional_size = struct.unpack_from("<H", coff, 20)[0]
    optional_offset = pe_offset + 24
    magic_raw = _read(stream, optional_offset, 2)
    if magic_raw is None:
        return []
    magic = struct.unpack("<H", magic_raw)[0]
    if magic == PE32:
        data_directories = optional_offset + 0x60
    elif magic == PE32_PLUS:
        data_directories = optional_offset + 0x70
    else:
        return []
    # Data directory entry 1 is the import table; the table is 8 bytes each.
    entry = _read(stream, data_directories + 8, 16)
    if entry is None:
        return []
    import_rva, import_size = struct.unpack_from("<II", entry)
    if not import_rva or not import_size:
        return []

    rows = _sections(stream, optional_offset + optional_size, section_count)

    def file_offset(rva: int) -> int | None:
        for virtual_address, virtual_size, raw_offset, raw_size in rows:
            span = max(virtual_size, raw_size)
            if virtual_address <= rva < virtual_address + span:
                return raw_offset + (rva - virtual_address)
        return None

    offset = file_offset(import_rva)
    if offset is None:
        return []
    names: list[str] = []
    for _ in range(_MAX_DESCRIPTORS):
        descriptor = _read(stream, offset, 20)
        if descriptor is None:
            break
        name_rva = struct.unpack_from("<I", descriptor, 12)[0]
        if not name_rva:
            break
        name_offset = file_offset(name_rva)
        if name_offset is None:
            break
        raw_name = _read_up_to(stream, name_offset, _MAX_NAME)
        end = raw_name.find(b"\0")
        if end <= 0:
            break
        names.append(raw_name[:end].decode("ascii", errors="replace").lower())
        offset += 20
    return names
