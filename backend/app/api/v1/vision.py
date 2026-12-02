"""GOFIX VISION: photo of a household problem -> indicative, safe analysis -> qualification questions -> AI MATCH -> quote.

Adapted from the VISION spec to this stack:
- Upload goes through the API (multipart) instead of a signed URL: storage is local/private for now. The photo is
  re-encoded to WebP (EXIF / GPS removed) and stored PRIVATE: only its owner, and the providers who receive the
  linked request, can see it.
- Engine V1 ("text-hints-1") reads the user's description with the AI MATCH parser and checks the photo quality
  (dark / blurry). It never claims a certain diagnosis and caps its confidence. V2 (image classifier, trained on the
  photos users agreed to share) plugs in behind `analyse_case` without changing the API.
- Safety rules run first, on the description and on the answers (gas, fire, live wires, structural risk): an urgent
  case shows the emergency message and no repair advice.
- Professionals and the quote request reuse AI MATCH (/match/recommend, POST /requests with vision_case_id).
- Retention: cases and photos are deleted after `vision_retention_days`; the user can delete a case at any time.
  Photos the user agreed to share for training are copied without any user link into `vision_dataset`.
- V2: when an image model is active (vision_ml.py), the photo is read by the `vision` container and combined with
  the description; any failure falls back to V1. When the analysis is not conclusive, the user can ask a GoFix
  expert (admin role vision_expert): the expert's labels feed the next training runs (only with consent).
"""
from datetime import datetime, timedelta, timezone
from io import BytesIO
from typing import Literal, Optional

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from PIL import Image, ImageFilter, ImageOps, ImageStat
from pydantic import BaseModel, Field

from app.adapters.storage import get_storage
from app.core.db import db
from app.core.deps import client_ip, get_current_user, require_admin
from app.core.logging import get_logger
from app.core.ratelimit import hit
from app.services import antivirus
from app.api.v1 import vision_ml
from app.data import vision_rules as R
from app.data.vision_problems import PROBLEMS
from app.models.user import User
from app.services import intent as intent_svc
from app.services.audit import audit
from app.services.config_store import get_setting, is_enabled
from app.services.notify import notify_key
from app.services.faq_search import norm

router = APIRouter(tags=["vision"])
log = get_logger("vision")

ENGINE = "text-hints-1"
EXPERT_ROLES = ("super_admin", "moderator", "vision_expert")
RANK = {"normal": 0, "caution": 1, "urgent": 2}
MAX_BYTES = 8 * 1024 * 1024
TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}
DEFAULT_RETENTION_DAYS = 90


def _now():
    return datetime.now(timezone.utc)


def _oid(v: str) -> ObjectId:
    try:
        return ObjectId(v)
    except (InvalidId, TypeError):
        raise HTTPException(404, "not_found")


async def _enabled():
    if not await is_enabled("vision"):
        raise HTTPException(404, "feature_disabled")


async def _event(case_id, user_id, event: str, **meta):
    """Audit trail without the photo or the description."""
    await db.vision_events.insert_one({"case_id": case_id, "user_id": user_id, "event": event, "meta": meta, "created_at": _now()})


async def _owned(cid: str, user: User) -> dict:
    case = await db.vision_cases.find_one({"_id": _oid(cid), "user_id": ObjectId(user.id)})
    if not case:
        raise HTTPException(404, "not_found")
    return case


# ---------------------------------------------------------------- photo: re-encode, quality, private storage

def _prepare(data: bytes) -> tuple[bytes, bytes, dict]:
    """(full webp, thumb webp, quality flags). Raises ValueError for anything that is not a readable image."""
    try:
        Image.open(BytesIO(data)).verify()
        img = ImageOps.exif_transpose(Image.open(BytesIO(data))).convert("RGB")
    except Exception:
        raise ValueError("invalid_image")
    w, h = img.size
    gray = img.convert("L")
    gray.thumbnail((512, 512))
    brightness = ImageStat.Stat(gray).mean[0]
    sharpness = ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES)).var[0]
    quality = {"dark": brightness < 45, "blurry": sharpness < 60, "small": min(w, h) < 480}
    out = []
    for size, q in (((1600, 1600), 82), ((480, 480), 75)):
        copy = img.copy()
        copy.thumbnail(size, Image.LANCZOS)  # keeps the whole picture (no crop): the provider must see everything
        buf = BytesIO()
        copy.save(buf, "WEBP", quality=q, method=4)
        out.append(buf.getvalue())
    return out[0], out[1], quality


