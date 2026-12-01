"""PE import-table parsing (stdlib only, no pefile)."""

from __future__ import annotations

import pytest

import pe_builder

from qt_commander import pe


def test_reads_the_import_directory(tmp_path):
    image = pe_builder.write(
        tmp_path / "inject.dll", ["QT5QUICKWIDGETSD.DLL", "KERNEL32.dll"]
    )
    assert pe.imports(image) == ["qt5quickwidgetsd.dll", "kernel32.dll"]


def test_reads_a_pe32_image_as_well(tmp_path):
    image = pe_builder.write(tmp_path / "x86.dll", ["QT5CORED.DLL"], magic=0x10B)
    assert pe.imports(image) == ["qt5cored.dll"]


def test_no_imports_is_an_empty_list(tmp_path):
    image = pe_builder.write(tmp_path / "bare.dll", [])
    assert pe.imports(image) == []


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"MZ",                                   # truncated stub, as tests use
        b"not a PE image at all",
        b"\x7fELF" + b"\0" * 64,                 # the other binary format
    ],
)
def test_non_pe_input_never_raises(tmp_path, payload):
    path = tmp_path / "thing.bin"
    path.write_bytes(payload)
    assert pe.imports(path) == []


@pytest.mark.parametrize(
    "cut, expected",
    [
        (0x10, []),          # no e_lfanew yet
        (0x45, []),          # PE signature cut in half
        (0x60, []),          # optional header magic only, no data directory
        (0x150, []),         # section table truncated
        (0x210, []),         # import descriptor truncated
        (0x250, ["kernel32.dll"]),  # everything the reader needs is present
    ],
)
def test_truncated_images_degrade_gracefully(tmp_path, cut, expected):
    image = pe_builder.build(["KERNEL32.dll"])
    path = tmp_path / f"cut-{cut}.dll"
    path.write_bytes(image[:cut])
    assert pe.imports(path) == expected


def test_missing_file_is_not_an_exception(tmp_path):
    assert pe.imports(tmp_path / "absent.dll") == []


def test_target_delegates_to_the_shared_parser(tmp_path):
    """``target`` keeps its old entry point but must not fork a second copy."""
    from qt_commander import target

    image = pe_builder.write(tmp_path / "shared.dll", ["KERNEL32.dll"])
    assert target._pe_imports(image) == pe.imports(image) == ["kernel32.dll"]
