"""GoFix VISION inference container: photo (+ description) -> problems, with the model version the backend asks for.

Internal only (no port published): the backend calls POST /predict. Models are read, never written, from the
backend's private storage (volume mounted read-only): <MODELS_ROOT>/<version>/{model.onnx, labels.json, text_model.json}.
If this container cannot start or crashes (e.g. the CPU lacks instructions onnxruntime needs), the backend answers
with its text engine: nothing breaks for users.
"""
import os
import re
import threading
from collections import OrderedDict
from io import BytesIO
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from PIL import Image

from predict import VisionModel
from textmodel import TextModel

MODELS_ROOT = Path(os.environ.get("MODELS_ROOT", "/data/storage/private/vision_models"))
VERSION_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")
MAX_BYTES = 10 * 1024 * 1024
KEEP = 2  # models kept in memory (the active one + the previous one during a switch)

app = FastAPI(title="GoFix VISION inference", docs_url=None, redoc_url=None)
_cache: "OrderedDict[str, tuple[VisionModel, TextModel | None]]" = OrderedDict()
_lock = threading.Lock()


def _load(version: str):
    if not VERSION_RE.match(version):
        raise HTTPException(422, "invalid_version")
    with _lock:
        if version in _cache:
            _cache.move_to_end(version)
            return _cache[version]
        folder = MODELS_ROOT / version
        if not (folder / "model.onnx").exists() or not (folder / "labels.json").exists():
            raise HTTPException(404, "model_not_found")
        text_file = folder / "text_model.json"
        loaded = (VisionModel(folder), TextModel.load(text_file) if text_file.exists() else None)
        _cache[version] = loaded
        while len(_cache) > KEEP:
            _cache.popitem(last=False)
        return loaded


@app.get("/health")
def health():
    flags = ""
    try:
        flags = next((l for l in Path("/proc/cpuinfo").read_text().splitlines() if l.startswith("flags")), "")
    except OSError:
        pass
    return {"ok": True, "loaded": list(_cache), "cpu": {f: f in flags.split() for f in ("sse4_2", "avx", "avx2", "avx512f")}}


@app.post("/predict")
def predict(version: str = Form(...), description: str = Form(default="", max_length=1000), lang: str = Form(default="fr"),
            file: UploadFile = File(...)):
    image_model, text_model = _load(version)
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "file_too_large")
    try:
        with Image.open(BytesIO(data)) as img:
            probs = image_model.probs(img)
    except (OSError, ValueError):
        raise HTTPException(415, "invalid_image")
    weight = float((image_model.meta.get("fusion") or {}).get("text_weight") or 0)
    text_probs = text_model.predict(description) if text_model and weight > 0 and description.strip() else {}
    for label, p in text_probs.items():
        if label in probs:
            probs[label] = (1 - weight) * probs[label] + weight * p
    return {"version": version, "problems": image_model.select(probs), "text_used": bool(text_probs)}