def _delete_files(case: dict):
    storage = get_storage()
    for k in ("photo_key", "thumb_key"):
        if case.get(k):
            storage.delete(case[k], private=True)


# ---------------------------------------------------------------- engine V1 + safety

def _safety(text: str, answers: dict) -> tuple[str, list[str]]:
    t = intent_svc._with_ar_stems(norm(text or ""))
    reasons, level = [], "normal"
    rank = {"normal": 0, "caution": 1, "urgent": 2}
    for reason, lvl, words in R.SAFETY_RULES:
        if any(intent_svc._has(t, w) for w in words):
            if reason == "gas_appliance" and "gas" in reasons:
                continue
            reasons.append(reason)
            level = lvl if rank[lvl] > rank[level] else level
    for (qid, val), (reason, lvl) in R.SAFETY_ANSWERS.items():
        if answers.get(qid) == val:
            if reason not in reasons:
                reasons.append(reason)
            level = lvl if rank[lvl] > rank[level] else level
    if "gas" in reasons and "gas_appliance" in reasons:
        reasons.remove("gas_appliance")
    return level, reasons


def _safety_message(level: str, reasons: list[str], lang: str) -> str | None:
    tx = R.TEXTS[R.lang_of(lang)]
    if level == "urgent":
        return tx["safety_urgent"]
    if level == "caution":
        return " ".join(tx["safety_caution"][r] for r in reasons if r in tx["safety_caution"]) or None
    return None


async def _trade_names(lang: str) -> dict:
    field = {"fr": "name_fr", "ar": "name_ar", "en": "name_en"}[R.lang_of(lang)]
    cats = await db.taxonomy_categories.find({"key": {"$in": R.TRADES}}, {"_id": 0, "key": 1, "name_fr": 1, field: 1}).to_list(100)
    return {c["key"]: c.get(field) or c.get("name_fr") or c["key"] for c in cats}


def _original_words(text: str, hint: str) -> str:
    """The parser returns normalised clues ("evier"); show the user's own words instead ("évier")."""
    words = text.split()
    n = len(hint.split())
    for i in range(len(words) - n + 1):
        chunk = " ".join(words[i:i + n])
        if norm(chunk) == hint or intent_svc._with_ar_stems(norm(chunk)).endswith(hint):
            return chunk.strip(".,;:!?«»\"'()")
    return hint


def _problem_label(key: str, lang: str) -> str:
    p = PROBLEMS.get(key) or {}
    return p.get(R.lang_of(lang)) or p.get("fr") or key


