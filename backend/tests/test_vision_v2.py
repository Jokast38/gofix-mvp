"""VISION V2: expert opinion when the analysis is not enough, labels for training, API for the training machine,
model registry with admin activation, photo + description fusion and fallback to the text engine."""
from bson import ObjectId

from app.api.v1 import vision_ml
from app.core.config import settings
from tests.conftest import Api, login, register, run
from tests.test_vision import _analysed, _create, _jpeg

TOKEN = "t" * 48


def _expert_case(c: Api, description="", consent_dataset=True) -> dict:
    return _analysed(c, description, consent_dataset=consent_dataset)


def test_expert_opinion_labels_the_photo_for_training(mdb):
    c, u = register()
    v = _expert_case(c, "Regardez, appelez-moi au 0555 12 34 56 ou a@b.dz")
    assert not v["conclusive"] and v["expert"] is None
    assert c.post(f"/vision/cases/{v['id']}/expert", json={"note": "C'est sous l'évier"}).json()["expert"]["status"] == "pending"
    assert c.post(f"/vision/cases/{v['id']}/expert", json={}).json()["detail"] == "expert_already_requested"
    other, _ = register()
    assert other.post(f"/vision/cases/{v['id']}/expert", json={}).status_code == 404

    expert = login("expert.vision@gofix.dz")
    assert c.get("/admin/vision/reviews").status_code == 403
    queue = expert.get("/admin/vision/reviews").json()
    item = next(i for i in queue["items"] if i["id"] == v["id"])
    assert item["user_note"] == "C'est sous l'évier" and "full_name" not in item and queue["pending"] >= 1
    assert len(queue["problems"]) == 27 and "plumber" in queue["trades"]
    # Photo: the expert can see it once an opinion was asked; a support agent cannot.
    assert expert.get(f"/vision/cases/{v['id']}/photo").status_code == 200
    assert login("support@gofix.dz").get(f"/vision/cases/{v['id']}/photo").status_code == 404
    staff_notif = run(mdb.notifications.find_one({"type": "vision_expert", "link": "/admin?tab=vision"}))
    assert staff_notif

    bad = expert.post(f"/admin/vision/reviews/{v['id']}", json={"trade": "plumber", "problems": ["fissure"], "message": "ok ok"})
    assert bad.json()["detail"] == "invalid_problem"
    r = expert.post(f"/admin/vision/reviews/{v['id']}", json={
        "trade": "plumber", "problems": ["water_leak", "exposed_wiring"], "safety_level": "caution",
        "message": "Fuite sous l'évier, des fils sont proches : coupez le disjoncteur avant tout."})
    assert r.status_code == 200 and r.json()["answer"]["trade"] == "plumber"

    mine = c.get(f"/vision/cases/{v['id']}").json()
    assert mine["conclusive"] and mine["category_key"] == "plumber" and mine["expert"]["status"] == "answered"
    assert [p["label"] for p in mine["expert"]["problems"]] == ["Fuite d'eau visible", "Fils dénudés ou apparents"]
    assert mine["safety_level"] == "caution" and "electric" in mine["safety_reasons"] and "disjoncteur" in mine["safety_message"]
    assert [q["id"] for q in mine["questions"]][0] == "water_running"
    assert run(mdb.notifications.find_one({"user_id": ObjectId(u["id"]), "type": "vision_expert", "link": f"/vision/{v['id']}"}))

    d = run(mdb.vision_dataset.find_one({"case_id": ObjectId(v["id"])}))
    assert d["label_source"] == "expert" and d["problems"] == ["water_leak", "exposed_wiring"] and d["category_key"] == "plumber"
    assert "0555" not in d["description"] and "a@b.dz" not in d["description"] and "[tel]" in d["description"]
    assert "user_id" not in d and isinstance(d["holdout"], bool)
    # The client then picks another trade: the expert label is kept for training.
    c.post(f"/vision/cases/{v['id']}/answers", json={"category_key": "electrician", "answers": {}})
    assert run(mdb.vision_dataset.find_one({"case_id": ObjectId(v["id"])}))["category_key"] == "plumber"
    # An unusable photo leaves the training set.
    expert.post(f"/admin/vision/reviews/{v['id']}", json={"trade": "plumber", "problems": [], "message": "Photo floue",
                                                           "photo_usable": False})
    assert not run(mdb.vision_dataset.find_one({"case_id": ObjectId(v["id"])}))
    stats = login("moderateur@gofix.dz").get("/admin/vision/stats").json()
    assert stats["expert"]["answered"] >= 1 and "machine_right_pct" in stats["expert"]


