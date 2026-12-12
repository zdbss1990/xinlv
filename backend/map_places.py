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
            {"name": str(item.get("name", "")), "address": " ".join(str(item.get(k) or "") for k in ("city", "district", "address", "name")).strip(), "point": item.get("location")}
            for item in result.get("result", [])[:8] if item.get("name")
        ]}
    except (httpx.HTTPError, ValueError, TypeError):
        raise HTTPException(503, "MAP_PROVIDER_UNAVAILABLE") from None


def configured():
    return bool(os.getenv("XINGLV_BAIDU_MAP_AK", "").strip() and os.getenv("XINGLV_MAP_ENABLED") == "1")


def provider(path, params):
    """Bounded call; no secret or full provider response in logs."""
    if not configured():
        raise HTTPException(503, "MAP_NOT_CONFIGURED")
    global _day, _count, _last
    with _lock:
        today = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
        if today != _day:
            _day, _count = today, 0
        if _count >= 80:
            raise HTTPException(429, "MAP_QUOTA_LIMIT")
        wait = max(0, .5 - (time.monotonic() - _last))
        if wait: time.sleep(wait)
        _last = time.monotonic()
        _count += 1
    try:
        with httpx.Client(timeout=8, trust_env=False) as client:
            response = client.get("https://api.map.baidu.com/" + path, params={**params, "output": "json", "ak": os.environ["XINGLV_BAIDU_MAP_AK"].strip()})
            response.raise_for_status()
            body = response.json()
        if body.get("status") != 0:
            raise ValueError("provider error")
        return body["result"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise HTTPException(503, "MAP_PROVIDER_UNAVAILABLE") from None


@router.get("/reverse")
def reverse(lat: float = Query(ge=-90, le=90), lng: float = Query(ge=-180, le=180), actor: Actor = Depends(current_user)):
    result = provider("reverse_geocoding/v3/", {"location": f"{lat},{lng}", "coordtype": "bd09ll"})
    address = result.get("formatted_address")
    if not address:
        raise HTTPException(404, "MAP_ADDRESS_NOT_FOUND")
    return {"address": address}


def commute_result(conditions):
    def coordinate(field):
        point = conditions.get(field + "_point")
        if not point:
            result = provider("geocoding/v3/", {"address": conditions[field]})
            if not result.get("precise") and result.get("confidence", 0) < 70:
                raise HTTPException(422, "MAP_ADDRESS_AMBIGUOUS")
            point = result["location"]
        return f"{point['lat']},{point['lng']}"
    mode = conditions.get("travel_mode", "transit")
    route = provider("directionlite/v1/" + {"transit":"transit", "driving":"driving", "cycling":"riding"}[mode],
                     {"origin": coordinate("origin"), "destination": coordinate("destination"), "coord_type":"bd09ll"})
    routes = route.get("routes") or []
    if not routes:
        raise HTTPException(404, "MAP_ROUTE_NOT_FOUND")
    best = routes[0]
    seconds, meters = best.get("duration"), best.get("distance")
    if not isinstance(seconds, (int,float)) or not isinstance(meters,(int,float)) or seconds < 0 or meters < 0:
        raise HTTPException(503, "MAP_PROVIDER_UNAVAILABLE")
    minutes = round(seconds / 60, 1)
    cap = conditions.get("commute_max_minutes")
    reply = f"百度地图通勤查询\n\n出发地：{conditions['origin']}\n\n目的地：{conditions['destination']}\n\n预计单程 {minutes:g} 分钟，距离 {meters / 1000:.1f} 公里。"
    if cap is not None:
        reply += f"\n\n通勤上限 {cap} 分钟：{'符合' if seconds <= cap * 60 else '超出'}。"
    def paths(value):
        if isinstance(value, list):
            for item in value:
                yield from paths(item)
        elif isinstance(value, dict):
            if isinstance(value.get("path"), str):
                yield value["path"]
            elif isinstance(value.get("steps"), list):
                yield from paths(value["steps"])
    lines = []
    remaining = 4000
    for path in paths(best.get("steps", [])):
        if remaining < 2: break
        line = []
        for pair in path.split(";")[:remaining]:
            try:
                lng, lat = map(float, pair.split(","))
                if -180 <= lng <= 180 and -90 <= lat <= 90:
                    line.append({"lat": lat, "lng": lng})
            except ValueError:
                continue
        if len(line) > 1:
            lines.append(line)
            remaining -= len(line)
    return reply + "\n\n数据为地图服务估算，实际耗时随路况变化。", {"minutes": minutes, "distance_m": meters, "lines": lines[:100], "origin": conditions["origin"], "destination": conditions["destination"], "mode": mode, "limit": cap, "within_limit": None if cap is None else seconds <= cap * 60}
