"""VISION V2, machine side.

- Model registry (`vision_models`): the training machine uploads candidates; an admin compares and activates one
  (one click back to the previous one, or to the text-only engine). Nothing goes live without a person.
- Inference client: the active model runs in the separate `vision` container (docker compose --profile vision),
  so a crash there (e.g. a CPU without the instructions onnxruntime expects) never takes the API down. Any error
  or timeout -> None -> the text engine answers alone.
- API for the training machine (/ml/vision/*), protected by VISION_ML_TOKEN (.env only, closed when empty):
  labelled photos (only those users agreed to share, already anonymous) and model upload.
"""
import hashlib
import hmac
import json
import math
import re
from datetime import datetime, timezone
from typing import Optional

import httpx
from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import Response

from app.adapters.storage import get_storage
from app.core.config import settings
from app.core.db import db
from app.core.deps import client_ip, require_admin
from app.core.logging import get_logger
from app.data.vision_problems import PROBLEMS
from app.models.user import User
from app.services.audit import audit
from app.services.notify import notify_key

router = APIRouter(tags=["vision-ml"])
log = get_logger("vision_ml")

VERSION_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")
# form field -> (stored name, max bytes, required)
MODEL_FILES = {"model": ("model.onnx", 150 << 20, True), "labels": ("labels.json", 2 << 20, True),
               "metrics": ("metrics.md", 1 << 20, True), "report": ("report.json", 5 << 20, False),
               "text_model": ("text_model.json", 40 << 20, False)}
HOLDOUT_SHARE = 5  # 1 expert photo in 5 is never trained on: it measures models on real GoFix photos


def _now():
    return datetime.now(timezone.utc)


def _finite(v):
    """NaN / infinity (a score with no test photo) -> None: they are not valid JSON."""
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, dict):
        return {k: _finite(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_finite(x) for x in v]
    return v


def is_holdout(case_id) -> bool:
    """Stable: the same case always lands on the same side, whichever machine computes it."""
    return int(hashlib.sha256(str(case_id).encode()).hexdigest()[:8], 16) % HOLDOUT_SHARE == 0


_PHONE = re.compile(r"(?:\+?\d[\s.-]?){8,}")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def scrub(text: str) -> str:
    """Training copies of descriptions keep the words of the problem, not phone numbers or e-mails."""
    return _EMAIL.sub("[email]", _PHONE.sub("[tel]", text or "")).strip()[:1000]


# ---------------------------------------------------------------- inference client

async def active_model() -> Optional[dict]:
    return await db.vision_models.find_one({"status": "active"}, {"version": 1})


async def predict_photo(photo: bytes, description: str, lang: str) -> Optional[dict]:
    """{"version", "problems": [{"problem", "score"}]} from the active model, or None (no model, service down)."""
    if not settings.vision_service_url:
        return None
    model = await active_model()
    if not model:
        return None
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=2.0)) as client:
            r = await client.post(f"{settings.vision_service_url}/predict",
                                  data={"version": model["version"], "description": description or "", "lang": lang or "fr"},
                                  files={"file": ("photo.webp", photo, "image/webp")})
            r.raise_for_status()
            out = r.json()
    except Exception as e:  # network, timeout, crash, bad JSON: the text engine takes over
        log.warning("vision_service_unavailable", extra={"ctx": {"error": type(e).__name__}})
        return None
    problems = [{"problem": p["problem"], "score": round(float(p["score"]), 3)} for p in out.get("problems") or []
                if p.get("problem") in PROBLEMS and isinstance(p.get("score"), (int, float))]
    return {"version": model["version"], "problems": sorted(problems, key=lambda p: -p["score"])}


# ---------------------------------------------------------------- API for the training machine

async def ml_auth(authorization: str = Header(default="")):
    token = settings.vision_ml_token
    if not token:
        raise HTTPException(404, "not_found")
    given = authorization.removeprefix("Bearer ").strip()
    if not hmac.compare_digest(given.encode(), token.encode()):
        raise HTTPException(401, "invalid_token")


