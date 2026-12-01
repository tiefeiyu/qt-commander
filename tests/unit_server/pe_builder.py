"""Build throwaway PE images for the import-table and dependency tests.

The parsers only care about the headers, the section table and the import
directory, so a few hundred bytes is enough.  Keeping the fixtures synthetic
means the tests run on every platform, not only where a real Qt artifact is
checked in.
"""
from __future__ import annotations

import struct
from pathlib import Path

_PE_OFFSET = 0x40
_OPTIONAL = 0x58
_OPTIONAL_SIZE = 240  # PE32+
_RAW_OFFSET = 0x200
_RAW_RVA = 0x1000
_RAW_SIZE = 0x200


def build(names: list[str], *, magic: int = 0x20B) -> bytes:
    """Return a PE image whose import table lists ``names``."""
    data = bytearray(_RAW_OFFSET + _RAW_SIZE)
    data[0:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, _PE_OFFSET)
    data[_PE_OFFSET:_PE_OFFSET + 4] = b"PE\0\0"
    # COFF header: machine, sections, timestamp, symbols, count, opt size, flags
    struct.pack_into("<HHIIIHH", data, _PE_OFFSET + 4,
                     0x8664, 1, 0, 0, 0, _OPTIONAL_SIZE, 0x2022)
    struct.pack_into("<H", data, _OPTIONAL, magic)
    directories = _OPTIONAL + (0x70 if magic == 0x20B else 0x60)
    struct.pack_into("<II", data, directories + 8,
                     _RAW_RVA, len(names) * 20 + 20)
    section = _OPTIONAL + _OPTIONAL_SIZE
    data[section:section + 8] = b".idata\0\0"
    struct.pack_into("<IIII", data, section + 8,
                     _RAW_SIZE, _RAW_RVA, _RAW_SIZE, _RAW_OFFSET)

    descriptors = _RAW_OFFSET
    names_offset = descriptors + len(names) * 20 + 20
    cursor = names_offset
    for index, name in enumerate(names):
        encoded = name.encode("ascii") + b"\0"
        struct.pack_into("<IIIII", data, descriptors + index * 20,
                         0, 0, 0, _RAW_RVA + (cursor - _RAW_OFFSET), 0)
        data[cursor:cursor + len(encoded)] = encoded
        cursor += len(encoded)
    if cursor > len(data):
        raise ValueError("synthetic image is too small for those names")
    return bytes(data)


def write(path: Path, names: list[str], **kwargs) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(build(names, **kwargs))
    return path
