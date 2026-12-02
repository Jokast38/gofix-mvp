"""Private files encrypted on disk, and the virus scan of uploads (fake clamd speaking the INSTREAM protocol)."""
import asyncio
import io
import struct

import pytest
from PIL import Image

from app.adapters.storage import MAGIC, LocalStorageAdapter, get_storage
from app.core.config import settings
from app.scripts import encrypt_storage
from tests.conftest import login, register, run
from tests.test_vision import _jpeg

KEY = "k" * 40


def test_private_files_are_encrypted_and_old_files_still_read(tmp_path):
    plain = LocalStorageAdapter(str(tmp_path))
    old = plain.save(b"ancien fichier", "pdf", private=True, folder="documents/u1")
    enc = LocalStorageAdapter(str(tmp_path), KEY)
    key = enc.save(b"%PDF-1.4 carte d'identite", "pdf", private=True, folder="documents/u1")
    on_disk = (tmp_path / "private" / key).read_bytes()
    assert on_disk.startswith(MAGIC) and b"identite" not in on_disk
    assert enc.read(key, private=True) == b"%PDF-1.4 carte d'identite"
    assert enc.read(old, private=True) == b"ancien fichier"  # written before the key was set
    # Public files (served by Nginx) and VISION models (read from disk by the vision container) stay as they are.
    pub = enc.save(b"photo publique", "webp", folder="photos")
    assert (tmp_path / "public" / pub).read_bytes() == b"photo publique"
    enc.write("vision_models/v1/model.onnx", b"\x08onnx", private=True, encrypt=False)
    assert (tmp_path / "private" / "vision_models/v1/model.onnx").read_bytes() == b"\x08onnx"
    # The wrong key cannot read it; no key at all says so clearly.
    with pytest.raises(Exception):
        LocalStorageAdapter(str(tmp_path), "autre-cle-" * 4).read(key, private=True)
    with pytest.raises(RuntimeError):
        LocalStorageAdapter(str(tmp_path)).read(key, private=True)


def test_existing_files_are_encrypted_by_the_script(tmp_path, monkeypatch):
    plain = LocalStorageAdapter(str(tmp_path))
    a = plain.save(b"doc A", "pdf", private=True, folder="documents/u1")
    plain.write("vision_models/v1/model.onnx", b"\x08model", private=True)
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path))
    monkeypatch.setattr(settings, "storage_encryption_key", KEY)
    assert encrypt_storage.main(apply=False) == 0
    assert not (tmp_path / "private" / a).read_bytes().startswith(MAGIC)  # dry run changes nothing
    encrypt_storage.main(apply=True)
    assert (tmp_path / "private" / a).read_bytes().startswith(MAGIC)
    assert (tmp_path / "private" / "vision_models/v1/model.onnx").read_bytes() == b"\x08model"
    assert get_storage().read(a, private=True) == b"doc A"
    encrypt_storage.main(apply=True)  # a second run does not encrypt twice
    assert get_storage().read(a, private=True) == b"doc A"


def test_uploaded_document_is_encrypted_through_the_api(mdb, monkeypatch):
    monkeypatch.setattr(settings, "storage_encryption_key", KEY)
    pro = login("attente.pro@gofix.dz")
    r = pro.post("/provider/documents", data={"doc_type": "diploma"}, files={"file": ("d.pdf", b"%PDF-1.4\nsecret\n%%EOF", "application/pdf")})
    assert r.status_code == 201, r.text
    p = run(mdb.professional_profiles.find_one({"documents.type": "diploma", "documents.name": "d.pdf"}))
    doc = next(d for d in p["documents"] if isinstance(d, dict) and d.get("name") == "d.pdf")
    raw = (get_storage().root / "private" / doc["key"]).read_bytes()
    assert raw.startswith(MAGIC) and b"secret" not in raw
    assert get_storage().read(doc["key"], private=True).startswith(b"%PDF-1.4")


class FakeClamd:
    """Answers like clamd: "stream: OK", or "stream: <signature> FOUND" when the file holds the EICAR marker."""

    def __init__(self):
        self.server = None
        self.scanned = 0

    async def _handle(self, reader, writer):
        assert await reader.readexactly(10) == b"zINSTREAM\0"
        data = b""
        while True:
            (n,) = struct.unpack("!I", await reader.readexactly(4))
            if not n:
                break
            data += await reader.readexactly(n)
        self.scanned += 1
        writer.write(b"stream: Eicar-Test-Signature FOUND\0" if b"EICAR" in data else b"stream: OK\0")
        await writer.drain()
        writer.close()

    async def start(self):
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        return self.server.sockets[0].getsockname()[1]


@pytest.fixture
def clamd(monkeypatch):
    fake = FakeClamd()
    port = run(fake.start())
    monkeypatch.setattr(settings, "clamav_host", "127.0.0.1")
    monkeypatch.setattr(settings, "clamav_port", port)
    yield fake
    fake.server.close()


def test_documents_are_scanned_and_infected_ones_refused(clamd):
    pro = login("attente.pro@gofix.dz")
    ok = pro.post("/provider/documents", data={"doc_type": "id_card"}, files={"file": ("id.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")})
    assert ok.status_code == 201, ok.text
    bad = pro.post("/provider/documents", data={"doc_type": "id_card"},
                   files={"file": ("id.pdf", b"%PDF-1.4\nEICAR-STANDARD-ANTIVIRUS-TEST-FILE\n%%EOF", "application/pdf")})
    assert bad.status_code == 422 and bad.json()["detail"] == "file_infected"
    assert clamd.scanned == 2


def test_vision_photos_are_scanned(clamd):
    c, _ = register()
    r = c.post("/vision/cases", data={"consent_photo": "true"}, files={"file": ("p.jpg", _jpeg(), "image/jpeg")})
    assert r.status_code == 201, r.text
    assert clamd.scanned == 1


def test_upload_refused_when_the_scanner_is_down(monkeypatch):
    monkeypatch.setattr(settings, "clamav_host", "127.0.0.1")
    monkeypatch.setattr(settings, "clamav_port", 9)  # nothing listens there
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(buf, "PNG")
    r = login("attente.pro@gofix.dz").post("/provider/documents", data={"doc_type": "id_card"},
                                           files={"file": ("id.png", buf.getvalue(), "image/png")})
    assert r.status_code == 503 and r.json()["detail"] == "scan_unavailable"
