"""手動中断、go_away / 切断からの再接続(再開ハンドル)。"""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient
from google.genai import types

from tests.helpers import example, headers, make_app
from tests.test_live_bridge import (
    Events,
    FakeConnect,
    FakeLiveSession,
    ScriptedFactory,
    audio_msg,
)
from tests.test_server_session import wait_for
from thinklet_agent_server.live.bridge import (
    MANUAL_INTERRUPT_TEXT,
    GeminiLiveBridge,
    SessionLimitError,
)
from thinklet_agent_server.live.config_builder import build_live_config


# ------------------------------------------------------------------ 手動中断(結合)
def test_interrupt_flushes_client_and_tells_gemini():
    async def script(ev):
        await ev.on_audio(b"\x00\x00" * 960 * 3)  # speaking

    factory = ScriptedFactory(script)
    with TestClient(make_app(factory)) as c:
        with c.websocket_connect("/v1/ws", headers=headers()) as ws:
            ws.send_json(example("hello-thinklet"))
            ws.receive_json()
            ws.send_json({"type": "conversation.start"})
            ws.receive_json()
            ws.send_bytes(b"\x01" + b"\x00\x00" * 640)
            while ws.receive().get("text") != '{"type": "state", "state": "speaking"}':
                pass
            ws.send_json({"type": "interrupt"})
            seen = []
            while True:
                m = ws.receive()
                if m.get("text"):
                    seen.append(m["text"])
                    if '"listening"' in m["text"]:
                        break
            assert '{"type": "audio.flush"}' in seen
            wait_for(lambda: factory.bridge.interrupts == 1)


def test_interrupt_outside_conversation_is_ignored():
    factory = ScriptedFactory(lambda ev: asyncio.sleep(0))
    with TestClient(make_app(factory)) as c:
        with c.websocket_connect("/v1/ws", headers=headers()) as ws:
            ws.send_json(example("hello-thinklet"))
            ws.receive_json()
            ws.send_json({"type": "interrupt"})
            ws.send_json({"type": "conversation.start"})
            assert (
                ws.receive_json()["type"] == "conversation.started"
            )  # 何も届かず、エラーにもならない


# ------------------------------------------------------------------ Bridge: 手動中断の送信
class SeqClient:
    """connect() のたびに、用意した接続を順に返す。"""

    def __init__(self, *connects: FakeConnect) -> None:
        self.connects = list(connects)
        self.calls: list[types.LiveConnectConfig] = []
        self.aio = self
        self.live = self

    def connect(self, model: str, config):
        self.calls.append(config)
        return self.connects.pop(0)


class FakeSession2(FakeLiveSession):
    def __init__(self, turns) -> None:
        super().__init__(turns)
        self.client_content: list = []

    async def send_client_content(self, turns, turn_complete) -> None:
        self.client_content.append((turns, turn_complete))


def make_bridge(*sessions: FakeSession2, error_after: int | None = None):
    connects = [FakeConnect(s) for s in sessions]
    events = Events()
    client = SeqClient(*connects)
    b = GeminiLiveBridge(client, "m", build_live_config("p", []), events, "t")
    return b, events, client, connects


def resumption(handle: str, resumable: bool = True) -> types.LiveServerMessage:
    return types.LiveServerMessage(
        session_resumption_update=types.LiveServerSessionResumptionUpdate(
            new_handle=handle, resumable=resumable
        )
    )


def go_away(seconds: int) -> types.LiveServerMessage:
    return types.LiveServerMessage(go_away=types.LiveServerGoAway(time_left=f"{seconds}s"))


async def test_send_interrupt_sends_text_with_turn_complete():
    s1 = FakeSession2([])
    b, _, _, _ = make_bridge(s1)
    await b.open()
    await b.send_interrupt()
    await b.close()
    ((turns, turn_complete),) = s1.client_content
    assert turn_complete is True and turns.role == "user"
    assert turns.parts[0].text == MANUAL_INTERRUPT_TEXT == "（ボタンで中断しました）"


