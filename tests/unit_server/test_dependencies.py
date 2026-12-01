"""Host-side dependency resolution for an injection library."""

from __future__ import annotations

import pe_builder

from qt_commander import dependencies


def _library(tmp_path, names, name="inject.dll"):
    return pe_builder.write(tmp_path / name, names)


def test_system_modules_are_recognised():
    assert dependencies.is_system_module("KERNEL32.dll")
    assert dependencies.is_system_module("api-ms-win-crt-runtime-l1-1-0.dll")
    assert dependencies.is_system_module("user32.dll")
    assert not dependencies.is_system_module("Qt5QuickWidgetsd.dll")
    assert not dependencies.is_system_module("msvcp140d.dll")


def test_resolves_a_dependency_from_the_library_directory(tmp_path):
    library = _library(tmp_path, ["QT5QUICKWIDGETSD.DLL", "KERNEL32.dll"])
    source = tmp_path / "qt"
    pe_builder.write(source / "Qt5QuickWidgetsd.dll", [])

    report = dependencies.resolve(library, [tmp_path, source], loaded=set())

    assert report["missing"] == []
    assert set(report["resolved"]) == {"qt5quickwidgetsd.dll"}


def test_reports_a_dependency_nobody_can_supply(tmp_path):
    library = _library(tmp_path, ["QT5QUICKWIDGETSD.DLL"])

    report = dependencies.resolve(library, [tmp_path], loaded=set())

    assert report["missing"] == ["qt5quickwidgetsd.dll"]


def test_a_dependency_already_loaded_in_the_target_is_not_missing(tmp_path):
    """The loader reuses a mapped module by name, whatever is on disk."""
    library = _library(tmp_path, ["QT5QUICKWIDGETSD.DLL"])

    report = dependencies.resolve(
        library, [tmp_path], loaded={"qt5quickwidgetsd.dll"}
    )

    assert report["missing"] == []
    assert report["resolved"] == {}
    assert report["loaded_known"] is True


def test_walks_transitive_dependencies(tmp_path):
    library = _library(tmp_path, ["QT5CORED.DLL"])
    source = tmp_path / "qt"
    pe_builder.write(source / "Qt5Cored.dll", ["QT5GUID.DLL"])
    pe_builder.write(source / "Qt5Guid.dll", [])

    report = dependencies.resolve(library, [source], loaded=set())

    assert report["missing"] == []
    assert set(report["resolved"]) == {"qt5cored.dll", "qt5guid.dll"}


def test_transitive_gap_is_reported_too(tmp_path):
    library = _library(tmp_path, ["QT5CORED.DLL"])
    source = tmp_path / "qt"
    pe_builder.write(source / "Qt5Cored.dll", ["QT5GUID.DLL"])

    report = dependencies.resolve(library, [source], loaded=set())

    assert report["missing"] == ["qt5guid.dll"]


def test_resolve_flags_when_the_loaded_set_is_unknown(tmp_path):
    """``loaded_known`` is what lets the caller decide to trust a miss."""
    library = _library(tmp_path, ["KERNEL32.dll"])

    known = dependencies.resolve(library, [tmp_path], loaded=set())
    unknown = dependencies.resolve(library, [tmp_path], loaded=None)

    assert known["loaded_known"] is True
    assert unknown["loaded_known"] is False


def test_preflight_describes_the_artifact_library(tmp_path):
    library = _library(tmp_path, ["QT5QUICKWIDGETSD.DLL"])

    report = dependencies.preflight(library, 999999999)

    assert report["library"] == str(library)
    assert "qt5quickwidgetsd.dll" in report["missing"]
    assert str(library.resolve().parent) in report["checked"]


def test_system_provided_covers_the_allowlist():
    assert dependencies.system_provided("kernel32.dll")
    assert dependencies.system_provided("api-ms-win-crt-heap-l1-1-0.dll")
    assert not dependencies.system_provided("qt5quickwidgetsd.dll")
