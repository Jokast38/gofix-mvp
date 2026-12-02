"""Training pipeline run by the trainer container (driven by n8n).

sync     : copy the GoFix expert-labelled photos (anonymous) from the API; photos deleted at GoFix disappear here too.
run      : public dataset + GoFix photos -> several image models trained in parallel (one process each) + the text
           model on the expert-labelled descriptions -> evaluation on the GoFix HOLDOUT (1 expert photo in 5, never
           trained on) -> the best model is uploaded as a CANDIDATE only if it beats the active one. An admin decides.
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import numpy as np
from PIL import Image, ImageOps

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent / "vision"))  # repository layout (in the image, everything sits in one folder)
TRAIN_PY = HERE / "train.py" if (HERE / "train.py").exists() else HERE.parent / "vision" / "train.py"
from predict import VisionModel  # noqa: E402
from taxonomy import PROBLEMS  # noqa: E402
from textmodel import TextModel  # noqa: E402

WORK = Path(os.environ.get("WORK_DIR", "/work"))
PUBLIC = Path(os.environ.get("PUBLIC_DATASET", "/public/dataset"))
API = os.environ.get("GOFIX_API_URL", "").rstrip("/")
TOKEN = os.environ.get("GOFIX_ML_TOKEN", "")
MAX_PARALLEL = int(os.environ.get("MAX_PARALLEL", "2"))
GOFIX_REPEAT = int(os.environ.get("GOFIX_REPEAT", "3"))  # GoFix photos look like real requests: they count more
MIN_HOLDOUT = int(os.environ.get("MIN_HOLDOUT", "30"))     # below: compare models on the public test split only
MIN_GAIN = float(os.environ.get("MIN_GAIN", "0.01"))       # mAP points a candidate must win to be proposed
TEXT_WEIGHTS = (0.0, 0.2, 0.35, 0.5)
TRAIN_LIMIT = int(os.environ.get("TRAIN_LIMIT", "0"))      # >0 = quick check on N photos (never in real use)


def log(path: Path, msg: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def _client() -> httpx.Client:
    if not API or not TOKEN:
        raise RuntimeError("GOFIX_API_URL et GOFIX_ML_TOKEN doivent être définis (ml/training.env)")
    return httpx.Client(base_url=API, headers={"Authorization": f"Bearer {TOKEN}"}, timeout=120)


# ---------------------------------------------------------------- sync

def sync(min_new: int = 50, force: bool = False) -> dict:
    root = WORK / "gofix"
    images = root / "images"
    images.mkdir(parents=True, exist_ok=True)
    items, after = [], None
    with _client() as c:
        while True:
            page = c.get("/ml/vision/dataset", params={"limit": 1000, **({"after_id": after} if after else {})}).json()
            items += page["items"]
            after = page.get("next")
            if not after:
                break
        labelled = [i for i in items if i["label_source"] == "expert" and i["problems"]]
        wanted = {i["id"] for i in labelled}
        for p in images.glob("*.jpg"):  # deleted at GoFix (user's right to erasure) -> deleted here
            if p.stem not in wanted:
                p.unlink()
        downloaded = 0
        for i in labelled:
            target = images / f"{i['id']}.jpg"
            if target.exists():
                continue
            r = c.get(f"/ml/vision/dataset/{i['id']}/photo")
            if r.status_code != 200:
                continue
            with Image.open(io.BytesIO(r.content)) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((640, 640))
                im.save(target, "JPEG", quality=90)
            downloaded += 1
        summary = c.get("/ml/vision/summary").json()
    with open(root / "gofix.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["id", "file", "labels", "trade", "holdout", "lang", "description"])
        w.writeheader()
        for i in labelled:
            if (images / f"{i['id']}.jpg").exists():
                w.writerow({"id": i["id"], "file": f"{i['id']}.jpg", "labels": "|".join(i["problems"]), "trade": i["trade"] or "",
                            "holdout": int(i["holdout"]), "lang": i["lang"], "description": i["description"]})
    holdout = sum(1 for i in labelled if i["holdout"])
    new = summary.get("new_expert_since_active", 0)
    should = force or new >= min_new
    return {"gofix_expert": len(labelled), "gofix_holdout": holdout, "downloaded": downloaded, "new_since_active": new,
            "active_model": summary.get("active_model"), "public_dataset": (PUBLIC / "manifest.csv").exists(),
            "should_train": should, "min_new": min_new}


def _gofix_rows() -> list[dict]:
    path = WORK / "gofix" / "gofix.csv"
    return list(csv.DictReader(open(path, encoding="utf-8"))) if path.exists() else []


# ---------------------------------------------------------------- dataset of one run

def build_dataset(run_dir: Path) -> tuple[Path, dict]:
    ds = run_dir / "dataset"
    (ds / "images").mkdir(parents=True, exist_ok=True)
    rows = []
    if (PUBLIC / "manifest.csv").exists():
        os.symlink(PUBLIC / "images", ds / "images" / "public", target_is_directory=True)
        for r in csv.DictReader(open(PUBLIC / "manifest.csv", encoding="utf-8")):
            rows.append(r | {"file": "images/public/" + r["file"].split("/", 1)[1]})
    gofix = [r for r in _gofix_rows() if r["holdout"] == "0"]
    if gofix:
        os.symlink(WORK / "gofix" / "images", ds / "images" / "gofix", target_is_directory=True)
    for r in gofix:
        trades = "|".join(sorted({PROBLEMS[l]["trade"] or "" for l in r["labels"].split("|") if l in PROBLEMS} - {""}))
        row = {"file": f"images/gofix/{r['file']}", "source": "gofix", "labels": r["labels"], "trades": trades,
               "split_hint": "train", "licence": "GoFix", "original": r["id"], "dhash": ""}
        rows += [row] * GOFIX_REPEAT
    if not rows:
        raise RuntimeError("aucune donnée : jeu public absent et aucune photo GoFix étiquetée")
    with open(ds / "manifest.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["file", "source", "labels", "trades", "split_hint", "licence", "original", "dhash"])
        w.writeheader()
        w.writerows(rows)
    return ds, {"public": len(rows) - len(gofix) * GOFIX_REPEAT, "gofix_train": len(gofix)}


def train_image(run_dir: Path, ds: Path, arch: str, epochs: int, workers: int) -> dict:
    out = run_dir / arch
    logfile = run_dir / f"{arch}.log"
    cmd = [sys.executable, str(TRAIN_PY), "--data", str(ds), "--out", str(out), "--arch", arch,
           "--epochs", str(epochs), "--workers", str(workers)] + (["--limit", str(TRAIN_LIMIT)] if TRAIN_LIMIT else [])
    # Each parallel run gets its share of the cores (otherwise they fight for all of them and everything crawls)
    threads = str(max(1, (os.cpu_count() or 2) // max(1, MAX_PARALLEL)))
    env = os.environ | {"OMP_NUM_THREADS": threads, "MKL_NUM_THREADS": threads}
    with open(logfile, "a", encoding="utf-8") as f:
        code = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=TRAIN_PY.parent, env=env).returncode
    return {"arch": arch, "ok": code == 0 and (out / "model.onnx").exists(), "dir": str(out)}


def train_text(run_dir: Path) -> dict:
    rows = [r for r in _gofix_rows() if r["holdout"] == "0" and r["description"].strip()]
    model = TextModel.fit([r["description"] for r in rows], [set(r["labels"].split("|")) for r in rows], list(PROBLEMS))
    if not model:
        return {"ok": False, "reason": f"pas assez de descriptions étiquetées ({len(rows)})"}
    model.save(run_dir / "text_model.json")
    return {"ok": True, "labels": model.labels, "descriptions": len(rows)}


# ---------------------------------------------------------------- evaluation

def _ap(p: np.ndarray, y: np.ndarray) -> float:
    if y.sum() == 0:
        return float("nan")
    order = np.argsort(-p)
    y = y[order]
    precision = np.cumsum(y) / np.arange(1, len(y) + 1)
    return float((precision * y).sum() / y.sum())


def evaluate_on_holdout(model_dir: Path, text: TextModel | None, weight: float, holdout: list[dict]) -> dict:
    """mAP on GoFix holdout photos, for the labels this model knows and that appear at least 3 times."""
    vm = VisionModel(model_dir)
    labels = vm.meta["labels"]
    P, Y = [], []
    for r in holdout:
        with Image.open(WORK / "gofix" / "images" / r["file"]) as im:
            probs = vm.probs(im)
        if text and weight > 0 and r["description"].strip():
            for label, p in text.predict(r["description"]).items():
                if label in probs:
                    probs[label] = (1 - weight) * probs[label] + weight * p
        truth = set(r["labels"].split("|"))
        P.append([probs[l] for l in labels])
        Y.append([int(l in truth) for l in labels])
    P, Y = np.array(P), np.array(Y)
    per = {l: _ap(P[:, i], Y[:, i]) for i, l in enumerate(labels) if Y[:, i].sum() >= 3}
    vals = [v for v in per.values() if not math.isnan(v)]
    return {"n": len(holdout), "map": round(float(np.mean(vals)), 4) if vals else None,
            "per_label": {k: round(v, 3) for k, v in per.items()}}


def _public_map(model_dir: Path) -> float | None:
    meta = json.loads((model_dir / "labels.json").read_text(encoding="utf-8"))
    vals = [v["ap"] for v in meta["per_label"].values() if isinstance(v.get("ap"), (int, float)) and not math.isnan(v["ap"])]
    return round(float(np.mean(vals)), 4) if vals else None


def run(run_dir: Path, variants: list[str], epochs: int, workers: int, upload: bool = True) -> dict:
    run_dir.mkdir(parents=True, exist_ok=True)
    logfile = run_dir / "run.log"
    ds, counts = build_dataset(run_dir)
    log(logfile, f"jeu : {counts}, variantes {variants}, {MAX_PARALLEL} en parallèle")
    with ThreadPoolExecutor(max_workers=MAX_PARALLEL + 1) as pool:
        text_job = pool.submit(train_text, run_dir)
        sem = threading.Semaphore(MAX_PARALLEL)

        def one(arch):
            with sem:
                log(logfile, f"début {arch}")
                res = train_image(run_dir, ds, arch, epochs, workers)
                log(logfile, f"fin {arch} : {'ok' if res['ok'] else 'ÉCHEC (voir ' + arch + '.log)'}")
                return res
        image_jobs = [pool.submit(one, a) for a in variants]
        text_res = text_job.result()
        image_res = [j.result() for j in image_jobs]
    # A run killed while sharing the machine (usually memory) gets one more chance alone
    for i, res in enumerate(image_res):
        if not res["ok"] and len(variants) > 1:
            log(logfile, f"nouvel essai seul : {res['arch']}")
            shutil.rmtree(run_dir / res["arch"], ignore_errors=True)
            image_res[i] = train_image(run_dir, ds, res["arch"], epochs, workers)
            log(logfile, f"fin {res['arch']} (seul) : {'ok' if image_res[i]['ok'] else 'ÉCHEC'}")
    log(logfile, f"modèle texte : {text_res}")
    text = TextModel.load(run_dir / "text_model.json") if text_res.get("ok") else None
    holdout = [r for r in _gofix_rows() if r["holdout"] == "1"]
    use_holdout = len(holdout) >= MIN_HOLDOUT
    candidates = []
    for res in image_res:
        if not res["ok"]:
            continue
        d = Path(res["dir"])
        entry = {"arch": res["arch"], "public_map": _public_map(d), "text_weight": 0.0, "holdout": None}
        if use_holdout:
            best = None
            for w in (TEXT_WEIGHTS if text else (0.0,)):
                ev = evaluate_on_holdout(d, text, w, holdout)
                if best is None or (ev["map"] or 0) > (best[1]["map"] or 0):
                    best = (w, ev)
            entry["text_weight"], entry["holdout"] = best
        entry["score"] = entry["holdout"]["map"] if use_holdout and entry["holdout"]["map"] is not None else entry["public_map"]
        candidates.append(entry)
        log(logfile, f"{res['arch']} : {entry['score']} ({'photos GoFix' if use_holdout else 'test public'})")
    if not candidates:
        raise RuntimeError("aucun modèle image n'a terminé")
    winner = max(candidates, key=lambda e: e["score"] or 0)

    summary = {}
    if API and TOKEN:
        with _client() as c:
            summary = c.get("/ml/vision/summary").json()
    active = summary.get("active_model")
    active_score, compared_on = None, None
    if active:
        local = WORK / "published" / active["version"]
        if use_holdout and local.exists():
            aw = float((json.loads((local / "labels.json").read_text(encoding="utf-8")).get("fusion") or {}).get("text_weight") or 0)
            at = TextModel.load(local / "text_model.json") if (local / "text_model.json").exists() else None
            active_score, compared_on = evaluate_on_holdout(local, at, aw, holdout)["map"], "photos GoFix (même holdout)"
        elif local.exists():
            active_score, compared_on = _public_map(local), "test public"
        else:
            active_score, compared_on = (active.get("holdout") or {}).get("map"), "score enregistré du modèle actif"
    improved = active is None or active_score is None or (winner["score"] or 0) >= active_score + MIN_GAIN
    version = f"v{time.strftime('%Y%m%d-%H%M')}-{winner['arch'].split('_')[0]}"
    report = {"version": version, "winner": winner, "candidates": candidates, "text_model": text_res, "data": counts,
              "gofix_holdout": winner["holdout"] or {"n": len(holdout), "map": None},
              "evaluated_on": "photos GoFix" if use_holdout else f"test public (moins de {MIN_HOLDOUT} photos GoFix de contrôle)",
              "active": {"version": active["version"], "score": active_score, "compared_on": compared_on} if active else None,
              "improved": improved, "uploaded": False}
    if improved and upload:
        win_dir = run_dir / winner["arch"]
        meta = json.loads((win_dir / "labels.json").read_text(encoding="utf-8"))
        meta |= {"version": version, "fusion": {"text_weight": winner["text_weight"]}}
        (win_dir / "labels.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
        files = {"model": ("model.onnx", (win_dir / "model.onnx").read_bytes()),
                 "labels": ("labels.json", (win_dir / "labels.json").read_bytes()),
                 "metrics": ("metrics.md", (win_dir / "metrics.md").read_bytes() + _report_md(report).encode()),
                 "report": ("report.json", json.dumps(report, ensure_ascii=False, default=float).encode())}
        if text and winner["text_weight"] > 0:
            files["text_model"] = ("text_model.json", (run_dir / "text_model.json").read_bytes())
        with _client() as c:
            r = c.post("/ml/vision/models", data={"version": version}, files=files)
        report["uploaded"] = r.status_code == 201
        report["upload_status"] = r.status_code
        if report["uploaded"]:
            pub = WORK / "published" / version
            shutil.copytree(win_dir, pub, ignore=shutil.ignore_patterns("best.pt", "predictions.npz"), dirs_exist_ok=True)
            if "text_model" in files:
                shutil.copy(run_dir / "text_model.json", pub / "text_model.json")
    (run_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    (run_dir / "report.md").write_text(_report_md(report), encoding="utf-8")
    log(logfile, f"terminé : gagnant {winner['arch']} ({winner['score']}), amélioration {improved}, envoyé {report['uploaded']}")
    return report


def _report_md(r: dict) -> str:
    fmt = lambda v: "—" if v is None else f"{v * 100:.1f} %"  # noqa: E731
    lines = ["", f"## Comparaison de l'entraînement {r['version']}", "",
             f"Évalué sur : {r['evaluated_on']}. Photos GoFix d'entraînement : {r['data'].get('gofix_train', 0)}.", "",
             "| Modèle | Score (mAP) | Test public | Poids du texte |", "|---|---:|---:|---:|"]
    for c in r["candidates"]:
        lines.append(f"| {c['arch']} | {fmt(c['score'])} | {fmt(c['public_map'])} | {c['text_weight']:.2f} |")
    if r["active"]:
        lines += ["", f"Modèle actif {r['active']['version']} : {fmt(r['active']['score'])} ({r['active']['compared_on']})."]
    lines += ["", "Meilleur que le modèle actif : " + ("oui" if r["improved"] else "non") + "."]
    return "\n".join(lines) + "\n"
