"""サーバーのプレビューページ(会話中の映像だけ。PREVIEW_TOKEN 未設定なら無効)。"""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from tests.helpers import ESP32, THINKLET, RecordingFactory, example, headers, make_app
from tests.test_server_session import wait_for
from thinklet_agent_server.preview.store import PreviewStore

TOKEN = "t" * 16
JPEG = b"\xff\xd8frame\xff\xd9"
AUTH = ("anyone", TOKEN)


# ------------------------------------------------------------------ PreviewStore
def test_store_keeps_only_latest_and_clears():
    s = PreviewStore()
    assert s.get("a") is None
    s.update("a", b"1", 10.0)
    s.update("a", b"2", 11.0)
    assert s.get("a") == (b"2", 11.0)
    s.clear("a")
    assert s.get("a") is None
    s.clear("a")  # 無くても例外にならない


# ------------------------------------------------------------------ 無効・認証
def test_routes_do_not_exist_without_token():
    with TestClient(make_app()) as c:
        for path in ("/preview", "/preview/status.json", f"/preview/{ESP32}.jpg"):
            assert c.get(path, auth=AUTH).status_code == 404


def test_short_token_disables_preview():
    with TestClient(make_app(preview_token="short")) as c:
        assert c.get("/preview", auth=("u", "short")).status_code == 404


def test_requires_basic_auth_with_challenge():
    with TestClient(make_app(preview_token=TOKEN)) as c:
        r = c.get("/preview")
        assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Basic")
        assert c.get("/preview", auth=("u", "x" * 16)).status_code == 401
        assert c.get(f"/preview/{ESP32}.jpg").status_code == 401
        assert c.get("/preview/status.json").status_code == 401
        ok = c.get("/preview", auth=AUTH)
        assert ok.status_code == 200 and ok.headers["content-type"].startswith("text/html")
        assert ok.headers["cache-control"] == "no-store"
        assert ok.headers["x-content-type-options"] == "nosniff"


def test_unknown_device_is_404_and_no_frame_is_404():
    with TestClient(make_app(preview_token=TOKEN)) as c:
        assert c.get("/preview/nobody.jpg", auth=AUTH).status_code == 404
        assert c.get(f"/preview/{ESP32}.jpg", auth=AUTH).status_code == 404


# ------------------------------------------------------------------ フレームの流れ
def conversing_esp32(c):
    ws = c.websocket_connect("/v1/ws", headers=headers(ESP32))
    ws.__enter__()
    ws.send_json(example("hello-esp32"))
    ws.receive_json()
    ws.send_json({"type": "conversation.start"})
    assert ws.receive_json()["type"] == "conversation.started"
    return ws


def test_stream_frame_is_served_and_cleared_when_conversation_ends():
    with TestClient(make_app(RecordingFactory(), preview_token=TOKEN)) as c:
        ws = conversing_esp32(c)
        ws.send_bytes(b"\x03" + JPEG)
        wait_for(lambda: c.get(f"/preview/{ESP32}.jpg", auth=AUTH).status_code == 200)
        r = c.get(f"/preview/{ESP32}.jpg", auth=AUTH)
        assert r.content == JPEG and r.headers["content-type"] == "image/jpeg"
        assert r.headers["cache-control"] == "no-store"
        assert r.headers["x-content-type-options"] == "nosniff"
        st = c.get("/preview/status.json", auth=AUTH).json()
        dev = next(d for d in st["devices"] if d["id"] == ESP32)
        assert dev["online"] and dev["in_conversation"] and dev["frame_age_s"] is not None
        ws.send_json({"type": "conversation.stop"})
        wait_for(lambda: c.get(f"/preview/{ESP32}.jpg", auth=AUTH).status_code == 404)
        ws.__exit__(None, None, None)


def test_frame_is_cleared_on_disconnect():
    with TestClient(make_app(RecordingFactory(), preview_token=TOKEN)) as c:
        ws = conversing_esp32(c)
        ws.send_bytes(b"\x03" + JPEG)
        wait_for(lambda: c.get(f"/preview/{ESP32}.jpg", auth=AUTH).status_code == 200)
        ws.__exit__(None, None, None)
        wait_for(lambda: c.get(f"/preview/{ESP32}.jpg", auth=AUTH).status_code == 404)


def test_snapshot_0x04_is_not_shown_in_preview():
    with TestClient(make_app(RecordingFactory(), preview_token=TOKEN)) as c:
        ws = conversing_esp32(c)
        ws.send_bytes(b"\x04" + JPEG)  # 保留中の呼び出しがなくても、プレビューには出さない
        time.sleep(0.2)
        assert c.get(f"/preview/{ESP32}.jpg", auth=AUTH).status_code == 404
        ws.__exit__(None, None, None)


def test_frames_outside_conversation_are_not_kept():
    with TestClient(make_app(RecordingFactory(), preview_token=TOKEN)) as c:
        with c.websocket_connect("/v1/ws", headers=headers(ESP32)) as ws:
            ws.send_json(example("hello-esp32"))
            ws.receive_json()
            ws.send_bytes(b"\x03" + JPEG)  # Standby
            time.sleep(0.2)
            assert c.get(f"/preview/{ESP32}.jpg", auth=AUTH).status_code == 404


def test_status_lists_devices_with_names_and_offline():
    with TestClient(make_app(preview_token=TOKEN)) as c:
        st = c.get("/preview/status.json", auth=AUTH).json()
        ids = {d["id"]: d for d in st["devices"]}
        assert THINKLET in ids and ESP32 in ids
        assert ids[ESP32]["name"] and ids[ESP32]["online"] is False
        assert ids[ESP32]["frame_age_s"] is None
        assert "token" not in str(st)


def test_html_uses_textcontent_and_encodes_ids():
    with TestClient(make_app(preview_token=TOKEN)) as c:
        html = c.get("/preview", auth=AUTH).text
    assert "textContent" in html and "innerHTML" not in html
    assert "encodeURIComponent" in html


def test_replaced_connection_does_not_leave_or_erase_frames():
    with TestClient(make_app(RecordingFactory(), preview_token=TOKEN)) as c:
        old = conversing_esp32(c)
        old.send_bytes(b"\x03" + JPEG)
        wait_for(lambda: c.get(f"/preview/{ESP32}.jpg", auth=AUTH).status_code == 200)
        with c.websocket_connect("/v1/ws", headers=headers(ESP32)) as new:  # 同じ ID で置き換え
            new.send_json(example("hello-esp32"))
            new.receive_json()
            # 新しい接続は会話していない。古い映像は、配信も保持もしない
            wait_for(lambda: c.get(f"/preview/{ESP32}.jpg", auth=AUTH).status_code == 404)
        old.__exit__(None, None, None)
