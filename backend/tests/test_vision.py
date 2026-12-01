"""GOFIX VISION: photo case -> indicative analysis + safety -> answers -> quote request with the private photo."""
import io
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from PIL import Image

from app.adapters.storage import get_storage
from app.api.v1.vision import purge_expired
from tests.conftest import Api, login, register, run


def _jpeg(color=(150, 140, 130), size=(900, 700), noise=True) -> bytes:
    img = Image.new("RGB", size, color)
    if noise:  # some edges so that the photo is not "blurry"
        px = img.load()
        for x in range(0, size[0], 7):
            for y in range(0, size[1], 5):
                px[x, y] = (20, 20, 20)
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=Image.Exif())
    return buf.getvalue()


def _create(c: Api, description="", photo=None, **form):
    data = {"description": description, "consent_photo": "true", "lang": "fr", **{k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in form.items()}}
    return c._req("POST", "/vision/cases", files={"file": ("p.jpg", photo or _jpeg(), "image/jpeg")}, data=data)


def _analysed(c: Api, description, **form) -> dict:
    r = _create(c, description, **form)
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert c.post(f"/vision/cases/{cid}/analyze").status_code == 202
    return c.get(f"/vision/cases/{cid}").json()


def test_photo_is_private_reencoded_and_quality_checked(mdb):
    c, u = register()
    assert _create(c, "fuite", consent_photo=False).json()["detail"] == "consent_required"
    assert c._req("POST", "/vision/cases", files={"file": ("x.txt", b"hello", "text/plain")}, data={"consent_photo": "true"}).status_code == 415
    assert c._req("POST", "/vision/cases", files={"file": ("x.jpg", b"not an image", "image/jpeg")}, data={"consent_photo": "true"}).status_code == 415
    dark = _create(c, "", photo=_jpeg(color=(5, 5, 5), noise=False)).json()
    case = run(mdb.vision_cases.find_one({"_id": ObjectId(dark["id"])}))
    assert case["quality"]["dark"] and case["quality"]["blurry"]
    stored = get_storage().read(case["photo_key"], private=True)
    assert stored[:4] == b"RIFF" and b"Exif" not in stored  # WebP, metadata removed
    # Owner only: another user (or an anonymous visitor) cannot see the photo, nor the case.
    assert c.get(f"/vision/cases/{dark['id']}/photo").headers["content-type"] == "image/webp"
    other, _ = register()
    assert other.get(f"/vision/cases/{dark['id']}/photo").status_code == 404
    assert other.get(f"/vision/cases/{dark['id']}").status_code == 404
    assert Api().get(f"/vision/cases/{dark['id']}/photo").status_code == 401
    # No description -> analysis not conclusive, manual choice, and the photo quality notes.
    c.post(f"/vision/cases/{dark['id']}/analyze")
    v = c.get(f"/vision/cases/{dark['id']}").json()
    assert v["status"] == "completed" and not v["conclusive"] and v["category_key"] is None and v["confidence"] == 0
    assert "non concluante" in v["summary"] and any("sombre" in n for n in v["quality_notes"])


def test_indicative_analysis_never_certain_and_questions():
    c, _ = register()
    v = _analysed(c, "J'ai une fuite d'eau sous l'évier de la cuisine à Bab Ezzouar")
    assert v["conclusive"] and v["category_key"] == "plumber" and v["confidence"] <= 0.85
    assert "à confirmer" in v["summary"] and v["safety_level"] == "normal"
    assert v["wilaya_code"] == 16  # place found in the description
    assert [q["id"] for q in v["questions"]] == ["water_running", "valve_closed", "gas_smell", "since"]
    assert v["questions"][0]["options"][0] == {"id": "yes", "label": "Oui"}
    ar = _analysed(c, "عندي مشكل في الكهرباء البريز ما تخدمش", lang="ar")
    assert ar["category_key"] == "electrician" and ar["questions"][0]["text"].startswith("هل")


def test_safety_rules_stop_repair_advice():
    c, _ = register()
    gas = _analysed(c, "Ça sent le gaz dans la cuisine, la cuisinière ne s'allume plus")
    assert gas["safety_level"] == "urgent" and gas["safety_reasons"] == ["gas"] and "14" in gas["safety_message"]
    appliance = _analysed(c, "Ma cuisinière à gaz ne s'allume plus")
    assert appliance["safety_level"] == "caution" and appliance["safety_reasons"] == ["gas_appliance"]
    sparks = _analysed(c, "my socket makes sparks and smells burning", lang="en")
    assert sparks["safety_level"] == "urgent" and "Do not try to repair" in sparks["safety_message"]
    darija = _analysed(c, "كاين ريحة الغاز في الكوزينة", lang="ar")
    assert darija["safety_level"] == "urgent"
    # A calm description, but an answer reveals the danger -> urgent after the answers.
    v = _analysed(c, "La machine à laver ne démarre plus")
    r = c.post(f"/vision/cases/{v['id']}/answers", json={"category_key": "appliance_repair", "answers": {"appliance": "washer", "burn_marks": "yes"}})
    assert r.status_code == 200, r.text
    assert r.json()["safety_level"] == "urgent" and r.json()["urgency"] == "high"


