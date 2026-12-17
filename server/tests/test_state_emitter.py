"""state / transcript の送出規則。Session は記録用の偽物。"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from tests.helpers import THINKLET, example, headers, make_app
from tests.test_live_bridge import ScriptedFactory
from tests.test_server_session import wait_for
from thinklet_agent_server.audio.codec import DownlinkFramer
from thinklet_agent_server.audio.pacer import Pacer
from thinklet_agent_server.session.state_emitter import StateEmitter

F40 = b"\x00\x00" * 960  # pcm16 24kHz 40ms


class FakeSession:
    def __init__(self, codec: str = "pcm16") -> None:
        self.tag = "t"
        self.hello = SimpleNamespace(audio=SimpleNamespace(codec=codec))
        self.out: list = []  # 送った順(dict か bytes)
        self.touched = 0
        self.transport = self
        self.ended = None

    async def send(self, msg) -> None:
        self.out.append(msg)

    async def send_bytes(self, data: bytes) -> None:
        self.out.append(data)

    async def send_error(self, code, message, fatal=False) -> None:
        self.out.append(("error", code))

    async def end_conversation(self, reason: str) -> None:
        self.ended = reason

    def touch(self) -> None:
        self.touched += 1


def states(s: FakeSession) -> list[str]:
    return [m["state"] for m in s.out if isinstance(m, dict) and m["type"] == "state"]


def kinds(s: FakeSession) -> list[str]:
    out = []
    for m in s.out:
        if isinstance(m, bytes):
            out.append("audio")
        elif m["type"] == "state":
            out.append(m["state"])
        elif m["type"] == "transcript":
            out.append(f"{m['role']}{'!' if m['final'] else ''}")
        else:
            out.append(m["type"])
    return out


class SyncEmitter:
    """各通知のあと、送出キューを空にして、送った順を決まったものにする。"""

    def __init__(self, s: FakeSession, codec: str = "pcm16") -> None:
        self.pacer = Pacer(self._audio, s.send)
        self.e = StateEmitter(s, self.pacer, DownlinkFramer(codec, 24000, 60))
        self.s = s

    async def _audio(self, packet: bytes) -> None:
        self.s.out.append(packet)

    def __getattr__(self, name):
        fn = getattr(self.e, name)
        if not callable(fn):
            return fn

        async def call(*a):
            r = fn(*a)
            if asyncio.iscoroutine(r):
                r = await r
            await self.pacer.drain()
            return r

        return call


@pytest.fixture
def em():
    s = FakeSession()
    return SyncEmitter(s), s


async def test_normal_turn_order_listening_after_audio(em):
    e, s = em
    await e.on_activity_start()
    await e.on_user_transcript("音量を 下げて")
    await e.on_activity_end()
    await e.on_audio(F40)
    await e.on_audio(F40)
    await e.on_agent_transcript("はい")
    await e.on_turn_complete()
    expected = ["user!", "thinking", "speaking", "audio", "audio", "agent", "agent!", "listening"]
    assert kinds(s) == expected
    assert s.out[0]["text"] == "音量を下げて"
    assert all(m["turn_id"] == 1 for m in s.out if isinstance(m, dict) and "turn_id" in m)


async def test_thinking_is_optional(em):
    e, s = em
    await e.on_audio(F40)  # ACTIVITY_END を受けずに話し始めた
    await e.on_turn_complete()
    assert states(s) == ["speaking", "listening"]


async def test_state_is_not_repeated(em):
    e, s = em
    await e.on_activity_end()
    await e.on_activity_end()
    await e.on_audio(F40)
    await e.on_audio(F40)
    assert states(s) == ["thinking", "speaking"]


async def test_no_listening_while_tool_call_is_pending(em):
    e, s = em
    await e.on_activity_start()
    await e.on_activity_end()  # thinking
    await e.tool_call_started("c1")
    await e.on_turn_complete()  # Live は、ツール呼び出しの時点で turnComplete を送る
    assert states(s) == ["thinking"]
    await e.tool_call_done("c1")
    await e.on_audio(F40)  # ツール応答の後に話し始める
    await e.on_turn_complete()
    assert states(s) == ["thinking", "speaking", "listening"]


async def test_tool_call_without_prior_activity_end_sends_thinking(em):
    e, s = em
    await e.tool_call_started("c1")
    assert states(s) == ["thinking"]


async def test_speaking_continues_while_tool_runs(em):
    e, s = em
    await e.on_audio(F40)  # 「調べます」
    await e.tool_call_started("c1")  # すでに speaking なので thinking にしない
    await e.on_turn_complete()
    assert states(s) == ["speaking"]


async def test_interrupted_flushes_then_listens_immediately(em):
    e, s = em
    await e.on_audio(F40)
    await e.on_agent_transcript("途中")
    await e.on_interrupted()
    assert kinds(s)[-4:] == ["agent", "agent!", "audio.flush", "listening"]


async def test_interrupted_while_tool_pending_still_listens(em):
    e, s = em
    await e.tool_call_started("c1")
    await e.on_interrupted()
    assert states(s) == ["thinking", "listening"]


async def test_turn_id_follows_activity_start_not_arrival_order(em):
    e, s = em
    await e.on_activity_start()  # turn 1
    await e.on_activity_end()
    await e.on_activity_start()  # turn 2(前のターンの文字起こしが遅れて届く)
    await e.on_user_transcript("1つ目")
    assert s.out[-1]["turn_id"] == 2  # 直近の ACTIVITY_START に結びつく(到着順の仕様)


async def test_agent_transcript_is_cumulative_and_resets_per_turn(em):
    e, s = em
    await e.on_agent_transcript("日本 の")
    await e.on_agent_transcript(" 歴史")
    await e.on_turn_complete()
    texts = [(m["text"], m["final"]) for m in s.out if isinstance(m, dict) and "text" in m]
    assert texts == [("日本の", False), ("日本の歴史", False), ("日本の歴史", True)]
    await e.on_agent_transcript("次")
    assert s.out[-1]["text"] == "次"


async def test_turn_complete_without_agent_text_sends_no_transcript(em):
    e, s = em
    await e.on_turn_complete()
    assert kinds(s) == []


async def test_opus_downlink_is_encoded_into_frame_sized_packets():
    s = FakeSession(codec="opus")
    e = SyncEmitter(s, codec="opus")
    await e.on_audio(b"\x00\x00" * 1440 * 2 + b"\x00\x00" * 100)  # 60ms × 2 + 端数
    packets = [m for m in s.out if isinstance(m, bytes)]
    assert len(packets) == 2 and all(0 < len(p) < 400 for p in packets)
    await e.on_turn_complete()  # 端数が無音で埋められて、送り切られる
    packets = [m for m in s.out if isinstance(m, bytes)]
    assert len(packets) == 3
    assert states(s) == ["speaking", "listening"]


async def test_audio_is_flushed_on_interrupt_and_listening_sent_directly():
    s = FakeSession()
    sent = []
    pacer = Pacer(lambda b: _record(sent, b), s.send, lead_ms=60)  # 先行量を小さくして、溜める
    e = StateEmitter(s, pacer, DownlinkFramer("pcm16", 24000, None))
    for _ in range(10):  # 400ms 分。先行 60ms を超えた分は、キューに残る
        await e.on_audio(F40)
    await asyncio.sleep(0.02)
    assert pacer.pending > 0
    await e.on_interrupted()
    assert pacer.pending == 0
    assert kinds(s)[-1] == "listening" and kinds(s)[-2] == "audio.flush"
    await pacer.close()


async def _record(sent: list, b: bytes) -> None:
    sent.append(b)


async def test_live_closed_ends_conversation_with_error(em):
    e, s = em
    await e.on_closed(ConnectionError("1011"))
    assert ("error", "live_unavailable") in s.out
    assert s.ended == "error"


async def test_activity_touches_idle_timer(em):
    e, s = em
    await e.on_activity_start()
    await e.on_audio(F40)
    assert s.touched == 2


# ------------------------------------------------------------------ 無操作タイムアウト(結合)
def test_idle_timeout_counts_agent_speech_as_activity():
    async def script(ev):
        for _ in range(4):  # 0.4 秒、エージェントが話し続ける(タイムアウトは 0.25 秒)
            await ev.on_audio(F40)
            import asyncio

            await asyncio.sleep(0.1)

    with TestClient(make_app(ScriptedFactory(script), conversation_idle_timeout_ms=250)) as c:
        with c.websocket_connect("/v1/ws", headers=headers()) as ws:
            ws.send_json(example("hello-thinklet"))
            ws.receive_json()
            ws.send_json({"type": "conversation.start"})
            ws.receive_json()
            t0 = time.monotonic()
            ws.send_bytes(b"\x01" + b"\x00\x00" * 640)
            msgs = []
            while True:
                m = ws.receive()
                if m.get("text") and '"conversation.ended"' in m["text"]:
                    break
                msgs.append(m)
            elapsed = time.monotonic() - t0
            assert elapsed >= 0.45  # 発話中は終わらない(発話がなければ 0.25 秒で終わる)
            wait_for(lambda: not c.app.state.manager.sessions[THINKLET].in_conversation)


# ------------------------------------------------------------------ 手動中断
async def test_manual_interrupt_finalizes_transcript_flushes_and_discards(em):
    e, s = em
    await e.on_audio(F40)
    await e.on_agent_transcript("途中")
    await e.manual_interrupt()
    texts = [(m["text"], m["final"]) for m in s.out if isinstance(m, dict) and "text" in m]
    assert texts[-1] == ("途中", True)  # 中断で、途中までの文字起こしが確定する
    assert kinds(s)[-2:] == ["audio.flush", "listening"]
    n = len(s.out)
    await e.on_interrupted()  # Gemini の interrupted。flush は繰り返してよい
    await e.on_audio(F40)  # 中断の後の音声は、捨てる
    await e.on_agent_transcript("捨てる")
    assert len(s.out) == n + 1 and s.out[-1] == {"type": "audio.flush"}
    await e.on_turn_complete()  # 中断されたターンの終わり。まだ、短い応答が続くかもしれない
    await e.on_audio(F40)  # 中断テキストへの短い応答も、捨てる
    assert not any(isinstance(m, bytes) for m in s.out[n:])
    await e.on_turn_complete()  # 2回目: 破棄の終わり
    await e.on_audio(F40)  # 次のターンの音声は、通常どおり
    assert states(s)[-1] == "speaking"
    assert isinstance(s.out[-1], bytes)


async def test_discard_ends_after_tail_window_without_second_turn_complete(em, monkeypatch):
    from thinklet_agent_server.session import state_emitter

    monkeypatch.setattr(state_emitter, "DISCARD_TAIL_S", 0.05)
    e, s = em
    await e.manual_interrupt()
    await e.on_turn_complete()
    await e.on_audio(F40)
    assert states(s) == [] and not any(isinstance(m, bytes) for m in s.out)  # 窓の中は捨てる
    await asyncio.sleep(0.08)
    await e.on_audio(F40)  # モデルが静かだった: 窓の後は、通常どおり
    assert states(s)[-1] == "speaking"


async def test_barge_in_finalizes_previous_agent_transcript_before_new_turn(em):
    e, s = em
    await e.on_activity_start()
    await e.on_agent_transcript("長い話")
    await e.on_activity_start()  # ACTIVITY_START が interrupted より先に届いた
    final = [m for m in s.out if isinstance(m, dict) and m.get("final") and m["role"] == "agent"]
    assert final == [
        {"type": "transcript", "turn_id": 1, "role": "agent", "text": "長い話", "final": True}
    ]
    await e.on_user_transcript("割り込み")
    assert s.out[-1]["turn_id"] == 2


async def test_is_busy_covers_user_speech_agent_turn_and_tools(em):
    e, s = em
    assert e.e.is_busy() is False
    await e.on_activity_start()
    assert e.e.is_busy() is True  # ユーザーが話している
    await e.on_activity_end()
    await e.on_turn_complete()
    assert e.e.is_busy() is False
    await e.on_audio(F40)
    assert e.e.is_busy() is True  # エージェントが話している
    await e.on_turn_complete()
    await e.tool_call_started("c1")
    assert e.e.is_busy() is True  # ツール待ち
    await e.tool_call_done("c1")
    await e.on_turn_complete()  # ツール呼び出しのターンの終わり(飲み込まれる)
    assert e.e.is_busy() is True  # まだ、応答を待っている
    await e.on_audio(F40)
    await e.on_turn_complete()
    assert e.e.is_busy() is False


async def test_reconnect_mid_turn_returns_to_listening(em):
    e, s = em
    await e.on_audio(F40)
    await e.on_agent_transcript("話の途中")
    await e.on_reconnected()
    assert states(s)[-1] == "listening"
    assert [m["final"] for m in s.out if isinstance(m, dict) and "text" in m][-1] is True


async def test_reconnect_keeps_state_while_tool_is_pending(em):
    e, s = em
    await e.tool_call_started("c1")
    await e.on_reconnected()
    assert states(s) == ["thinking"]


async def test_whitespace_only_fragment_is_not_sent_as_transcript(em):
    e, s = em
    await e.on_agent_transcript("\n")
    assert s.out == []


async def test_discard_also_ends_when_user_starts_speaking(em):
    e, s = em
    await e.manual_interrupt()
    await e.on_activity_start()
    await e.on_audio(F40)
    assert states(s)[-1] == "speaking"


async def test_blank_agent_transcript_is_not_sent(em):
    e, s = em
    await e.on_agent_transcript("\n")
    await e.on_turn_complete()
    assert not any(isinstance(m, dict) and m["type"] == "transcript" and m["final"] for m in s.out)


async def test_session_limit_error_is_reported_as_session_limit(em):
    from thinklet_agent_server.live.bridge import SessionLimitError

    e, s = em
    await e.on_closed(SessionLimitError("x"))
    assert ("error", "session_limit") in s.out and s.ended == "error"


# ------------------------------------------------------------------ ツールが速く返るとき
async def test_fast_tool_response_before_turn_complete_does_not_send_listening(em):
    """Live は、ツール呼び出しの時点の turnComplete を送る。応答が速いと、それが応答の後に届く。"""
    e, s = em
    await e.on_activity_end()  # thinking
    await e.tool_call_started("c1")
    await e.tool_call_done("c1")  # クライアントが、数十 ms で返した
    await e.on_turn_complete()  # ツール呼び出しのターンの終わり(遅れて届く)
    assert states(s) == ["thinking"]  # listening にしない(半二重のマイクが開いてしまう)
    await e.on_audio(F40)
    await e.on_turn_complete()
    assert states(s) == ["thinking", "speaking", "listening"]


async def test_turn_complete_after_answer_audio_is_not_swallowed_when_live_sent_none(em):
    e, s = em
    await e.tool_call_started("c1")
    await e.tool_call_done("c1")
    await e.on_audio(F40)  # ツールの turnComplete が来ないまま、応答が始まった
    await e.on_turn_complete()  # これは応答の終わり
    assert states(s) == ["thinking", "speaking", "listening"]


async def test_turn_complete_swallow_applies_only_once(em):
    e, s = em
    await e.tool_call_started("c1")
    await e.tool_call_done("c1")
    await e.on_turn_complete()  # 飲み込む
    await e.on_turn_complete()  # 次は通常
    assert states(s) == ["thinking", "listening"]


async def test_flush_downlink_flushes_pacer_inside_frame_lock(em):
    e, _ = em
    held: list[bool] = []
    real_flush = e.e.pacer.flush

    def flush() -> None:
        held.append(e.e._frame_lock.locked())  # エンコード中のパケットが flush のあとに積まれない
        real_flush()

    e.e.pacer.flush = flush
    await e.on_interrupted()
    assert held == [True]


async def test_on_closed_ends_conversation_even_if_sending_the_error_fails():
    # 切断済みの WebSocket への送信が例外になっても、会話の登録を解放する(先勝ちの締め出し防止)
    class BrokenSession(FakeSession):
        async def send_error(self, code, message, fatal=False) -> None:
            raise ConnectionError("closed")

    s = BrokenSession()
    pacer = Pacer(lambda b: _record([], b), s.send)
    e = StateEmitter(s, pacer, DownlinkFramer("pcm16", 24000, None))
    await e.on_closed(ConnectionError("1011"))
    assert s.ended == "error"
    await pacer.close()
