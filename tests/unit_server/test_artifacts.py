"""Artifact layout and manifest matching."""

from __future__ import annotations

import json

import pe_builder

from qt_commander import artifacts


def _make_artifact(tmp_path, version, qt_debug=False):
    directory = artifacts.build_dir(
        os_name="windows",
        arch="x64",
        compiler="mingw",
        compiler_version=version,
        qt_version="5.15.2",
        qt_debug=qt_debug,
        root=tmp_path,
    )
    artifacts.write_manifest(
        directory,
        os_name="windows",
        arch="x64",
        compiler="mingw",
        compiler_version=version,
        qt_version="5.15.2",
        qt_debug=qt_debug,
        build_type="Debug",
        injector="bin/qtc-inject.exe",
        library="lib/qt_commander_inject.dll",
    )
    return directory


def _target(**extra):
    return {
        "os": "windows",
        "arch": "x64",
        "qt_version": "5.15.2",
        "debug": False,
        "toolchain": "mingw",
        **extra,
    }


def test_build_dir_is_nested_and_compact(tmp_path):
    path = artifacts.build_dir(
        os_name="windows",
        arch="x64",
        compiler="msvc",
        compiler_version="19.29.30153",
        qt_version="5.15.2",
        qt_debug=True,
        root=tmp_path,
    )
    assert path == (
        tmp_path / "windows-x64" / "msvc-19.29" / "qt-5.15.2-debug"
    )


def test_msvc_toolset_version_normalizes():
    assert artifacts.compiler_slug("msvc", "14.29.30133") == "msvc-19.29"
    assert artifacts.compiler_abbrev("msvc", "19.29.30153") == "19.29"


def test_find_matches_one_manifest(tmp_path):
    directory = artifacts.build_dir(
        os_name="windows",
        arch="x64",
        compiler="msvc",
        compiler_version="19.29.30153",
        qt_version="5.15.2",
        qt_debug=True,
        root=tmp_path,
    )
    artifacts.write_manifest(
        directory,
        os_name="windows",
        arch="x64",
        compiler="msvc",
        compiler_version="19.29.30153",
        qt_version="5.15.2",
        qt_debug=True,
        build_type="Debug",
        injector="bin/qtc-inject.exe",
        library="lib/qt_commander_inject.dll",
    )
    found = artifacts.find(
        {
            "os": "windows",
            "arch": "x64",
            "qt_version": "5.15.2",
            "debug": True,
            "toolchain": "msvc",
        },
        root=tmp_path,
    )
    assert found["ok"] is True
    assert found["directory"] == directory
    assert json.loads((directory / "manifest.json").read_text())["qt"]["debug"]


def test_find_rejects_wrong_qt(tmp_path):
    directory = artifacts.build_dir(
        os_name="windows",
        arch="x64",
        compiler="msvc",
        compiler_version="19.29",
        qt_version="6.8.3",
        qt_debug=False,
        root=tmp_path,
    )
    artifacts.write_manifest(
        directory,
        os_name="windows",
        arch="x64",
        compiler="msvc",
        compiler_version="19.29",
        qt_version="6.8.3",
        qt_debug=False,
        build_type="Release",
        injector="bin/qtc-inject.exe",
        library="lib/qt_commander_inject.dll",
    )
    found = artifacts.find(
        {
            "os": "windows",
            "arch": "x64",
            "qt_version": "5.15.2",
            "debug": True,
            "toolchain": "msvc",
        },
        root=tmp_path,
    )
    assert found["ok"] is False
    assert found["error"] == "E_ARTIFACT_NOT_FOUND"


def test_find_prefers_versioned_over_unknown(tmp_path):
    good = _make_artifact(tmp_path, "13.1.0")
    _make_artifact(tmp_path, None)
    found = artifacts.find(_target(), root=tmp_path)
    assert found["ok"] is True
    assert found["directory"] == good


def test_find_prefers_exact_version(tmp_path):
    exact = _make_artifact(tmp_path, "13.1.0")
    _make_artifact(tmp_path, "14.2.0")
    found = artifacts.find(_target(compiler_version="13.1.0"), root=tmp_path)
    assert found["ok"] is True
    assert found["directory"] == exact


def test_find_stays_ambiguous_when_both_versioned(tmp_path):
    _make_artifact(tmp_path, "13.1.0")
    _make_artifact(tmp_path, "14.2.0")
    found = artifacts.find(_target(), root=tmp_path)
    assert found["ok"] is False
    assert found["error"] == "E_ARTIFACT_AMBIGUOUS"
    assert found["candidates"]
    assert "artifact_dir" in found["hint"]