# ------------------------------------------------------------------ Bridge: 再接続
async def test_go_away_waits_while_busy_then_reconnects_with_latest_handle():
    s1 = FakeSession2([[resumption("h1"), resumption("h2"), go_away(30)]])
    s2 = FakeSession2([[audio_msg(b"\x01\x00")]])
    b, events, client, connects = make_bridge(s1, s2)
    events.busy = True  # エージェントが話している(ターンの途中)
    await b.open()
    await asyncio.sleep(0.5)
    assert b.reconnects == 0  # ターンの切れ目まで待つ
    events.busy = False
    await asyncio.sleep(0.5)
    assert b.reconnects == 1
    assert ("on_reconnected",) in events.log
    assert client.calls[1].session_resumption.handle == "h2"  # 直近のハンドル
    assert connects[0].exited  # 古い接続は閉じる
    assert ("on_audio", b"\x01\x00") in events.log  # 新しい接続の通知が届く
    await b.send_audio(b"\x00\x00", 24000)  # 送信は新しい接続へ
    assert len(s2.sent) == 1 and not s1.sent
    await b.close()


async def test_go_away_reconnects_immediately_when_time_is_short():
    s1 = FakeSession2([[resumption("h1"), go_away(3)]])
    s2 = FakeSession2([])
    b, events, _, _ = make_bridge(s1, s2)
    events.busy = True  # ずっと話している。time_left が短いので、待たずに再接続する
    await b.open()
    await asyncio.sleep(0.4)
    assert b.reconnects == 1
    await b.close()


async def test_connection_loss_recovers_with_handle():
    class Dies(FakeSession2):
        async def receive(self):
            for m in self.turns.pop(0):
                yield m
            raise ConnectionError("1000 Session exceeded maximum allowed duration")

    s1 = Dies([[resumption("h1")]])
    s2 = FakeSession2([[audio_msg(b"\x02\x00")]])
    b, events, _, _ = make_bridge(s1, s2)
    await b.open()
    await asyncio.sleep(0.4)
    assert b.reconnects == 1
    assert ("on_audio", b"\x02\x00") in events.log
    assert not any(e[0] == "on_closed" for e in events.log)  # クライアントには知らせない
    await b.close()


async def test_reconnect_failure_reports_session_limit():
    class Dies(FakeSession2):
        async def receive(self):
            for m in self.turns.pop(0):
                yield m
            raise ConnectionError("1000")

    s1 = Dies([[resumption("h1")]])
    b, events, _, _ = make_bridge(
        s1,
        FakeConnect(None, error=RuntimeError("down")),
    )
    # FakeConnect を直接渡すため、作り直す
    connects = [
        FakeConnect(s1),
        FakeConnect(None, RuntimeError("down")),
        FakeConnect(None, RuntimeError("down")),
    ]
    client = SeqClient(*connects)
    events = Events()
    b = GeminiLiveBridge(client, "m", build_live_config("p", []), events, "t")
    await b.open()
    await asyncio.sleep(0.5)
    closed = [e for e in events.log if e[0] == "on_closed"]
    assert len(closed) == 1 and isinstance(closed[0][1], SessionLimitError)
    await b.close()


async def test_audio_during_reconnect_is_dropped_not_sent_to_old_session():
    s1 = FakeSession2([])
    b, _, _, _ = make_bridge(s1)
    await b.open()
    b._reconnecting = True
    await b.send_audio(b"\x00\x00", 24000)
    assert s1.sent == []
    b._reconnecting = False
    await b.close()


async def test_close_during_go_away_wait_cancels_cleanly():
    s1 = FakeSession2([[resumption("h1"), go_away(60)]])
    b, events, client, _ = make_bridge(s1)
    events.busy = True
    await b.open()
    await asyncio.sleep(0.1)  # turnComplete を待っている
    await b.close()
    assert client.calls and len(client.calls) == 1  # 再接続しない


async def test_on_reconnected_is_notified_before_new_receive_loop_starts():
    s1 = FakeSession2([[resumption("h1"), go_away(30)]])
    s2 = FakeSession2([[audio_msg(b"\x01\x00")]])
    b, events, _, _ = make_bridge(s1, s2)

    async def slow_reconnected() -> None:
        await asyncio.sleep(0.2)  # 通知の間に、新しい受信ループが動いていないこと
        events.log.append(("on_reconnected",))

    events.on_reconnected = slow_reconnected
    await b.open()
    await asyncio.sleep(1.0)
    names = [e[0] for e in events.log]
    # 新しい応答を、リセットが巻き込まない
    assert names.index("on_reconnected") < names.index("on_audio")
    await b.close()
