# Changelog

Notable changes are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

The version is the git tag: `setuptools-scm` derives the package version from it
at build time, and CMake compiles the same tag into the C++ runtime (see
[docs/versioning.md](docs/versioning.md)). Nothing in the tree hardcodes it, so
a heading here always matches a tag after the release.

Before 0.9.0 the project was installed from source only; the `v0.x` git tags
below are pre-PyPI milestones and are kept for history.

## [0.11.0] — 2026-12-08

### Added

- `qt_act(action="drop", paths=[...])`: synthetic target-side file drag and
  drop. It delivers DragEnter/DragMove/Drop with `text/uri-list` URLs to a
  QWidget, QML item or QML window — the sequence a file-manager drop produces.
  The source-side OS drag loop is not driven, so `accepted` reports what the
  target did with the drop. Covered by both e2e scripts.
- `qt_act`'s `duration_ms` now paces drag move steps (it was accepted and
  ignored): the GUI thread pumps events and sleeps in short slices, so
  time-based drag handlers and timers see a gesture. `0` keeps the old
  as-fast-as-possible behaviour.

### Fixed

- `qt_act` on a pure QML (`QQuickWindow`) target rejected `press`, `release`,
  `drag`, `hover` and `scroll`: virtual items allowed only click/dblclick/
  context_menu/key/type and window targets only click/dblclick/key plus the
  window actions, so a self-drawn scrollbar thumb, slider or map could not be
  dragged at all. QML items and QML windows now implement the full mouse
  surface: `press`/`release` keep the held-button state across calls and report
  `held_buttons`; `drag` interpolates a 10-step press/move/release with the
  held mask set, resolving `to` as an element-relative point or a locator;
  `hover` drives the QQuickWindow hover family and finishes with
  `QEvent::Leave`; `scroll` dispatches a wheel event at the target point; and
  `context_menu` sends a right-button click. Window mouse actions no longer
  require `position` (it defaults to the window centre). Covered by
  `scripts/qml_window_test.py`, which now drags a QML `drag.target` thumb,
  presses/releases a MouseArea, and exercises hover, wheel, context menu and
  the same actions through a window target, plus
  `scripts/widget_mouse_test.py` for the QWidget side (press/release, drag,
  hover, wheel and context-menu position).
- `position` was silently ignored on QML virtual items: every event landed at
  the item centre and still returned `ok`, so a verification could pass against
  the wrong control. It is now honoured (element-relative) for click/dblclick/
  press/release/drag/hover/scroll/context_menu on QML items, and for
  `scroll`/`hover` on QWidget targets too (those two used the widget centre).
- `context_menu` on a QML item silently sent a left-button click: the flag was
  read but never used on the QML branch. It is now a right-button click
  (`context_menu=true` on a click appends one), the held-buttons mask is
  carried into that click when a button is already down, and QML mouse actions
  report `mouse`/`held_buttons` like the widget path.
- A drag `to` locator that is ambiguous or resolves only to hidden items now
  reports `E_AMBIGUOUS` (with the candidate list) or `E_HIDDEN` instead of a
  generic `E_NOT_FOUND`, matching how a QML target is resolved. The shared
  error mapping replaced five hand-written copies.
- Widget-backed virtual items (tabs, cells, menu entries) reject `position`
  and `key`/`type` instead of silently clicking the item: the old whitelist
  message promised actions those items never implemented.
- The tool description, README and design doc listed every action for every
  target kind; they now state the per-target capability matrix and the QML
  smoothed-drag threshold lag.

## [0.10.2] — 2026-12-01

### Fixed

- Injection failed with a bare `target LoadLibraryW returned NULL` on any Qt
  target that does not itself deploy every Qt module the injection library
  links — most commonly `Qt5QuickWidgetsd.dll`, which `qt_commander_inject`
  imports for its QML support but a widgets-only or Qt Quick application never
  loads. The artifact shipped no Qt runtime, and the injector used
  `CreateRemoteThread` + `LoadLibraryW(full path)`, which resolves the
  library's own imports against the *target's* search path, never the
  library's directory. The reporter's data: rebuilding the artifact did not
  help, and copying `Qt5QuickWidgetsd.dll` next to the target did.
