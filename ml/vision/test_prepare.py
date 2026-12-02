"""python -m pytest ml/vision -q   (offline: builds a fake Roboflow COCO export and a fake folder dataset)"""
import csv
import json
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prepare  # noqa: E402


@pytest.mark.parametrize("text,ok", [
    ("CC BY 4.0", "CC BY 4.0"),
    ("License: Creative Commons Attribution 4.0 International", "CC BY 4.0"),
    ("Public Domain", "Public Domain"),
    ("MIT", "MIT"),
    ("CC BY-NC 4.0", None),
    ("CC BY-SA 4.0", None),
    ("CC BY-NC-ND 4.0", None),
    ("Please submit your images", None),  # "mit" inside a word is not a licence
    ("Private", None),
    ("", None),
])
def test_licences(text, ok):
    assert prepare.parse_licence(text)[0] == ok


def picture(path: Path, seed: int, exif=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (900, 700), (seed * 37 % 255, seed * 91 % 255, seed * 53 % 255))
    d = ImageDraw.Draw(img)
    for i in range(seed % 7 + 2):
        d.rectangle([i * 60 + seed, i * 40, i * 60 + 200 + seed, i * 40 + 90], fill=((i * 70 + seed) % 255, 30, 200))
    kw = {}
    if exif:
        e = Image.Exif()
        e[0x010F] = "PhoneMaker"
        kw["exif"] = e
    img.save(path, "JPEG", **kw)


def test_build_maps_dedupes_caps_and_credits(tmp_path, monkeypatch):
    data = tmp_path / "data"
    # Roboflow-like COCO export: augmented copies, one unannotated image, one unmapped class, multi-label image
    rf = data / "raw" / "rf_fake" / "files" / "train"
    picture(rf / "a_jpg.rf.111.jpg", 1, exif=True)
    picture(rf / "a_jpg.rf.222.jpg", 1)                       # augmented copy of "a"
    picture(rf / "b_jpg.rf.333.jpg", 2)
    picture(rf / "c_jpg.rf.444.jpg", 3)                       # no annotation
    picture(rf / "d_jpg.rf.555.jpg", 4)                       # unmapped class only
    coco = {"categories": [{"id": 0, "name": "defects"}, {"id": 1, "name": "Crack"}, {"id": 2, "name": "Water Seepage"}, {"id": 3, "name": "graffiti"}],
            "images": [{"id": i, "file_name": n} for i, n in enumerate(["a_jpg.rf.111.jpg", "a_jpg.rf.222.jpg", "b_jpg.rf.333.jpg", "c_jpg.rf.444.jpg", "d_jpg.rf.555.jpg"])],
            "annotations": [{"image_id": 0, "category_id": 1}, {"image_id": 1, "category_id": 1}, {"image_id": 2, "category_id": 1},
                            {"image_id": 2, "category_id": 2}, {"image_id": 4, "category_id": 3}]}
    (rf / "_annotations.coco.json").write_text(json.dumps(coco))
    (data / "raw" / "rf_fake" / "source.json").write_text(json.dumps({"licence": "CC BY 4.0", "version": 3, "authors": ["ws (Roboflow Universe)"]}))
    # Folder dataset: 4 positives capped at 2, one copy of b (cross-source duplicate)
    fold = data / "raw" / "fold_fake" / "files" / "set"
    for i in range(4):
        picture(fold / "Positive" / f"p{i}.jpg", 10 + i)
    picture(fold / "Negative" / "n0.jpg", 20)
    picture(fold / "Negative" / "p0.jpg", 21)                 # same file name as a positive: a different image
    picture(fold / "Negative" / "dup.jpg", 2)
    (data / "raw" / "fold_fake" / "source.json").write_text(json.dumps({"licence": "CC BY 4.0", "authors": ["A. Author"]}))
    # A rejected source must not bring anything
    (data / "raw" / "nc_fake").mkdir(parents=True)
    (data / "raw" / "nc_fake" / "source.json").write_text(json.dumps({"rejected": "licence non commerciale (NC)"}))

    monkeypatch.setattr(prepare, "SOURCES", [
        {"key": "rf_fake", "kind": "roboflow", "title": "RF fake", "url": "https://example.org/rf",
         "labels": {"crack": "wall_crack", "water_seepage": "dampness", "defects": None}},
        {"key": "fold_fake", "kind": "mendeley", "title": "Folder fake", "url": "https://example.org/f",
         "labels": {"positive": "wall_crack", "negative": "no_visible_problem"}, "max_per_label": 2},
        {"key": "nc_fake", "kind": "roboflow", "title": "NC fake", "url": "https://example.org/nc", "labels": {}},
    ])
    prepare.main(["--data", str(data), "build"])

    out = data / "dataset"
    rows = list(csv.DictReader(open(out / "manifest.csv", encoding="utf-8")))
    rf_rows = [r for r in rows if r["source"] == "rf_fake"]
    assert sorted(r["labels"] for r in rf_rows) == ["dampness|wall_crack", "wall_crack"]   # a once, b multi-label
    assert {r["trades"] for r in rf_rows} == {"mason", "mason"}
    fold_rows = [r for r in rows if r["source"] == "fold_fake"]
    assert sum(r["labels"] == "wall_crack" for r in fold_rows) == 2                         # cap
    assert sum(r["labels"] == "no_visible_problem" for r in fold_rows) == 2                 # dup.jpg == b removed
    assert all("|" not in r["labels"] for r in fold_rows)                                   # names never merged
    assert "copies augmentées (Roboflow) retirées : 1" in (data / "dataset" / "report.md").read_text(encoding="utf-8")
    assert not [r for r in rows if r["source"] == "nc_fake"]
    for r in rows:
        with Image.open(out / r["file"]) as im:
            assert max(im.size) <= 640 and not im.getexif()                                 # resized, metadata gone
    report = (out / "report.md").read_text(encoding="utf-8")
    assert "`graffiti` (1)" in report and "sans annotation : 1" in report and "licence non commerciale" in report
    credits = (out / "CREDITS.md").read_text(encoding="utf-8")
    assert "RF fake**, version 3" in credits and "A. Author" in credits and "NC fake" not in credits


def test_unknown_problem_in_mapping_stops_the_build(tmp_path, monkeypatch):
    data = tmp_path / "data"
    picture(data / "raw" / "x" / "files" / "Crack" / "1.jpg", 1)
    (data / "raw" / "x" / "source.json").write_text(json.dumps({"licence": "CC BY 4.0"}))
    monkeypatch.setattr(prepare, "SOURCES", [{"key": "x", "kind": "mendeley", "title": "x", "url": "", "labels": {"crack": "fissure"}}])
    with pytest.raises(SystemExit):
        prepare.main(["--data", str(data), "build"])