def _oid(v: str) -> ObjectId:
    try:
        return ObjectId(v)
    except (InvalidId, TypeError):
        raise HTTPException(404, "not_found")


def _item(d: dict) -> dict:
    return {"id": str(d["_id"]), "trade": d.get("category_key"), "problems": d.get("problems") or [],
            "label_source": d.get("label_source", "user"), "holdout": bool(d.get("holdout")),
            "lang": d.get("lang") or "fr", "description": d.get("description") or "",
            "created_at": d.get("created_at"), "updated_at": d.get("updated_at") or d.get("created_at")}


@router.get("/ml/vision/dataset", dependencies=[Depends(ml_auth)])
async def ml_dataset(after_id: Optional[str] = None, limit: int = 500):
    """Every training photo's labels, paged by id. The trainer re-reads the full list at each run: relabelled photos
    are updated and photos deleted by their owner disappear from its copy too."""
    q = {"_id": {"$gt": _oid(after_id)}} if after_id else {}
    limit = max(1, min(limit, 1000))
    docs = await db.vision_dataset.find(q).sort("_id", 1).limit(limit).to_list(limit)
    return {"items": [_item(d) for d in docs], "next": str(docs[-1]["_id"]) if len(docs) == limit else None}


@router.get("/ml/vision/dataset/{item_id}/photo", dependencies=[Depends(ml_auth)])
async def ml_photo(item_id: str):
    d = await db.vision_dataset.find_one({"_id": _oid(item_id)}, {"photo_key": 1})
    if not d:
        raise HTTPException(404, "not_found")
    try:
        data = get_storage().read(d["photo_key"], private=True)
    except FileNotFoundError:
        raise HTTPException(404, "not_found")
    return Response(data, media_type="image/webp")


@router.get("/ml/vision/summary", dependencies=[Depends(ml_auth)])
async def ml_summary():
    """What n8n checks before starting a run: how many expert labels exist, and how many arrived since the active
    model was trained."""
    expert = {"label_source": "expert"}
    active = await db.vision_models.find_one({"status": "active"})
    since = (active or {}).get("created_at")
    by_problem = {d["_id"]: d["n"] async for d in db.vision_dataset.aggregate(
        [{"$match": expert}, {"$unwind": "$problems"}, {"$group": {"_id": "$problems", "n": {"$sum": 1}}}])}
    return {
        "total": await db.vision_dataset.count_documents({}),
        "expert": await db.vision_dataset.count_documents(expert),
        "expert_holdout": await db.vision_dataset.count_documents(expert | {"holdout": True}),
        "new_expert_since_active": await db.vision_dataset.count_documents(
            expert | ({"updated_at": {"$gt": since}} if since else {})),
        "by_problem": by_problem,
        "active_model": {"version": active["version"], "created_at": active["created_at"],
                         "holdout": (active.get("report") or {}).get("gofix_holdout")} if active else None,
    }


async def _read_upload(f: UploadFile, max_bytes: int) -> bytes:
    data = await f.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(413, "file_too_large")
    return data


