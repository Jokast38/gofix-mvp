"""Description -> problems, learnt from the descriptions GoFix experts labelled (FR, AR, darija in Latin or Arabic
letters, EN). Character n-grams inside words, TF-IDF, one logistic regression per problem.

Shared by the trainer (fit, needs scikit-learn + scipy) and the `vision` container (predict, numpy only), so the
text is cut into features in exactly one place. Saved as plain JSON: vocabulary, idf, weights.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from collections import Counter
from pathlib import Path

N_MIN, N_MAX = 2, 4
MAX_FEATURES = 20000
MIN_POSITIVES = 20  # a problem with fewer expert-labelled descriptions gets no text output

_AR_DIACRITICS = re.compile(r"[ً-ٰٟـ]")
_AR_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"})
_TOKEN = re.compile(r"\[tel\]|\[email\]|[^\W_]+", re.UNICODE)


def normalise(text: str) -> str:
    text = _AR_DIACRITICS.sub("", (text or "").lower()).translate(_AR_MAP)
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return " ".join(_TOKEN.findall(text))


def ngrams(text: str) -> Counter:
    out = Counter()
    for word in normalise(text).split():
        if word in ("[tel]", "[email]"):
            continue
        w = f" {word} "
        for n in range(N_MIN, N_MAX + 1):
            for i in range(len(w) - n + 1):
                out[w[i:i + n]] += 1
    return out


class TextModel:
    def __init__(self, labels: list[str], vocab: dict[str, int], idf: list[float], coef: list[list[float]], intercept: list[float]):
        self.labels, self.vocab, self.idf, self.coef, self.intercept = labels, vocab, idf, coef, intercept

    # -------- predict (numpy-free on purpose: a handful of n-grams, a few hundred multiplications)
    def predict(self, text: str) -> dict[str, float]:
        feats = {}
        for g, c in ngrams(text).items():
            j = self.vocab.get(g)
            if j is not None:
                feats[j] = (1 + math.log(c)) * self.idf[j]
        if not feats:
            return {}
        norm = math.sqrt(sum(v * v for v in feats.values()))
        out = {}
        for k, label in enumerate(self.labels):
            z = self.intercept[k] + sum(self.coef[k][j] * v / norm for j, v in feats.items())
            out[label] = 1 / (1 + math.exp(-max(-30.0, min(30.0, z))))
        return out

    def save(self, path: Path) -> None:
        Path(path).write_text(json.dumps({"kind": "gofix-text-ngram-lr", "n": [N_MIN, N_MAX], "labels": self.labels,
                                          "vocab": self.vocab, "idf": self.idf, "coef": self.coef, "intercept": self.intercept},
                                         ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "TextModel":
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(d["labels"], d["vocab"], d["idf"], d["coef"], d["intercept"])

    # -------- fit (trainer only)
    @classmethod
    def fit(cls, texts: list[str], targets: list[set[str]], candidate_labels: list[str]) -> "TextModel | None":
        import numpy as np
        from scipy.sparse import csr_matrix
        from sklearn.linear_model import LogisticRegression

        labels = [l for l in candidate_labels if sum(l in t for t in targets) >= MIN_POSITIVES
                  and sum(l not in t for t in targets) >= MIN_POSITIVES]
        if not labels:
            return None
        grams = [ngrams(t) for t in texts]
        df = Counter(g for doc in grams for g in doc)
        vocab = {g: i for i, (g, n) in enumerate(df.most_common(MAX_FEATURES)) if n >= 2}
        n_docs = len(texts)
        idf = [0.0] * len(vocab)
        for g, i in vocab.items():
            idf[i] = math.log((1 + n_docs) / (1 + df[g])) + 1
        rows, cols, vals = [], [], []
        for r, doc in enumerate(grams):
            feats = {vocab[g]: (1 + math.log(c)) * idf[vocab[g]] for g, c in doc.items() if g in vocab}
            norm = math.sqrt(sum(v * v for v in feats.values())) or 1.0
            for j, v in feats.items():
                rows.append(r)
                cols.append(j)
                vals.append(v / norm)
        X = csr_matrix((vals, (rows, cols)), shape=(n_docs, len(vocab)))
        coef, intercept = [], []
        for label in labels:
            y = np.array([label in t for t in targets], dtype=int)
            lr = LogisticRegression(C=4.0, class_weight="balanced", max_iter=2000).fit(X, y)
            coef.append([round(float(w), 5) for w in lr.coef_[0]])
            intercept.append(float(lr.intercept_[0]))
        return cls(labels, vocab, [round(v, 5) for v in idf], coef, intercept)
