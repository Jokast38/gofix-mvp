"""Runs an exported VISION model on photos, with only onnxruntime + Pillow + numpy (no PyTorch).
This is the reference for the future server container / app: same preprocessing as train.py eval_tf().

    python predict.py runs/v1 photo1.jpg photo2.jpg
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps


class VisionModel:
    def __init__(self, run_dir: Path | str):
        import onnxruntime as ort

        run_dir = Path(run_dir)
        self.meta = json.loads((run_dir / "labels.json").read_text(encoding="utf-8"))
        self.session = ort.InferenceSession(str(run_dir / "model.onnx"), providers=["CPUExecutionProvider"])

    def preprocess(self, img: Image.Image) -> np.ndarray:
        cfg = self.meta["input"]
        img = ImageOps.exif_transpose(img).convert("RGB")
        w, h = img.size
        short, size = cfg["resize_short_side"], cfg["size"]
        # torchvision Resize(int): short side -> `short`, long side truncated, bilinear
        nw, nh = (short, int(short * h / w)) if w <= h else (int(short * w / h), short)
        img = img.resize((nw, nh), Image.Resampling.BILINEAR)
        left, top = int(round((nw - size) / 2.0)), int(round((nh - size) / 2.0))
        img = img.crop((left, top, left + size, top + size))
        x = np.asarray(img, dtype=np.float32) / 255.0
        x = (x - np.array(cfg["mean"], dtype=np.float32)) / np.array(cfg["std"], dtype=np.float32)
        return x.transpose(2, 0, 1)[None]

    def probs(self, img: Image.Image) -> dict[str, float]:
        """Raw probability of every label (enabled or not)."""
        out = self.session.run(None, {"image": self.preprocess(img)})[0][0]
        return {label: float(p) for label, p in zip(self.meta["labels"], out)}

    def select(self, probs: dict[str, float]) -> list[dict]:
        """Enabled problems above their threshold, most likely first. Never a certainty: callers cap the confidence."""
        out = []
        for label, p in probs.items():
            cfg = self.meta["per_label"][label]
            if cfg["enabled"] and p >= cfg["threshold"]:
                out.append({"problem": label, "trade": self.meta["trades"][label], "score": round(float(p), 3),
                            "safety": self.meta["safety"].get(label)})
        return sorted(out, key=lambda d: -d["score"])

    def predict(self, img: Image.Image) -> list[dict]:
        return self.select(self.probs(img))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    model = VisionModel(sys.argv[1])
    for path in sys.argv[2:]:
        with Image.open(path) as im:
            print(path, json.dumps(model.predict(im), ensure_ascii=False))
