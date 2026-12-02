"""Virus scan of uploaded files (ID documents, diplomas, VISION photos) with the ClamAV daemon (clamd, INSTREAM).

- CLAMAV_HOST empty -> no scan (development).
- CLAMAV_HOST set -> every upload is scanned; infected -> 422 "file_infected"; scanner unreachable -> 503
  "scan_unavailable" (fail closed: nothing unscanned is stored).
Images are also re-encoded by Pillow, which drops anything hidden in them; PDFs are kept as sent, hence the scan."""
import asyncio
import struct

from fastapi import HTTPException

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger("antivirus")
CHUNK = 64 * 1024
TIMEOUT = 30


async def _instream(data: bytes) -> str:
    reader, writer = await asyncio.wait_for(asyncio.open_connection(settings.clamav_host, settings.clamav_port), 5)
    try:
        writer.write(b"zINSTREAM\0")
        for i in range(0, len(data), CHUNK):
            part = data[i:i + CHUNK]
            writer.write(struct.pack("!I", len(part)) + part)
        writer.write(struct.pack("!I", 0))
        await writer.drain()
        reply = await asyncio.wait_for(reader.read(4096), TIMEOUT)
        return reply.rstrip(b"\0\n").decode("utf-8", "replace")
    finally:
        writer.close()


async def scan(data: bytes, what: str) -> None:
    """Raises HTTPException when the file must not be stored."""
    if not settings.clamav_host:
        return
    try:
        reply = await _instream(data)
    except (OSError, asyncio.TimeoutError) as e:
        log.error("antivirus_unavailable", extra={"ctx": {"error": type(e).__name__, "what": what}})
        raise HTTPException(503, "scan_unavailable")
    if reply.endswith("OK"):
        return
    if reply.endswith("FOUND"):
        log.warning("antivirus_infected", extra={"ctx": {"what": what, "signature": reply.split(":", 1)[-1].strip()[:120]}})
        raise HTTPException(422, "file_infected")
    log.error("antivirus_error", extra={"ctx": {"what": what, "reply": reply[:200]}})
    raise HTTPException(503, "scan_unavailable")