async def analyse_case(case: dict) -> dict:
    """V1 text engine, combined with the image model when one is active (V2). Never a certainty: the confidence is
    capped and a disagreement between the photo and the words asks the user to choose."""
    lang = case.get("lang") or "fr"
    tx = R.TEXTS[R.lang_of(lang)]
    description = case.get("description") or ""
    parsed = await intent_svc.parse(description, "professional") if description else None
    category, hints = None, []
    if parsed and parsed.get("category_key") in R.TRADES:
        category = parsed["category_key"]
        hints = [_original_words(description, h) for h in (parsed.get("evidence") or {}).get("category", []) if h][:3]
    confidence = round(min(R.TEXT_ENGINE_MAX, 0.6 + 0.1 * len(hints)), 2) if category else 0.0
    level, reasons = _safety(description, case.get("answers") or {})

    image, engine, conflict = None, ENGINE, False
    try:
        photo = get_storage().read(case["photo_key"], private=True)
        image = await vision_ml.predict_photo(photo, description, lang)
    except FileNotFoundError:
        image = None
    problems = [p for p in (image or {}).get("problems", []) if p["problem"] != "no_visible_problem"][:3]
    if image:
        engine = f"{image['version']}+{ENGINE}"
    if problems:
        top = problems[0]
        img_trade = PROBLEMS[top["problem"]]["trade"]
        if not category or category == img_trade:
            bonus = 0.1 if category == img_trade else 0.0
            confidence = round(min(R.IMAGE_ENGINE_MAX, max(confidence, top["score"]) + bonus), 2)
            category = img_trade
        else:  # the photo and the words disagree: let the user choose
            conflict, confidence = True, min(confidence, 0.6)
        for p in problems:  # what the photo shows can only raise a caution, never an emergency alone
            reason = PROBLEMS[p["problem"]].get("safety")
            if reason and reason not in reasons:
                reasons.append(reason)
                level = "caution" if RANK[level] < RANK["caution"] else level

    names = await _trade_names(lang)
    conclusive = bool(category and confidence >= R.CONFIDENCE_MIN and not conflict)
    quote = {"fr": "« {} »", "ar": "«{}»", "en": "“{}”"}[R.lang_of(lang)]
    shown = ", ".join(_problem_label(p["problem"], lang).lower() for p in problems)
    if problems and conflict:
        summary = tx["summary_photo_conflict"].format(problems=shown)
    elif problems and conclusive:
        key = "summary_photo_text" if hints else "summary_photo"
        summary = tx[key].format(problems=shown, hints=", ".join(quote.format(h) for h in hints), trade=names.get(category, category))
    elif conclusive:
        summary = tx["summary_found"].format(hints=", ".join(quote.format(h) for h in hints), trade=names.get(category, category))
    else:
        summary = tx["summary_weak"] if description else tx["summary_none"]
    quality_notes = [tx[f"quality_{k}"] for k, bad in (case.get("quality") or {}).items() if bad]
    return {"engine": engine, "category_key": category, "confidence": confidence, "conclusive": conclusive,
            "summary": summary, "safety_level": level, "safety_reasons": reasons, "safety_message": _safety_message(level, reasons, lang),
            "quality_notes": quality_notes, "urgency": (parsed or {}).get("urgency", "normal"),
            "problems": problems, "photo_conflict": conflict,
            "wilaya_code": (parsed or {}).get("wilaya_code"), "commune": (parsed or {}).get("commune"),
            "questions": R.questions_for(category, lang) if category else [], "analysed_at": _now()}


def _expert_view(case: dict, lang: str) -> Optional[dict]:
    ex = case.get("expert")
    if not ex:
        return None
    return {"status": ex["status"], "requested_at": ex.get("requested_at"), "answered_at": ex.get("answered_at"),
            "user_note": ex.get("user_note"), "category_key": ex.get("trade"), "message": ex.get("message"),
            "safety_level": ex.get("safety_level"),
            "problems": [{"key": k, "label": _problem_label(k, lang)} for k in ex.get("problems") or []]}


def _view(case: dict, lang: str | None = None) -> dict:
    res = case.get("result") or {}
    lang = lang or case.get("lang") or "fr"
    ex = case.get("expert") or {}
    expert_trade = ex.get("trade") if ex.get("status") == "answered" else None
    questions = res.get("questions") or (R.questions_for(expert_trade, lang) if expert_trade else [])
    return {"id": str(case["_id"]), "status": case["status"], "description": case.get("description") or "",
            "wilaya_code": case.get("wilaya_code"), "commune": case.get("commune"), "consent_dataset": case.get("consent_dataset", False),
            "category_key": case.get("final_category_key") or expert_trade or res.get("category_key"),
            "suggested_category_key": expert_trade or res.get("category_key"),
            "confidence": res.get("confidence"), "conclusive": res.get("conclusive", False) or bool(expert_trade), "summary": res.get("summary"),
            "problems": [{"key": p["problem"], "label": _problem_label(p["problem"], lang), "score": p["score"]} for p in res.get("problems") or []],
            "photo_conflict": res.get("photo_conflict", False), "expert": _expert_view(case, lang),
            "safety_level": res.get("safety_level", "unknown"), "safety_reasons": res.get("safety_reasons", []),
            "safety_message": res.get("safety_message"), "quality_notes": res.get("quality_notes", []),
            "questions": questions, "answers": case.get("answers") or {}, "urgency": case.get("urgency") or res.get("urgency", "normal"),
            "engine": res.get("engine"), "request_id": str(case["request_id"]) if case.get("request_id") else None,
            "request_text": case.get("request_text"), "created_at": case["created_at"], "expires_at": case.get("expires_at"),
            "trades": R.TRADES, "confidence_min": R.CONFIDENCE_MIN}


