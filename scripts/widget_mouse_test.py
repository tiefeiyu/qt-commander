"""Regression for the QWidget mouse surface (linked mode).

The QML probe app covers QML items and QQuickWindow targets; this one covers
the QWidget path, including `position` on wheel/hover and the held-button state
across press/release. Every assertion reads what the target widget recorded.
"""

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

from qt_commander.client import RpcClient, RpcError  # noqa: E402
from qt_commander.session import Session  # noqa: E402


def find_node(nodes, object_name):
    for node in nodes:
        if node.get("objectName") == object_name:
            return node
        found = find_node(node.get("children", []), object_name)
        if found:
            return found
    return None


async def wait_descriptor(process, rendezvous):
    for _ in range(100):
        files = list(rendezvous.glob(f"descriptor-{process.pid}.json"))
        if files:
            return json.loads(files[-1].read_text(encoding="utf-8"))
        if process.poll() is not None:
            raise RuntimeError(f"widget test app exited: {process.returncode}")
        await asyncio.sleep(0.2)
    raise RuntimeError("widget test app did not publish a descriptor")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--exe",
        default=str(ROOT / "build" / "linked-mingw5" / "qt-linked-test.exe"),
    )
    args = parser.parse_args()
    exe = Path(args.exe).resolve()
    if not exe.exists():
        raise SystemExit(f"missing test app: {exe}")

    rendezvous = Path(tempfile.mkdtemp(prefix="qtc-widgetmouse-"))
    env = dict(os.environ)
    env["QT_COMMANDER_RENDEZVOUS"] = str(rendezvous)
    process = subprocess.Popen(
        [str(exe)],
        cwd=str(exe.parent),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        descriptor = await wait_descriptor(process, rendezvous)
        client = await RpcClient.connect(
            "127.0.0.1", int(descriptor["port"]), descriptor["token"]
        )
        session = Session(
            descriptor["session_id"],
            int(descriptor["pid"]),
            client,
            client.hello,
        )

        found = await session.call(
            "query",
            {
                "where": {"object_name": "mouseProbe"},
                "props": ["text", "accessibleName"],
            },
        )
        node = find_node(found["tree"], "mouseProbe")
        assert node is not None, found
        probe_id = node["id"]
        width = node["rect"]["w"]
        height = node["rect"]["h"]

        async def probe():
            got = await session.call(
                "get",
                {
                    "target": {"id": probe_id},
                    "props": ["text", "accessibleName"],
                },
            )
            return got["props"]

        async def act(**params):
            return await session.call(
                "act", {"target": {"id": probe_id}, **params}
            )

        # position selects the point the wheel is delivered to; the widget sees
        # it in its own coordinates.
        await act(action="scroll", position={"x": 10, "y": 20}, dy=-120)
        after = await probe()
        assert after["accessibleName"] == "wheel 10 20", after
        assert after["text"] == "wheel 0,-120 mods=none", after

        # No position keeps the documented centre default.
        await act(action="scroll", dy=120)
        after = await probe()
        assert after["accessibleName"] == f"wheel {width // 2} {height // 2}", after

        # hover honours position as well, and still finishes with Leave.
        await act(action="hover", position={"x": 12, "y": 18})
        after = await probe()
        assert after["accessibleName"] == "hover 12 18", after
        assert "leave" in after["text"], after

        # press/release keep the held-button state across calls.
        pressed = await act(action="press")
        assert pressed.get("held_buttons") == ["left"], pressed
        released = await act(action="release")
        assert released.get("held_buttons") == [], released

        # A drag sends a press, several held moves and a release; the release
        # overwrites the text, so the last held move is recorded separately.
        started = time.monotonic()
        await act(
            action="drag",
            to={"x": width // 2, "y": height // 2 + 20},
            duration_ms=150,
        )
        drag_elapsed = time.monotonic() - started
        after = await probe()
        assert after["accessibleName"] == "move buttons=left", after
        # duration_ms is applied by pacing the move steps.
        assert drag_elapsed >= 0.12, drag_elapsed

        # context_menu reports the point it was raised at.
        await act(action="context_menu", position={"x": 10, "y": 20})
        after = await probe()
        assert "menu 1 at 10,20" in after["text"], after

        # A drop delivers target-side DnD events with file URLs.
        drop_file = Path(tempfile.gettempdir()) / "qtc-widget-drop.txt"
        drop_file.write_text("drop payload", encoding="utf-8")
        dropped = await act(action="drop", paths=[str(drop_file)])
        after = await probe()
        assert dropped.get("accepted") is True, dropped
        assert after["accessibleName"] == f"drop {drop_file.name}", after
        assert after["text"] == "dropped", after

        # The widget under the pointer may not accept drops; the platform
        # walks up to the nearest accepting ancestor and the synthetic drop
        # must do the same.
        parent_query = await session.call(
            "query", {"where": {"object_name": "dropParent"}}
        )
        parent_node = find_node(parent_query["tree"], "dropParent")
        assert parent_node is not None, parent_query
        dropped = await session.call(
            "act",
            {
                "target": {"id": parent_node["id"]},
                "action": "drop",
                "position": {"x": 50, "y": 20},
                "paths": [str(drop_file)],
            },
        )
        assert dropped.get("accepted") is True, dropped
        got = await session.call(
            "get",
            {
                "target": {"id": parent_node["id"]},
                "props": ["accessibleName"],
            },
        )
        assert got["props"]["accessibleName"] == f"drop {drop_file.name}", got

        # Widget-backed virtual items do not implement position and have no
        # keyboard/text surface; reject instead of silently clicking.
        tabs = await session.call(
            "query", {"where": {"object_name": "mainTabs"}}
        )
        tabs_node = find_node(tabs["tree"], "mainTabs")
        assert tabs_node is not None, tabs
        listed = await session.call(
            "items", {"owner": tabs_node["id"], "limit": 10}
        )
        assert listed["items"], listed
        tab_id = listed["items"][0]["id"]
        for params, code in (
            (
                {"action": "click", "position": {"x": 5, "y": 5}},
                "E_INVALID_ARGUMENT",
            ),
            ({"action": "key", "keys": ["Tab"]}, "E_NOT_IMPLEMENTED"),
            ({"action": "type", "text": "x"}, "E_NOT_IMPLEMENTED"),
        ):
            try:
                await session.call("act", {"target": {"id": tab_id}, **params})
            except RpcError as exc:
                assert exc.code == code, (params, exc.code)
            else:
                raise AssertionError(
                    f"virtual item accepted {params['action']} unexpectedly"
                )

        await session.close()
        print(
            "widget-mouse regression: OK",
            f"probe={width}x{height}",
        )
    finally:
        process.terminate()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill()


if __name__ == "__main__":
    asyncio.run(main())