def test_find_treats_unknown_flavour_as_ambiguous(tmp_path):
    """An unknown Debug/Release must never be silently resolved to release."""
    release = _make_artifact(tmp_path, "19.44.35207", qt_debug=False)
    debug = _make_artifact(tmp_path, "19.44.35207", qt_debug=True)
    found = artifacts.find(
        {
            "os": "windows",
            "arch": "x64",
            "qt_version": "5.15.2",
            "debug": None,
            "toolchain": "mingw",
            "compiler_version": "19.44.35207",
        },
        root=tmp_path,
    )
    assert found["ok"] is False
    assert found["error"] == "E_ARTIFACT_AMBIGUOUS"
    directories = {candidate["directory"] for candidate in found["candidates"]}
    assert directories == {str(release), str(debug)}
    assert "explicitly" in found["hint"]


def test_manifest_records_canonical_build_id(tmp_path):
    directory = _make_artifact(tmp_path, "19.44.35207")
    manifest = json.loads((directory / "manifest.json").read_text())
    assert manifest["schema"] == 2
    assert manifest["build_id"] == "qt5.15.2/mingw-x64/Debug"
    assert artifacts.manifest_build_id(manifest) == manifest["build_id"]


def test_manifest_build_id_is_derived_for_legacy_schema(tmp_path):
    legacy = {
        "schema": 1,
        "target": {"os": "windows", "arch": "x64"},
        "compiler": {"family": "msvc", "version": "19.44"},
        "qt": {"version": "5.15.2", "debug": False},
        "build_type": "Release",
    }
    assert artifacts.manifest_build_id(legacy) == "qt5.15.2/msvc-x64/Release"
    assert artifacts.manifest_build_id(None) is None


def _fake_build(tmp_path, *, with_binaries=True):
    build = tmp_path / "build"
    build.mkdir()
    if with_binaries:
        injector = build / "src" / "qtc-inject.exe"
        library = build / "src" / "qt_commander_inject.dll"
        for path in (injector, library):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"MZ")
    return build


def test_install_from_build_writes_artifact_layout(tmp_path):
    build = _fake_build(tmp_path)
    root = tmp_path / "artifacts"
    installed = artifacts.install_from_build(
        build,
        os_name="windows",
        arch="x64",
        compiler="msvc",
        compiler_version="19.44.35207",
        qt_version="5.15.2",
        qt_debug=False,
        build_type="Release",
        root=root,
    )
    assert installed["build_id"] == "qt5.15.2/msvc-x64/Release"
    artifact_dir = installed["artifact_dir"]
    assert artifact_dir == root / "windows-x64/msvc-19.44/qt-5.15.2-release"
    assert (artifact_dir / "bin/qtc-inject.exe").read_bytes() == b"MZ"
    assert (artifact_dir / "lib/qt_commander_inject.dll").is_file()
    manifest = json.loads(installed["manifest"].read_text())
    assert manifest["library"] == "lib/qt_commander_inject.dll"
    assert manifest["build_id"] == "qt5.15.2/msvc-x64/Release"


def test_install_from_build_reports_missing_binaries(tmp_path):
    installed = artifacts.install_from_build(
        _fake_build(tmp_path, with_binaries=False),
        os_name="windows",
        arch="x64",
        compiler="msvc",
        compiler_version=None,
        qt_version="5.15.2",
        qt_debug=True,
        build_type="Debug",
        root=tmp_path / "artifacts",
    )
    assert installed["manifest"] is None
    assert installed["injector"] is None
    assert installed["library"] is None


def _install_release(tmp_path, *, build_info=None):
    build = _fake_build(tmp_path)
    if build_info is not None:
        (build / artifacts.BUILD_INFO_FILE).write_text(
            json.dumps(build_info), encoding="utf-8"
        )
    return artifacts.install_from_build(
        build,
        os_name="windows",
        arch="x64",
        compiler="msvc",
        compiler_version="19.44.35207",
        qt_version="5.15.2",
        qt_debug=False,
        build_type="Release",
        root=tmp_path / "artifacts",
    )


def test_install_from_build_records_the_source_commit(tmp_path):
    installed = _install_release(tmp_path, build_info={
        "version": "0.8.1.dev14",
        "commit": "3760124abc",
        "describe": "v0.8.0-14-g3760124",
    })
    manifest = json.loads(installed["manifest"].read_text())
    assert manifest["source"] == {
        "version": "0.8.1.dev14",
        "commit": "3760124abc",
        "describe": "v0.8.0-14-g3760124",
    }
    assert installed["source"]["commit"] == "3760124abc"


def test_install_from_build_without_build_info_has_no_source_key(tmp_path):
    installed = _install_release(tmp_path)
    manifest = json.loads(installed["manifest"].read_text())
    assert "source" not in manifest
    assert installed["source"] is None


