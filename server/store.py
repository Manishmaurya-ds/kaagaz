"""Temporary file store. Uploads and results are deleted automatically after FILE_TTL_MINUTES."""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", "/tmp/kaagaz-data"))
TTL = int(os.environ.get("FILE_TTL_MINUTES", "60")) * 60
ID_RE = re.compile(r"^[a-f0-9]{32}$")

DATA_DIR.mkdir(parents=True, exist_ok=True)


def _dir(fid: str) -> Path:
    if not ID_RE.match(fid or ""):
        raise KeyError(fid)
    d = DATA_DIR / fid
    if not d.exists():
        raise KeyError(fid)
    return d


def put(src: Path | None, name: str, data: bytes | None = None, move: bool = True) -> str:
    fid = uuid.uuid4().hex
    d = DATA_DIR / fid
    d.mkdir(parents=True)
    ext = Path(name).suffix.lower()
    target = d / f"file{ext}"
    if data is not None:
        target.write_bytes(data)
    elif move:
        shutil.move(str(src), target)
    else:
        shutil.copy(src, target)
    (d / "meta.json").write_text(json.dumps({"name": name, "created": time.time()}))
    return fid


def path(fid: str) -> Path:
    d = _dir(fid)
    for p in d.iterdir():
        if p.name.startswith("file"):
            return p
    raise KeyError(fid)


def meta(fid: str) -> dict:
    d = _dir(fid)
    m = json.loads((d / "meta.json").read_text())
    p = path(fid)
    m.update(id=fid, size=p.stat().st_size, ext=p.suffix.lower().lstrip("."))
    return m


def cache_dir(fid: str) -> Path:
    c = _dir(fid) / "cache"
    c.mkdir(exist_ok=True)
    return c


def cleanup_loop():
    while True:
        now = time.time()
        for d in DATA_DIR.iterdir():
            try:
                if now - d.stat().st_mtime > TTL:
                    shutil.rmtree(d, ignore_errors=True)
            except FileNotFoundError:
                pass
        time.sleep(300)


def start_cleanup():
    threading.Thread(target=cleanup_loop, daemon=True).start()
