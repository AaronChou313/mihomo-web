"""Standalone Mihomo Web Controller (FlClash-inspired UI)."""
from __future__ import annotations

import asyncio
import json
from fastapi import Request
import os
import socket
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

import uvicorn
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

if __package__:
    from . import broker, portable, profiles, system_proxy
    from .telemetry import Telemetry
else:
    import broker, portable, profiles, system_proxy
    from telemetry import Telemetry

PORT = int(os.getenv("MIHOMO_WEB_PORT", "9787"))
GATEWAY = os.getenv("MIHOMO_WEB_GATEWAY", "")
PUBLIC_HOST = os.getenv("MIHOMO_WEB_HOST", "")
LAN_HOST = os.getenv("MIHOMO_WEB_LAN_HOST", "127.0.0.1")
STATIC_DIR = Path(__file__).resolve().parent / "static"
telemetry = Telemetry()
LOCK = asyncio.Lock()
DELAY_SEM = asyncio.Semaphore(5)


@asynccontextmanager
async def lifespan(_: FastAPI):
    telemetry.start()
    try:
        yield
    finally:
        await telemetry.stop()


app = FastAPI(title="Mihomo Web", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


profiles.STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
@app.middleware("http")
async def protect(request: Request, call_next):
    if portable.controller and request.url.path.startswith("/api/profiles") and (request.url.path != "/api/profiles" or request.method != "GET"):
        return Response(status_code=403)
    host = request.headers.get("host", "")
    local = request.client.host == "127.0.0.1" and host in (f"localhost:{PORT}", f"127.0.0.1:{PORT}")
    if request.headers.get("sec-fetch-site") == "cross-site" and request.url.path.startswith("/api/"):
        return Response(status_code=403)
    if not local:
        if not GATEWAY or not PUBLIC_HOST or host != PUBLIC_HOST or request.client.host != GATEWAY:
            return Response(status_code=403)
    if request.method not in ("GET","HEAD") and request.headers.get("x-mihomo-web") != "mihomo":
        return Response(status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    return response


class ModeBody(BaseModel):
    mode: Literal["rule", "global", "direct"]


class ConfigPatch(BaseModel):
    system_proxy: bool | None = None
    allow_lan: bool | None = None
    tun_enable: bool | None = None


class SelectBody(BaseModel):
    group: str = Field(min_length=1, max_length=256)
    node: str = Field(min_length=1, max_length=512)


class DelayBody(BaseModel):
    name: str = Field(min_length=1, max_length=512)
    url: str = "https://www.gstatic.com/generate_204"
    timeout: int = Field(5000, ge=100, le=15000)


class GroupDelayBody(BaseModel):
    group: str = Field(min_length=1, max_length=256)
    url: str = "https://www.gstatic.com/generate_204"
    timeout: int = Field(5000, ge=100, le=15000)


class ProfileCreate(BaseModel):
    name: str = Field(default="", max_length=120)
    url: str | None = Field(default=None, max_length=4096)
    text: str | None = Field(default=None, max_length=3_000_000)


class ProfileUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    url: str | None = Field(default=None, max_length=4096)
    text: str | None = Field(default=None, max_length=3_000_000)


async def _fetch_proxies_and_groups() -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    version, cfg, raw = await asyncio.gather(
        broker.request("GET", "/version"),
        broker.request("GET", "/configs"),
        broker.request("GET", "/proxies"),
    )
    all_map = raw.get("proxies") or {}
    groups = []
    nodes = {}
    for name, info in all_map.items():
        if "all" in info:
            if name == "GLOBAL" and cfg.get("mode") != "global":
                continue
            groups.append({
                "name": name,
                "type": info.get("type", ""),
                "current": info.get("now") or "",
                "delay": (info.get("history") or [{}])[-1].get("delay"),
                "fixed": info.get("fixed") or "",
                "hidden": bool(info.get("hidden")),
                "nodes": info.get("all") or [],
            })
        else:
            hist = info.get("history") or []
            last = hist[-1] if hist else None
            nodes[name] = {
                "name": name,
                "type": info.get("type", ""),
                "alive": info.get("alive", True),
                "udp": bool(info.get("udp", False)),
                "delay": last.get("delay") if last else None,
                "history": hist[-1:],
            }
    return version, groups, {"config": cfg, "nodes": nodes}


# Backward-compatible endpoint for mac/network_probe.py
@app.get("/api/mihomo")
async def legacy_snapshot():
    st = await broker.engine_state()
    if not st.get("ready"):
        return {"state": "stopped", "mode": "rule", "groups": [], "nodes": {}}
    version, groups, extra = await _fetch_proxies_and_groups()
    return {
        "state": "running" if st.get("enabled") else "stopped",
        "version": version.get("version"),
        "mode": extra["config"].get("mode", "rule"),
        "port": st.get("mixed_port", 7891),
        "system_tun": bool((extra["config"].get("tun") or {}).get("enable")),
        "groups": groups,
        "nodes": extra["nodes"],
    }


@app.get("/api/overview")
async def overview():
    try:
        st = await broker.engine_state()
    except HTTPException as exc:
        return {"running": False, "error": exc.detail}
    running = bool(st.get("ready") and st.get("enabled"))
    version, cfg, groups, rules_count, nodes_count = {}, {}, [], 0, 0
    if st.get("ready"):
        version, groups, extra = await _fetch_proxies_and_groups()
        cfg = extra["config"]
        nodes_count = len(extra["nodes"])
        try:
            rules = await broker.request("GET", "/rules")
            rules_count = len(rules.get("rules") or [])
        except Exception:
            pass
    lib = {"items": []} if portable.controller else profiles.list_profiles()
    active_prof = next((p for p in lib["items"] if p["active"]), None)
    if active_prof:
        active_prof.pop("url", None)
    visible_groups = [g for g in groups if not g["hidden"] and g["name"] != "GLOBAL"]
    tun_cfg = cfg.get("tun") or {}
    tun_ip = (tun_cfg.get("inet4-address") or ["198.18.0.1/30"])[0].split("/")[0]
    proxy_enabled = st.get("system_proxy")
    if proxy_enabled is None:
        proxy_enabled = await asyncio.to_thread(system_proxy.active, st.get("mixed_port",7891))
    return {
        "running": running,
        "external": bool(portable.controller),
        "settings_supported": bool(st.get("settings_supported")),
        "engine_ready": bool(st.get("ready")),
        "version": version.get("version", ""),
        "pid": st.get("pid"),
        "uptime_sec": telemetry.mihomo_uptime_seconds(st.get("pid")) if running else 0,
        "mode": cfg.get("mode", "rule"),
        "mixed_port": st.get("mixed_port", 7891),
        "allow_lan": bool(cfg.get("allow-lan", False)),
        "tun_enabled": bool(tun_cfg.get("enable", st.get("tun", False))),
        "tun_device": tun_cfg.get("device", "utun"),
        "tun_ip": tun_ip,
        "lan_host": LAN_HOST,
        "system_proxy": bool(proxy_enabled),
        "exit": telemetry.exit_info,
        "services": telemetry.service_checks,
        "active_profile": active_prof,
        "counts": {
            "groups": len(groups),
            "visible_groups": len(visible_groups),
            "proxies": nodes_count,
            "rules": rules_count,
            "connections": len(telemetry.active_connections),
            "recent_requests": telemetry.total_requests,
        },
        "visible_groups": [
            {"name": g["name"], "current": g["current"], "type": g["type"]}
            for g in visible_groups
        ],
        "telemetry": {
            "up_bps": telemetry.up_bps,
            "down_bps": telemetry.down_bps,
            "up_peak": telemetry.up_peak,
            "down_peak": telemetry.down_peak,
            "up_total": telemetry.up_total,
            "down_total": telemetry.down_total,
            "mem_core": telemetry.mem_core,
            "mem_app": telemetry.mem_app,
            "history": list(telemetry.history),
        },
    }


@app.get("/api/telemetry")
async def get_telemetry():
    return {
        "up_bps": telemetry.up_bps,
        "down_bps": telemetry.down_bps,
        "up_peak": telemetry.up_peak,
        "down_peak": telemetry.down_peak,
        "up_total": telemetry.up_total,
        "down_total": telemetry.down_total,
        "mem_core": telemetry.mem_core,
        "mem_app": telemetry.mem_app,
        "connections": len(telemetry.active_connections),
        "recent_requests": telemetry.total_requests,
        "history": list(telemetry.history),
    }


@app.post("/api/engine/{action}")
async def engine_action(action: Literal["start", "stop", "restart"]):
    async with LOCK:
        mapped = {"start": "enable", "stop": "disable", "restart": "restart"}[action]
        await broker.engine_control(mapped)
    return {"ok": True}


@app.put("/api/mode")
async def set_mode(body: ModeBody):
    async with LOCK:
        await broker.request("PATCH", "/configs", json={"mode": body.mode})
    return {"ok": True, "mode": body.mode}


@app.patch("/api/settings")
async def patch_settings(body: ConfigPatch):
    settings = body.model_dump(exclude_none=True)
    async with LOCK:
        st = await broker.engine_state()
        if not st.get("settings_supported"):
            raise HTTPException(409, "请先升级系统守护程序")
        return await broker.request("POST", "/engine/control", timeout=80,
                                    json=dict(action="settings", revision=st["revision"], settings=settings))


@app.post("/api/probe")
async def run_probe():
    exit_info, checks = await asyncio.gather(telemetry.refresh_exit_info(), telemetry.check_services())
    return {"exit": exit_info, "services": checks}


@app.get("/api/proxies")
async def get_proxies():
    if not (await broker.engine_state()).get("ready"):
        return {"mode":"rule", "groups":[], "nodes":{}, "stopped":True}
    _, groups, extra = await _fetch_proxies_and_groups()
    return {"mode": extra["config"].get("mode", "rule"), "groups": groups, "nodes": extra["nodes"]}


@app.put("/api/proxies/select")
async def select_proxy(body: SelectBody):
    async with LOCK:
        await broker.request("PUT", f"/proxies/{quote(body.group, safe='')}", json={"name": body.node})
    return {"ok": True}


@app.post("/api/proxies/delay")
async def test_delay(body: DelayBody):
    async with DELAY_SEM:
        try:
            res = await broker.request(
                "GET",
                f"/proxies/{quote(body.name, safe='')}/delay",
                params={"url": body.url, "timeout": body.timeout},
                timeout=body.timeout / 1000 + 3,
            )
            return {"name": body.name, "delay": res.get("delay")}
        except HTTPException as exc:
            if exc.status_code == 504 or exc.status_code == 409 and "HTTP 504" in str(exc.detail):
                return {"name": body.name, "delay": None, "error": "超时"}
            raise


@app.post("/api/proxies/group-delay")
async def test_group_delay(body: GroupDelayBody, stream: bool = False):
    raw = await broker.request("GET", "/proxies")
    names = raw["proxies"].get(body.group, {}).get("all", [])
    if not names:
        raise HTTPException(404, "找不到策略组")
    async def measure(name):
        try:
            return await test_delay(DelayBody(name=name, url=body.url, timeout=body.timeout))
        except HTTPException as exc:
            return {"name": name, "delay": None, "error": str(exc.detail)}

    async def results():
        tasks = [asyncio.create_task(measure(n)) for n in names]
        try:
            for task in asyncio.as_completed(tasks):
                yield await task
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    if stream:
        async def lines():
            async for row in results():
                yield json.dumps(row) + "\n"
        return StreamingResponse(lines(), media_type="application/x-ndjson")
    rows = [row async for row in results()]
    delays = {r["name"]: r["delay"] for r in rows if r["delay"]}
    if not delays:
        raise HTTPException(502, "全部节点测速失败")
    return {"delays": delays, "total": len(rows)}


@app.get("/api/connections")
async def get_connections():
    return {
        "active": telemetry.active_connections,
        "recent": list(telemetry.recent_requests),
        "upload_total": telemetry.up_total,
        "download_total": telemetry.down_total,
        "total_requests": telemetry.total_requests,
    }


@app.delete("/api/connections")
async def close_all_connections():
    await broker.request("DELETE", "/connections")
    return {"ok": True}


@app.delete("/api/connections/{cid}")
async def close_connection(cid: str):
    await broker.request("DELETE", f"/connections/{quote(cid, safe='')}")
    return {"ok": True}


@app.get("/api/rules")
async def get_rules():
    data = await broker.request("GET", "/rules")
    return {"rules": data.get("rules") or []}


@app.get("/api/logs")
async def get_logs():
    return {"logs": list(telemetry.logs)}


@app.get("/api/profiles")
async def api_list_profiles():
    if portable.controller:
        data = await broker.request("GET", "/providers/proxies")
        return {"external": True, "providers": [
            {"name": name, "count": len(row.get("proxies") or []), "updated": row.get("updatedAt")}
            for name, row in data.get("providers", {}).items()]}
    return profiles.list_profiles()


@app.get("/api/profiles/{pid}")
async def api_get_profile(pid: str):
    data = profiles.load_library()
    row = data["items"].get(pid)
    if not row:
        raise HTTPException(404, "配置不存在")
    return {**profiles.summarize_profile(pid, row, data.get("active")), "source": row.get("source", "")}


@app.get("/api/profiles/{pid}/download")
async def api_download_profile(pid: str):
    data = profiles.load_library()
    row = data["items"].get(pid)
    if not row:
        raise HTTPException(404, "配置不存在")
    filename = f"{row.get('name') or pid}.yaml"
    return Response(
        content=row.get("source", ""),
        media_type="text/yaml; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{quote(filename)}"'},
    )


@app.post("/api/profiles")
async def api_create_profile(body: ProfileCreate):
    async with LOCK:
        return await profiles.create_profile(body.name, body.url, body.text)


@app.put("/api/profiles/{pid}")
async def api_update_profile(pid: str, body: ProfileUpdate):
    async with LOCK:
        return await profiles.update_profile(pid, body.name, body.url, body.text)


@app.post("/api/profiles/{pid}/activate")
async def api_activate_profile(pid: str):
    async with LOCK:
        return await profiles.activate_profile(pid)


@app.post("/api/profiles/{pid}/refresh")
async def api_refresh_profile(pid: str):
    async with LOCK:
        return await profiles.refresh_profile(pid)


@app.post("/api/profiles/refresh-all")
async def api_refresh_all():
    lib = profiles.load_library()
    results = []
    for pid, row in list(lib["items"].items()):
        if row.get("url"):
            try:
                async with LOCK:
                    r = await profiles.refresh_profile(pid)
                results.append({"id": pid, "ok": True, "changed": r["changed"]})
            except HTTPException as exc:
                results.append({"id": pid, "ok": False, "error": exc.detail})
    return {"results": results}


@app.delete("/api/profiles/{pid}")
async def api_delete_profile(pid: str):
    async with LOCK:
        return await profiles.delete_profile(pid)


@app.get("/{path:path}")
async def spa(path: str):
    target = (STATIC_DIR / path).resolve()
    if path and target.is_file() and STATIC_DIR.resolve() in target.parents:
        return FileResponse(target, headers={"Cache-Control": "no-cache"})
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


def _bind_sockets(hosts: list[str], port: int) -> list[socket.socket]:
    socks = []
    for h in hosts:
        h = h.strip()
        if not h:
            continue
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE if os.name == "nt" else socket.SO_REUSEADDR, 1)
        try:
            s.bind((h, port))
            s.listen(128)
            s.set_inheritable(False)
            socks.append(s)
        except OSError:
            s.close()
    if len(socks) != len([h for h in hosts if h.strip()]):
        for sock in socks: sock.close()
        raise RuntimeError("等待监听地址就绪")

    return socks


def main() -> None:
    port = PORT
    hosts = os.getenv("MIHOMO_WEB_HOSTS", "127.0.0.1").split(",")
    socks = _bind_sockets(hosts, port)
    config = uvicorn.Config(app, proxy_headers=False, log_level="warning", access_log=False)
    server = uvicorn.Server(config)
    asyncio.run(server.serve(sockets=socks))


if __name__ == "__main__":
    main()