# ---------------------------------------------------------------- API

@router.post("/vision/cases", status_code=201)
async def create_case(file: UploadFile = File(...), description: str = Form(default="", max_length=1000),
                      wilaya_code: Optional[int] = Form(default=None, ge=1, le=58), commune: Optional[str] = Form(default=None, max_length=80),
                      consent_photo: bool = Form(default=False), consent_dataset: bool = Form(default=False),
                      lang: Literal["fr", "ar", "en"] = Form(default="fr"), user: User = Depends(get_current_user)):
    """V03-V05: the photo (explicit consent required) + an optional description. Returns the case with photo quality notes."""
    await _enabled()
    if not consent_photo:
        raise HTTPException(422, "consent_required")
    await hit(f"vision:{user.id}", 20, 3600)
    if (file.content_type or "") not in TYPES:
        raise HTTPException(415, "unsupported_media_type")
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "file_too_large")
    await antivirus.scan(data, "vision_photo")
    try:
        full, thumb, quality = _prepare(data)
    except ValueError:
        raise HTTPException(415, "unsupported_media_type")
    storage = get_storage()
    folder = f"vision/{user.id}"
    now = _now()
    days = int(await get_setting("vision_retention_days") or DEFAULT_RETENTION_DAYS)
    doc = {"user_id": ObjectId(user.id), "photo_key": storage.save(full, "webp", private=True, folder=folder),
           "thumb_key": storage.save(thumb, "webp", private=True, folder=folder), "description": description.strip()[:1000],
           "wilaya_code": wilaya_code, "commune": commune, "lang": lang, "consent_dataset": consent_dataset, "quality": quality,
           "status": "uploaded", "answers": {}, "created_at": now, "updated_at": now, "expires_at": now + timedelta(days=days)}
    doc["_id"] = (await db.vision_cases.insert_one(doc)).inserted_id
    await _event(doc["_id"], doc["user_id"], "created", quality=quality, has_description=bool(doc["description"]))
    return _view(doc)


@router.post("/vision/cases/{cid}/analyze", status_code=202)
async def analyze(cid: str, user: User = Depends(get_current_user)):
    """V06: runs the engine. V1 answers at once (status completed); clients poll GET /vision/cases/{id} anyway, so a
    slower engine (V2, queued) keeps the same contract."""
    await _enabled()
    case = await _owned(cid, user)
    if case["status"] not in ("uploaded", "completed", "failed"):
        return {"status": case["status"]}
    await db.vision_cases.update_one({"_id": case["_id"]}, {"$set": {"status": "processing", "updated_at": _now()}})
    try:
        result = await analyse_case(case)
    except Exception:
        log.exception("vision_analysis_failed")
        await db.vision_cases.update_one({"_id": case["_id"]}, {"$set": {"status": "failed", "updated_at": _now()}})
        await _event(case["_id"], case["user_id"], "failed")
        return {"status": "failed"}
    upd = {"status": "completed", "result": result, "updated_at": _now()}
    if not case.get("wilaya_code") and result.get("wilaya_code"):
        upd |= {"wilaya_code": result["wilaya_code"], "commune": result.get("commune")}
    await db.vision_cases.update_one({"_id": case["_id"]}, {"$set": upd})
    await _event(case["_id"], case["user_id"], "analysed", engine=result["engine"], category=result["category_key"],
                 confidence=result["confidence"], safety=result["safety_level"])
    return {"status": "completed"}


@router.get("/vision/cases/{cid}")
async def get_case(cid: str, user: User = Depends(get_current_user)):
    await _enabled()
    return _view(await _owned(cid, user))


class AnswersIn(BaseModel):
    category_key: str = Field(min_length=2, max_length=80)  # confirmed or chosen by the user (manual choice V07)
    answers: dict[str, str] = Field(default_factory=dict, max_length=10)
    description: Optional[str] = Field(default=None, max_length=1000)
    wilaya_code: Optional[int] = Field(default=None, ge=1, le=58)
    commune: Optional[str] = Field(default=None, max_length=80)


