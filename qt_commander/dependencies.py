"""Work out whether an injection library can actually load in a target.

``LoadLibraryW`` failing inside the target returns nothing but a NULL module
handle: the loader's reason (missing dependency, bad entry point, wrong
architecture) never reaches the caller.  Walking the import graph on the host
first turns that opaque failure into a list of file names, and catches the
most common cause -- an artifact that links Qt but does not ship it -- before
a remote thread is ever created.

The model mirrors what the load itself will do.  ``injector_win_native.cpp``
loads the library with ``LOAD_WITH_ALTERED_SEARCH_PATH``, so the base
directory of the search is the library's own directory rather than the
target executable's.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from . import pe

# Provided by Windows itself on every supported release.  Everything else --
# including the Qt runtime and the MSVC redistributables -- is looked up on
# disk, so a genuinely absent DLL is reported instead of assumed present.
_SYSTEM_MODULES = frozenset({
    "advapi32.dll", "bcrypt.dll", "cfgmgr32.dll", "combase.dll", "comctl32.dll",
    "comdlg32.dll", "crypt32.dll", "dbghelp.dll", "dwmapi.dll", "dxgi.dll",
    "gdi32.dll", "gdiplus.dll", "imm32.dll", "iphlpapi.dll", "kernel32.dll",
    "kernelbase.dll", "mpr.dll", "msvcrt.dll", "ncrypt.dll", "netapi32.dll",
    "ntdll.dll", "ole32.dll", "oleaut32.dll", "opengl32.dll", "powrprof.dll",
    "propsys.dll", "psapi.dll", "rpcrt4.dll", "secur32.dll", "setupapi.dll",
    "shell32.dll", "shlwapi.dll", "ucrtbase.dll", "user32.dll", "userenv.dll",
    "usp10.dll", "uxtheme.dll", "version.dll", "winhttp.dll", "wininet.dll",
    "winmm.dll", "winspool.drv", "wldap32.dll", "ws2_32.dll", "wtsapi32.dll",
})
_SYSTEM_PREFIXES = ("api-ms-win-", "ext-ms-")


def is_system_module(name: str) -> bool:
    """True for modules Windows always provides, whatever the deployment."""
    lowered = name.lower()
    return lowered in _SYSTEM_MODULES or lowered.startswith(_SYSTEM_PREFIXES)


def system_search_dirs() -> list[Path]:
    """Directories Windows searches for a dependency before PATH."""
    if sys.platform != "win32":
        return []
    root = Path(os.environ.get("SystemRoot") or r"C:\Windows")
    candidates = [root / "System32", root / "SysWOW64", root]
    return [path for path in candidates if path.is_dir()]


def search_path_dirs() -> list[Path]:
    return [
        Path(entry)
        for entry in (os.environ.get("PATH") or "").split(os.pathsep)
        if entry and Path(entry).is_dir()
    ]


def loaded_modules(pid: int) -> set[str] | None:
    """Return the lowercased base names mapped into ``pid``.

    ``None`` means "could not tell" (not on Windows, or the target refused a
    handle).  Callers must not treat that as "nothing is loaded": a dependency
    that is already mapped into the target loads without touching the disk, so
    guessing here would produce false failures.
    """
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)

        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL,
                                         wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        psapi.EnumProcessModules.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(wintypes.HMODULE),
            wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
        ]
        psapi.EnumProcessModules.restype = wintypes.BOOL
        psapi.GetModuleBaseNameW.argtypes = [
            wintypes.HANDLE, wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD,
        ]
        psapi.GetModuleBaseNameW.restype = wintypes.DWORD

        # PROCESS_QUERY_INFORMATION | PROCESS_VM_READ
        handle = kernel32.OpenProcess(0x0400 | 0x0010, False, int(pid))
        if not handle:
            return None
        try:
            needed = wintypes.DWORD()
            if not psapi.EnumProcessModules(
                handle, None, 0, ctypes.byref(needed)
            ):
                return None
            count = needed.value // ctypes.sizeof(wintypes.HMODULE)
            if count <= 0:
                return set()
            modules = (wintypes.HMODULE * count)()
            if not psapi.EnumProcessModules(
                handle, modules, ctypes.sizeof(modules), ctypes.byref(needed)
            ):
                return None
            buffer = ctypes.create_unicode_buffer(260)
            names: set[str] = set()
            for module in modules:
                if not module:
                    continue
                if psapi.GetModuleBaseNameW(handle, module, buffer, 260):
                    names.add(buffer.value.lower())
            return names
        finally:
            kernel32.CloseHandle(handle)
    except (AttributeError, OSError, ValueError):
        return None


def _locate(name: str, directories: list[Path]) -> Path | None:
    for directory in directories:
        try:
            candidate = directory / name
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    if sys.platform == "win32":
        # NTFS is case-insensitive, so an exact miss above already means the
        # file is absent; scanning the directory would only cost time.
        return None
    # Tests and cross-inspection can run on a case-sensitive filesystem, and
    # PE import names are conventionally capitalised.
    for directory in directories:
        try:
            for entry in directory.iterdir():
                if entry.name.lower() == name and entry.is_file():
                    return entry
        except OSError:
            continue
    return None


def system_provided(name: str) -> bool:
    """True when Windows itself can supply ``name``.

    The allowlist covers the modules that are always present; the System32
    lookup covers the rest (``d3d11.dll``, the redistributable MSVC runtime,
    ...).  Neither is bundled into an artifact -- shipping Windows' own DLLs
    would be both redundant and, for the debug CRT, a licence violation.
    """
    if is_system_module(name):
        return True
    return _locate(name, system_search_dirs()) is not None


def resolve(
    library: Path,
    directories: list[Path],
    *,
    loaded: set[str] | None = None,
) -> dict[str, object]:
    """Classify the imports of ``library`` and everything it pulls in.

    Returns ``missing`` (names that neither the target nor the search
    directories can supply) and ``resolved`` (name -> file that will be used).
    """
    present = loaded or set()
    visited: set[str] = set()
    missing: list[str] = []
    resolved: dict[str, Path] = {}
    queue: list[Path] = [library]
    while queue:
        current = queue.pop()
        for name in pe.imports(current):
            if name in visited:
                continue
            visited.add(name)
            if is_system_module(name) or name in present:
                continue
            hit = _locate(name, directories)
            if hit is None:
                missing.append(name)
                continue
            resolved[name] = hit
            queue.append(hit)
    return {
        "missing": sorted(missing),
        "resolved": {name: str(path) for name, path in sorted(resolved.items())},
        "checked": sorted(str(path) for path in directories),
        "loaded_known": loaded is not None,
    }


def preflight(library: Path, pid: int | None = None) -> dict[str, object]:
    """Resolve ``library``'s dependencies as the target process would see them."""
    directories: list[Path] = [library.resolve().parent]
    directories.extend(system_search_dirs())
    directories.extend(search_path_dirs())
    loaded = loaded_modules(pid) if pid is not None else None
    result = resolve(library, directories, loaded=loaded)
    result["library"] = str(library)
    return result
