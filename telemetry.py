"""Live telemetry collectors: traffic sparklines, memory, recent requests, exit IP."""
from __future__ import annotations

import asyncio
import collections
import os
import subprocess
import time
from typing import Any

import httpx

if __package__:
    from . import broker
else:
    import broker

SERVICES = [
    {"id": "google", "name": "Google", "url": "https://www.gstatic.com/generate_204"},
    {"id": "github", "name": "GitHub", "url": "https://github.com/"},
    {"id": "openai", "name": "OpenAI", "url": "https://api.openai.com/v1/models"},
    {"id": "gemini", "name": "Gemini", "url": "https://gemini.google.com/app"},
]


def probe_status(service: str, response: httpx.Response) -> str:
    code = response.status_code
    if service == "gemini":
        location = response.headers.get("location", "")
        if location.startswith(("https://www.google.com/sorry/", "/sorry/")):
            return "google_challenge"
        if code == 429:
            return "rate_limited"
        if 300 <= code < 400:
            return "redirect"
        if code in (200, 403) and any(marker in response.content[:262144].lower() for marker in (
            b"unsupported_country_region_territory", b"gemini isn't currently supported in your country",
            "Gemini 目前在你所在的国家/地区尚不受支持".encode(),
        )):
            return "region_restricted"
    if service == "openai" and code in (401, 403):
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        error = payload.get("error", payload) if isinstance(payload, dict) else {}
        if isinstance(error, dict) and error.get("code") == "unsupported_country_region_territory":
            return "region_restricted"
        # The models endpoint expects credentials. This probe deliberately sends none.
        if code == 401:
            return "reachable"
    return "reachable" if 200 <= code < 400 else "http_error"