@router.post("/ml/vision/models", status_code=201, dependencies=[Depends(ml_auth)])
async def ml_upload_model(version: str = Form(...), model: UploadFile = File(...), labels: UploadFile = File(...),
                          metrics: UploadFile = File(...), report: Optional[UploadFile] = File(default=None),
                          text_model: Optional[UploadFile] = File(default=None)):
    """A trained candidate. It stays inactive until an admin activates it."""
    if not VERSION_RE.match(version):
        raise HTTPException(422, "invalid_version")
    if await db.vision_models.find_one({"version": version}):
        raise HTTPException(409, "version_exists")
    uploads = {"model": model, "labels": labels, "metrics": metrics, "report": report, "text_model": text_model}
    blobs = {}
    for field, (_, max_bytes, required) in MODEL_FILES.items():
        if uploads[field] is not None:
            blobs[field] = await _read_upload(uploads[field], max_bytes)
        elif required:
            raise HTTPException(422, f"missing_{field}")
    try:
        meta = _finite(json.loads(blobs["labels"]))
        rep = _finite(json.loads(blobs["report"])) if "report" in blobs else {}
        if "text_model" in blobs:
            json.loads(blobs["text_model"])
    except ValueError:
        raise HTTPException(422, "invalid_json")
    labels_list = meta.get("labels")
    if not isinstance(labels_list, list) or not labels_list or any(l not in PROBLEMS for l in labels_list) \
            or set(meta.get("per_label") or {}) != set(labels_list):
        raise HTTPException(422, "invalid_labels")
    if not blobs["model"].startswith(b"\x08"):  # ONNX protobuf starts with field 1 (ir_version)
        raise HTTPException(422, "invalid_model")
    storage = get_storage()
    # Not encrypted: the `vision` container reads them from the disk, and a model holds no personal data.
    keys = {field: storage.write(f"vision_models/{version}/{MODEL_FILES[field][0]}", data, private=True, encrypt=False)
            for field, data in blobs.items()}
    doc = {"version": version, "status": "candidate", "created_at": _now(), "files": keys,
           "labels": labels_list, "per_label": meta["per_label"], "rules": meta.get("rules"), "data": meta.get("data"),
           "fusion": meta.get("fusion"), "report": rep, "metrics_md": blobs["metrics"].decode("utf-8", "replace")[:200_000]}
    await db.vision_models.insert_one(doc)
    async for admin in db.users.find({"admin_role": {"$in": ["super_admin", "moderator", "vision_expert"]}}, {"_id": 1}):
        await notify_key(admin["_id"], "vision_model", "vision_model_candidate", link="/admin?tab=vision",
                         channels=("inapp",), version=version)
    log.info("vision_model_uploaded", extra={"ctx": {"version": version}})
    return {"version": version, "status": "candidate"}


# ---------------------------------------------------------------- admin: compare and activate

def _model_view(d: dict) -> dict:
    d = _finite(d)
    return {"version": d["version"], "status": d["status"], "created_at": d["created_at"], "activated_at": d.get("activated_at"),
            "labels": d.get("labels", []), "per_label": d.get("per_label", {}), "data": d.get("data"), "report": d.get("report", {}),
            "metrics_md": d.get("metrics_md", ""), "has_text_model": "text_model" in (d.get("files") or {})}


@router.get("/admin/vision/models")
async def admin_models(_: User = Depends(require_admin("moderator", "vision_expert"))):
    docs = await db.vision_models.find().sort("created_at", -1).limit(30).to_list(30)
    return {"items": [_model_view(d) for d in docs], "service_configured": bool(settings.vision_service_url)}


@router.post("/admin/vision/models/{version}/activate")
async def admin_activate(version: str, request: Request, admin: User = Depends(require_admin("moderator"))):
    target = await db.vision_models.find_one({"version": version})
    if not target:
        raise HTTPException(404, "not_found")
    now = _now()
    await db.vision_models.update_many({"status": "active"}, {"$set": {"status": "retired", "retired_at": now}})
    await db.vision_models.update_one({"_id": target["_id"]}, {"$set": {"status": "active", "activated_at": now,
                                                                       "activated_by": ObjectId(admin.id)}})
    await audit("vision.model_activate", admin, "vision_model", version, {}, client_ip(request))
    return {"version": version, "status": "active"}


@router.post("/admin/vision/models/deactivate")
async def admin_deactivate(request: Request, admin: User = Depends(require_admin("moderator"))):
    """Back to the text-only engine (e.g. the model misbehaves in production)."""
    res = await db.vision_models.update_many({"status": "active"}, {"$set": {"status": "retired", "retired_at": _now()}})
    await audit("vision.model_deactivate", admin, "vision_model", None, {"count": res.modified_count}, client_ip(request))
    return {"active": None}
