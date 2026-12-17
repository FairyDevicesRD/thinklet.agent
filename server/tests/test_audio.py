"""Opus、フレーム化、pacer、半二重。"""

from __future__ import annotations

import asyncio
import math
import struct
import time

from fastapi.testclient import TestClient

from tests.helpers import ESP32, example, headers, make_app
from tests.test_live_bridge import ScriptedFactory
from tests.test_server_session import wait_for
from thinklet_agent_server.audio.codec import DownlinkFramer, OpusDecoder, OpusEncoder
from thinklet_agent_server.audio.pacer import Pacer


def sine(ms: int, rate: int = 24000, amp: int = 8000) -> bytes:
    n = rate * ms // 1000
    return b"".join(struct.pack("<h", int(amp * math.sin(i / 9))) for i in range(n))


def rms(pcm: bytes) -> float:
    xs = struct.unpack(f"<{len(pcm) // 2}h", pcm)
    return math.sqrt(sum(x * x for x in xs) / len(xs))


# ------------------------------------------------------------------ codec
def test_opus_round_trip_is_one_packet_per_frame_and_small():
    enc, dec = OpusEncoder(24000, 60), OpusDecoder(24000, 60)
    pcm = sine(60)
    pkt = enc.encode(pcm)
    assert 0 < len(pkt) <= 400  # 24kbps の固定なので、約180バイト
    out = dec.decode(pkt)
    assert len(out) == len(pcm)


def test_opus_cbr_packet_size_is_stable():
    enc = OpusEncoder(24000, 60)
    sizes = {len(enc.encode(sine(60, amp=a))) for a in (200, 4000, 12000)}
    assert max(sizes) - min(sizes) <= 2  # CBR(AUTO や VBR ではない)


def test_opus_decoder_conceals_lost_and_broken_packets():
    dec = OpusDecoder(24000, 60)
    good = dec.decode(OpusEncoder(24000, 60).encode(sine(60)))
    assert rms(good) > 100
    for bad in (b"", b"\xff\x00garbage-garbage"):
        out = dec.decode(bad)
        assert len(out) == len(good)  # 無音か補間で、長さは保つ
    assert dec.lost == 2


def test_opus_works_for_all_frame_lengths_and_16khz_uplink():
    for rate, ms in ((24000, 20), (24000, 40), (24000, 60), (16000, 60)):
        pkt = OpusEncoder(rate, ms).encode(sine(ms, rate))
        assert len(OpusDecoder(rate, ms).decode(pkt)) == rate * ms // 1000 * 2


def test_framer_pcm16_splits_into_40ms_and_carries_remainder():
    f = DownlinkFramer("pcm16", 24000, None)
    assert f.frame_ms == 40
    frames = f.push(b"\x00\x00" * 2000)  # 1920 バイト×2 を超える
    assert [len(x) for x in frames] == [1920, 1920][: len(frames)] and len(frames) == 2
    assert f.push(b"\x00\x00" * 50) == []
    (last,) = f.flush()
    assert len(last) == 1920
    assert f.flush() == []


def test_framer_opus_uses_declared_frame_ms():
    f = DownlinkFramer("opus", 24000, 20)
    assert f.frame_ms == 20
    assert len(f.push(sine(60))) == 3


def test_framer_reset_drops_remainder():
    f = DownlinkFramer("pcm16", 24000, None)
    f.push(b"\x00\x00" * 100)
    f.reset()
    assert f.flush() == []


# ------------------------------------------------------------------ pacer
async def test_pacer_never_runs_ahead_of_real_time_plus_lead():
    sent: list[tuple[float, int]] = []
    t0 = time.monotonic()
    lead_ms, frame_ms, n = 100, 20, 20

    async def send_audio(b: bytes) -> None:
        sent.append((time.monotonic() - t0, len(sent) + 1))

    async def send_control(m) -> None: ...

    p = Pacer(send_audio, send_control, lead_ms=lead_ms)
    for _ in range(n):
        p.enqueue_audio(b"x", frame_ms)
    await p.drain()
    await p.close()
    assert len(sent) == n
    for t, k in sent:
        ahead_ms = k * frame_ms - t * 1000  # 送った音声の長さ - 経過時間
        assert ahead_ms <= lead_ms + frame_ms + 15  # タイマーの誤差
    assert sent[-1][0] >= (n * frame_ms - lead_ms - frame_ms) / 1000 - 0.02  # 実際に待った


async def test_pacer_without_lead_sends_immediately_in_order():
    out: list = []

    async def a(b):
        out.append(b)

    async def c(m):
        out.append(m["n"])

    p = Pacer(a, c, lead_ms=None)
    p.enqueue_audio(b"1", 1000)
    p.enqueue_control({"n": 2})
    p.enqueue_audio(b"3", 1000)
    await p.drain()
    await p.close()
    assert out == [b"1", 2, b"3"]


async def test_pacer_control_message_goes_after_all_audio_of_the_turn():
    out: list = []

    async def a(b):
        out.append("audio")

    async def c(m):
        out.append(m["type"])

    p = Pacer(a, c, lead_ms=40)
    for _ in range(5):
        p.enqueue_audio(b"x", 20)
    p.enqueue_control({"type": "state"})
    await p.drain()
    await p.close()
    assert out == ["audio"] * 5 + ["state"]