class Telemetry:
    def __init__(self) -> None:
        self.up_bps = 0
        self.down_bps = 0
        self.up_peak = 0
        self.down_peak = 0
        self.up_total = 0
        self.down_total = 0
        self.history: collections.deque[dict[str, int]] = collections.deque(maxlen=48)
        self.mem_core = 0
        self.mem_app = 0
        self.active_connections: list[dict[str, Any]] = []
        self.recent_requests: collections.deque[dict[str, Any]] = collections.deque(maxlen=260)
        self._seen_conn: dict[str, dict[str, Any]] = {}
        self.total_requests = 0
        self.logs: collections.deque[dict[str, Any]] = collections.deque(maxlen=250)
        self.exit_info: dict[str, Any] = {"ip": "", "country": "", "org": "", "city": "", "checked_at": 0}
        self.service_checks: list[dict[str, Any]] = []
        self.started_at = time.time()
        self._tasks: list[asyncio.Task[Any]] = []
        self._stop = False

    def start(self) -> None:
        self._stop = False
        self._tasks = [
            asyncio.create_task(self._connections_loop(), name="connections"),
            asyncio.create_task(self._memory_loop(), name="memory"),
            asyncio.create_task(self._logs_loop(), name="logs"),
            asyncio.create_task(self._exit_loop(), name="exit-ip"),
        ]

    async def stop(self) -> None:
        self._stop = True
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    async def _logs_loop(self):
        while not self._stop:
            try:
                lines = (await broker.request("GET", "/engine/logs"))["text"].splitlines()
                self.logs.clear()
                for line in lines[-250:]:
                    self.logs.append({"type": "log", "payload": line})
            except Exception:
                pass
            await asyncio.sleep(4)

    async def _memory_loop(self):
        while not self._stop:
            try:
                pid = (await broker.engine_state()).get("pid")
                if pid:
                    proc = await asyncio.create_subprocess_exec("/bin/ps", "-o", "rss=", "-p", f"{pid},{os.getpid()}", "-o", "pid=", stdout=asyncio.subprocess.PIPE)
                    out, _ = await proc.communicate()
                    rss = {int(p): int(n)*1024 for n,p in (line.split() for line in out.splitlines())}
                    self.mem_core, self.mem_app = rss.get(pid,0), rss.get(os.getpid(),0)
                else:
                    self.mem_core = 0
            except Exception:
                pass
            await asyncio.sleep(5)

    async def _connections_loop(self) -> None:
        last = None
        prev_bytes: dict[str, tuple[int, int, float]] = {}
        while not self._stop:
            try:
                data = await broker.request("GET", "/connections", timeout=5.0)
                now = time.time()
                self.up_total = int(data.get("uploadTotal") or 0)
                self.down_total = int(data.get("downloadTotal") or 0)
                if last:
                    dt = max(.1, now-last[0])
                    self.up_bps = max(0, int((self.up_total-last[1])/dt))
                    self.down_bps = max(0, int((self.down_total-last[2])/dt))
                    self.up_peak = max(self.up_peak, self.up_bps)
                    self.down_peak = max(self.down_peak, self.down_bps)
                    self.history.append(dict(t=int(now), up=self.up_bps, down=self.down_bps))
                last = now, self.up_total, self.down_total
                raw_conns = data.get("connections") or []
                current_ids: set[str] = set()
                formatted: list[dict[str, Any]] = []
                for c in raw_conns:
                    cid = c.get("id", "")
                    current_ids.add(cid)
                    up = int(c.get("upload") or 0)
                    down = int(c.get("download") or 0)
                    p_up, p_down, p_t = prev_bytes.get(cid, (up, down, now))
                    dt_s = max(0.5, now - p_t)
                    up_rate = max(0, int((up - p_up) / dt_s)) if cid in prev_bytes else 0
                    down_rate = max(0, int((down - p_down) / dt_s)) if cid in prev_bytes else 0
                    prev_bytes[cid] = (up, down, now)
                    meta = c.get("metadata") or {}
                    chains = c.get("chains") or []
                    host = meta.get("host") or meta.get("destinationIP") or "unknown"
                    entry = {
                        "id": cid,
                        "host": host,
                        "port": str(meta.get("destinationPort") or ""),
                        "network": (meta.get("network") or "tcp").upper(),
                        "type": meta.get("type") or "",
                        "process": meta.get("process") or "",
                        "source_ip": meta.get("sourceIP") or "",
                        "dest_ip": meta.get("destinationIP") or "",
                        "rule": c.get("rule") or "",
                        "rule_payload": c.get("rulePayload") or "",
                        "chains": chains,
                        "node": chains[0] if chains else "DIRECT",
                        "group": chains[-1] if chains else "DIRECT",
                        "upload": up,
                        "download": down,
                        "up_rate": up_rate,
                        "down_rate": down_rate,
                        "start": c.get("start") or "",
                        "active": True,
                        "seen_at": now,
                    }
                    formatted.append(entry)
                    if cid not in self._seen_conn:
                        self.total_requests += 1
                    self._seen_conn[cid] = entry
                # Move closed connections to recent_requests ring buffer
                for cid in list(self._seen_conn.keys()):
                    if cid not in current_ids:
                        closed = dict(self._seen_conn.pop(cid))
                        closed["active"] = False
                        closed["up_rate"] = 0
                        closed["down_rate"] = 0
                        closed["closed_at"] = now
                        self.recent_requests.appendleft(closed)
                        prev_bytes.pop(cid, None)
                formatted.sort(key=lambda x: x["start"], reverse=True)
                self.active_connections = formatted
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            await asyncio.sleep(2.0)

    async def refresh_exit_info(self) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                proxy=broker.proxy_url(), trust_env=False, timeout=8.0
            ) as client:
                resp = await client.get("https://ipinfo.io/json")
                if resp.is_success:
                    d = resp.json()
                    self.exit_info = {
                        "ip": d.get("ip") or "",
                        "country": d.get("country") or "",
                        "city": d.get("city") or "",
                        "org": d.get("org") or "",
                        "checked_at": int(time.time()),
                    }
                    return self.exit_info
        except Exception:
            pass
        self.exit_info = {"ip": "", "checked_at": int(time.time())}
        return self.exit_info

    async def check_services(self) -> list[dict[str, Any]]:
        async def probe_one(svc: dict[str, str]) -> dict[str, Any]:
            t0 = time.monotonic()
            try:
                async with httpx.AsyncClient(
                    proxy=broker.proxy_url(), trust_env=False, timeout=8.0, follow_redirects=False
                ) as client:
                    r = await client.get(svc["url"], headers={"User-Agent": "Mozilla/5.0"})
                ms = round((time.monotonic() - t0) * 1000)
                status = probe_status(svc["id"], r)
                return {**svc, "ok": status == "reachable", "status": status, "code": r.status_code, "ms": ms}
            except httpx.TimeoutException:
                return {**svc, "ok": False, "status": "timeout", "code": 0, "ms": None}
            except Exception:
                return {**svc, "ok": False, "status": "connection_failed", "code": 0, "ms": None}

        self.service_checks = list(await asyncio.gather(*(probe_one(s) for s in SERVICES)))
        return self.service_checks

    async def _exit_loop(self) -> None:
        await asyncio.sleep(1.5)
        while not self._stop:
            await self.refresh_exit_info()
            await self.check_services()
            await asyncio.sleep(300.0)

    def mihomo_uptime_seconds(self, pid: int | None) -> int:
        if not pid:
            return 0
        try:
            out = subprocess.check_output(["ps", "-o", "etime=", "-p", str(pid)], text=True, timeout=2).strip()
            days, _, clock = out.rpartition("-")
            total = 0
            for part in clock.split(":"):
                total = total * 60 + int(part)
            return int(days or 0)*86400 + total
        except Exception:
            return 0
