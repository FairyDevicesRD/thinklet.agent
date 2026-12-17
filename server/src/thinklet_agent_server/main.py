"""thinklet.agent.server のエントリポイント(FastAPI、`/v1/ws`)。"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import time
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Response, WebSocket
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse
from starlette.websockets import WebSocketDisconnect

from thinklet_agent_server.config import (
    CLOSE_UNSUPPORTED_VERSION,
    PROTOCOL_VERSION,
    ROOT,
    Settings,
    load_dotenv,
)
from thinklet_agent_server.devices.registry import DeviceRegistry
from thinklet_agent_server.live.bridge import LiveFactory, gemini_live_factory, stub_live_factory
from thinklet_agent_server.photos.store import PhotoStore
from thinklet_agent_server.preview.page import PAGE
from thinklet_agent_server.session.manager import SessionManager
from thinklet_agent_server.session.session import ProtocolViolation, Session

log = logging.getLogger(__name__)

PROTOCOL_REVISION = "1.0-rev4"  # protocol/PROTOCOL_REVISION と一致させる(tests で確認)
PREVIEW_TOKEN_MIN_LEN = 16
_basic = HTTPBasic(auto_error=False)  # 注釈から参照するので、モジュール直下に置く
NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


LOOP_LAG_INTERVAL_S = 0.5  # イベントループの遅れを測る間隔
LOOP_LAG_WARN_S = 1.0  # これを超えて遅れたら警告する(WebSocket の ping の応答が遅れる原因になる)


async def monitor_loop_lag(interval: float = LOOP_LAG_INTERVAL_S, warn: float = LOOP_LAG_WARN_S):
    """イベントループが詰まっていないかを見る。keepalive ping timeout の切り分け用。"""
    while True:
        started = time.monotonic()
        await asyncio.sleep(interval)
        lag = time.monotonic() - started - interval
        if lag > warn:
            log.warning("イベントループが %.1f 秒遅れました(ブロッキング処理の疑い)", lag)


class WebSocketTransport:
    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws

    async def send_text(self, data: str) -> None:
        await self.ws.send_text(data)

    async def send_bytes(self, data: bytes) -> None:
        await self.ws.send_bytes(data)

    async def close(self, code: int, reason: str = "") -> None:
        await self.ws.close(code, reason)


def create_app(
    settings: Settings | None = None,
    registry: DeviceRegistry | None = None,
    live_factory: LiveFactory | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    registry = registry or DeviceRegistry.load(settings.devices_file)
    if live_factory is None:
        if settings.google_cloud_project:
            log.info(
                "Gemini: model=%s location=%s voice=%s",
                settings.gemini_live_model,
                settings.google_cloud_location,
                settings.gemini_live_voice or "(既定)",
            )
            live_factory = gemini_live_factory(settings)
        else:
            log.warning("GOOGLE_CLOUD_PROJECT が未設定です。Gemini には接続しません(スタブ)")
            live_factory = stub_live_factory
    factory = live_factory
    manager = SessionManager(registry, settings.audit_log_args, PhotoStore(settings.photo_dir))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        lag_task = asyncio.get_running_loop().create_task(monitor_loop_lag())
        yield
        lag_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await lag_task
        for s in list(manager.sessions.values()):
            await s.cleanup()

    app = FastAPI(title="thinklet-agent-server", lifespan=lifespan)
    app.state.manager = manager
    app.state.registry = registry

    @app.get("/healthz")
    def healthz() -> dict[str, object]:
        return {
            "status": "ok",
            "protocol_revision": PROTOCOL_REVISION,
            "sessions": len(manager.sessions),
        }

    _register_preview(app, settings, manager, registry)

    @app.websocket("/v1/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        h = ws.headers
        auth = h.get("authorization", "")
        token = auth[len("Bearer ") :] if auth.startswith("Bearer ") else None
        device = registry.authenticate(h.get("device-id"), token)
        if device is None:
            log.warning("認証失敗: Device-Id=%s", h.get("device-id"))
            await ws.send_denial_response(
                PlainTextResponse("認証に失敗しました\n", status_code=401)
            )
            return
        await ws.accept()
        if h.get("protocol-version") != PROTOCOL_VERSION:
            await ws.close(CLOSE_UNSUPPORTED_VERSION, "Protocol-Version は 1 です")
            return
        session = Session(
            WebSocketTransport(ws), device, manager, settings, factory, h.get("client-id")
        )
        connected_at = time.monotonic()
        await manager.register(session)
        log.info("[%s] 接続(Client-Id=%s)", session.tag, session.client_id or "-")
        try:
            while True:
                event = await ws.receive()
                if event["type"] == "websocket.disconnect":
                    # code=1005(クローズのフレームなし)は、クライアントが先に閉じた場合と、
                    # サーバーが ping の無応答で閉じた場合の、どちらにも出る。経過時間で見分ける
                    log.info(
                        "[%s] WebSocket 切断 code=%s reason=%r 接続から %.1f 秒",
                        session.tag,
                        event.get("code"),
                        event.get("reason"),
                        time.monotonic() - connected_at,
                    )
                    break
                if event.get("text") is not None:
                    await session.handle_text(event["text"])
                elif event.get("bytes") is not None:
                    await session.handle_bytes(event["bytes"])
        except (WebSocketDisconnect, ProtocolViolation):
            pass
        finally:
            await session.cleanup()

    return app


def _register_preview(
    app: FastAPI, settings: Settings, manager: SessionManager, registry: DeviceRegistry
) -> None:
    """プレビューのルート。`PREVIEW_TOKEN`(16 文字以上)が未設定なら、登録しない(404)。"""
    token = settings.preview_token
    if not token:
        return
    if len(token) < PREVIEW_TOKEN_MIN_LEN:
        log.error(
            "PREVIEW_TOKEN が %d 文字未満です。プレビューは無効にします", PREVIEW_TOKEN_MIN_LEN
        )
        return

    def authed(cred: Annotated[HTTPBasicCredentials | None, Depends(_basic)]) -> None:
        # ユーザー名は任意、パスワード = トークン。401 には WWW-Authenticate を付ける
        # (無いと、ブラウザが入力を求めない)
        if cred is None or not hmac.compare_digest(
            cred.password.encode("utf-8"), token.encode("utf-8")
        ):
            raise HTTPException(
                401, "認証が必要です", headers={"WWW-Authenticate": 'Basic realm="preview"'}
            )

    @app.get("/preview", dependencies=[Depends(authed)])
    def preview_page() -> HTMLResponse:
        return HTMLResponse(PAGE, headers=NO_STORE)

    @app.get("/preview/status.json", dependencies=[Depends(authed)])
    def preview_status() -> Response:
        now = time.monotonic()
        devices = []
        for cfg in registry.devices.values():
            sess = manager.sessions.get(cfg.id)
            frame = manager.preview.get(cfg.id)
            devices.append(
                {
                    "id": cfg.id,
                    "name": cfg.name,
                    "online": sess is not None and sess.hello is not None,
                    "in_conversation": sess is not None and sess.in_conversation,
                    "frame_age_s": None if frame is None else round(now - frame[1], 1),
                }
            )
        return JSONResponse({"devices": devices}, headers=NO_STORE)

    @app.get("/preview/{device_id}.jpg", dependencies=[Depends(authed)])
    def preview_frame(device_id: str) -> Response:
        sess = manager.sessions.get(device_id)
        in_conv = sess is not None and sess.in_conversation
        frame = manager.preview.get(device_id) if in_conv else None
        if frame is None:
            return Response(status_code=404, headers=NO_STORE)
        return Response(frame[0], media_type="image/jpeg", headers=NO_STORE)


def app_factory() -> FastAPI:
    """.env と環境変数から、アプリを作る。"""
    load_dotenv(ROOT / ".env")
    settings = Settings.from_env()
    logging.basicConfig(
        level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    return create_app(settings)


def __getattr__(name: str) -> FastAPI:
    # `uvicorn thinklet_agent_server.main:app` 用。import しただけでは devices.yaml を読まない。
    if name == "app":
        return app_factory()
    raise AttributeError(name)
