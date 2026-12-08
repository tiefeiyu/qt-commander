"""Regression for a pure QML/QQuickWindow target (no QWidget top-level)."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from qt_commander import ops
from qt_commander.client import RpcClient, RpcError
from qt_commander.session import Session


def find_qml(node, qml_id):
    if node.get("qml_id") == qml_id or node.get("objectName") == qml_id:
        return node
    for child in node.get("children", []):
        found = find_qml(child, qml_id)
        if found:
            return found
    return None


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--exe",
        default=str(ROOT / "build" / "qmlwindow-mingw5" / "qmlwindow-test.exe"),
    )
    args = parser.parse_args()
    exe = Path(args.exe).resolve()
    if not exe.exists():
        raise SystemExit(f"missing test app: {exe}")

    rendezvous = Path(tempfile.mkdtemp(prefix="qtc-qmlwindow-"))
    env = dict(os.environ)
    env["QT_COMMANDER_RENDEZVOUS"] = str(rendezvous)
    env.setdefault("QML2_IMPORT_PATH", r"C:\Software\Qt\5.15.2\mingw81_64\qml")
    process = subprocess.Popen(
        [str(exe)],
        cwd=str(exe.parent),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        descriptor = None
        for _ in range(100):
            files = list(rendezvous.glob(f"descriptor-{process.pid}.json"))
            if files:
                descriptor = json.loads(files[-1].read_text())
                break
            if process.poll() is not None:
                raise RuntimeError(f"QML test app exited: {process.returncode}")
            await asyncio.sleep(0.2)
        if descriptor is None:
            raise RuntimeError("QML test app did not publish a descriptor")

        client = await RpcClient.connect(
            "127.0.0.1", int(descriptor["port"]), descriptor["token"]
        )
        session = Session(
            descriptor["session_id"],
            int(descriptor["pid"]),
            client,
            client.hello,
        )
        windows = await session.call("windows", {"visible": True})
        assert windows["count"] == 1, windows
        window = windows["windows"][0]
        assert window["class"] == "QQuickWindow", window
        all_windows = await session.call("windows", {"include_hidden": True})
        assert all_windows["count"] == 2, all_windows
        hidden_windows = [
            item for item in all_windows["windows"] if not item["visible"]
        ]
        assert len(hidden_windows) == 1, all_windows
        assert hidden_windows[0]["objectName"] == "hiddenWindow", hidden_windows

        tree = await session.call(
            "query",
            {"scope": {"id": window["id"]}, "limit": 500, "props": ["text"]},
        )
        assert tree["count"] >= 5, tree
        action = find_qml(tree["tree"][0], "actionMouse")
        status = find_qml(tree["tree"][0], "statusLabel")
        field = find_qml(tree["tree"][0], "nameField")
        row3 = find_qml(tree["tree"][0], "click-row-3")
        click_result = find_qml(tree["tree"][0], "clickResult")
        call_probe = find_qml(tree["tree"][0], "callProbe")
        assert action and status and field and row3 and click_result and call_probe

        items = await session.call("items", {"owner": window["id"], "limit": 20})
        assert items["visible"] >= 1, items

        got = await session.call(
            "get", {"target": {"id": action["id"]}, "props": ["objectName"]}
        )
        assert got["props"]["objectName"] == "actionMouse", got

        clicked = await session.call(
            "act", {"target": {"id": action["id"]}, "action": "click"}
        )
        assert clicked["ok"] and clicked["dispatched"], clicked
        await asyncio.sleep(0.2)
        status_after = await session.call(
            "get", {"target": {"id": status["id"]}, "props": ["text"]}
        )
        assert status_after["props"]["text"] == "clicked", status_after

        row_click = await session.call(
            "act", {"target": {"id": row3["id"]}, "action": "click"}
        )
        assert row_click["ok"] and row_click["dispatched"], row_click
        await asyncio.sleep(0.2)
        row_result = await session.call(
            "get", {"target": {"id": click_result["id"]}, "props": ["text"]}
        )
        assert row_result["props"]["text"] == "row-3", row_result

        echoed = await session.call(
            "call",
            {
                "target": {"id": call_probe["id"]},
                "method": "echo",
                "args": ["hello"],
            },
        )
        assert echoed.get("result") == "hello", echoed
        await asyncio.sleep(0.2)
        echo_effect = await session.call(
            "get", {"target": {"id": click_result["id"]}, "props": ["text"]}
        )
        assert echo_effect["props"]["text"] == "hello", (echoed, echo_effect)

        typed = await session.call(
            "act",
            {
                "target": {"id": field["id"]},
                "action": "type",
                "text": "hello",
                "clear": True,
            },
        )
        assert typed.get("text_after") == "hello", typed
        typed_get = await session.call(
            "get", {"target": {"id": field["id"]}, "props": ["text"]}
        )
        assert typed_get["props"]["text"] == "hello", typed_get

        hidden_tree = await session.call(
            "query",
            {
                "where": {"qml_id": "hiddenField"},
                "include_hidden": True,
                "limit": 10,
            },
        )
        hidden = find_qml(hidden_tree["tree"][0], "hiddenField")
        assert hidden, hidden_tree
        hidden_id = hidden["id"]
        try:
            await session.call(
                "act",
                {
                    "target": {"id": hidden_id},
                    "action": "type",
                    "text": "nope",
                },
            )
        except RpcError as exc:
            assert exc.code == "E_HIDDEN", exc.code
        else:
            raise AssertionError("hidden type unexpectedly succeeded")
        hidden_typed = await session.call(
            "act",
            {
                "target": {"id": hidden_id},
                "action": "type",
                "text": "hidden-ok",
                "clear": True,
                "include_hidden": True,
            },
        )
        assert hidden_typed.get("text_after") == "hidden-ok", hidden_typed
        try:
            await session.call(
                "set",
                {"target": {"id": hidden_id}, "name": "text", "value": "nope"},
            )
        except RpcError as exc:
            assert exc.code == "E_HIDDEN", exc.code
        else:
            raise AssertionError("hidden set unexpectedly succeeded")
        hidden_set = await session.call(
            "set",
            {
                "target": {"id": hidden_id},
                "name": "text",
                "value": "set-hidden",
                "include_hidden": True,
            },
        )
        assert hidden_set.get("new") == "set-hidden", hidden_set

        # --- Mouse surface on QML items and QQuickWindow targets ---
        # Every probe writes an observable counter/state, so these assertions
        # check what the target application actually received rather than the
        # shape of the RPC reply.

        probe = find_qml(tree["tree"][0], "probeState")
        drag_thumb = find_qml(tree["tree"][0], "dragThumb")
        drag_mouse = find_qml(tree["tree"][0], "dragMouse")
        position_mouse = find_qml(tree["tree"][0], "positionMouse")
        hover_mouse = find_qml(tree["tree"][0], "hoverMouse")
        wheel_mouse = find_qml(tree["tree"][0], "wheelMouse")
        drop_area = find_qml(tree["tree"][0], "dropArea")
        assert all(
            [probe, drag_thumb, drag_mouse, position_mouse, hover_mouse,
             wheel_mouse, drop_area]
        ), "missing QML probe nodes"

        async def get_props(target_id, props):
            got = await session.call(
                "get", {"target": {"id": target_id}, "props": props}
            )
            return got["props"]

        async def act(params):
            return await session.call("act", params)

        async def counters():
            return await get_props(
                probe["id"],
                [
                    "dragPressCount",
                    "dragReleaseCount",
                    "dragMoveCount",
                    "leftClickCount",
                    "rightClickCount",
                    "hoverEnterCount",
                    "hoverLeaveCount",
                    "wheelCount",
                    "wheelDelta",
                    "dropEnterCount",
                    "dropCount",
                    "dropUrls",
                    "positionHit",
                    "positionX",
                    "rightPressButtons",
                ],
            )

        def center(rect):
            return {
                "x": rect["x"] + rect["w"] / 2.0,
                "y": rect["y"] + rect["h"] / 2.0,
            }

        # position={x,y} is element-relative and must actually be honoured on
        # a QML item: the two halves of positionArea report different hits.
        pos_result = await act(
            {
                "target": {"id": position_mouse["id"]},
                "action": "click",
                "position": {"x": 180, "y": 22},
            }
        )
        await asyncio.sleep(0.1)
        hit = await counters()
        assert abs(hit["positionX"] - 180) <= 1, (
            "position was ignored on a QML item: the click landed at x=%s"
            % hit["positionX"]
        )
        assert hit["positionHit"] == "right"
        # The reply echoes the converted scene point so the mapping is
        # inspectable, not just inferred from the click's effect.
        assert abs(
            pos_result["resolved"]["point"]["x"]
            - (position_mouse["rect"]["x"] + 180)
        ) <= 1, pos_result["resolved"]
        await act(
            {
                "target": {"id": position_mouse["id"]},
                "action": "click",
                "position": {"x": 20, "y": 22},
            }
        )
        await asyncio.sleep(0.1)
        hit = await counters()
        assert abs(hit["positionX"] - 20) <= 1, hit
        assert hit["positionHit"] == "left"

        # press/release are separate actions on a QML item and keep the held
        # button state across calls.
        before = await counters()
        pressed = await act({"target": {"id": drag_mouse["id"]}, "action": "press"})
        assert pressed.get("held_buttons") == ["left"], pressed
        assert (
            await get_props(drag_mouse["id"], ["pressed"])
        )["pressed"] is True, pressed
        after = await counters()
        assert after["dragPressCount"] == before["dragPressCount"] + 1
        released = await act(
            {"target": {"id": drag_mouse["id"]}, "action": "release"}
        )
        assert released.get("held_buttons") == [], released
        assert (
            await get_props(drag_mouse["id"], ["pressed"])
        )["pressed"] is False, released
        after = await counters()
        assert after["dragReleaseCount"] == before["dragReleaseCount"] + 1

        # Window targets: same mouse surface, positions in window coordinates.
        thumb_center = center(drag_thumb["rect"])
        before = await counters()
        wpressed = await act(
            {
                "target": {"id": window["id"]},
                "action": "press",
                "position": thumb_center,
            }
        )
        assert (
            await get_props(drag_mouse["id"], ["pressed"])
        )["pressed"] is True, wpressed
        await act(
            {
                "target": {"id": window["id"]},
                "action": "release",
                "position": thumb_center,
            }
        )
        after = await counters()
        assert after["dragPressCount"] == before["dragPressCount"] + 1
        assert after["dragReleaseCount"] == before["dragReleaseCount"] + 1

        y_before = (await get_props(drag_thumb["id"], ["y"]))["y"]
        await act(
            {
                "target": {"id": window["id"]},
                "action": "drag",
                "position": thumb_center,
                "to": {"x": thumb_center["x"], "y": thumb_center["y"] + 60},
            }
        )
        await asyncio.sleep(0.1)
        y_after = (await get_props(drag_thumb["id"], ["y"]))["y"]
        # A QML MouseArea.drag target is smoothed by default: Qt resets the
        # drag origin when the pointer crosses the platform drag threshold, so
        # the item lags the pointer by that threshold (a real user sees the
        # same). The drag must cover most of the requested distance.
        moved = y_after - y_before
        assert 45 <= moved <= 60, (y_before, y_after)

        # The locator form of `to`: the destination is an element, and its
        # scene centre becomes the pointer end (window coordinates here).
        fresh = await session.call(
            "query", {"scope": {"id": window["id"]}, "limit": 500}
        )
        fresh_thumb = find_qml(fresh["tree"][0], "dragThumb")
        fresh_track = find_qml(fresh["tree"][0], "dragTrack")
        assert fresh_thumb and fresh_track
        track_center = center(fresh_track["rect"])
        await act(
            {
                "target": {"id": window["id"]},
                "action": "drag",
                "position": center(fresh_thumb["rect"]),
                "to": {"qml_id": "dragTrack"},
            }
        )
        await asyncio.sleep(0.1)
        y_after = (await get_props(drag_thumb["id"], ["y"]))["y"]
        # Centring the thumb in the track means y = track centre - half height;
        # smoothing leaves it short by (up to) the platform drag threshold.
        expected = track_center["y"] - fresh_track["rect"]["y"] - 22
        assert expected - 15 <= y_after <= expected + 10, (
            expected,
            y_after,
        )

        # A locator that cannot be resolved uniquely keeps the reason: an
        # ambiguous match must say so (and list candidates), a hidden one must
        # say E_HIDDEN, not a generic E_NOT_FOUND.
        for qml_id, code in (
            ("duplicateItem", "E_AMBIGUOUS"),
            ("hiddenField", "E_HIDDEN"),
        ):
            try:
                await act(
                    {
                        "target": {"id": drag_mouse["id"]},
                        "action": "drag",
                        "to": {"qml_id": qml_id},
                    }
                )
            except RpcError as exc:
                assert exc.code == code, (qml_id, exc.code)
            else:
                raise AssertionError(f"drag to {qml_id} unexpectedly succeeded")

        # The same drag on the QML item itself: to={x,y} is item-local and the
        # move sequence must drive the drag.target over several steps.
        pre = await session.call(
            "query", {"scope": {"id": window["id"]}, "limit": 500}
        )
        pre_mouse = find_qml(pre["tree"][0], "dragMouse")
        assert pre_mouse
        y_before = (await get_props(drag_thumb["id"], ["y"]))["y"]
        moves_before = (await counters())["dragMoveCount"]
        started = time.monotonic()
        drag_result = await act(
            {
                "target": {"id": drag_mouse["id"]},
                "action": "drag",
                "to": {"x": 22, "y": 102},
                "duration_ms": 150,
            }
        )
        drag_elapsed = time.monotonic() - started
        await asyncio.sleep(0.1)
        y_after = (await get_props(drag_thumb["id"], ["y"]))["y"]
        # Same smoothing lag as the window drag; the move sequence itself must
        # be multi-step so drag handlers that integrate positions work.
        moved = y_after - y_before
        assert 62 <= moved <= 80, (y_before, y_after)
        assert (await counters())["dragMoveCount"] >= moves_before + 8
        # duration_ms is applied by pacing the move steps, not by teleporting.
        assert drag_elapsed >= 0.12, drag_elapsed
        # Both converted points are echoed: the scene start and the scene end.
        pre_center = center(pre_mouse["rect"])
        assert abs(
            drag_result["resolved"]["point"]["x"] - pre_center["x"]
        ) <= 1, drag_result["resolved"]
        assert abs(
            drag_result["resolved"]["to"]["x"]
            - (pre_mouse["rect"]["x"] + 22)
        ) <= 1, drag_result["resolved"]
        assert abs(
            drag_result["resolved"]["to"]["y"]
            - (pre_mouse["rect"]["y"] + 102)
        ) <= 1, drag_result["resolved"]

        # hover enters and leaves the item.
        before = await counters()
        await act({"target": {"id": hover_mouse["id"]}, "action": "hover"})
        await asyncio.sleep(0.1)
        after = await counters()
        assert after["hoverEnterCount"] > before["hoverEnterCount"], after
        assert after["hoverLeaveCount"] > before["hoverLeaveCount"], after

        before = await counters()
        await act(
            {
                "target": {"id": window["id"]},
                "action": "hover",
                "position": center(hover_mouse["rect"]),
            }
        )
        await asyncio.sleep(0.1)
        after = await counters()
        assert after["hoverEnterCount"] > before["hoverEnterCount"], after
        assert after["hoverLeaveCount"] > before["hoverLeaveCount"], after

        # wheel events reach the item under the pointer.
        before = await counters()
        await act({"target": {"id": wheel_mouse["id"]}, "action": "scroll", "dy": -120})
        await asyncio.sleep(0.1)
        after = await counters()
        assert after["wheelCount"] == before["wheelCount"] + 1, after
        assert after["wheelDelta"] == before["wheelDelta"] - 120, after

        before = await counters()
        await act(
            {
                "target": {"id": window["id"]},
                "action": "scroll",
                "position": center(wheel_mouse["rect"]),
                "dy": -240,
            }
        )
        await asyncio.sleep(0.1)
        after = await counters()
        assert after["wheelCount"] == before["wheelCount"] + 1, after
        assert after["wheelDelta"] == before["wheelDelta"] - 240, after

        # A synthetic drop delivers target-side DnD events with file URLs:
        # DragEnter/DragMove/Drop, exactly what a file-manager drop sends.
        drop_file = rendezvous / "qtc-drop-payload.txt"
        drop_file.write_text("drop payload", encoding="utf-8")
        before = await counters()
        dropped = await act(
            {
                "target": {"id": drop_area["id"]},
                "action": "drop",
                "paths": [str(drop_file)],
            }
        )
        await asyncio.sleep(0.1)
        after = await counters()
        assert dropped.get("accepted") is True, (dropped, after)
        assert after["dropCount"] == before["dropCount"] + 1, after
        assert after["dropEnterCount"] > before["dropEnterCount"], after
        assert drop_file.name in after["dropUrls"], after

        before = await counters()
        dropped = await act(
            {
                "target": {"id": window["id"]},
                "action": "drop",
                "position": center(drop_area["rect"]),
                "paths": [str(drop_file)],
            }
        )
        await asyncio.sleep(0.1)
        after = await counters()
        assert dropped.get("accepted") is True, dropped
        assert after["dropCount"] == before["dropCount"] + 1, after

        # context_menu on a QML item is a right click, not a silent left click.
        before = await counters()
        await act({"target": {"id": position_mouse["id"]}, "action": "context_menu"})
        await asyncio.sleep(0.1)
        after = await counters()
        assert after["rightClickCount"] == before["rightClickCount"] + 1, after
        assert after["leftClickCount"] == before["leftClickCount"], after

        before = await counters()
        await act(
            {
                "target": {"id": window["id"]},
                "action": "context_menu",
                "position": center(position_mouse["rect"]),
            }
        )
        await asyncio.sleep(0.1)
        after = await counters()
        assert after["rightClickCount"] == before["rightClickCount"] + 1, after
        assert after["leftClickCount"] == before["leftClickCount"], after

        # A right click while the left button is held must carry both in the
        # buttons mask: press and release are separate actions, so the held
        # state has to reach the context-menu click.
        before = await counters()
        await act({"target": {"id": position_mouse["id"]}, "action": "press"})
        await act(
            {"target": {"id": position_mouse["id"]}, "action": "context_menu"}
        )
        after = await counters()
        assert after["rightPressButtons"] == 3, after  # LeftButton | RightButton
        assert after["rightClickCount"] == before["rightClickCount"] + 1, after
        await act({"target": {"id": position_mouse["id"]}, "action": "release"})

        # context_menu=true appends the menu request to a plain click, matching
        # the widget path's click + QContextMenuEvent pair.
        before = await counters()
        await act(
            {
                "target": {"id": position_mouse["id"]},
                "action": "click",
                "context_menu": True,
            }
        )
        await asyncio.sleep(0.1)
        after = await counters()
        assert after["leftClickCount"] == before["leftClickCount"] + 1, after
        assert after["rightClickCount"] == before["rightClickCount"] + 1, after

        before = await counters()
        await act(
            {
                "target": {"id": window["id"]},
                "action": "click",
                "position": center(position_mouse["rect"]),
                "context_menu": True,
            }
        )
        await asyncio.sleep(0.1)
        after = await counters()
        assert after["leftClickCount"] == before["leftClickCount"] + 1, after
        assert after["rightClickCount"] == before["rightClickCount"] + 1, after

        shot = await ops.screenshot(
            session, max_width=800, annotate="all", max_labels=12
        )
        assert shot.result["width"] > 0 and len(shot.binary) > 0
        assert shot.result["annotate_shown"] > 0

        element = await ops.screenshot(
            session, target={"id": action["id"]}, max_width=0, annotate="none"
        )
        assert element.result["width"] > 0 and element.result["height"] > 0

        await session.close()
        print(
            "qml-window regression: OK",
            f"tree={tree['count']}",
            f"shot={shot.result['width']}x{shot.result['height']}",
            f"element={element.result['width']}x{element.result['height']}",
        )
    finally:
        process.terminate()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill()


if __name__ == "__main__":
    asyncio.run(main())
