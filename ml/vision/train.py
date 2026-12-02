"""Trains the VISION V2 problem classifier on data/dataset (built by prepare.py) and exports it to ONNX.

Multi-label: one sigmoid per problem, a photo can show several problems or none.
Backbone: torchvision MobileNetV3-Large (BSD-3 code, ImageNet weights). Small (~21 MB), fast on a CPU without GPU
or AVX-512, and small enough to run on a phone later.

    python train.py --data data/dataset --out runs/v1              # full training (GPU strongly advised: Colab)
    python train.py --data data/dataset --out runs/smoke --limit 300 --epochs 1   # quick check on a laptop

Output (runs/<name>/):
    model.onnx      input "image" float32 [N,3,224,224] (preprocessing below), output "probs" [N,labels] in 0..1
    labels.json     labels, per-label thresholds and "enabled", preprocessing, metrics: what the app/server reads
    metrics.md      per-problem precision / recall on the test split, in French, for GoFix
    best.pt         PyTorch weights (to resume or fine-tune on GoFix photos)
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from torch import nn
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler
from torchvision import models, transforms

sys.path.insert(0, str(Path(__file__).resolve().parent))
from taxonomy import PROBLEMS, TARGET_MIN  # noqa: E402

SIZE, RESIZE = 224, 256
MEAN, STD = [0.485, 0.456, 0.406], [0.229, 0.224, 0.225]
MIN_PRECISION = 0.80   # a suggestion shown to a client must be right at least 4 times out of 5
MIN_AP = 0.60          # below this average precision on validation, the label is exported disabled
MIN_SUPPORT = 15       # fewer test photos than this: metrics are too noisy to trust, label disabled
THRESHOLD_FLOOR = 0.50  # a suggestion needs at least an even chance


def eval_tf():
    """Must match predict.py and any future server/app code: resize short side 256, centre crop 224, ImageNet norm."""
    return transforms.Compose([transforms.Resize(RESIZE), transforms.CenterCrop(SIZE), transforms.ToTensor(),
                               transforms.Normalize(MEAN, STD)])


def train_tf():
    return transforms.Compose([
        transforms.RandomResizedCrop(SIZE, scale=(0.5, 1.0)),
        transforms.RandomHorizontalFlip(),
        transforms.RandomRotation(10),
        transforms.ColorJitter(0.3, 0.3, 0.3, 0.03),  # phone cameras, dim kitchens, yellow light
        transforms.ToTensor(),
        transforms.Normalize(MEAN, STD),
    ])


class Photos(Dataset):
    def __init__(self, root: Path, rows: list[dict], labels: list[str], tf):
        self.root, self.rows, self.tf = root, rows, tf
        self.index = {label: i for i, label in enumerate(labels)}
        self.targets = torch.zeros(len(rows), len(labels))
        for r, row in enumerate(rows):
            for label in row["labels"].split("|"):
                if label in self.index:
                    self.targets[r, self.index[label]] = 1

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        with Image.open(self.root / self.rows[i]["file"]) as im:
            return self.tf(im.convert("RGB")), self.targets[i]


def split_rows(rows: list[dict], seed: int) -> tuple[list, list, list]:
    """Roboflow's own valid/test splits are kept (their augmented copies only live in train). The rest is split
    80/10/10 per source, so every source is represented in validation and test."""
    train, val, test = [], [], []
    rest: dict[str, list] = {}
    for r in rows:  # "train" = forced into training (GoFix photos: their holdout is kept apart by the trainer)
        {"valid": val, "test": test, "train": train}.get(r["split_hint"], rest.setdefault(r["source"], [])).append(r)
    rng = random.Random(seed)
    for src in sorted(rest):
        items = sorted(rest[src], key=lambda r: r["file"])
        rng.shuffle(items)
        n = len(items)
        test += items[: n // 10]
        val += items[n // 10: n // 5]
        train += items[n // 5:]
    return train, val, test


ARCHS = ("mobilenet_v3_large", "efficientnet_b0")  # both BSD-3 (torchvision), both small enough for a CPU or a phone


def build_model(n_labels: int, pretrained: bool, arch: str = "mobilenet_v3_large") -> nn.Module:
    if arch == "efficientnet_b0":
        m = models.efficientnet_b0(weights=models.EfficientNet_B0_Weights.IMAGENET1K_V1 if pretrained else None)
        m.classifier[1] = nn.Linear(m.classifier[1].in_features, n_labels)
        return m
    m = models.mobilenet_v3_large(weights=models.MobileNet_V3_Large_Weights.IMAGENET1K_V2 if pretrained else None)
    m.classifier[3] = nn.Linear(m.classifier[3].in_features, n_labels)
    return m


@torch.no_grad()
def predict(model, loader, device) -> tuple[np.ndarray, np.ndarray]:
    model.eval()
    probs, targets = [], []
    for x, y in loader:
        probs.append(torch.sigmoid(model(x.to(device))).float().cpu())
        targets.append(y)
    return torch.cat(probs).numpy(), torch.cat(targets).numpy()


def average_precision(p: np.ndarray, y: np.ndarray) -> float:
    if y.sum() == 0:
        return float("nan")
    order = np.argsort(-p)
    y = y[order]
    tp = np.cumsum(y)
    precision = tp / np.arange(1, len(y) + 1)
    return float((precision * y).sum() / y.sum())


def pick_threshold(p: np.ndarray, y: np.ndarray) -> float:
    """Lowest threshold whose precision reaches MIN_PRECISION (best recall at that precision); else the F0.5 best.
    Never below THRESHOLD_FLOOR: client photos differ from the public test photos, a model that is "sure" at 20 %
    there would show far too many wrong suggestions in real life."""
    best_t, best_f = 0.5, -1.0
    for t in np.arange(THRESHOLD_FLOOR, 0.96, 0.01):
        pred = p >= t
        tp, fp, fn = (pred & (y == 1)).sum(), (pred & (y == 0)).sum(), (~pred & (y == 1)).sum()
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        if prec >= MIN_PRECISION and tp > 0:
            return round(float(t), 2)
        f = (1.25 * prec * rec / (0.25 * prec + rec)) if prec + rec else 0.0
        if f > best_f:
            best_t, best_f = float(t), f
    return round(best_t, 2)


def label_metrics(p: np.ndarray, y: np.ndarray, t: float) -> dict:
    pred = p >= t
    tp, fp, fn = int((pred & (y == 1)).sum()), int((pred & (y == 0)).sum()), int((~pred & (y == 1)).sum())
    return {"support": int(y.sum()), "precision": tp / (tp + fp) if tp + fp else 0.0,
            "recall": tp / (tp + fn) if tp + fn else 0.0, "ap": average_precision(p, y)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=Path(__file__).resolve().parent / "data" / "dataset")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--epochs", type=int, default=15)
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--limit", type=int, default=0, help="use only N photos (quick check)")
    ap.add_argument("--no-pretrained", action="store_true", help="offline tests only")
    ap.add_argument("--arch", choices=ARCHS, default="mobilenet_v3_large")
    args = ap.parse_args(argv)

    torch.manual_seed(args.seed)
    random.seed(args.seed)
    args.out.mkdir(parents=True, exist_ok=True)
    rows = list(csv.DictReader(open(args.data / "manifest.csv", encoding="utf-8")))
    if args.limit:
        random.Random(args.seed).shuffle(rows)
        rows = rows[: args.limit]
    counts = Counter(label for r in rows for label in r["labels"].split("|"))
    floor = TARGET_MIN if not args.limit else 1
    labels = sorted(label for label, n in counts.items() if n >= floor and label in PROBLEMS)
    skipped = {label: n for label, n in counts.items() if label not in labels}
    rows = [r for r in rows if set(r["labels"].split("|")) & set(labels)]
    train_rows, val_rows, test_rows = split_rows(rows, args.seed)
    print(f"{len(labels)} problèmes entraînés, écartés (trop peu de photos) : {skipped or 'aucun'}")
    print(f"photos : {len(train_rows)} entraînement / {len(val_rows)} validation / {len(test_rows)} test")

    train_ds = Photos(args.data, train_rows, labels, train_tf())
    val_ds, test_ds = Photos(args.data, val_rows, labels, eval_tf()), Photos(args.data, test_rows, labels, eval_tf())
    # Rare problems are drawn more often (1/sqrt(frequency) of the image's rarest label)
    freq = train_ds.targets.sum(0).clamp(min=1)
    w = (train_ds.targets / freq.sqrt()).max(1).values
    sampler = WeightedRandomSampler(w.double(), num_samples=len(train_ds), replacement=True)
    kw = {"batch_size": args.batch, "num_workers": args.workers, "pin_memory": torch.cuda.is_available()}
    train_dl = DataLoader(train_ds, sampler=sampler, drop_last=len(train_ds) > args.batch, **kw)
    val_dl, test_dl = DataLoader(val_ds, **kw), DataLoader(test_ds, **kw)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = build_model(len(labels), not args.no_pretrained, args.arch).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    steps = max(1, args.epochs * len(train_dl))
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=args.lr, total_steps=steps, pct_start=0.15)
    loss_fn = nn.BCEWithLogitsLoss()
    scaler = torch.amp.GradScaler(enabled=device == "cuda")
    best_map, history = -1.0, []
    for epoch in range(1, args.epochs + 1):
        model.train()
        t0, total, n = time.time(), 0.0, 0
        for x, y in train_dl:
            x, y = x.to(device, non_blocking=True), y.to(device, non_blocking=True)
            with torch.autocast(device_type=device, enabled=device == "cuda"):
                loss = loss_fn(model(x), y)
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            sched.step()
            total, n = total + loss.item() * len(x), n + len(x)
        p, y = predict(model, val_dl, device)
        aps = [average_precision(p[:, i], y[:, i]) for i in range(len(labels))]
        val_map = float(np.nanmean(aps)) if not all(math.isnan(a) for a in aps) else 0.0
        history.append({"epoch": epoch, "loss": total / max(n, 1), "val_map": val_map})
        flag = ""
        if val_map > best_map:
            best_map, flag = val_map, "  <- meilleur"
            torch.save({"labels": labels, "arch": args.arch, "state_dict": model.state_dict()}, args.out / "best.pt")
        print(f"époque {epoch}/{args.epochs}  perte {total / max(n, 1):.4f}  mAP validation {val_map:.3f}  ({time.time() - t0:.0f} s){flag}")

    model.load_state_dict(torch.load(args.out / "best.pt", map_location=device)["state_dict"])
    p_val, y_val = predict(model, val_dl, device)
    p_test, y_test = predict(model, test_dl, device)
    np.savez_compressed(args.out / "predictions.npz", val=p_val, val_y=y_val, test=p_test, test_y=y_test)  # for the evaluator
    per_label = {}
    for i, label in enumerate(labels):
        t = pick_threshold(p_val[:, i], y_val[:, i])
        m = label_metrics(p_test[:, i], y_test[:, i], t)
        val_ap = average_precision(p_val[:, i], y_val[:, i])
        enabled = (not math.isnan(val_ap) and val_ap >= MIN_AP and m["support"] >= MIN_SUPPORT
                   and m["precision"] >= MIN_PRECISION - 0.1)
        per_label[label] = {"threshold": t, "enabled": enabled, "val_ap": val_ap, **m}

    export_onnx(model.to("cpu").eval(), args.out / "model.onnx")
    meta = {
        "model": f"gofix-vision-{args.arch}", "arch": args.arch, "version": args.out.name, "created": time.strftime("%Y-%m-%d"),
        "input": {"name": "image", "size": SIZE, "resize_short_side": RESIZE, "crop": "center", "mean": MEAN, "std": STD,
                  "layout": "NCHW", "range": "0..1 then normalised", "color": "RGB"},
        "output": {"name": "probs", "activation": "sigmoid"},
        "labels": labels, "trades": {label: PROBLEMS[label]["trade"] for label in labels},
        "safety": {label: PROBLEMS[label]["safety"] for label in labels if PROBLEMS[label].get("safety")},
        "per_label": per_label, "skipped_labels": skipped,
        "data": {"train": len(train_rows), "val": len(val_rows), "test": len(test_rows)}, "history": history,
        "rules": {"min_precision": MIN_PRECISION, "min_ap": MIN_AP, "min_support": MIN_SUPPORT},
    }
    (args.out / "labels.json").write_text(json.dumps(_finite(meta), ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    report = render_metrics(meta)
    (args.out / "metrics.md").write_text(report, encoding="utf-8")
    print("\n" + report)


def _finite(v):
    """NaN (no test photo for a label) -> null: NaN is not valid JSON for the API and the app."""
    if isinstance(v, (float, np.floating)):
        return float(v) if math.isfinite(v) else None
    if isinstance(v, dict):
        return {k: _finite(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_finite(x) for x in v]
    return v


class WithSigmoid(nn.Module):
    def __init__(self, m):
        super().__init__()
        self.m = m

    def forward(self, image):
        return torch.sigmoid(self.m(image))


def export_onnx(model: nn.Module, path: Path) -> None:
    dummy = torch.randn(1, 3, SIZE, SIZE)
    wrapped = WithSigmoid(model).eval()
    kw = {"input_names": ["image"], "output_names": ["probs"], "opset_version": 17}
    try:  # TorchScript exporter: one self-contained file, works on every onnxruntime
        torch.onnx.export(wrapped, (dummy,), str(path), dynamic_axes={"image": {0: "n"}, "probs": {0: "n"}}, dynamo=False, **kw)
    except TypeError:  # older torch without the dynamo argument
        torch.onnx.export(wrapped, (dummy,), str(path), dynamic_axes={"image": {0: "n"}, "probs": {0: "n"}}, **kw)
    try:
        import onnxruntime as ort
    except ImportError:
        print("onnxruntime absent : vérification ONNX sautée")
        return
    x = torch.randn(4, 3, SIZE, SIZE)
    ref = wrapped(x).detach().numpy()
    got = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"]).run(None, {"image": x.numpy()})[0]
    diff = float(np.abs(ref - got).max())
    if diff > 1e-3:
        raise SystemExit(f"ONNX différent de PyTorch (écart {diff:.5f})")
    print(f"ONNX vérifié (écart max avec PyTorch {diff:.6f}), {path.stat().st_size / 1e6:.1f} Mo")


def render_metrics(meta: dict) -> str:
    pct = lambda v: f"{v * 100:.0f} %"  # noqa: E731
    out = [f"# Modèle VISION {meta['version']} — résultats sur les photos de test", "",
           f"Photos : {meta['data']['train']} entraînement, {meta['data']['val']} validation, {meta['data']['test']} test.",
           f"Un problème est **activé** si sa précision moyenne (AP) en validation dépasse {pct(MIN_AP)}, qu'il a au moins "
           f"{MIN_SUPPORT} photos de test et une précision proche de {pct(MIN_PRECISION)}. Sinon l'app garde l'analyse du texte.", "",
           "- **Précision** : quand le modèle propose ce problème, à quelle fréquence il a raison.",
           "- **Rappel** : sur les photos qui montrent ce problème, combien il en trouve.", "",
           "| Problème | Photos test | Précision | Rappel | AP | Seuil | Activé |", "|---|---:|---:|---:|---:|---:|---|"]
    for label, m in sorted(meta["per_label"].items(), key=lambda kv: -(kv[1]["ap"] if not math.isnan(kv[1]["ap"]) else -1)):
        ap = "—" if math.isnan(m["ap"]) else pct(m["ap"])
        out.append(f"| {PROBLEMS[label]['fr']} | {m['support']} | {pct(m['precision'])} | {pct(m['recall'])} | {ap} | "
                   f"{m['threshold']:.2f} | {'oui' if m['enabled'] else 'non'} |")
    if meta["skipped_labels"]:
        out += ["", "Non entraînés (moins de 200 photos) : " + ", ".join(PROBLEMS.get(k, {}).get("fr", k) for k in meta["skipped_labels"]) + "."]
    out += ["", "Limite : les photos de test viennent des mêmes jeux publics que l'entraînement. Les vrais chiffres "
                "se mesureront sur des photos GoFix (à garder de côté, jamais utilisées pour l'entraînement)."]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