- `qt_build`/`scripts/package_artifacts.py` now stage the injection library's
  Qt runtime into the artifact's `lib/` directory (walks the PE import graph
  and copies what the Qt kit's `bin` can supply), and the injector loads the
  library with `LoadLibraryExW(..., LOAD_WITH_ALTERED_SEARCH_PATH)` so those
  files resolve from the library's own directory. Nothing is written into the
  target's deployment and nothing depends on the target's `PATH`. The staged
  set is recorded in `manifest.json` under `dependencies`.
- `CreateRemoteThread` only passes one argument, so `LoadLibraryExW` cannot be
  used as the thread entry point directly (three arguments: a garbage `hFile`/
  `dwFlags` on x64, an unbalanced stack on x86). The injector now writes a
  small machine-code stub into the target that performs the call and stores
  both the returned `HMODULE` and `GetLastError()` in a shared result block,
  so a load failure names its cause (`126` module not found, `127` entry point
  not found, `193` architecture mismatch, `1114` `DllMain` failed) instead of
  being opaque.
- New `E_INJECTION_MISSING_DEPENDENCY` (reason `missing_dependency`): before
  creating a remote thread, the host resolves the library's import graph
  against the artifact, the target's already-loaded modules and the normal
  Windows search path, and refuses to inject when a dependency cannot be
  satisfied, listing the files in `details.missing`. When the target's loaded
  modules cannot be read, the check only annotates a later failure rather than
  blocking it.
- The MSVC debug CRT is deliberately *not* redistributed; a target that does
  not already provide it is reported by the same preflight instead of failing
  silently, and `qt_build` lists it in `manifest.dependencies.unresolved`.
- Windows now reports an injector/target bitness mismatch explicitly (a 64-bit
  injector cannot drive a 32-bit target) instead of failing inside the target.
- Covered by `tests/unit_server/test_pe.py`,
  `tests/unit_server/test_dependencies.py` (synthetic PE images, so they run on
  every platform), the bundling cases in `test_artifacts.py`/`test_packaging.py`
  and the two attach-failure cases in `test_server.py`.

## [0.10.1] — 2026-11-19

### Fixed

- `qt_act(action="type", submit=true)` could take the target process down when
  Enter closed a modal dialog and destroyed the QLineEdit that received it: the
  matching KeyRelease — and the KeyRelease of a character that destroyed its own
  widget — was still dispatched to the freed widget, and Qt dereferences the
  receiver before any handler runs (`QCoreApplication::notifyInternal2`), so the
  crash surfaced inside `Qt5Cored.dll` rather than in the application. The
  keystroke receiver is now anchored in a `QPointer` (not just the addressed
  target: the editable can be a child of it), every synthetic event is followed
  by a liveness check before the next one is dispatched, and a destroyed editor
  reports `resolved={"id": ..., "gone": true}` with `text_after` at the last text
  observed before the fatal event. The same one-event-per-liveness-check rule now
  covers `hover` (Enter/HoverEnter/HoverMove/Leave, previously two unchecked
  events per helper call) and the `QWindow`/QML-window dispatch paths (`key`,
  `click`, and every read after `processEvents()`).
- Covered by `scripts/type_submit_regression.py`: 11 scenarios against the new
  destructive modes of `tests/test-apps/modal` (Enter deleting the page, the
  editable child, or the whole container; a character destroying the editor on
  its KeyPress or KeyRelease; a rebuild in place; `QTextEdit`/`QPlainTextEdit`;
  a hover handler deleting its widget) plus non-destructive controls that catch
  an over-eager `gone`. Seven of the eleven fail against the pre-fix runtime.

## [0.10.0] — 2026-11-13

### Added