def _request_text(case: dict, category_name: str, answers: dict, lang: str) -> str:
    """Message prefilled for the quote request (the user can still edit it in AI MATCH)."""
    tx = R.TEXTS[R.lang_of(lang)]
    lines = [case.get("description") or category_name]
    details = []
    for q in R.questions_for(case.get("final_category_key"), lang):
        if q["id"] in answers:
            label = next((o["label"] for o in q["options"] if o["id"] == answers[q["id"]]), None)
            if label:
                details.append(f"- {q['text']} {label}")
    if details:
        lines += ["", f"{tx['answers_title']} :" if R.lang_of(lang) == "fr" else f"{tx['answers_title']}:", *details]
    lines += ["", tx["request_photo"]]
    return "\n".join(lines)[:1900]


@router.post("/vision/cases/{cid}/answers")
async def answers(cid: str, body: AnswersIn, user: User = Depends(get_current_user)):
    """V07-V09: the user confirms or picks the trade and answers the questions -> safety is re-evaluated, urgency set,
    and the text of the quote request is prepared. With consent, the labelled photo joins the training set."""
    await _enabled()
    case = await _owned(cid, user)
    if case["status"] not in ("completed", "answered"):
        raise HTTPException(409, "not_analysed")
    if body.category_key not in R.TRADES:
        raise HTTPException(422, "category_not_allowed")
    clean = {k: v for k, v in body.answers.items() if R.valid_answer(k, v)}
    description = (body.description if body.description is not None else case.get("description") or "").strip()[:1000]
    lang = case.get("lang") or "fr"
    level, reasons = _safety(description, clean)
    urgency = "high" if level == "urgent" or (case.get("result") or {}).get("urgency") == "high" or clean.get("since") == "today" \
        or any((k, v) in R.URGENT_ANSWERS for k, v in clean.items()) else "normal"
    names = await _trade_names(lang)
    case |= {"final_category_key": body.category_key, "description": description}
    text = _request_text(case, names.get(body.category_key, body.category_key), clean, lang)
    upd = {"final_category_key": body.category_key, "answers": clean, "description": description, "urgency": urgency,
           "status": "answered", "request_text": text, "updated_at": _now(),
           "result.safety_level": level, "result.safety_reasons": reasons, "result.safety_message": _safety_message(level, reasons, lang),
           "result.questions": R.questions_for(body.category_key, lang)}
    if body.wilaya_code:
        upd |= {"wilaya_code": body.wilaya_code, "commune": body.commune}
    await db.vision_cases.update_one({"_id": case["_id"]}, {"$set": upd})
    suggested = (case.get("result") or {}).get("category_key")
    await _event(case["_id"], case["user_id"], "answered", category=body.category_key, suggested=suggested,
                 corrected=suggested != body.category_key, safety=level)
    if case.get("consent_dataset"):
        await _add_to_dataset(case, body.category_key)
    return _view(await db.vision_cases.find_one({"_id": case["_id"]}))


async def _add_to_dataset(case: dict, category: str, problems: Optional[list[str]] = None, source: str = "user"):
    """Training copy, with no user id: the photo, the scrubbed description and the labels. "user" = trade confirmed by
    the client; "expert" = trade + visible problems set by a GoFix expert (an expert label is never overwritten by a
    user answer). Removed if the user deletes the case; it survives the automatic purge (anonymous)."""
    storage = get_storage()
    now = _now()
    fields = {"description": vision_ml.scrub(case.get("description") or ""), "lang": case.get("lang") or "fr", "updated_at": now}
    existing = await db.vision_dataset.find_one({"case_id": case["_id"]})
    if existing and existing.get("label_source") == "expert" and source != "expert":
        await db.vision_dataset.update_one({"_id": existing["_id"]}, {"$set": fields})
        return
    fields |= {"category_key": category, "label_source": source}
    if problems is not None:
        fields["problems"] = problems
    if existing:
        await db.vision_dataset.update_one({"_id": existing["_id"]}, {"$set": fields})
        return
    try:
        data = storage.read(case["photo_key"], private=True)
    except FileNotFoundError:
        return
    key = storage.save(data, "webp", private=True, folder=f"vision_dataset/{category}")
    await db.vision_dataset.insert_one({"case_id": case["_id"], "photo_key": key, "problems": [],
                                        "suggested_key": (case.get("result") or {}).get("category_key"),
                                        "holdout": vision_ml.is_holdout(case["_id"]), "created_at": now, **fields})


