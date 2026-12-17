"""rev4: image ツール(take_photo)の写真の保存(PhotoStore、ToolBridge、デバイス間操作)。"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.helpers import example, headers, make_app
from tests.test_remote import call_device, calls_script, response, scenario, start_and_trigger
from tests.test_server_session import wait_for
from thinklet_agent_server.photos.store import PhotoStore, safe_device_dir
from thinklet_agent_server.protocol.messages import ToolDecl
from thinklet_agent_server.session import tool_bridge
from thinklet_agent_server.session.tool_bridge import ToolBridge

JPEG = b"\xff\xd8photo\xff\xd9"


# ------------------------------------------------------------------ PhotoStore
def test_safe_device_dir_uses_allowlist():
    assert safe_device_dir("aa:bb:cc:dd:ee:ff") == "aa-bb-cc-dd-ee-ff"
    assert safe_device_dir("thinklet-001") == "thinklet-001"
    assert safe_device_dir("a/b\\c d") == "a-b-c-d"
    assert safe_device_dir("アトム") == "---"


@pytest.mark.parametrize("bad", ["", ".", ".."])
def test_safe_device_dir_rejects_dot_names(bad):
    with pytest.raises(ValueError):
        safe_device_dir(bad)


async def test_save_writes_jpeg_under_device_dir_and_returns_relative_path(tmp_path):
    store = PhotoStore(tmp_path / "photos")
    rel, n = await store.save("aa:bb:cc:dd:ee:ff", JPEG)
    assert n == len(JPEG)
    p = Path(rel)
    assert not p.is_absolute() and p.parts[0] == "aa-bb-cc-dd-ee-ff" and p.suffix == ".jpg"
    assert (tmp_path / "photos" / rel).read_bytes() == JPEG
    # 一時ファイルは残らない
    assert [f.name for f in (tmp_path / "photos" / p.parts[0]).iterdir()] == [p.name]


async def test_save_never_overwrites_same_millisecond(tmp_path, monkeypatch):
    store = PhotoStore(tmp_path)
    monkeypatch.setattr(store, "_stamp", lambda: "20260101-000000-000")
    a, _ = await store.save("d", b"one")
    b, _ = await store.save("d", b"two")
    assert a != b
    assert (tmp_path / a).read_bytes() == b"one" and (tmp_path / b).read_bytes() == b"two"


# ------------------------------------------------------------------ ToolBridge(単体)
class FakeSession:
    tag = "t"

    def __init__(self, tmp_path, tools=(), timeout_ms=1000) -> None:
        self.settings = SimpleNamespace(tool_timeout_ms=timeout_ms)
        self.out: list[dict] = []
        self.device = SimpleNamespace(id="aa:bb:cc:dd:ee:ff")
        self.hello = SimpleNamespace(tools=list(tools))
        self.manager = SimpleNamespace(photos=PhotoStore(tmp_path))

    async def send(self, msg) -> None:
        self.out.append(msg)

    async def send_error(self, code, message, fatal=False) -> None:
        self.out.append({"type": "error", "code": code})


PHOTO = ToolDecl(name="take_photo", remote=True, image=True)


async def settle() -> None:
    await asyncio.sleep(0.01)


async def test_image_tool_saves_photo_and_hides_image_from_gemini(tmp_path):
    s = FakeSession(tmp_path, [PHOTO])
    tb = ToolBridge(s)
    task = asyncio.create_task(tb.call("take_photo", {}))
    await settle()
    assert tb.on_snapshot(JPEG) is True
    tb.on_tool_result("c-1", True, {"shot": 1}, None)
    out = await task
    assert out.ok and out.snapshot is None  # 画像は呼び出し元にも Gemini にも渡さない
    assert out.result["bytes"] == len(JPEG)
    assert (tmp_path / out.result["path"]).read_bytes() == JPEG
    assert set(out.result) == {"path", "bytes"}


async def test_image_tool_ok_without_0x04_is_a_failure(tmp_path):
    tb = ToolBridge(FakeSession(tmp_path, [PHOTO]))
    task = asyncio.create_task(tb.call("take_photo", {}))
    await settle()
    tb.on_tool_result("c-1", True, None, None)
    out = await task
    assert (out.ok, out.error) == (False, "photo was not received")
    assert list(tmp_path.iterdir()) == []


async def test_image_tool_failure_result_passes_through(tmp_path):
    tb = ToolBridge(FakeSession(tmp_path, [PHOTO]))
    task = asyncio.create_task(tb.call("take_photo", {}))
    await settle()
    tb.on_tool_result("c-1", False, None, "camera busy")
    assert (await task).error == "camera busy"


async def test_save_failure_is_a_failed_result(tmp_path):
    s = FakeSession(tmp_path, [PHOTO])
    s.manager.photos = PhotoStore(tmp_path / "file")
    (tmp_path / "file").write_text("x")  # ディレクトリを作れない
    tb = ToolBridge(s)
    task = asyncio.create_task(tb.call("take_photo", {}))
    await settle()
    tb.on_snapshot(JPEG)
    tb.on_tool_result("c-1", True, None, None)
    out = await task
    assert (out.ok, out.error) == (False, "could not save the photo")


async def test_take_snapshot_still_returns_image_for_gemini(tmp_path):
    tb = ToolBridge(FakeSession(tmp_path, [PHOTO]))
    task = asyncio.create_task(tb.call("take_snapshot", {}))
    await settle()
    tb.on_snapshot(JPEG)
    tb.on_tool_result("c-1", True, {"a": 1}, None)
    out = await task
    assert out.snapshot == JPEG and out.result == {"a": 1}
    assert list(tmp_path.iterdir()) == []  # 保存しない


async def test_undeclared_tool_does_not_take_0x04(tmp_path):
    tb = ToolBridge(FakeSession(tmp_path, [PHOTO]))
    task = asyncio.create_task(tb.call("set_volume", {}))
    await settle()
    assert tb.on_snapshot(JPEG) is False
    tb.on_tool_result("c-1", True, None, None)
    await task


async def test_image_tools_are_serialized_per_device(tmp_path):
    s = FakeSession(tmp_path, [PHOTO])
    tb = ToolBridge(s)
    t1 = asyncio.create_task(tb.call("take_photo", {}))
    t2 = asyncio.create_task(tb.call("take_snapshot", {}))  # 種類をまたいでも 1 件ずつ
    await settle()
    assert [m["call_id"] for m in s.out] == ["c-1"]  # 2 件目はまだ送らない
    tb.on_snapshot(JPEG)
    tb.on_tool_result("c-1", True, None, None)
    await t1
    await settle()
    assert [m["call_id"] for m in s.out] == ["c-1", "c-2"]
    tb.on_snapshot(JPEG)
    tb.on_tool_result("c-2", True, None, None)
    assert (await t2).snapshot == JPEG


async def test_late_0x04_after_timeout_is_not_taken_by_next_call(tmp_path, monkeypatch):
    """期限切れの後に遅れて届いた 0x04 が、次の image 呼び出しに付かない。"""
    monkeypatch.setattr(tool_bridge, "IMAGE_SETTLE_GRACE_S", 0.3)
    s = FakeSession(tmp_path, [PHOTO], timeout_ms=50)
    tb = ToolBridge(s)
    out1 = await tb.call("take_photo", {})
    assert out1.error == "tool_timeout"
    t2 = asyncio.create_task(tb.call("take_photo", {}, timeout_ms=2000))
    await asyncio.sleep(0.1)
    assert [m["call_id"] for m in s.out if m["type"] == "tool_call"] == ["c-1"]  # まだ送らない
    assert tb.on_snapshot(b"late") is False  # 保留がないので捨てられる
    tb.on_tool_result("c-1", True, None, None)  # 遅れた tool_result で、すぐ解ける
    await asyncio.sleep(0.05)
    assert [m["call_id"] for m in s.out if m["type"] == "tool_call"] == ["c-1", "c-2"]
    tb.on_snapshot(JPEG)
    tb.on_tool_result("c-2", True, None, None)
    out2 = await t2
    assert out2.ok and (tmp_path / out2.result["path"]).read_bytes() == JPEG


async def test_next_call_waits_only_grace_if_no_late_result(tmp_path, monkeypatch):
    monkeypatch.setattr(tool_bridge, "IMAGE_SETTLE_GRACE_S", 0.2)
    s = FakeSession(tmp_path, [PHOTO], timeout_ms=30)
    tb = ToolBridge(s)
    await tb.call("take_photo", {})
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    t2 = asyncio.create_task(tb.call("take_photo", {}, timeout_ms=30))
    await t2
    assert loop.time() - t0 >= 0.2  # 猶予を待ってから送った


async def test_cancelled_image_call_also_settles(tmp_path, monkeypatch):
    monkeypatch.setattr(tool_bridge, "IMAGE_SETTLE_GRACE_S", 0.2)
    s = FakeSession(tmp_path, [PHOTO])
    tb = ToolBridge(s)
    t1 = asyncio.create_task(tb.call("take_photo", {}))
    await settle()
    t1.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t1
    t2 = asyncio.create_task(tb.call("take_photo", {}))
    await asyncio.sleep(0.05)
    assert [m["call_id"] for m in s.out if m["type"] == "tool_call"] == ["c-1"]
    t2.cancel()


# ------------------------------------------------------------------ デバイス間操作(結合)
def test_remote_take_photo_is_saved_and_caller_gets_path_without_image(tmp_path):
    with scenario(calls_script(call_device(tool="take_photo", args={})), photo_dir=tmp_path) as (
        c,
        f,
        a,
        b,
    ):
        start_and_trigger(a)
        call = next_call(b)
        assert call["name"] == "take_photo"
        b.send_bytes(b"\x04" + JPEG)
        b.send_json({"type": "tool_result", "call_id": call["call_id"], "ok": True})
        r = response(f)
    assert r.image_jpeg is None  # 画像を呼び出し元に見せない
    res = r.response["result"]
    assert (tmp_path / res["path"]).read_bytes() == JPEG
    assert res["path"].startswith("aa-bb-cc-dd-ee-ff/")


def test_esp32_own_conversation_take_photo_is_saved(tmp_path):
    from fastapi.testclient import TestClient

    from tests.helpers import ESP32
    from tests.test_live_bridge import ScriptedFactory
    from thinklet_agent_server.live.bridge import ToolCallRequest

    async def script(ev):
        await ev.on_tool_calls([ToolCallRequest("g1", "take_photo", {})])

    factory = ScriptedFactory(script)
    with TestClient(make_app(factory, photo_dir=tmp_path)) as c:
        with c.websocket_connect("/v1/ws", headers=headers(ESP32)) as ws:
            ws.send_json(example("hello-esp32"))
            ws.receive_json()
            ws.send_json({"type": "conversation.start"})
            assert ws.receive_json()["type"] == "conversation.started"
            ws.send_bytes(b"\x01" + b"\x00\x00" * 640)
            call = next_call(ws)
            ws.send_bytes(b"\x04" + JPEG)
            ws.send_json({"type": "tool_result", "call_id": call["call_id"], "ok": True})
            wait_for(lambda: factory.bridge.tool_responses)
    (r,) = factory.bridge.tool_responses[0]
    assert r.image_jpeg is None
    assert (tmp_path / r.response["result"]["path"]).read_bytes() == JPEG


def next_call(ws) -> dict:
    import json

    while True:
        m = ws.receive()
        if m.get("text") and '"tool_call"' in m["text"]:
            return json.loads(m["text"])


def test_take_photo_is_not_listed_for_devices_without_camera():
    from tests.helpers import esp32_no_video_hello

    hello = esp32_no_video_hello()
    hello["tools"].append(
        {"name": "take_photo", "description": "撮影", "remote": True, "image": True}
    )
    from tests.test_remote import response as _resp  # noqa: F401

    with scenario(calls_script(ToolCallRequestList()), esp32_hello=hello) as (c, f, a, b):
        start_and_trigger(a)
        r = _resp(f)
    (dev,) = r.response["result"]["devices"]
    assert "take_photo" not in [t["name"] for t in dev["tools"]]


def ToolCallRequestList():
    from thinklet_agent_server.live.bridge import ToolCallRequest

    return ToolCallRequest("g1", "list_devices", {})


async def test_unrelated_late_result_does_not_release_settle(tmp_path, monkeypatch):
    """放棄した image 呼び出し以外の遅れた tool_result では、待ちを解かない。"""
    monkeypatch.setattr(tool_bridge, "IMAGE_SETTLE_GRACE_S", 0.4)
    s = FakeSession(tmp_path, [PHOTO], timeout_ms=30)
    tb = ToolBridge(s)
    await tb.call("set_volume", {})  # c-1(image ではない)。期限切れ
    await tb.call("take_photo", {})  # c-2。期限切れで、待ちを仕掛ける
    t3 = asyncio.create_task(tb.call("take_photo", {}, timeout_ms=2000))
    await asyncio.sleep(0.05)
    tb.on_tool_result("c-1", True, None, None)  # 無関係な遅れた結果
    await asyncio.sleep(0.05)
    assert [m["call_id"] for m in s.out if m["type"] == "tool_call"] == ["c-1", "c-2"]
    tb.on_tool_result("c-2", True, None, None)  # 放棄した呼び出しの結果で解ける
    await asyncio.sleep(0.05)
    assert [m["call_id"] for m in s.out if m["type"] == "tool_call"] == ["c-1", "c-2", "c-3"]
    tb.on_snapshot(JPEG)
    tb.on_tool_result("c-3", True, None, None)
    out = await t3
    assert (tmp_path / out.result["path"]).read_bytes() == JPEG


async def test_settle_waits_for_all_abandoned_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(tool_bridge, "IMAGE_SETTLE_GRACE_S", 0.15)
    s = FakeSession(tmp_path, [PHOTO], timeout_ms=30)
    tb = ToolBridge(s)
    await tb.call("take_photo", {})  # c-1 期限切れ
    await tb.call("take_photo", {})  # 猶予のあと c-2 を送り、期限切れ
    t3 = asyncio.create_task(tb.call("take_photo", {}, timeout_ms=2000))
    await asyncio.sleep(0.03)
    tb.on_tool_result("c-1", True, None, None)  # c-1 だけでは、c-2 の分が残る
    await asyncio.sleep(0.03)
    assert [m["call_id"] for m in s.out if m["type"] == "tool_call"] == ["c-1", "c-2"]
    tb.on_tool_result("c-2", True, None, None)
    await asyncio.sleep(0.05)
    assert [m["call_id"] for m in s.out if m["type"] == "tool_call"][-1] == "c-3"
    t3.cancel()
