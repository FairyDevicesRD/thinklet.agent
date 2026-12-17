from fastapi.testclient import TestClient

from tests.helpers import make_app
from thinklet_agent_server.main import PROTOCOL_REVISION


def test_healthz():
    res = TestClient(make_app()).get("/healthz")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["protocol_revision"] == PROTOCOL_REVISION


async def test_loop_lag_monitor_warns_when_the_event_loop_is_blocked(caplog):
    import asyncio
    import logging
    import time

    from thinklet_agent_server.main import monitor_loop_lag

    caplog.set_level(logging.WARNING, logger="thinklet_agent_server.main")
    task = asyncio.create_task(monitor_loop_lag(interval=0.05, warn=0.1))
    await asyncio.sleep(0.01)
    time.sleep(0.4)  # ブロッキング処理
    await asyncio.sleep(0.1)
    task.cancel()
    assert any("イベントループが" in r.getMessage() for r in caplog.records)


async def test_loop_lag_monitor_is_quiet_when_the_loop_is_free(caplog):
    import asyncio
    import logging

    from thinklet_agent_server.main import monitor_loop_lag

    caplog.set_level(logging.WARNING, logger="thinklet_agent_server.main")
    task = asyncio.create_task(monitor_loop_lag(interval=0.02, warn=0.2))
    await asyncio.sleep(0.2)
    task.cancel()
    assert not caplog.records


def test_settings_from_env_reads_timeouts():
    from thinklet_agent_server.config import Settings

    s = Settings.from_env({"TOOL_TIMEOUT_MS": "5000", "CONVERSATION_IDLE_TIMEOUT_MS": "30000"})
    assert (s.tool_timeout_ms, s.conversation_idle_timeout_ms) == (5000, 30000)
    d = Settings.from_env({})
    assert (d.tool_timeout_ms, d.conversation_idle_timeout_ms) == (15000, 120000)