@router.get("/vision/cases")
async def history(page: int = 1, user: User = Depends(get_current_user)):
    """V12: the user's cases, newest first."""
    await _enabled()
    page = max(1, page)
    q = {"user_id": ObjectId(user.id)}
    docs = await db.vision_cases.find(q).sort("created_at", -1).skip((page - 1) * 20).limit(20).to_list(20)
    return {"items": [_view(d) for d in docs], "total": await db.vision_cases.count_documents(q), "page": page}


@router.delete("/vision/cases/{cid}", status_code=204)
async def delete_case(cid: str, user: User = Depends(get_current_user)):
    """Effective deletion: photo files, training copy and case. A request already sent keeps its text, not the photo."""
    case = await _owned(cid, user)
    await delete_cases([case])
    await _event(case["_id"], case["user_id"], "deleted")


async def delete_cases(cases: list[dict], keep_dataset: bool = False):
    storage = get_storage()
    for case in cases:
        _delete_files(case)
        if not keep_dataset:
            async for d in db.vision_dataset.find({"case_id": case["_id"]}):
                storage.delete(d["photo_key"], private=True)
            await db.vision_dataset.delete_many({"case_id": case["_id"]})
        else:
            await db.vision_dataset.update_many({"case_id": case["_id"]}, {"$set": {"case_id": None}})
        await db.vision_cases.delete_one({"_id": case["_id"]})


@router.get("/vision/cases/{cid}/photo")
async def photo(cid: str, size: Literal["full", "thumb"] = "full", user: User = Depends(get_current_user)):
    """Private photo: the owner, a provider who received the linked request (and whose access is not locked), or a
    GoFix expert once the owner asked for an expert opinion."""
    case = await db.vision_cases.find_one({"_id": _oid(cid)})
    if not case:
        raise HTTPException(404, "not_found")
    me = ObjectId(user.id)
    allowed = case["user_id"] == me or bool(case.get("expert") and user.admin_role in EXPERT_ROLES)
    if not allowed and case.get("request_id"):
        allowed = bool(await db.requests.find_one({"_id": case["request_id"], "recipients": {"$elemMatch": {"provider_user_id": me, "locked": False}}}))
    if not allowed:
        raise HTTPException(404, "not_found")
    try:
        data = get_storage().read(case["thumb_key" if size == "thumb" else "photo_key"], private=True)
    except FileNotFoundError:
        raise HTTPException(404, "not_found")
    return Response(data, media_type="image/webp", headers={"Cache-Control": "private, max-age=600"})


async def link_request(case_id: str, user_id: ObjectId) -> ObjectId:
    """Called by POST /requests with vision_case_id: the case must belong to the client and be qualified."""
    case = await db.vision_cases.find_one({"_id": _oid(case_id), "user_id": user_id})
    if not case or case["status"] not in ("answered", "quoted"):
        raise HTTPException(422, "vision_case_invalid")
    return case["_id"]


async def mark_quoted(case_oid: ObjectId, request_oid: ObjectId):
    await db.vision_cases.update_one({"_id": case_oid}, {"$set": {"status": "quoted", "request_id": request_oid, "updated_at": _now()}})
    case = await db.vision_cases.find_one({"_id": case_oid}, {"user_id": 1})
    await _event(case_oid, case and case["user_id"], "quoted")


async def purge_expired(now: datetime | None = None) -> int:
    """Scheduler: retention reached -> photos and cases deleted (anonymous training copies are kept)."""
    now = now or _now()
    cases = await db.vision_cases.find({"expires_at": {"$lte": now}}).to_list(500)
    await delete_cases(cases, keep_dataset=True)
    return len(cases)


