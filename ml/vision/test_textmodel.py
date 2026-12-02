"""Text model: learns problems from expert-labelled descriptions (FR / darija / AR), JSON round trip, numpy-free predict."""
import random
import sys
from pathlib import Path

import pytest

pytest.importorskip("sklearn")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from textmodel import TextModel, normalise  # noqa: E402

LEAK = ["fuite d'eau sous l'évier", "ça coule sous le lavabo", "kayen tasrib ta3 lma f cuisine", "الماء يقطر تحت المغسلة",
        "le tuyau fuit dans la salle de bain", "fuite au plafond de la cuisine", "lma yhabet mel plafond", "تسرب الماء من الأنبوب"]
MOLD = ["moisissure noire au plafond", "taches noires d'humidité sur le mur", "l'7it fih l'3fen", "عفن أسود في الحائط",
        "champignons dans la salle de bain", "mur moisi derrière l'armoire", "رطوبة وعفن في الغرفة", "moisissures sur la peinture"]


def _data(n=60, seed=1):
    rng = random.Random(seed)
    texts, targets = [], []
    for _ in range(n):
        if rng.random() < 0.5:
            texts.append(rng.choice(LEAK) + " " + rng.choice(["svp", "urgent", "", "depuis hier"]))
            targets.append({"water_leak"})
        else:
            texts.append(rng.choice(MOLD) + " " + rng.choice(["svp", "", "depuis un mois"]))
            targets.append({"mold"})
    return texts, targets


def test_normalise_handles_accents_arabic_and_masks():
    assert normalise("Évier FUITÉ") == "evier fuite"
    assert normalise("إصلاح الأنبوب") == normalise("اصلاح الانبوب")
    assert "[tel]" in normalise("appelez [tel] svp")


def test_fit_predict_and_json_round_trip(tmp_path):
    texts, targets = _data()
    model = TextModel.fit(texts, targets, ["water_leak", "mold", "burnt_outlet"])
    assert model.labels == ["water_leak", "mold"]  # burnt_outlet: no examples -> no text output
    leak = model.predict("il y a une fuite sous l'évier de la cuisine")
    assert leak["water_leak"] > 0.6 and leak["mold"] < 0.4
    assert model.predict("عفن في الحائط")["mold"] > 0.6
    assert model.predict("") == {} and model.predict("xyz qwv") == {}
    model.save(tmp_path / "t.json")
    again = TextModel.load(tmp_path / "t.json")
    assert again.predict("fuite sous l'évier") == pytest.approx(model.predict("fuite sous l'évier"), abs=1e-4)


def test_too_few_examples_gives_no_model():
    texts, targets = _data(n=20)
    assert TextModel.fit(texts, targets, ["water_leak", "mold"]) is None