def test_without_training_consent_the_expert_answers_but_nothing_is_kept(mdb):
    c, _ = register()
    v = _expert_case(c, "", consent_dataset=False)
    c.post(f"/vision/cases/{v['id']}/expert", json={})
    login("expert.vision@gofix.dz").post(f"/admin/vision/reviews/{v['id']}", json={"trade": "mason", "problems": ["wall_crack"], "message": "Fissure de surface"})
    assert c.get(f"/vision/cases/{v['id']}").json()["category_key"] == "mason"
    assert not run(mdb.vision_dataset.find_one({"case_id": ObjectId(v["id"])}))


def _onnx_like() -> bytes:
    return b"\x08\x08" + b"\x00" * 64


def _labels(labels=("water_leak", "wall_crack")) -> bytes:
    import json
    # "NaN" exactly as Python's json writes a score with no test photo: must not break the API
    return json.dumps({"labels": list(labels), "per_label": {l: {"threshold": 0.5, "enabled": True, "ap": float("nan")} for l in labels},
                       "rules": {}, "data": {"train": 10}}).encode()


def _upload(api: Api, version: str, labels: bytes | None = None):
    files = {"model": ("model.onnx", _onnx_like()), "labels": ("labels.json", labels or _labels()),
             "metrics": ("metrics.md", b"# ok"), "report": ("report.json", b'{"gofix_holdout": {"n": 0}}')}
    return api._req("POST", "/ml/vision/models", data={"version": version}, files=files,
                    headers={"Authorization": f"Bearer {TOKEN}"})


def test_training_machine_api_needs_the_token_and_models_need_an_admin(mdb, monkeypatch):
    monkeypatch.setattr(settings, "vision_ml_token", "")
    assert Api().get("/ml/vision/summary").status_code == 404  # closed when no token is configured
    monkeypatch.setattr(settings, "vision_ml_token", TOKEN)
    assert Api().get("/ml/vision/summary").status_code == 401
    assert Api().get("/ml/vision/summary", headers={"Authorization": "Bearer wrong"}).status_code == 401
    ml = Api(TOKEN)
    c, _ = register()
    v = _expert_case(c)
    c.post(f"/vision/cases/{v['id']}/expert", json={})
    login("expert.vision@gofix.dz").post(f"/admin/vision/reviews/{v['id']}", json={"trade": "painter", "problems": ["mold"], "message": "Moisissure"})
    summary = ml.get("/ml/vision/summary").json()
    assert summary["expert"] >= 1 and summary["by_problem"].get("mold", 0) >= 1
    items, after = [], None
    while True:
        page = ml.get("/ml/vision/dataset", params={"limit": 2, **({"after_id": after} if after else {})}).json()
        items += page["items"]
        after = page["next"]
        if not after:
            break
    item = next(i for i in items if i["problems"] == ["mold"])
    assert item["trade"] == "painter" and item["label_source"] == "expert" and "case_id" not in item
    assert ml.get(f"/ml/vision/dataset/{item['id']}/photo").headers["content-type"] == "image/webp"

    assert _upload(ml, "Bad Version").json()["detail"] == "invalid_version"
    assert _upload(ml, "v-bad", _labels(("fissure",))).json()["detail"] == "invalid_labels"
    assert _upload(ml, "v-test-1").status_code == 201
    assert _upload(ml, "v-test-1").json()["detail"] == "version_exists"
    assert run(mdb.notifications.find_one({"type": "vision_model"}))

    expert, mod = login("expert.vision@gofix.dz"), login("moderateur@gofix.dz")
    listed = expert.get("/admin/vision/models").json()["items"]
    assert listed[0]["version"] == "v-test-1" and listed[0]["status"] == "candidate" and listed[0]["metrics_md"] == "# ok"
    assert listed[0]["per_label"]["water_leak"]["ap"] is None
    assert expert.post("/admin/vision/models/v-test-1/activate").status_code == 403  # experts label, moderators decide
    assert mod.post("/admin/vision/models/v-test-1/activate").json()["status"] == "active"
    assert ml.get("/ml/vision/summary").json()["active_model"]["version"] == "v-test-1"
    assert _upload(ml, "v-test-2").status_code == 201
    mod.post("/admin/vision/models/v-test-2/activate")
    statuses = {m["version"]: m["status"] for m in mod.get("/admin/vision/models").json()["items"]}
    assert statuses["v-test-2"] == "active" and statuses["v-test-1"] == "retired"
    mod.post("/admin/vision/models/deactivate")
    assert run(mdb.vision_models.count_documents({"status": "active"})) == 0
    assert run(mdb.audit_logs.find_one({"action": "vision.model_activate"}))


