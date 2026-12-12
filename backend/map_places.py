"""Explicitly enabled Baidu place suggestions; no key or location retained."""
import os
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from access import Actor, current_user

router = APIRouter(prefix="/api/maps")
_lock = threading.Lock()
_day = ""
_count = 0
_last = 0.0


@router.get("/suggestions")
def suggestions(query: str = Query(min_length=2, max_length=80),
                city: str = Query(min_length=1, max_length=40),
                actor: Actor = Depends(current_user)):
    key = os.getenv("XINGLV_BAIDU_MAP_AK", "").strip()
    if not key or os.getenv("XINGLV_MAP_ENABLED") != "1":
        return {"available": False, "items": []}
    global _day, _count, _last
    with _lock:
        today = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
        if today != _day:
            _day, _count = today, 0
        now = time.monotonic()
        if _count >= 80 or now - _last < .5:
            raise HTTPException(429, "MAP_QUOTA_LIMIT")
        _count += 1
        _last = now
    try:
        with httpx.Client(timeout=4, trust_env=False) as client:
            response = client.get("https://api.map.baidu.com/place/v3/suggestion",
                                  params={"query": query, "region": city, "output": "json", "ak": key})
            response.raise_for_status()
            result = response.json()
        if result.get("status") != 0:
            raise ValueError("provider error")
        return {"available": True, "items": [
            {"name": str(item.get("name", "")), "address": " ".join(str(item.get(k) or "") for k in ("city", "district", "address")).strip()}
            for item in result.get("result", [])[:8] if item.get("name")
        ]}
    except (httpx.HTTPError, ValueError, TypeError):
        raise HTTPException(503, "MAP_PROVIDER_UNAVAILABLE") from None
