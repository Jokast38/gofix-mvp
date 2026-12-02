"""Trainer API, called by n8n on the training machine's Docker network (never exposed to the internet).

POST /sync              {"min_new": 50, "force": false} -> copies GoFix expert photos, says whether to train
POST /runs              {"variants": [...], "epochs": 15, "callback_url": "<n8n resume URL>"} -> starts a run (202)
GET  /runs, /runs/{id}  status, report, last log lines
One run at a time. When it ends (success or failure), the trainer POSTs the result to callback_url so the n8n
workflow resumes (Wait node "on webhook call").
"""
import hmac
import json
import os
import threading
import time
import traceback
from pathlib import Path
from typing import Optional

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

import pipeline

KEY = os.environ.get("TRAINER_KEY", "")
CALLBACK_PREFIX = os.environ.get("CALLBACK_PREFIX", "http://n8n:5678/")  # only n8n may be called back
RUNS = pipeline.WORK / "runs"
app = FastAPI(title="GoFix VISION trainer", docs_url=None, redoc_url=None)
_state = {"current": None}
_lock = threading.Lock()


def auth(x_trainer_key: str = Header(default="")):
    if KEY and not hmac.compare_digest(x_trainer_key.encode(), KEY.encode()):
        raise HTTPException(401, "invalid_key")


class SyncIn(BaseModel):
    min_new: int = Field(default=50, ge=0, le=100000)
    force: bool = False


class RunIn(BaseModel):
    variants: list[str] = Field(default_factory=lambda: ["mobilenet_v3_large", "efficientnet_b0"], min_length=1, max_length=4)
    epochs: int = Field(default=15, ge=1, le=100)
    workers: int = Field(default=2, ge=0, le=16)
    callback_url: Optional[str] = None
    upload: bool = True


@app.get("/health")
def health():
    return {"ok": True, "running": _state["current"], "api": bool(pipeline.API), "public_dataset": (pipeline.PUBLIC / "manifest.csv").exists()}


@app.post("/sync", dependencies=[Depends(auth)])
def sync(body: SyncIn):
    try:
        return pipeline.sync(body.min_new, body.force)
    except (httpx.HTTPError, RuntimeError) as e:
        raise HTTPException(502, f"sync_failed: {e}")


def _status(run_id: str) -> dict:
    d = RUNS / run_id
    if not d.exists():
        raise HTTPException(404, "not_found")
    status = json.loads((d / "status.json").read_text(encoding="utf-8")) if (d / "status.json").exists() else {}
    logs = (d / "run.log").read_text(encoding="utf-8").splitlines()[-30:] if (d / "run.log").exists() else []
    return status | {"id": run_id, "log": logs}


def _worker(run_id: str, body: RunIn):
    d = RUNS / run_id
    status = {"state": "running", "started_at": time.time(), "variants": body.variants, "callback_url": body.callback_url}
    (d / "status.json").write_text(json.dumps(status), encoding="utf-8")
    try:
        report = pipeline.run(d, body.variants, body.epochs, body.workers, upload=body.upload)
        status |= {"state": "done", "report": report}
    except Exception as e:
        pipeline.log(d / "run.log", "ERREUR " + "".join(traceback.format_exception_only(type(e), e)).strip())
        status |= {"state": "failed", "error": str(e)}
    status["ended_at"] = time.time()
    (d / "status.json").write_text(json.dumps(status, default=float), encoding="utf-8")
    with _lock:
        _state["current"] = None
    _callback(d, body.callback_url, status | {"id": run_id})


def _callback(d: Path, url: Optional[str], payload: dict):
    if not url:
        return
    payload = {k: v for k, v in payload.items() if k != "callback_url"}
    try:
        httpx.post(url, json=payload, timeout=30)
    except httpx.HTTPError:
        pipeline.log(d / "run.log", "rappel n8n impossible")


@app.on_event("startup")
def _interrupted_runs():
    """A run cut by a restart (power cut, Docker restart) is marked failed and n8n is told at once, instead of
    waiting 24 hours for a callback that will never come."""
    for st in RUNS.glob("*/status.json") if RUNS.exists() else []:
        status = json.loads(st.read_text(encoding="utf-8"))
        if status.get("state") == "running":
            status |= {"state": "failed", "error": "interrompu (redémarrage de la machine ou de Docker)", "ended_at": time.time()}
            st.write_text(json.dumps(status, default=float), encoding="utf-8")
            pipeline.log(st.parent / "run.log", "ERREUR entraînement interrompu par un redémarrage")
            _callback(st.parent, status.get("callback_url"), status | {"id": st.parent.name})


@app.post("/runs", status_code=202, dependencies=[Depends(auth)])
def start(body: RunIn):
    unknown = [v for v in body.variants if v not in ("mobilenet_v3_large", "efficientnet_b0")]
    if unknown:
        raise HTTPException(422, f"unknown_variant: {unknown}")
    if body.callback_url and not body.callback_url.startswith(CALLBACK_PREFIX):
        raise HTTPException(422, "callback_not_allowed")
    with _lock:
        if _state["current"]:
            raise HTTPException(409, f"run_in_progress: {_state['current']}")
        run_id = time.strftime("%Y%m%d-%H%M%S")
        _state["current"] = run_id
    (RUNS / run_id).mkdir(parents=True, exist_ok=True)
    threading.Thread(target=_worker, args=(run_id, body), daemon=True).start()
    return {"id": run_id, "state": "running"}


@app.get("/runs", dependencies=[Depends(auth)])
def runs():
    ids = sorted((p.name for p in RUNS.glob("*") if p.is_dir()), reverse=True)[:20] if RUNS.exists() else []
    return {"items": [{k: v for k, v in _status(i).items() if k != "log"} for i in ids], "running": _state["current"]}


@app.get("/runs/{run_id}", dependencies=[Depends(auth)])
def run_status(run_id: str):
    if not run_id.replace("-", "").isdigit():
        raise HTTPException(404, "not_found")
    return _status(run_id)