def test_photo_model_is_combined_with_the_words_and_never_certain(mdb, monkeypatch):
    run(mdb.vision_models.insert_one({"version": "v-fusion", "status": "active", "created_at": None}))
    try:
        answer = {}

        async def fake(photo, description, lang):
            assert photo[:4] == b"RIFF"
            return {"version": "v-fusion", "problems": answer["problems"]}
        monkeypatch.setattr(vision_ml, "predict_photo", fake)
        c, _ = register()
        answer["problems"] = [{"problem": "water_leak", "score": 0.8}, {"problem": "no_visible_problem", "score": 0.7}]
        v = _analysed(c, "")
        assert v["conclusive"] and v["category_key"] == "plumber" and v["confidence"] == 0.8
        assert v["summary"].startswith("La photo évoque : fuite d'eau visible") and v["engine"] == "v-fusion+text-hints-1"
        assert [p["key"] for p in v["problems"]] == ["water_leak"]
        # Photo and words agree -> small bonus, still capped
        answer["problems"] = [{"problem": "water_leak", "score": 0.97}]
        assert _analysed(c, "fuite d'eau sous l'évier")["confidence"] == 0.9
        # They disagree -> the user chooses
        answer["problems"] = [{"problem": "water_leak", "score": 0.9}]
        conflict = _analysed(c, "ma prise électrique ne marche plus")
        assert not conflict["conclusive"] and conflict["photo_conflict"] and "autre métier" in conflict["summary"]
        # Dangerous-looking photo: caution, never an emergency on the photo alone
        answer["problems"] = [{"problem": "exposed_wiring", "score": 0.85}]
        wires = _analysed(c, "")
        assert wires["safety_level"] == "caution" and wires["safety_reasons"] == ["electric"] and "disjoncteur" in wires["safety_message"]
    finally:
        run(mdb.vision_models.delete_many({"version": "v-fusion"}))


def test_service_down_falls_back_to_the_text_engine(mdb, monkeypatch):
    run(mdb.vision_models.insert_one({"version": "v-down", "status": "active", "created_at": None}))
    try:
        monkeypatch.setattr(settings, "vision_service_url", "http://127.0.0.1:9")  # nothing listens there
        c, _ = register()
        v = _analysed(c, "J'ai une fuite d'eau sous l'évier")
        assert v["engine"] == "text-hints-1" and v["category_key"] == "plumber" and v["problems"] == []
        assert run(vision_ml.predict_photo(_jpeg(), "", "fr")) is None
    finally:
        run(mdb.vision_models.delete_many({"version": "v-down"}))


def test_expert_needs_an_analysed_case():
    c, _ = register()
    cid = _create(c, "").json()["id"]
    assert c.post(f"/vision/cases/{cid}/expert", json={}).json()["detail"] == "not_analysed"