async def test_pacer_flush_discards_queue_and_waiting_item():
    out: list = []

    async def a(b):
        out.append(b)

    async def c(m):
        out.append(m["n"])

    p = Pacer(a, c, lead_ms=20)
    for i in range(10):
        p.enqueue_audio(bytes([i]), 100)  # 1秒分。先頭の1〜2個以外は待つ
    p.enqueue_control({"n": "listening"})
    await asyncio.sleep(0.03)
    dropped = p.flush()
    assert dropped >= 8
    p.enqueue_audio(b"new", 20)
    await asyncio.wait_for(p.drain(), 1.0)  # 古い待ちに引きずられない
    await p.close()
    assert b"new" in out and "listening" not in out
    assert len([x for x in out if isinstance(x, bytes)]) <= 4


async def test_pacer_on_sent_runs_after_send():
    order: list = []

    async def a(b):
        order.append("audio")

    async def c(m):
        order.append("ctl")

    p = Pacer(a, c)
    p.enqueue_audio(b"x", 10)
    p.enqueue_control({"type": "state"}, on_sent=lambda: order.append("sent"))
    await p.drain()
    await p.close()
    assert order == ["audio", "ctl", "sent"]


# ------------------------------------------------------------------ 結合: opus + 半二重(ESP32)
def esp32_session(script, steps, **settings):
    factory = ScriptedFactory(script)
    with TestClient(make_app(factory, **settings)) as c:
        with c.websocket_connect("/v1/ws", headers=headers(ESP32)) as ws:
            ws.send_json(example("hello-esp32"))
            ack = ws.receive_json()
            assert ack["audio_down"]["codec"] == "opus"
            ws.send_json({"type": "conversation.start"})
            assert ws.receive_json() == {"type": "conversation.started", "mode": "half_duplex"}
            steps(ws, factory, c.app.state.manager.sessions[ESP32])
    return factory


def opus_up(ms: int = 60) -> bytes:
    return b"\x01" + OpusEncoder(24000, ms).encode(sine(ms))


def test_esp32_uplink_opus_is_decoded_to_pcm_at_client_rate():
    async def script(ev): ...

    def steps(ws, factory, session):
        ws.send_bytes(opus_up())
        ws.send_bytes(opus_up())
        wait_for(lambda: len(factory.bridge.audio) == 2)

    factory = esp32_session(script, steps)
    assert [(len(p), r) for p, r in factory.bridge.audio] == [(2880, 24000)] * 2
    assert rms(factory.bridge.audio[0][0]) > 100  # デコードされた音になっている


def test_esp32_downlink_is_opus_packets_and_listening_comes_after_them():
    async def script(ev):
        await ev.on_activity_end()
        await ev.on_audio(sine(600))  # 60ms × 10
        await ev.on_turn_complete()

    def steps(ws, factory, session):
        ws.send_bytes(opus_up())
        msgs = []
        while not (msgs and msgs[-1] == {"type": "state", "state": "listening"}):
            m = ws.receive()
            if m.get("bytes") is not None:
                msgs.append(m["bytes"])
            else:
                import json

                msgs.append(json.loads(m["text"]))
        packets = [m for m in msgs if isinstance(m, bytes)]
        assert len(packets) == 10
        assert all(p[0] == 0x02 and 100 < len(p) < 400 for p in packets)
        states = [m["state"] for m in msgs if isinstance(m, dict)]
        assert states == ["thinking", "speaking", "listening"]
        # 先行量の制限(downlink_lead_ms=1000): 600ms 分は、待たずに送られる

    esp32_session(script, steps)


def test_half_duplex_discards_uplink_while_speaking_then_accepts_after_listening():
    gate = {}

    async def script(ev):
        if not gate.get("spoke"):
            gate["spoke"] = True
            await ev.on_audio(sine(120))  # speaking(まだ listening にしない)
        else:
            await ev.on_turn_complete()

    def steps(ws, factory, session):
        ws.send_bytes(opus_up())  # 1個目: listening 中なので受理 → 応答で speaking になる
        wait_for(lambda: len(factory.bridge.audio) == 1)
        wait_for(lambda: session.conversation.emitter.delivered_state == "speaking")
        before = session.dropped_frames
        ws.send_bytes(opus_up())  # speaking の間: 破棄
        wait_for(lambda: session.dropped_frames == before + 1)
        assert len(factory.bridge.audio) == 1
        # ターンの終わり: listening が届くまで、サーバーは次の 0x01 を受けない。届いたら受理する
        session.conversation.emitter.delivered_state = "listening"
        ws.send_bytes(opus_up())
        wait_for(lambda: len(factory.bridge.audio) == 2)

    esp32_session(script, steps)


def test_open_mode_does_not_discard_uplink_while_speaking():
    async def script(ev):
        await ev.on_audio(sine(120))

    factory = ScriptedFactory(script)
    with TestClient(make_app(factory)) as c:
        with c.websocket_connect("/v1/ws", headers=headers(ESP32)) as ws:
            ws.send_json(example("hello-esp32"))
            ws.receive_json()
            ws.send_json({"type": "conversation.start", "mode": "open"})
            ws.receive_json()
            session = c.app.state.manager.sessions[ESP32]
            ws.send_bytes(opus_up())
            wait_for(lambda: session.conversation.emitter.delivered_state == "speaking")
            ws.send_bytes(opus_up())
            wait_for(lambda: len(factory.bridge.audio) == 2)
