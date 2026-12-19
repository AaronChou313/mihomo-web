"""Profile library & subscription management for standalone Mac Mihomo Web."""
from __future__ import annotations

import json
import os
import re
import ipaddress
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import yaml
from fastapi import HTTPException

if __package__:
    from . import broker
else:
    import broker

STATE_DIR = Path(os.getenv("MIHOMO_WEB_STATE", "~/.config/mihomo-web")).expanduser()
LIBRARY_PATH = STATE_DIR / "profiles.json"
MAX_SIZE = 3_000_000


def private_host(host):
    suffixes = os.getenv("MIHOMO_WEB_PRIVATE_DOMAINS", "").lower().split(",")
    if host == "localhost" or any(x and (host == x or host.endswith("." + x)) for x in suffixes):
        return True
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        return False


def _ensure_library() -> None:
    STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)


def load_library() -> dict[str, Any]:
    _ensure_library()
    if not LIBRARY_PATH.exists():
        return {"items": {}, "active": None}
    try:
        data = json.loads(LIBRARY_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("items"), dict):
            return data
    except (OSError, ValueError):
        raise HTTPException(500, "无法读取配置库，已停止写入") from None
    raise HTTPException(500, "配置库格式无效")


def save_library(data: dict[str, Any]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = LIBRARY_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(LIBRARY_PATH)


def parse_userinfo(header: str | None) -> dict[str, Any]:
    if not header:
        return {}
    out: dict[str, int] = {}
    for k, v in re.findall(r"(upload|download|total|expire)\s*=\s*(\d+)", header, re.I):
        out[k.lower()] = int(v)
    return out


async def download_subscription(url: str) -> tuple[str, dict[str, Any]]:
    parsed = urlsplit(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(422, "请输入有效的 HTTP(S) 订阅链接")
    headers = {"User-Agent": "clash.meta/MihomoWeb"}
    is_private = private_host(parsed.hostname)
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=25.0, follow_redirects=True) as client:
            resp = await client.get(url.strip(), headers=headers)
        resp.raise_for_status()
        text = resp.text
        if len(text.encode("utf-8")) > MAX_SIZE:
            raise HTTPException(413, "配置文件体积过大")
        return text, parse_userinfo(resp.headers.get("subscription-userinfo"))
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        if not is_private:
            # Retry via local Mihomo proxy if direct failed
            try:
                async with httpx.AsyncClient(
                    proxy=broker.proxy_url(), trust_env=False, timeout=25.0, follow_redirects=True
                ) as client:
                    resp = await client.get(url.strip(), headers=headers)
                resp.raise_for_status()
                if len(resp.content) > MAX_SIZE:
                    raise HTTPException(413, "配置文件体积过大")
                return resp.text, parse_userinfo(resp.headers.get("subscription-userinfo"))
            except httpx.HTTPError:
                pass
        raise HTTPException(502, "订阅下载失败，请检查地址和网络") from exc


def parse_yaml_config(text: str) -> dict[str, Any]:
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise HTTPException(422, "YAML 格式错误，请检查缩进和字段") from exc
    if not isinstance(doc, dict):
        raise HTTPException(422, "配置内容必须是标准 Clash / Mihomo YAML 对象")
    return doc


def summarize_profile(pid: str, row: dict[str, Any], active_id: str | None) -> dict[str, Any]:
    counts = {"groups": 0, "proxies": 0, "rules": 0}
    try:
        doc = yaml.load(row.get("source") or "", Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
        if isinstance(doc, dict):
            counts["groups"] = len(doc.get("proxy-groups") or [])
            counts["proxies"] = len(doc.get("proxies") or [])
            counts["rules"] = len(doc.get("rules") or [])
    except Exception:
        pass
    usage = row.get("usage") or {}
    return {
        "id": pid,
        "name": row.get("name") or pid,
        "url": row.get("url") or "",
        "remote": bool(row.get("url")),
        "active": pid == active_id,
        "updated": row.get("updated") or 0,
        "usage": usage,
        "counts": counts,
    }


def list_profiles() -> dict[str, Any]:
    data = load_library()
    active = data.get("active")
    items = [summarize_profile(pid, row, active) for pid, row in data["items"].items()]
    items.sort(key=lambda x: (not x["active"], -(x["updated"] or 0)))
    return {"active": active, "items": items}


async def validate_and_apply(text: str, apply_now: bool) -> dict[str, Any]:
    parsed = parse_yaml_config(text)
    await broker.engine_validate(parsed)
    if apply_now:
        await broker.engine_control("apply", parsed)
    return parsed


async def create_profile(name: str, url: str | None, text: str | None) -> dict[str, Any]:
    usage: dict[str, Any] = {}
    clean_url = (url or "").strip() or None
    if clean_url and not text:
        source, usage = await download_subscription(clean_url)
    elif text:
        source = text
    else:
        raise HTTPException(422, "请提供订阅链接或 YAML 配置文本")
    await validate_and_apply(source, apply_now=False)
    data = load_library()
    pid = uuid.uuid4().hex
    label = (name or "").strip() or (urlsplit(clean_url).path.rsplit("/", 1)[-1] if clean_url else f"配置 {len(data['items']) + 1}")
    data["items"][pid] = {
        "name": label,
        "source": source,
        "url": clean_url,
        "usage": usage,
        "updated": time.time(),
    }
    save_library(data)
    return summarize_profile(pid, data["items"][pid], data.get("active"))


async def update_profile(pid: str, name: str | None, url: str | None, text: str | None) -> dict[str, Any]:
    data = load_library()
    row = data["items"].get(pid)
    if not row:
        raise HTTPException(404, "配置不存在")
    new_url = row.get("url") if url is None else (url.strip() or None)
    new_source = row["source"]
    usage = row.get("usage") or {}
    if text is not None and text.strip():
        new_source = text
    elif new_url and new_url != row.get("url"):
        new_source, usage = await download_subscription(new_url)
    if new_source != row["source"]:
        await validate_and_apply(new_source, apply_now=(data.get("active") == pid))
    if name is not None and name.strip():
        row["name"] = name.strip()
    row["url"] = new_url
    row["source"] = new_source
    row["usage"] = usage
    row["updated"] = time.time()
    save_library(data)
    return summarize_profile(pid, row, data.get("active"))


async def activate_profile(pid: str) -> dict[str, Any]:
    data = load_library()
    row = data["items"].get(pid)
    if not row:
        raise HTTPException(404, "配置不存在")
    await validate_and_apply(row["source"], apply_now=True)
    data["active"] = pid
    save_library(data)
    return {"ok": True, "active": pid}


async def refresh_profile(pid: str) -> dict[str, Any]:
    data = load_library()
    row = data["items"].get(pid)
    if not row:
        raise HTTPException(404, "配置不存在")
    if not row.get("url"):
        raise HTTPException(400, "此配置没有远程订阅地址")
    new_source, usage = await download_subscription(row["url"])
    changed = new_source != row.get("source")
    if changed:
        await validate_and_apply(new_source, apply_now=(data.get("active") == pid))
    row["source"] = new_source
    row["usage"] = usage
    row["updated"] = time.time()
    save_library(data)
    return {"ok": True, "changed": changed, "profile": summarize_profile(pid, row, data.get("active"))}


async def delete_profile(pid: str) -> dict[str, Any]:
    data = load_library()
    if pid not in data["items"]:
        raise HTTPException(404, "配置不存在")
    if data.get("active") == pid:
        raise HTTPException(409, "当前正在使用的配置无法直接删除，请先切换其他配置")
    del data["items"][pid]
    save_library(data)
    return {"ok": True}
