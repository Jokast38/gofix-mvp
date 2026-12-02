"""Builds the VISION V2 training set from public datasets (sources.py) mapped onto the GoFix problem list (taxonomy.py).

    python prepare.py fetch [--only KEY ...] [--force]   download + check licences      -> data/raw/<key>/
    python prepare.py build                              merge, dedupe, re-encode, label -> data/dataset/
    python prepare.py report                             print data/dataset/report.md again
    python prepare.py preview [--only KEY ...]           12 photos per source class -> data/preview/index.html
    python prepare.py pack                               data/gofix_vision.zip for Google Colab (train_colab.ipynb)

Roboflow sources need a free API key: set ROBOFLOW_API_KEY in the environment (never in a file of the repo).
Output (data/ is ignored by git):
    data/dataset/images/<source>/<id>.jpg   max 640 px, JPEG, no metadata
    data/dataset/manifest.csv               file, source, labels (multi-label, "|"), trades, split_hint, licence, original, dhash
    data/dataset/CREDITS.md                 attribution required by CC BY: ship it with the app ("Crédits")
    data/dataset/report.md                  images per problem vs the 200 / 500 targets, unmapped classes, rejected sources
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sources import ALLOWED_LICENCES, SOURCES  # noqa: E402
from taxonomy import PROBLEMS, TARGET_GOOD, TARGET_MIN  # noqa: E402

HERE = Path(__file__).resolve().parent
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
SPLITS = {"train", "valid", "val", "test"}
MAX_SIDE = 640
UA = {"User-Agent": "gofix-vision-dataset/1.0"}
ROBOFLOW_API = "https://api.roboflow.com"
MENDELEY_API = "https://data.mendeley.com/public-api/datasets"


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")


# ---------------------------------------------------------------- licences

def parse_licence(text: str | None) -> tuple[str | None, str | None]:
    """Returns (allowed licence name, None) or (None, reason). Looks for the first licence mentioned in the text."""
    if not text:
        return None, "licence introuvable"
    t = " ".join(str(text).split()).lower().replace("-", " ").replace("_", " ")
    t = t.replace("creative commons attribution", "cc by").replace("attribution", "by")
    m = re.search(r"cc\s*by((?:\s*(?:nc|nd|sa))*)\s*(\d\.\d)?", t)
    if m:
        extra = m.group(1).split()
        if "nc" in extra:
            return None, "licence non commerciale (NC)"
        if "nd" in extra:
            return None, "licence sans modification (ND)"
        if "sa" in extra:
            return None, "licence share-alike (SA) : à valider par un juriste"
        key = f"cc by {m.group(2) or '4.0'}"
        return (ALLOWED_LICENCES[key], None) if key in ALLOWED_LICENCES else (None, f"version non prévue : {key}")
    for key in ("cc0", "public domain", "mit", "apache 2.0"):
        if re.search(rf"\b{key}\b", t):  # word match: "mit" must not match "submit"
            return ALLOWED_LICENCES[key], None
    if "private" in t or "all rights reserved" in t:
        return None, "licence privée / tous droits réservés"
    return None, "licence non reconnue"


# ---------------------------------------------------------------- downloads

def http_json(url: str, headers: dict | None = None) -> dict:
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def download(url: str, dest: Path, headers: dict | None = None) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=120) as r, open(part, "wb") as f:
        total, done, last = int(r.headers.get("Content-Length") or 0), 0, 0.0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            done += len(chunk)
            if time.time() - last > 2:
                last = time.time()
                print(f"    {done >> 20} Mo" + (f" / {total >> 20} Mo" if total else ""), flush=True)
    part.replace(dest)
    return dest


def archive_tool() -> list[str] | None:
    """A tool able to open RAR/7z (zip is handled by Python). Windows 10+ ships bsdtar as System32\\tar.exe."""
    candidates = [Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32" / "tar.exe", "bsdtar", "7z", "7za"]
    for c in candidates:
        exe = shutil.which(str(c))
        if not exe:
            continue
        if Path(exe).stem.lower().startswith("7z"):
            return [exe, "x", "-y"]
        try:
            out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=10).stdout
        except OSError:
            continue
        if "bsdtar" in out:
            return [exe, "-xf"]
    return None


def extract(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():  # refuse paths escaping dest
                target = (dest / info.filename).resolve()
                if not str(target).startswith(str(dest.resolve())):
                    raise RuntimeError(f"chemin suspect dans l'archive : {info.filename}")
            z.extractall(dest)
        return
    tool = archive_tool()
    if not tool:
        raise RuntimeError(f"impossible d'ouvrir {archive.name} : installer 7-Zip ou bsdtar (libarchive-tools)")
    cmd = tool + [str(archive), f"-o{dest}"] if tool[1] == "x" else tool + [str(archive), "-C", str(dest)]
    subprocess.run(cmd, check=True, capture_output=True)


def fetch_mendeley(src: dict, raw: Path) -> dict:
    meta = http_json(f"{MENDELEY_API}/{src['dataset_id']}")
    lic = (meta.get("data_licence") or {})
    licence, why = parse_licence(lic.get("short_name") or lic.get("full_name"))
    info = {"licence": licence, "licence_raw": lic.get("short_name"), "licence_from": "API Mendeley",
            "version": meta.get("version"),
            "authors": [f"{c.get('first_name', '')} {c.get('last_name', '')}".strip() for c in meta.get("contributors") or []]}
    if not licence:
        return {**info, "rejected": why}
    for f in meta.get("files") or []:
        details = f.get("content_details") or {}
        name = f.get("filename") or f.get("id")
        print(f"  téléchargement {name}")
        archive = download(details["download_url"], raw / "_downloads" / name)
        expected = details.get("sha256_hash")
        if expected and sha256(archive) != expected:
            raise RuntimeError(f"empreinte SHA-256 différente pour {name}")
        if archive.suffix.lower() in {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz"}:
            print(f"  extraction {name}")
            extract(archive, raw / "files")
    shutil.rmtree(raw / "_downloads", ignore_errors=True)
    return info


def fetch_roboflow(src: dict, raw: Path) -> dict:
    key = os.environ.get("ROBOFLOW_API_KEY")
    if not key:
        return {"skipped": "ROBOFLOW_API_KEY absente"}
    auth = {"Authorization": f"Bearer {key}"}  # header, so the key never appears in a URL or an error message
    base = f"{ROBOFLOW_API}/{src['workspace']}/{src['project']}"
    meta = http_json(base, auth)
    project = meta.get("project") or {}
    version = src.get("version")
    if version is None:
        ids = [int(str(v.get("id", "")).rsplit("/", 1)[-1]) for v in meta.get("versions") or [] if str(v.get("id", "")).rsplit("/", 1)[-1].isdigit()]
        if not ids:
            return {"rejected": "aucune version publiée"}
        version = max(ids)
    ptype = str(project.get("type") or "")
    fmt = "multiclass" if "multi" in ptype else "folder" if "classification" in ptype else "coco"
    link = None
    for _ in range(30):  # Roboflow may need a moment to generate the export
        exp = http_json(f"{base}/{version}/{fmt}", auth)
        link = (exp.get("export") or {}).get("link")
        if link:
            break
        time.sleep(5)
    if not link:
        raise RuntimeError("export Roboflow non disponible, réessayer plus tard")
    print(f"  téléchargement v{version} ({fmt})")
    archive = download(link, raw / "_downloads" / "export.zip")
    extract(archive, raw / "files")
    shutil.rmtree(raw / "_downloads", ignore_errors=True)
    lic_text, lic_from = project.get("license"), "API Roboflow"
    if not lic_text:
        readmes = sorted((raw / "files").rglob("README*.txt"))
        lic_text = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in readmes)
        lic_from = "README de l'export"
    m = re.search(r"licen[cs]e[^\n:]*[:\s]+([^\n]{2,80})", lic_text or "", re.I)
    licence, why = parse_licence(m.group(1) if m else lic_text)
    info = {"licence": licence, "licence_raw": (m.group(1).strip() if m else None), "licence_from": lic_from,
            "version": version, "type": ptype or None, "authors": [f"{src['workspace']} (Roboflow Universe)"],
            "classes": project.get("classes")}
    if not licence:
        shutil.rmtree(raw / "files", ignore_errors=True)  # do not keep images we may not use
        return {**info, "rejected": why}
    return info


def fetch_local(src: dict, raw: Path) -> dict:
    path = Path(src["path"])
    if not path.is_dir():
        return {"rejected": f"dossier introuvable : {path}"}
    if not src.get("licence"):
        return {"rejected": "licence à renseigner dans sources.py"}
    return {"licence": src["licence"], "licence_from": "sources.py", "path": str(path), "authors": ["GoFix"]}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def cmd_fetch(args) -> None:
    raw_root = args.data / "raw"
    for src in SOURCES:
        if args.only and src["key"] not in args.only:
            continue
        raw = raw_root / src["key"]
        info_file = raw / "source.json"
        if info_file.exists() and not args.force:
            info = json.loads(info_file.read_text(encoding="utf-8"))
            if not info.get("skipped"):
                print(f"= {src['key']} : déjà récupéré ({info.get('licence') or info.get('rejected')})")
                continue
        print(f"> {src['key']} ({src['kind']})")
        if args.force:
            shutil.rmtree(raw, ignore_errors=True)
        raw.mkdir(parents=True, exist_ok=True)
        try:
            info = {"mendeley": fetch_mendeley, "roboflow": fetch_roboflow, "local": fetch_local}[src["kind"]](src, raw)
        except (urllib.error.URLError, RuntimeError, subprocess.CalledProcessError, KeyError, ValueError) as e:
            msg = getattr(e, "code", None) or str(e)
            print(f"  ERREUR : {msg}")
            info = {"skipped": f"erreur : {msg}"}
        info["fetched_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        info_file.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        state = info.get("rejected") and f"REFUSÉ ({info['rejected']})" or info.get("skipped") and f"ignoré ({info['skipped']})" or f"OK, {info['licence']}"
        print(f"  {state}")


# ---------------------------------------------------------------- reading a source

def split_of(path: Path) -> str:
    for part in path.parts:
        if part.lower() in SPLITS:
            return "valid" if part.lower() == "val" else part.lower()
    return ""


def read_items(root: Path) -> tuple[list[dict], Counter]:
    """Items = {path, classes (set of raw class names), split}. Understands COCO json, Roboflow _classes.csv and
    folder-per-class layouts. Images with no annotation are counted, not kept: we do not know what they show."""
    items, stats, seen = [], Counter(), set()
    for ann in root.rglob("*.json"):
        try:
            data = json.loads(ann.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if not (isinstance(data, dict) and {"images", "annotations", "categories"} <= data.keys()):
            continue
        cats = {c["id"]: c["name"] for c in data["categories"]}
        per_image = defaultdict(set)
        for a in data["annotations"]:
            if a.get("category_id") in cats:
                per_image[a["image_id"]].add(cats[a["category_id"]])
        for img in data["images"]:
            p = (ann.parent / img["file_name"]).resolve()
            seen.add(p)
            if not p.exists():
                stats["fichier manquant"] += 1
            elif not per_image.get(img["id"]):
                stats["sans annotation"] += 1
            else:
                items.append({"path": p, "classes": per_image[img["id"]], "split": split_of(p.relative_to(root))})
    for csv_file in root.rglob("_classes.csv"):
        with open(csv_file, encoding="utf-8") as f:
            rows = list(csv.reader(f))
        if not rows:
            continue
        header = [h.strip() for h in rows[0]]
        for row in rows[1:]:
            p = (csv_file.parent / row[0].strip()).resolve()
            seen.add(p)
            classes = {header[i] for i in range(1, len(header)) if i < len(row) and row[i].strip() == "1"}
            if not p.exists():
                stats["fichier manquant"] += 1
            elif not classes:
                stats["sans annotation"] += 1
            else:
                items.append({"path": p, "classes": classes, "split": split_of(p.relative_to(root))})
    for p in sorted(root.rglob("*")):
        if p.suffix.lower() not in IMAGE_EXT or p.resolve() in seen:
            continue
        parent = p.parent.name
        if p.parent == root or parent.lower() in SPLITS:
            stats["image sans classe"] += 1
            continue
        items.append({"path": p.resolve(), "classes": {parent}, "split": split_of(p.relative_to(root))})
    return items, stats


RF_AUGMENTED = re.compile(r"^(.*)_(jpe?g|png|webp|bmp)\.rf\.[0-9a-f]+$", re.I)


def group_key(path: Path) -> str:
    """Roboflow names copies 'img_jpg.rf.<hash>.jpg': augmented copies of one photo, in the same folder, share 'img'.
    Any other file is its own group (folder datasets reuse names like 00001.jpg in every class folder)."""
    m = RF_AUGMENTED.match(path.stem)
    return f"{path.parent}/{m.group(1).lower()}" if m else str(path)


def dhash(img: Image.Image) -> str:
    g = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    px = g.tobytes()  # mode L: one byte per pixel
    bits = "".join("1" if px[r * 9 + c] > px[r * 9 + c + 1] else "0" for r in range(8) for c in range(8))
    return f"{int(bits, 2):016x}"


# ---------------------------------------------------------------- build

def cmd_build(args) -> None:
    raw_root, out = args.data / "raw", args.data / "dataset"
    if out.exists():
        shutil.rmtree(out)
    (out / "images").mkdir(parents=True)
    rows, credits, report = [], [], {"sources": [], "unmapped": {}, "stats": Counter()}
    hashes: dict[str, str] = {}
    for src in SOURCES:
        info_file = raw_root / src["key"] / "source.json"
        if not info_file.exists():
            report["sources"].append((src, "non récupéré (lancer fetch)", 0))
            continue
        info = json.loads(info_file.read_text(encoding="utf-8"))
        if info.get("rejected") or info.get("skipped") or not info.get("licence"):
            report["sources"].append((src, info.get("rejected") or info.get("skipped") or "licence absente", 0))
            continue
        root = Path(info["path"]) if src["kind"] == "local" else raw_root / src["key"] / "files"
        items, stats = read_items(root)
        report["stats"].update(stats)
        mapping = {norm(k): v for k, v in src["labels"].items()}
        unknown = [p for p in mapping.values() if p is not None and p not in PROBLEMS]
        if unknown:
            raise SystemExit(f"{src['key']} : problème(s) inconnu(s) dans sources.py : {unknown}")
        unmapped = Counter()
        groups: dict[str, dict] = {}
        for it in items:
            labels = set()
            for c in it["classes"]:
                n = norm(c)
                if n not in mapping:
                    unmapped[c] += 1
                elif mapping[n]:
                    labels.add(mapping[n])
            if not labels:
                continue
            g = groups.setdefault(group_key(it["path"]), {**it, "labels": set()})
            g["labels"] |= labels  # augmented copies: keep one image, union of labels
        for g in groups.values():
            if len(g["labels"]) > 1:
                g["labels"].discard("no_visible_problem")  # a problem was seen: the image is not a negative
        if unmapped:
            report["unmapped"][src["key"]] = unmapped
        dup_aug = sum(1 for it in items if any(norm(c) in mapping and mapping[norm(c)] for c in it["classes"])) - len(groups)
        report["stats"]["copies augmentées (Roboflow) retirées"] += max(dup_aug, 0)
        order = sorted(groups.values(), key=lambda g: str(g["path"]))
        random.Random(src["key"]).shuffle(order)
        cap = src.get("max_per_label")
        per_label, kept = Counter(), 0
        (out / "images" / src["key"]).mkdir()
        for g in order:
            if cap and all(per_label[label] >= cap for label in g["labels"]):
                report["stats"]["au-delà du plafond par source"] += 1
                continue
            try:
                with Image.open(g["path"]) as im:
                    im = ImageOps.exif_transpose(im).convert("RGB")
                    h = dhash(im)
                    if h in hashes:
                        report["stats"]["doublons (même image)"] += 1
                        continue
                    im.thumbnail((MAX_SIDE, MAX_SIDE))
                    name = hashlib.sha1(str(g["path"].relative_to(root)).encode()).hexdigest()[:16] + ".jpg"
                    im.save(out / "images" / src["key"] / name, "JPEG", quality=90)  # no exif= : metadata dropped
            except (OSError, ValueError) as e:
                report["stats"]["image illisible"] += 1
                print(f"  illisible : {g['path'].name} ({e})")
                continue
            hashes[h] = src["key"]
            per_label.update(g["labels"])
            kept += 1
            labels = sorted(g["labels"])
            rows.append({"file": f"images/{src['key']}/{name}", "source": src["key"], "labels": "|".join(labels),
                         "trades": "|".join(sorted({PROBLEMS[x]["trade"] or "" for x in labels} - {""})),
                         "split_hint": g["split"], "licence": info["licence"],
                         "original": str(g["path"].relative_to(root)).replace("\\", "/"), "dhash": h})
        print(f"{src['key']} : {kept} images retenues")
        report["sources"].append((src, f"OK, {info['licence']}", kept))
        credits.append((src, info, kept))
    with open(out / "manifest.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["file", "source", "labels", "trades", "split_hint", "licence", "original", "dhash"])
        w.writeheader()
        w.writerows(rows)
    write_credits(out / "CREDITS.md", credits)
    text = render_report(rows, report)
    (out / "report.md").write_text(text, encoding="utf-8")
    print()
    print(text)


def write_credits(path: Path, credits: list) -> None:
    lines = ["# Crédits des images d'entraînement GoFix VISION", "",
             "Le modèle VISION a été entraîné en partie sur les jeux de données suivants.",
             "Modifications apportées : images redimensionnées (640 px max), ré-encodées en JPEG, métadonnées retirées,",
             "classes renommées selon la liste de problèmes GoFix, doublons retirés.", ""]
    for src, info, kept in credits:
        if not kept or src["kind"] == "local":
            continue
        authors = ", ".join(a for a in info.get("authors") or [] if a) or "auteur non indiqué"
        version = f", version {info['version']}" if info.get("version") else ""
        lines.append(f"- **{src['title']}**{version} — {authors}. {src['url']} — licence {info['licence']} — {kept} images.")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def render_report(rows: list[dict], report: dict) -> str:
    per_label, per_label_sources = Counter(), defaultdict(set)
    for r in rows:
        for label in r["labels"].split("|"):
            per_label[label] += 1
            per_label_sources[label].add(r["source"])
    out = ["# Jeu d'entraînement VISION V2", "", f"{len(rows)} images, {len(per_label)} problèmes couverts sur {len(PROBLEMS)}.",
           f"Objectif : {TARGET_MIN} images minimum par problème, {TARGET_GOOD} pour une précision correcte.", "",
           "## Images par problème", "", "| Problème | Métier | Images | Sources | État |", "|---|---|---:|---:|---|"]
    for pid, p in sorted(PROBLEMS.items(), key=lambda kv: (-per_label[kv[0]], kv[0])):
        n = per_label[pid]
        state = "bon" if n >= TARGET_GOOD else "minimum atteint" if n >= TARGET_MIN else "insuffisant" if n else "aucune image"
        out.append(f"| {p['fr']} (`{pid}`) | {p['trade'] or '—'} | {n} | {len(per_label_sources[pid])} | {state} |")
    per_trade = Counter()
    for r in rows:
        for t in r["trades"].split("|"):
            if t:
                per_trade[t] += 1
    out += ["", "## Images par métier", ""] + [f"- {t} : {n}" for t, n in per_trade.most_common()]
    out += ["", "## Sources", "", "| Source | État | Images |", "|---|---|---:|"]
    out += [f"| [{s['title']}]({s['url']}) | {state} | {n} |" for s, state, n in report["sources"]]
    if report["unmapped"]:
        out += ["", "## Classes non reliées (images ignorées)", "",
                "Ajouter la correspondance dans `sources.py` (problème GoFix, ou `None` pour les écarter exprès) :", ""]
        for key, counter in report["unmapped"].items():
            out.append(f"- `{key}` : " + ", ".join(f"`{c}` ({n})" for c, n in counter.most_common()))
    if report["stats"]:
        out += ["", "## Images écartées", ""] + [f"- {k} : {v}" for k, v in report["stats"].most_common()]
    return "\n".join(out) + "\n"


def cmd_preview(args) -> None:
    """One contact sheet (12 distinct photos) per source class + data/preview/index.html, to decide mappings by eye."""
    out = args.data / "preview"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    html = ["<!doctype html><meta charset=utf-8><title>VISION - aperçu des sources</title>",
            "<style>body{font:14px system-ui;margin:16px;max-width:1000px}img{max-width:100%;border:1px solid #ccc}"
            "h2{margin-top:40px}code{background:#eee;padding:1px 4px}</style>",
            "<h1>Aperçu des classes de chaque source</h1><p>Problèmes GoFix possibles : "
            + ", ".join(f"<code>{p}</code>" for p in PROBLEMS) + ", ou <code>None</code> pour écarter.</p>"]
    for src in SOURCES:
        if args.only and src["key"] not in args.only:
            continue
        info_file = args.data / "raw" / src["key"] / "source.json"
        info = json.loads(info_file.read_text(encoding="utf-8")) if info_file.exists() else {}
        if not info.get("licence"):
            continue
        root = Path(info["path"]) if src["kind"] == "local" else args.data / "raw" / src["key"] / "files"
        items, _ = read_items(root)
        by_class: dict[str, dict] = defaultdict(dict)
        for it in items:
            for c in it["classes"]:
                by_class[c].setdefault(group_key(it["path"]), it["path"])
        mapping = {norm(k): v for k, v in src["labels"].items()}
        html.append(f"<h2>{src['key']}</h2><p><a href='{src['url']}'>{src['title']}</a> — {info['licence']}</p>")
        (out / src["key"]).mkdir()
        for c, groups in sorted(by_class.items(), key=lambda kv: -len(kv[1])):
            paths = sorted(groups.values(), key=str)
            random.Random(f"{src['key']}/{c}").shuffle(paths)
            sheet = Image.new("RGB", (200 * 4, 200 * 3), "white")
            for i, p in enumerate(paths[:12]):
                try:
                    with Image.open(p) as im:
                        sheet.paste(ImageOps.fit(im.convert("RGB"), (200, 200)), ((i % 4) * 200, (i // 4) * 200))
                except OSError:
                    pass
            name = f"{src['key']}/{norm(c) or 'classe'}.jpg"
            sheet.save(out / name, "JPEG", quality=80)
            current = mapping[norm(c)] if norm(c) in mapping else "non relié"
            html.append(f"<h3><code>{c}</code> — {len(groups)} photos — actuel : <code>{current}</code></h3><img src='{name}'>")
        print(f"{src['key']} : {len(by_class)} classes")
    (out / "index.html").write_text("\n".join(html), encoding="utf-8")
    print(f"\nOuvrir {out / 'index.html'} dans le navigateur.")


def cmd_pack(args) -> None:
    """data/gofix_vision.zip = dataset + training code, the single file to put on Google Drive for Colab."""
    src = args.data / "dataset"
    if not (src / "manifest.csv").exists():
        raise SystemExit("Pas de jeu construit : lancer `python prepare.py build` d'abord.")
    target = args.data / "gofix_vision.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as z:  # JPEGs do not compress further
        for name in ("train.py", "predict.py", "taxonomy.py"):
            z.write(HERE / name, name)
        z.write(HERE.parents[1] / "backend" / "app" / "data" / "vision_problems.py", "vision_problems.py")
        for p in sorted(src.rglob("*")):
            if p.is_file():
                z.write(p, f"dataset/{p.relative_to(src).as_posix()}")
    print(f"{target} ({target.stat().st_size >> 20} Mo) : à déposer dans Google Drive, dossier GoFix/vision/")


def cmd_report(args) -> None:
    path = args.data / "dataset" / "report.md"
    print(path.read_text(encoding="utf-8") if path.exists() else "Pas encore de rapport : lancer `python prepare.py build`.")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=HERE / "data", help="dossier de travail (défaut : ml/vision/data)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="télécharger les sources et vérifier leur licence")
    f.add_argument("--only", nargs="*", help="clés de sources (voir sources.py)")
    f.add_argument("--force", action="store_true", help="re-télécharger même si déjà récupéré")
    sub.add_parser("build", help="construire data/dataset à partir des sources récupérées")
    sub.add_parser("report", help="réafficher le rapport")
    p = sub.add_parser("preview", help="planches de photos par classe pour choisir les correspondances")
    p.add_argument("--only", nargs="*", help="clés de sources (voir sources.py)")
    sub.add_parser("pack", help="zip du jeu + code d'entraînement, pour Google Colab")
    args = ap.parse_args(argv)
    {"fetch": cmd_fetch, "build": cmd_build, "report": cmd_report, "preview": cmd_preview, "pack": cmd_pack}[args.cmd](args)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