def test_read_build_info_ignores_empty_and_malformed_values(tmp_path):
    (tmp_path / artifacts.BUILD_INFO_FILE).write_text(
        json.dumps({"version": "1.0", "commit": "", "describe": None}),
        encoding="utf-8",
    )
    assert artifacts.read_build_info(tmp_path) == {"version": "1.0"}
    (tmp_path / artifacts.BUILD_INFO_FILE).write_text("{not json", encoding="utf-8")
    assert artifacts.read_build_info(tmp_path) == {}
    assert artifacts.read_build_info(tmp_path / "missing") == {}


def test_listing_exposes_the_source_version_and_commit(tmp_path):
    _install_release(tmp_path, build_info={
        "version": "0.9.0",
        "commit": "3760124f514852d19880060f35e7088c5c37c2e0",
        "describe": "v0.9.0",
    })
    entries = artifacts.listing(tmp_path / "artifacts")
    assert len(entries) == 1
    assert entries[0]["version"] == "0.9.0"
    assert entries[0]["commit"].startswith("3760124f")


def test_listing_reports_absent_source_fields_as_none(tmp_path):
    _install_release(tmp_path)
    entries = artifacts.listing(tmp_path / "artifacts")
    assert entries[0]["version"] is None
    assert entries[0]["commit"] is None


def _pe_build(tmp_path, imports=("QT5QUICKWIDGETSD.DLL",)):
    """A build tree whose injection library really is a PE with imports."""
    build = tmp_path / "build"
    injector = build / "src" / "qtc-inject.exe"
    library = build / "src" / "qt_commander_inject.dll"
    injector.parent.mkdir(parents=True, exist_ok=True)
    injector.write_bytes(b"MZ")
    pe_builder.write(library, list(imports))
    return build


def _qt_kit(tmp_path, files):
    bin_dir = tmp_path / "qt" / "bin"
    for name, imports in files.items():
        pe_builder.write(bin_dir / name, list(imports))
    return bin_dir


def _install_with_kit(tmp_path, build, qt_bin):
    return artifacts.install_from_build(
        build,
        os_name="windows",
        arch="x64",
        compiler="msvc",
        compiler_version="19.44.35207",
        qt_version="5.15.2",
        qt_debug=True,
        build_type="Debug",
        root=tmp_path / "artifacts",
        qt_bin=qt_bin,
    )


def test_install_from_build_bundles_the_qt_runtime(tmp_path):
    """An artifact must load on a target that does not deploy QuickWidgets."""
    build = _pe_build(tmp_path)
    qt_bin = _qt_kit(tmp_path, {
        "Qt5QuickWidgetsd.dll": ["QT5CORED.DLL"],
        "Qt5Cored.dll": ["KERNEL32.dll"],
    })

    installed = _install_with_kit(tmp_path, build, qt_bin)

    lib_dir = installed["artifact_dir"] / "lib"
    assert (lib_dir / "Qt5QuickWidgetsd.dll").is_file()
    assert (lib_dir / "Qt5Cored.dll").is_file()
    manifest = json.loads(installed["manifest"].read_text())
    assert manifest["dependencies"]["bundled"] == [
        "Qt5Cored.dll", "Qt5QuickWidgetsd.dll"
    ]
    assert manifest["dependencies"]["unresolved"] == []


def test_bundling_leaves_windows_modules_alone(tmp_path):
    build = _pe_build(tmp_path, imports=("KERNEL32.dll", "QT5CORED.DLL"))
    qt_bin = _qt_kit(tmp_path, {"Qt5Cored.dll": []})

    installed = _install_with_kit(tmp_path, build, qt_bin)

    assert installed["dependencies"]["bundled"] == ["Qt5Cored.dll"]
    assert not (installed["artifact_dir"] / "lib" / "kernel32.dll").exists()


def test_install_from_build_without_a_kit_records_no_dependencies(tmp_path):
    """Linux and hand-built artifacts keep their previous manifest shape."""
    installed = artifacts.install_from_build(
        _pe_build(tmp_path),
        os_name="windows",
        arch="x64",
        compiler="msvc",
        compiler_version="19.44.35207",
        qt_version="5.15.2",
        qt_debug=True,
        build_type="Debug",
        root=tmp_path / "artifacts",
    )
    manifest = json.loads(installed["manifest"].read_text())
    assert "dependencies" not in manifest
    assert installed["dependencies"]["bundled"] == []


def test_bundling_reports_a_dependency_the_kit_cannot_supply(tmp_path):
    build = _pe_build(tmp_path, imports=("QT5CORED.DLL", "VENDOR_HELPER.dll"))
    qt_bin = _qt_kit(tmp_path, {"Qt5Cored.dll": []})

    installed = _install_with_kit(tmp_path, build, qt_bin)

    assert installed["dependencies"]["unresolved"] == ["vendor_helper.dll"]