def test_answers_quote_request_and_provider_sees_photo(mdb):
    client = login("premium.client@gofix.dz")
    v = _analysed(client, "Fuite sous l'évier, ça coule partout", consent_dataset=True)
    cid = v["id"]
    assert client.post(f"/vision/cases/{cid}/answers", json={"category_key": "web_dev"}).json()["detail"] == "category_not_allowed"
    r = client.post(f"/vision/cases/{cid}/answers", json={"category_key": "plumber", "answers": {"water_running": "yes", "valve_closed": "no", "bogus": "x"},
                                                       "wilaya_code": 16})
    a = r.json()
    assert a["status"] == "answered" and a["answers"] == {"water_running": "yes", "valve_closed": "no"} and a["urgency"] == "high"
    assert "L'eau coule-t-elle en continu ? Oui" in a["request_text"] and "Photo jointe" in a["request_text"]
    # Consent given -> anonymous training copy labelled by the trade the user confirmed.
    ds = run(mdb.vision_dataset.find_one({"case_id": ObjectId(cid)}))
    assert ds and ds["category_key"] == "plumber" and "user_id" not in ds
    # Quote request through AI MATCH, linked to the case.
    pro = run(mdb.professional_profiles.find_one({"category_key": "plumber", "status": {"$in": ["verified", "published", "active"]}}))
    if not pro:
        pro = run(mdb.professional_profiles.find_one({"category_key": "plumber"}))
    other, _ = register()
    assert other.post("/requests", json={"kind": "professional", "profile_ids": [str(pro["_id"])], "category_key": "plumber",
                                         "message": a["request_text"], "vision_case_id": cid}).status_code in (402, 422)
    req = client.post("/requests", json={"kind": "professional", "profile_ids": [str(pro["_id"])], "category_key": "plumber", "wilaya_code": 16,
                                         "message": a["request_text"], "vision_case_id": cid})
    if req.status_code == 404:  # demo plumber not public in this dataset: open request instead
        req = client.post("/requests", json={"kind": "professional", "category_key": "plumber", "message": a["request_text"], "vision_case_id": cid})
    assert req.status_code == 201, req.text
    rid = ObjectId(req.json()["id"])
    case = run(mdb.vision_cases.find_one({"_id": ObjectId(cid)}))
    assert case["status"] == "quoted" and case["request_id"] == rid
    rec = run(mdb.requests.find_one({"_id": rid}))["recipients"][0]
    run(mdb.requests.update_one({"_id": rid}, {"$set": {"recipients.0.locked": False}}))
    provider_user = run(mdb.users.find_one({"_id": rec["provider_user_id"]}))
    from app.core.security import create_access_token
    prov = Api(create_access_token(str(provider_user["_id"]), provider_user.get("roles", []), None))
    item = next(x for x in prov.get("/requests/inbox").json()["items"] if x["id"] == str(rid))
    assert item["vision_case_id"] == cid
    assert prov.get(f"/vision/cases/{cid}/photo?size=thumb").status_code == 200
    # Locked recipient -> no photo.
    run(mdb.requests.update_one({"_id": rid}, {"$set": {"recipients.0.locked": True}}))
    assert prov.get(f"/vision/cases/{cid}/photo").status_code == 404
    # History, then effective deletion (files + training copy); the request keeps its text.
    assert any(x["id"] == cid for x in client.get("/vision/cases").json()["items"])
    keys = [case["photo_key"], case["thumb_key"], ds["photo_key"]]
    assert client._req("DELETE", f"/vision/cases/{cid}").status_code == 204
    assert not run(mdb.vision_cases.find_one({"_id": ObjectId(cid)})) and not run(mdb.vision_dataset.find_one({"case_id": ObjectId(cid)}))
    for k in keys:
        try:
            get_storage().read(k, private=True)
            raise AssertionError(f"file still there: {k}")
        except FileNotFoundError:
            pass
    assert run(mdb.requests.find_one({"_id": rid}))["message"]
    run(mdb.requests.delete_one({"_id": rid}))


def test_retention_purge_keeps_only_anonymous_training_copy(mdb):
    c, _ = register()
    v = _analysed(c, "Le mur de la chambre a besoin de peinture", consent_dataset=True)
    c.post(f"/vision/cases/{v['id']}/answers", json={"category_key": "painter", "answers": {"humidity": "no"}})
    oid = ObjectId(v["id"])
    case = run(mdb.vision_cases.find_one({"_id": oid}))
    run(mdb.vision_cases.update_one({"_id": oid}, {"$set": {"expires_at": datetime.now(timezone.utc) - timedelta(minutes=1)}}))
    assert run(purge_expired()) >= 1
    assert not run(mdb.vision_cases.find_one({"_id": oid}))
    ds = run(mdb.vision_dataset.find_one({"photo_key": {"$exists": True}, "case_id": None, "category_key": "painter"}))
    assert ds and get_storage().read(ds["photo_key"], private=True)
    try:
        get_storage().read(case["photo_key"], private=True)
        raise AssertionError("photo should be deleted")
    except FileNotFoundError:
        pass
    get_storage().delete(ds["photo_key"], private=True)
    run(mdb.vision_dataset.delete_one({"_id": ds["_id"]}))


def test_feature_flag_and_admin_stats(mdb):
    c, _ = register()
    run(mdb.feature_flags.update_one({"key": "vision"}, {"$set": {"enabled": False}}))
    try:
        assert _create(c, "fuite").json()["detail"] == "feature_disabled"
    finally:
        run(mdb.feature_flags.update_one({"key": "vision"}, {"$set": {"enabled": True}}))
    s = login("moderateur@gofix.dz").get("/admin/vision/stats").json()
    assert "conclusive_pct" in s and "dataset_total" in s
    assert c.get("/admin/vision/stats").status_code == 403
