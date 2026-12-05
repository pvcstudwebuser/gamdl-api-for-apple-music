"""Small authenticated HTTP bridge from ArchiveTune to a local GAMDL CLI.

Run this only on a trusted LAN or behind HTTPS + an access-controlled reverse proxy.
The GAMDL installation and its own account/session configuration are managed separately.
"""
from __future__ import annotations

import hmac
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import json

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

APP_DIR = Path(__file__).resolve().parent
API_KEY = os.environ.get("GAMDL_API_KEY", "").strip()
GAMDL_BIN = os.environ.get("GAMDL_BIN", "gamdl").strip() or "gamdl"
GAMDL_WORKDIR = Path(os.environ.get("GAMDL_WORKDIR", str(Path.home()))).expanduser().resolve()
OUTPUT_ROOT = Path(os.environ.get("GAMDL_OUTPUT_ROOT", str(APP_DIR / "cache"))).expanduser().resolve()
TIMEOUT_SECONDS = max(60, int(os.environ.get("GAMDL_TIMEOUT_SECONDS", "1200")))
ALLOWED_QUALITIES = {"alac", "aac", "aac-web", "aac-he", "aac-he-web"}
AUDIO_SUFFIXES = {".m4a", ".m4b", ".mp4", ".aac"}

app = FastAPI(title="ArchiveTune GAMDL Bridge", version="1.0.0")
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def require_key(provided: str | None) -> None:
    if not API_KEY:
        raise HTTPException(status_code=503, detail="Server is not configured: GAMDL_API_KEY is missing.")
    if not provided or not hmac.compare_digest(provided, API_KEY):
        raise HTTPException(status_code=401, detail="Invalid API key.")


def get_lock(key: str) -> threading.Lock:
    with _locks_guard:
        if key not in _locks:
            _locks[key] = threading.Lock()
        return _locks[key]


def lookup_track_url(track_id: str, country: str) -> str:
    query = urlencode({"id": track_id, "entity": "song", "country": country})
    request = Request(
        "https://itunes.apple.com/lookup?" + query,
        headers={"Accept": "application/json", "User-Agent": "ArchiveTune-GAMDL-Bridge/1.0"},
    )
    try:
        with urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise RuntimeError("Apple catalog lookup failed") from exc
    for item in payload.get("results", []):
        if str(item.get("trackId", "")) == track_id and item.get("trackViewUrl"):
            return str(item["trackViewUrl"])
    raise RuntimeError("Apple catalog did not return a song URL for this track ID")


def cached_audio(directory: Path) -> Path | None:
    if not directory.exists():
        return None
    candidates = [p for p in directory.rglob("*") if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES]
    if not candidates:
        return None
    candidates.sort(key=lambda p: (p.stat().st_size, p.name), reverse=True)
    return candidates[0]


def make_audio(track_id: str, quality: str, country: str) -> Path:
    track_dir = OUTPUT_ROOT / country / track_id / quality
    existing = cached_audio(track_dir)
    if existing:
        return existing

    track_url = lookup_track_url(track_id, country)
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix=f"{track_id}-{quality}-", dir=str(OUTPUT_ROOT)))
    command = [
        GAMDL_BIN,
        "--output-path", str(work_dir),
        "--song-codec-priority", quality,
        "--no-synced-lyrics",
        track_url,
    ]
    try:
        completed = subprocess.run(
            command,
            cwd=str(GAMDL_WORKDIR),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
        if completed.returncode != 0:
            # Keep details server-side; do not return subprocess output or credentials to the client.
            raise RuntimeError(f"GAMDL exited with status {completed.returncode}; inspect bridge server logs.")
        produced = cached_audio(work_dir)
        if not produced:
            raise RuntimeError("GAMDL completed without producing a supported audio file.")
        track_dir.mkdir(parents=True, exist_ok=True)
        final_path = track_dir / ("audio" + produced.suffix.lower())
        shutil.copy2(produced, final_path)
        return final_path
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("GAMDL timed out. Increase GAMDL_TIMEOUT_SECONDS or check the backend.") from exc
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


@app.get("/health")
def health(x_api_key: str | None = Header(default=None)):
    require_key(x_api_key)
    executable = shutil.which(GAMDL_BIN)
    return {"ok": bool(executable), "gamdl": Path(executable).name if executable else None}


@app.get("/stream/{track_id}")
async def stream(
    track_id: str,
    quality: str = Query(default="alac"),
    country: str = Query(default="us", min_length=2, max_length=2),
    x_api_key: str | None = Header(default=None),
):
    require_key(x_api_key)
    if not re.fullmatch(r"[0-9]{1,20}", track_id):
        raise HTTPException(status_code=400, detail="Invalid Apple track ID.")
    if quality not in ALLOWED_QUALITIES:
        raise HTTPException(status_code=400, detail="Unsupported quality option.")
    if not re.fullmatch(r"[a-zA-Z]{2}", country):
        raise HTTPException(status_code=400, detail="Country must be a two-letter storefront code.")

    key = f"{track_id}:{quality}:{country.lower()}"
    lock = get_lock(key)
    try:
        def resolve() -> Path:
            with lock:
                return make_audio(track_id, quality, country.lower())
        audio_path = await run_in_threadpool(resolve)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="GAMDL bridge could not resolve this track.") from exc

    return FileResponse(
        path=str(audio_path),
        media_type="audio/mp4",
        filename=audio_path.name,
        content_disposition_type="inline",
        headers={"Cache-Control": "private, max-age=3600"},
    )