@router.get("/admin/vision/stats")
async def stats(days: int = 30, _: User = Depends(require_admin("moderator", "support", "vision_expert"))):
    """Pilot follow-up: volume, share of conclusive analyses, how often users corrected the trade, safety alerts,
    and the size of the training set per trade (to decide when V2 can be trained)."""
    since = _now() - timedelta(days=max(1, min(days, 365)))
    ev = {e["_id"]: e["n"] async for e in db.vision_events.aggregate([{"$match": {"created_at": {"$gte": since}}}, {"$group": {"_id": "$event", "n": {"$sum": 1}}}])}
    analysed = [e async for e in db.vision_events.find({"created_at": {"$gte": since}, "event": "analysed"}, {"meta": 1})]
    answered = [e async for e in db.vision_events.find({"created_at": {"$gte": since}, "event": "answered"}, {"meta": 1})]
    experts = [e async for e in db.vision_events.find({"created_at": {"$gte": since}, "event": "expert_answered"}, {"meta": 1})]
    dataset = {d["_id"]: d["n"] async for d in db.vision_dataset.aggregate([{"$group": {"_id": "$category_key", "n": {"$sum": 1}}}])}
    pct = lambda a, b: round(a * 100 / b) if b else None  # noqa: E731
    return {"days": days, "events": ev,
            "conclusive_pct": pct(sum(1 for e in analysed if (e["meta"].get("confidence") or 0) >= R.CONFIDENCE_MIN), len(analysed)),
            "trade_corrected_pct": pct(sum(1 for e in answered if e["meta"].get("corrected")), len(answered)),
            "urgent_safety": sum(1 for e in answered if e["meta"].get("safety") == "urgent"),
            "dataset": dict(sorted(dataset.items(), key=lambda x: -x[1])), "dataset_total": sum(dataset.values()),
            "dataset_expert": await db.vision_dataset.count_documents({"label_source": "expert"}),
            "expert": {"requested": ev.get("expert_requested", 0), "answered": len(experts),
                       "pending": await db.vision_cases.count_documents({"expert.status": "pending"}),
                       # how often the machine had already found the trade the expert chose: the model's real-life score
                       "machine_right_pct": pct(sum(1 for e in experts if e["meta"].get("machine_right")), len(experts))}}


async def delete_user_data(uid: ObjectId):
    """Account deletion: every case of the user, with photos and training copies."""
    await delete_cases(await db.vision_cases.find({"user_id": uid}).to_list(10000))
    await db.vision_events.delete_many({"user_id": uid})


# ---------------------------------------------------------------- expert opinion (when the analysis is not enough)

class ExpertAskIn(BaseModel):
    note: Optional[str] = Field(default=None, max_length=500)


@router.post("/vision/cases/{cid}/expert")
async def ask_expert(cid: str, body: ExpertAskIn, user: User = Depends(get_current_user)):
    """The client asks a GoFix expert to look at the photo. One request per case."""
    await _enabled()
    case = await _owned(cid, user)
    if case["status"] not in ("completed", "answered", "quoted"):
        raise HTTPException(409, "not_analysed")
    if case.get("expert"):
        raise HTTPException(409, "expert_already_requested")
    await hit(f"vision_expert:{user.id}", 5, 86400)
    now = _now()
    expert = {"status": "pending", "requested_at": now, "user_note": (body.note or "").strip()[:500] or None}
    await db.vision_cases.update_one({"_id": case["_id"]}, {"$set": {"expert": expert, "updated_at": now}})
    await _event(case["_id"], case["user_id"], "expert_requested", conclusive=(case.get("result") or {}).get("conclusive", False))
    async for staff in db.users.find({"admin_role": "vision_expert"}, {"_id": 1}):
        await notify_key(staff["_id"], "vision_expert", "vision_expert_new", link="/admin?tab=vision", channels=("inapp", "push"))
    return _view(await db.vision_cases.find_one({"_id": case["_id"]}))


def _review_view(case: dict) -> dict:
    """What the expert sees: the photo (via the photo endpoint), the words, the answers and the machine's guess.
    No name, phone or address of the client."""
    res = case.get("result") or {}
    ex = case.get("expert") or {}
    return {"id": str(case["_id"]), "status": ex.get("status"), "requested_at": ex.get("requested_at"),
            "answered_at": ex.get("answered_at"), "user_note": ex.get("user_note"), "lang": case.get("lang") or "fr",
            "description": case.get("description") or "", "answers": case.get("answers") or {},
            "wilaya_code": case.get("wilaya_code"), "quality": case.get("quality") or {}, "consent_dataset": case.get("consent_dataset", False),
            "machine": {"engine": res.get("engine"), "category_key": res.get("category_key"), "confidence": res.get("confidence"),
                        "problems": res.get("problems") or [], "safety_level": res.get("safety_level"),
                        "safety_reasons": res.get("safety_reasons") or []},
            "final_category_key": case.get("final_category_key"),
            "answer": {k: ex.get(k) for k in ("trade", "problems", "safety_level", "message", "photo_usable")} if ex.get("status") == "answered" else None}


