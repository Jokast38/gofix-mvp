"""Offline end-to-end check of train.py + predict.py on a tiny synthetic dataset (no pretrained weights, 1 epoch)."""
import csv
import json
import sys
from pathlib import Path

import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("torchvision")
from PIL import Image, ImageDraw  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import train  # noqa: E402


def test_train_exports_a_usable_model(tmp_path):
    data = tmp_path / "dataset"
    (data / "images" / "s").mkdir(parents=True)
    rows = []
    for i in range(48):
        label = ["wall_crack", "mold", "water_leak|dampness"][i % 3]
        img = Image.new("RGB", (300, 260), (200, 200, 200))
        d = ImageDraw.Draw(img)
        if "wall_crack" in label:
            d.line([(0, i * 3), (300, 200 - i)], fill=(20, 20, 20), width=5)
        elif "mold" in label:
            for k in range(30):
                d.ellipse([(k * 37 + i) % 280, (k * 53) % 240, (k * 37 + i) % 280 + 12, (k * 53) % 240 + 12], fill=(40, 60, 30))
        else:
            d.rectangle([60, 40, 240, 220], fill=(90, 120, 200))
        img.save(data / "images" / "s" / f"{i}.jpg")
        rows.append({"file": f"images/s/{i}.jpg", "source": "s", "labels": label, "trades": "", "split_hint": "",
                     "licence": "CC BY 4.0", "original": f"{i}.jpg", "dhash": f"{i:016x}"})
    with open(data / "manifest.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    out = tmp_path / "run"
    train.main(["--data", str(data), "--out", str(out), "--epochs", "1", "--batch", "16", "--workers", "0",
                "--limit", "48", "--no-pretrained"])

    meta = json.loads((out / "labels.json").read_text(encoding="utf-8"))
    assert meta["labels"] == ["dampness", "mold", "wall_crack", "water_leak"]
    assert meta["trades"]["water_leak"] == "plumber"
    assert set(meta["per_label"]) == set(meta["labels"])
    assert all(0.5 <= v["threshold"] <= 0.95 for v in meta["per_label"].values())
    assert (out / "model.onnx").exists() and "Précision" in (out / "metrics.md").read_text(encoding="utf-8")

    ort = pytest.importorskip("onnxruntime")  # noqa: F841
    import predict
    model = predict.VisionModel(out)
    with Image.open(data / "images" / "s" / "0.jpg") as im:
        result = model.predict(im)
    assert isinstance(result, list)
    # Disabled labels are never returned, whatever their score
    for r in result:
        assert meta["per_label"][r["problem"]]["enabled"]
