"""Training-side view of the GoFix problem list. The list itself lives in backend/app/data/vision_problems.py
(also used by the expert review screen and the API), loaded here by path so ml/ does not need the backend installed.
In the trainer container the file is copied next to this one (vision_problems.py)."""
import importlib.util
from pathlib import Path

_here = Path(__file__).resolve().parent
_candidates = [_here / "vision_problems.py"]  # trainer image: copied next to this file
if len(_here.parents) > 1:  # repository: ml/vision -> backend/app/data
    _candidates.append(_here.parents[1] / "backend" / "app" / "data" / "vision_problems.py")
_path = next((p for p in _candidates if p.exists()), None)
if _path is None:
    raise ImportError("vision_problems.py introuvable (backend/app/data/vision_problems.py)")
_spec = importlib.util.spec_from_file_location("gofix_vision_problems", _path)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

PROBLEMS = _mod.PROBLEMS

TARGET_MIN = 200   # below: the label is not trained, the app keeps the text engine for it
TARGET_GOOD = 500  # from here, a first useful per-problem accuracy can be expected
