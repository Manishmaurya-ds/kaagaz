"""Tool registry. Every tool declares its metadata here, the UI is generated from it."""
from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .core import ANY_EXT, IMAGE_EXT, OFFICE_EXT, ToolError

CATEGORIES = [
    ("popular", "Popular"),
    ("india", "Made for India"),
    ("organize", "Organize"),
    ("edit", "Edit"),
    ("create", "Create"),
    ("convert_to", "Convert to PDF"),
    ("convert_from", "Convert from PDF"),
    ("images", "Images"),
    ("optimize", "Optimize and repair"),
    ("security", "Security"),
    ("view", "View and check"),
    ("invoices", "Invoices"),
]

ACCEPT_GROUPS = {
    "pdf": {"pdf"},
    "image": IMAGE_EXT | {"svg"},
    "office": OFFICE_EXT,
    "any": ANY_EXT,
    "xml": {"xml", "pdf"},
}

TOOLS: dict[str, dict] = {}


def opt(key: str, label: str, type: str = "text", default: Any = None, **kw) -> dict:
    """type: text, textarea, number, select, checkbox, color, password, pages, url, hidden, file"""
    d = {"key": key, "label": label, "type": type, "default": default}
    d.update(kw)
    return d


def register(id: str, name: str, cat: str, icon: str, desc: str, fn: Callable | None, *,
             accept: str | set = "pdf", multiple: bool = False, min_files: int = 1,
             ui: str = "default", options: list | tuple = (), also: tuple = (),
             preset: dict | None = None, hidden: bool = False, note: str | None = None,
             button: str | None = None, keywords: str = ""):
    if isinstance(accept, str):
        exts = set()
        for part in accept.split(","):
            exts |= ACCEPT_GROUPS.get(part.strip(), {part.strip()})
    else:
        exts = set(accept)
    TOOLS[id] = {
        "id": id, "name": name, "category": cat, "also": list(also), "icon": icon, "desc": desc,
        "accept": sorted(e for e in exts if e), "multiple": multiple, "min_files": min_files if exts else 0,
        "ui": ui, "options": list(options), "preset": preset or {}, "hidden": hidden, "note": note,
        "button": button or name, "keywords": keywords, "fn": fn,
    }


def tool(id: str, name: str, cat: str, icon: str, desc: str, **kw):
    def deco(fn):
        register(id, name, cat, icon, desc, fn, **kw)
        return fn
    return deco


def public_tools() -> list[dict]:
    return [{k: v for k, v in t.items() if k != "fn"} for t in TOOLS.values() if not t["hidden"]]


@dataclass
class InFile:
    path: Path
    name: str
    id: str = ""

    @property
    def ext(self) -> str:
        return self.path.suffix.lower().lstrip(".")

    @property
    def stem(self) -> str:
        return Path(self.name).stem


@dataclass
class Result:
    file: Path | None = None
    name: str | None = None
    report: dict | None = None


@dataclass
class Ctx:
    files: list[InFile]
    opts: dict
    work: Path = field(default_factory=lambda: Path(tempfile.mkdtemp(prefix="kaagaz_")))

    def out(self, name: str) -> Path:
        return self.work / name

    def get(self, key: str, default=None):
        v = self.opts.get(key, default)
        return default if v is None or v == "" else v

    def num(self, key: str, default: float) -> float:
        try:
            return float(self.opts.get(key, default))
        except (TypeError, ValueError):
            return default

    def flag(self, key: str, default: bool = False) -> bool:
        v = self.opts.get(key, default)
        if isinstance(v, str):
            return v.lower() in ("1", "true", "yes", "on")
        return bool(v)

    @property
    def first(self) -> InFile:
        if not self.files:
            raise ToolError("Add a file first.")
        return self.files[0]

    def cleanup(self):
        shutil.rmtree(self.work, ignore_errors=True)
