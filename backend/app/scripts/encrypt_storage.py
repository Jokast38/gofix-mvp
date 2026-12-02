"""Encrypts the private files written before STORAGE_ENCRYPTION_KEY was set (run once, after setting it):

    docker compose exec backend python -m app.scripts.encrypt_storage          # dry run: counts only
    docker compose exec backend python -m app.scripts.encrypt_storage --apply

VISION models stay as they are (the `vision` container reads them from the disk). Each file is replaced atomically."""
import os
import sys
from pathlib import Path

from app.adapters.storage import encrypt_bytes, is_encrypted
from app.core.config import settings

SKIP = ("vision_models",)


def main(apply: bool) -> int:
    if not settings.storage_encryption_key:
        print("STORAGE_ENCRYPTION_KEY is not set: nothing to do")
        return 1
    root = Path(settings.storage_local_root) / "private"
    todo = done = 0
    for p in root.rglob("*"):
        if not p.is_file() or p.name.endswith(".tmp") or p.relative_to(root).parts[0] in SKIP:
            continue
        data = p.read_bytes()
        if is_encrypted(data):
            done += 1
            continue
        todo += 1
        if apply:
            tmp = p.with_name(p.name + ".tmp")
            tmp.write_bytes(encrypt_bytes(data, settings.storage_encryption_key))
            os.replace(tmp, p)
    print(f"already encrypted: {done}, {'encrypted now' if apply else 'to encrypt (add --apply)'}: {todo}")
    return 0


if __name__ == "__main__":
    sys.exit(main("--apply" in sys.argv))
