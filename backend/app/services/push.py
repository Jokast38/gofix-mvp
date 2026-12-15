"""Mobile push notifications through the Expo push service (which relays to Apple APNs / Google FCM).
Tokens are registered by the app after the user accepted notifications; dead tokens are removed automatically."""
import asyncio
import os
import re

import httpx

from app.core.db import db
from app.core.logging import get_logger
from app.services.config_store import is_enabled

log = get_logger("push")
EXPO_URL = "https://exp.host/--/api/v2/push/send"
RECEIPTS_URL = "https://exp.host/--/api/v2/push/getReceipts"
TOKEN_RE = re.compile(r"^(ExponentPushToken|ExpoPushToken)\[[A-Za-z0-9_\-]{10,}\]$")
_tasks: set[asyncio.Task] = set()


def provider() -> str:
    return os.environ.get("PUSH_PROVIDER", "expo")


async def _send(messages: list[dict]) -> None:
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.post(EXPO_URL, json=messages, headers={"Accept": "application/json"})
    tickets = (r.json() or {}).get("data") or []
    for msg, ticket in zip(messages, tickets):
        if ticket.get("status") == "error":
            log.warning("push_error", extra={"ctx": {"error": (ticket.get("details") or {}).get("error"), "message": ticket.get("message")}})
            if (ticket.get("details") or {}).get("error") == "DeviceNotRegistered":
                await db.push_tokens.delete_one({"token": msg["to"]})


async def _run(messages: list[dict]) -> None:
    try:
        await _send(messages)
    except Exception:  # noqa: BLE001 - a push failure must never break the request that triggered it
        log.exception("push_failed")


async def push_to_user(user_id, title: str, body: str, link: str | None = None) -> int:
    """Queue a push to every device of the user (non-blocking). Returns the number of devices targeted."""
    if provider() != "expo" or not await is_enabled("push_notifications"):
        return 0
    tokens = [t["token"] async for t in db.push_tokens.find({"user_id": user_id}, {"token": 1})]
    if not tokens:
        return 0
    messages = [{"to": t, "title": title[:120], "body": body[:240], "sound": "default", "channelId": "default",
                 "data": {"link": link} if link else {}} for t in tokens]
    task = asyncio.create_task(_run(messages))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return len(tokens)

RECEIPT_DELAY = 4


async def _expo(url: str, payload) -> dict:
    async with httpx.AsyncClient(timeout=15) as c:
        return (await c.post(url, json=payload, headers={"Accept": "application/json"})).json() or {}


async def diagnose(user_id, title: str, body: str, link: str | None = None) -> dict:
    """Test push sent synchronously, then Expo's delivery receipts are read: the error of each device is returned
    (e.g. InvalidCredentials = FCM key missing/wrong on EAS, DeviceNotRegistered = app uninstalled or token stale)."""
    if provider() != "expo" or not await is_enabled("push_notifications"):
        return {"devices": 0, "reason": "push_disabled", "results": []}
    rows = [t async for t in db.push_tokens.find({"user_id": user_id}, {"token": 1, "platform": 1})]
    if not rows:
        return {"devices": 0, "reason": "no_device", "results": []}
    messages = [{"to": r["token"], "title": title[:120], "body": body[:240], "sound": "default", "channelId": "default",
                 "data": {"link": link} if link else {}} for r in rows]
    results = [{"platform": r.get("platform"), "status": "unknown", "error": None} for r in rows]
    try:
        tickets = (await _expo(EXPO_URL, messages)).get("data") or []
        ids = {}
        for i, ticket in enumerate(tickets):
            if ticket.get("status") == "ok":
                ids[ticket["id"]] = i
                results[i]["status"] = "sent"
            else:
                results[i].update(status="error", error=(ticket.get("details") or {}).get("error") or ticket.get("message"))
        if ids:
            await asyncio.sleep(RECEIPT_DELAY)  # FCM / APNs answer within a few seconds
            receipts = (await _expo(RECEIPTS_URL, {"ids": list(ids)})).get("data") or {}
            for rid, i in ids.items():
                rec = receipts.get(rid)
                if rec and rec.get("status") == "ok":
                    results[i]["status"] = "delivered"
                elif rec:
                    results[i].update(status="error", error=(rec.get("details") or {}).get("error") or rec.get("message"))
    except Exception as exc:  # noqa: BLE001 - reported to the caller, never raised
        log.exception("push_diagnose_failed")
        return {"devices": len(rows), "reason": "expo_unreachable", "detail": str(exc)[:200], "results": results}
    for r, res in zip(rows, results):
        if res["error"] == "DeviceNotRegistered":
            await db.push_tokens.delete_one({"_id": r["_id"]})
        if res["error"]:
            log.warning("push_test_error", extra={"ctx": {"error": res["error"], "platform": res["platform"]}})
    return {"devices": len(rows), "reason": None, "results": results}