- Full mouse surface in `qt_act`: `button=left|right|middle|back|forward` and
  `modifiers=["ctrl","shift","alt","meta"]` on all four dispatch paths (widget,
  window, QML item, virtual item). New actions `press`, `release` and
  `context_menu`; `press` reports `held_buttons` and the matching `release`
  clears it.
- `context_menu=true` on a click sends a `QContextMenuEvent` to the widget under
  the pointer. A plain right-click stays a click, so menus are explicit and a
  right-drag is not interrupted.
- Hover now also emits `Enter`/`Leave` and a plain mouse-move, so widgets with
  `setMouseTracking(true)` and custom `enterEvent`/`leaveEvent` see what a real
  pointer produces; wheel events carry their modifiers.

### Changed

- Synthetic mouse events now fill in the window/scene position as well as the
  widget and screen positions, so widgets reading `windowPos()` /
  `scenePosition()` get correct values instead of the widget-local point.

## [0.9.2] — 2026-11-12

### Fixed

- `qt_act` could take the target process down when the action destroyed its own
  target, for example a Close button that deletes its dialog. The post-action
  observation constructed a `QPointer` from the already-freed `QWidget*` (itself
  undefined behaviour), and the click/key/drag dispatch loops reused the raw
  pointer between events. The target's lifetime is now anchored in a `QPointer`
  before anything is dispatched, every post-dispatch read goes through it, and a
  destroyed target reports `observed: {id, gone: true}` instead of crashing.
  Covered by the injected test app's self-destructing dialog and the
  launch-time e2e.

## [0.9.1] — 2026-11-11

### Added

- `scripts/release.py`: one command to cut a release (dirty/branch/tag checks,
  unit tests, annotated tag, push, follow the workflow).
- PyPI publishing through Trusted Publishing (OIDC): the `Release` workflow's
  `pypi` job publishes tag pushes without any API token in the repository.

### Fixed

- The MCP server refused to start on any machine that routes traffic through a
  SOCKS proxy. FastMCP's startup banner asks PyPI for a newer version, and httpx
  raises `ImportError: Using SOCKS proxy, but the 'socksio' package is not
  installed` while constructing the client, which killed the server before it
  served anything. The update check is now off by default — startup touches no
  network — and `FASTMCP_CHECK_FOR_UPDATES=stable` turns it back on.
- The MSVC compiler probe always reported "unknown", so Windows artifacts were
  named `msvc-unknown` and their manifests carried no compiler version. `cl`
  prints its usage on stdout and the (localized) version banner on stderr, and
  the banner can contain bytes that are invalid in the console code page; the
  old single-stream `text=True` read lost it. Both streams are read and decoded
  leniently.
- Pre-release tags were compiled into the runtime as the raw `git describe`
  string instead of the tag version. Tagged builds now report the tag itself; a
  modified tree appends `.dev0`.
- The release workflow could not create the GitHub release at all (the job has
  no checkout, so `gh` could not infer the repository), and a manual
  `workflow_dispatch` run rebuilt artifacts with a dev version. `GH_REPO`, an
  optional `tag` input, `SETUPTOOLS_SCM_PRETEND_VERSION` and a quoted
  `-DQTC_VERSION` fix both; the `pypi` job is restricted to tag refs so a manual
  run can never publish a dev build.
- Release candidates are now marked as pre-releases, so the GitHub "Latest"
  badge stays on the stable version.

## [0.9.0] — 2026-11-11

### Added

- `qt_launch(program, library=...)`: start an application with the runtime
  preloaded (`LD_PRELOAD` on Linux, `DYLD_INSERT_LIBRARIES` on macOS), wait for
  its descriptor and attach. Accepts a macOS `.app` bundle. Not registered on
  Windows, which has no preload hook.
- `qt-commander` command line: `serve`, `doctor`, `install-artifacts`.
- Prebuilt injector archives per release, installed and checksum-verified by
  `qt-commander install-artifacts` instead of compiling the C++ runtime by hand.
- `scripts/package_artifacts.py` packages a plain CMake build tree into the
  artifact layout (used by the release workflow).
