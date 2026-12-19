"""Unix-socket client for the independent macOS Mihomo TUN daemon."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx
if __package__:
    from . import portable
else:
    import portable
from fastapi import HTTPException

DEFAULT_SOCKET = Path(os.getenv("MIHOMO_WEB_SOCKET", "/var/run/mihomo-web.sock"))


def socket_path() -> Path | None:
    return DEFAULT_SOCKET if DEFAULT_SOCKET.is_socket() else None


def client(timeout: float = 8.0) -> httpx.AsyncClient:
    sock = socket_path()
    if not sock:
        raise HTTPException(503, "本机 Mihomo TUN 守护服务未运行")
    return httpx.AsyncClient(
        base_url="http://localhost",
        transport=httpx.AsyncHTTPTransport(uds=str(sock), retries=2),
        trust_env=False,
        timeout=timeout,
    )


async def request(method: str, path: str, timeout: float = 8.0, **kwargs: Any) -> Any:
    try:
        if portable.engine or portable.controller:
            return await portable.request(method, path, timeout, **kwargs)
        async with client(timeout=timeout) as upstream:
            resp = await upstream.request(method, path, **kwargs)
        payload = resp.json() if resp.content else None
        if not resp.is_success:
            detail = (payload or {}).get("detail") or (payload or {}).get("message") or f"Mihomo 请求失败 ({resp.status_code})"
            raise HTTPException(resp.status_code, detail)
        return payload
    except HTTPException:
        raise
    except (httpx.HTTPError, ValueError, TypeError, OSError) as exc:
        raise HTTPException(502, f"无法连接本机 Mihomo 服务: {exc}") from exc


async def engine_state() -> dict[str, Any]:
    return await request("GET", "/engine/state", timeout=5.0)


async def engine_control(action: str, source: dict[str, Any] | None = None) -> Any:
    st = await engine_state()
    body: dict[str, Any] = {"action": action, "revision": st["revision"]}
    if source is not None:
        body["source"] = source
    return await request("POST", "/engine/control", json=body, timeout=80.0)


async def engine_validate(source: dict[str, Any]) -> Any:
    return await request("POST", "/engine/validate", json={"source": source}, timeout=45.0)


def proxy_url():
    port = portable.mixed_port if portable.engine or portable.controller else 7891
    if not port:
        raise HTTPException(409, '当前内核未开启 HTTP 或混合代理端口')
    return f'http://127.0.0.1:{port}'
