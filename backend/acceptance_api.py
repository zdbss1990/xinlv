"""Local-only run controller. No client-provided commands or paths."""
import ipaddress
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from acceptance_catalog import CASES, GROUPS, execute, fingerprints, select
from access import check_origin

router = APIRouter(prefix="/api/_acceptance")
runner = ThreadPoolExecutor(max_workers=1, thread_name_prefix="acceptance")
lock = Lock()
runs = {}
latest = {}
active = None


def local(request):
    if not request.client:
        raise HTTPException(404)
    try:
        loopback = ipaddress.ip_address(request.client.host).is_loopback
    except ValueError:
        loopback = False
    if not loopback:
        raise HTTPException(404)


class Start(BaseModel):
    target: str = Field(max_length=80)


def process(run_id, target, entries):
    global active
    try:
        for case in entries:
            with lock:
                entry = runs[run_id]["cases"][case.id]
                entry["status"] = "running"
            try:
                result = execute(case, allow_manual=target == case.id or target == "browser")
            except Exception:
                result = {"status": "failed", "actual": "验收运行器异常，请查本机服务日志。", "log": ""}
            with lock:
                entry.update(result)
                latest[case.id] = dict(entry)
    finally:
        with lock:
            runs[run_id]["finished_at"] = int(time.time())
            active = None


@router.get("")
def catalogue(request: Request):
    local(request)
    versions = fingerprints(CASES.values())
    with lock:
        results = {key: {**value, "status": value["status"] if value["fingerprint"] == versions[key] else "stale"}
                   for key, value in latest.items()}
        current = runs.get(active)
        return {"cases": [c.public() for c in CASES.values()], "groups": GROUPS, "latest": results,
                "active": active, "running": {key: dict(v) for key, v in current["cases"].items()} if current else {}}


@router.post("/runs", status_code=202)
def start(body: Start, request: Request):
    local(request)
    check_origin(request)
    try:
        entries = select(body.target)
    except ValueError:
        raise HTTPException(404, "ACCEPTANCE_CASE_UNAVAILABLE") from None
    versions = fingerprints(entries)
    global active
    with lock:
        if active:
            raise HTTPException(409, "ACCEPTANCE_RUNNING")
        run_id = uuid.uuid4().hex
        active = run_id
        runs[run_id] = {"id": run_id, "target": body.target, "started_at": int(time.time()), "finished_at": None,
                        "cases": {case.id: {"status": "queued", "fingerprint": versions[case.id], "run_id": run_id}
                                  for case in entries}}
        if len(runs) > 12:
            del runs[next(iter(runs))]
    runner.submit(process, run_id, body.target, entries)
    return {"run_id": run_id}


@router.get("/runs/{run_id}")
def view(run_id: str, request: Request):
    local(request)
    with lock:
        run = runs.get(run_id)
        if not run:
            raise HTTPException(404, "ACCEPTANCE_RUN_UNAVAILABLE")
        return {**run, "cases": {key: dict(value) for key, value in run["cases"].items()}}


class RoutePreview(BaseModel):
    tag_id: str = Field(max_length=32)
    text: str = Field(min_length=1, max_length=500)


@router.post("/route-preview")
def route_preview(body: RoutePreview, request: Request):
    local(request)
    check_origin(request)
    from workspace_route_preview import preview_route
    try:
        return preview_route(body.tag_id, body.text)
    except ValueError as error:
        if str(error) == "ROUTING_MODEL_DIRECTORY_MISSING":
            raise HTTPException(503, "ROUTING_PREVIEW_ENCODER_UNAVAILABLE") from None
        if str(error) != "INVALID_ROUTE_PREVIEW_INPUT":
            raise
        raise HTTPException(422, str(error)) from None
    except ImportError:
        raise HTTPException(503, "ROUTING_PREVIEW_DEPENDENCY_MISSING") from None
    except (OSError, RuntimeError):
        raise HTTPException(503, "ROUTING_PREVIEW_ENCODER_UNAVAILABLE") from None