- `QT_COMMANDER_ARTIFACTS` selects the artifact root, so an installed wheel can
  keep artifacts in a per-user directory.
- Artifact manifests record a `source` block (`version`, `commit`, `describe`)
  taken from the CMake configure step, so an artifact is traceable to a commit
  even when the version alone cannot distinguish dev builds. `qt_target_info`
  and `doctor --pid` print it.

### Changed

- `qt_build` default build directory now follows the resolved source tree.
- One version everywhere: the git tag is the only source. `setuptools-scm`
  derives the package version from it, and CMake compiles it into the runtime,
  so `library_version` is no longer a second, drifting number (it was `2.1.0`
  in `hello` and `2.0.0` in the descriptor, while the package said `2.0.0` and
  the tags said `v0.8.0`).
- The licence is now **MIT**. It was `MIT AND Anti-996` up to v0.8.0, which PyPI
  reports as "Other" and many legal reviews cannot accept; previous releases
  keep their original terms. The anti-996 text is kept as a non-binding note.
- Package metadata carries readme, keywords, classifiers and project URLs.

### Fixed

- `src/library/agent.cpp` used `QFile::readLink()`, which exists in neither Qt 5
  nor Qt 6, so the POSIX scope probe never compiled on Linux or macOS. It now
  uses `QFile::symLinkTarget()`. CI caught this on its first real Linux build.
- Version/commit resolution moved from the top-level `CMakeLists.txt` into
  `src/CMakeLists.txt`: the linked test apps add `src/` to their own project,
  so they were compiling an empty version and the runtime reported `""`.
- The inject library's startup no longer polls for 10 s before giving up: it is
  started from a `Q_COREAPP_STARTUP_FUNCTION` when the loader preloads it, with
  the polling path kept for runtime injection into an already-running process.
- A Release target could be reported as `debug: true` when the loader `PATH`
  contained a full Qt kit `bin`, so a Debug injector was loaded and timed out
  waiting for `QCoreApplication`. The injected runtime's flavour now comes from
  the modules actually loaded into the process; a directory holding both Qt
  runtimes reports `debug: null` and artifact selection asks instead of guessing.

## [0.8.0] — 2026-11-10

### Added

- `qt_target_info` reports `loaded_injector`, `expected_artifact`,
  `injection_state`, `restart_required` and `detected_from`.
- `qt_attach` failures carry `error.reason`, `error.restart_required` and
  `error.details` (target snapshot, chosen artifact, loaded injector, expected
  artifact). An already mapped library is refused before injecting.
- `qt_build(for_pid=...)` derives Qt major version, toolchain, architecture,
  build type, Qt kit and `vcvars_path` from the target; `source_dir` is
  optional.
- `manifest.json` (schema 2) records the canonical `build_id`.

### Fixed

- Injection failure was reported after a 20 s wait with no diagnosis; the
  library status file is now polled, so the reason arrives in about 10 s.

## [0.7.0] — 2026-11-09

### Added

- Async task results: `qt_act`/`qt_call`/`qt_set` return
  `{"state": "running", "task_id": ...}` when the target is still inside the
  call, and `qt_task` collects the result. The queue is not blocked meanwhile.

## [0.6.1] — 2026-11-09

### Fixed

- `qt_batch` shares one deadline across steps; an exhausted budget returns the
  completed steps with `cause="batch_timeout"` instead of losing them.

## [0.6.0] — 2026-11-09

### Added

- Bounded source scans, background build jobs with `qt_build_status`, and
  module-based target discovery for processes without a descriptor.

## [0.5.1] — 2026-11-06

### Fixed

- QML click target preservation and toolchain detection from executable imports.

## [0.5.0] — 2026-11-06

### Added

- One nested, target-keyed artifact root instead of per-directory manifests.

## [0.4.0] — 2026-11-04

### Added

- `qt_processes` discovers running Qt targets without injecting.

## [0.3.2] — 2026-11-04

### Documentation

- Installation guide for linked and injection modes.