@router.get("/admin/vision/reviews")
async def reviews(status: Literal["pending", "answered"] = "pending", page: int = 1,
                  _: User = Depends(require_admin("moderator", "vision_expert"))):
    page = max(1, page)
    q = {"expert.status": status}
    order = 1 if status == "pending" else -1  # oldest request first: nobody waits forever
    docs = await db.vision_cases.find(q).sort("expert.requested_at", order).skip((page - 1) * 20).limit(20).to_list(20)
    return {"items": [_review_view(d) for d in docs], "total": await db.vision_cases.count_documents(q),
            "pending": await db.vision_cases.count_documents({"expert.status": "pending"}), "page": page,
            "problems": [{"key": k, "trade": v["trade"], "fr": v["fr"], "en": v["en"], "ar": v["ar"], "safety": v.get("safety")}
                         for k, v in PROBLEMS.items()],
            "trades": R.TRADES}


class ExpertAnswerIn(BaseModel):
    trade: str = Field(min_length=2, max_length=80)
    problems: list[str] = Field(default_factory=list, max_length=6)
    safety_level: Literal["normal", "caution", "urgent"] = "normal"
    message: str = Field(min_length=3, max_length=1000)
    photo_usable: bool = True  # False: dark, blurry, unrelated -> never used for training


@router.post("/admin/vision/reviews/{cid}")
async def answer_review(cid: str, body: ExpertAnswerIn, request: Request,
                        admin: User = Depends(require_admin("moderator", "vision_expert"))):
    case = await db.vision_cases.find_one({"_id": _oid(cid), "expert": {"$exists": True}})
    if not case:
        raise HTTPException(404, "not_found")
    if body.trade not in R.TRADES:
        raise HTTPException(422, "category_not_allowed")
    problems = list(dict.fromkeys(body.problems))
    if any(p not in PROBLEMS for p in problems):
        raise HTTPException(422, "invalid_problem")
    now = _now()
    lang = case.get("lang") or "fr"
    res = case.get("result") or {}
    level = max(res.get("safety_level", "normal"), body.safety_level, key=lambda x: RANK.get(x, 0))
    reasons = list(res.get("safety_reasons") or [])
    for p in problems:
        reason = PROBLEMS[p].get("safety")
        if reason and reason not in reasons:
            reasons.append(reason)
    first = case["expert"].get("status") != "answered"
    expert = case["expert"] | {"status": "answered", "answered_at": now, "expert_id": ObjectId(admin.id), "trade": body.trade,
                               "problems": problems, "safety_level": body.safety_level, "message": body.message.strip(),
                               "photo_usable": body.photo_usable}
    upd = {"expert": expert, "updated_at": now, "result.safety_level": level, "result.safety_reasons": reasons,
           "result.safety_message": _safety_message(level, reasons, lang)}
    if not res.get("questions"):
        upd["result.questions"] = R.questions_for(body.trade, lang)
    await db.vision_cases.update_one({"_id": case["_id"]}, {"$set": upd})
    machine = res.get("category_key")
    await _event(case["_id"], case["user_id"], "expert_answered", trade=body.trade, problems=problems,
                 machine=machine, machine_right=machine == body.trade, safety=body.safety_level)
    await audit("vision.expert_answer", admin, "vision_case", cid, {"trade": body.trade, "problems": problems}, client_ip(request))
    if case.get("consent_dataset") and body.photo_usable:
        await _add_to_dataset(case | {"expert": expert}, body.trade, problems, source="expert")
    elif not body.photo_usable:  # a bad photo must not stay in the training set either
        async for d in db.vision_dataset.find({"case_id": case["_id"]}):
            get_storage().delete(d["photo_key"], private=True)
        await db.vision_dataset.delete_many({"case_id": case["_id"]})
    if first:
        await notify_key(case["user_id"], "vision_expert", "vision_expert_answered", link=f"/vision/{cid}", channels=("inapp", "push"))
    return _review_view(await db.vision_cases.find_one({"_id": case["_id"]}))
