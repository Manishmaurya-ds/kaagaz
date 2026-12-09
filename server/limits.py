"""Fair-use limits so one person can't overload a public server.

All limits are per visitor (IP address) and can be changed with environment variables.
Set a limit to 0 to turn it off.
"""
from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager

from .core import ToolError


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


RUNS_PER_MINUTE = _env_int("RATE_LIMIT_PER_MINUTE", 15)     # tool runs per visitor per minute
RUNS_PER_HOUR = _env_int("RATE_LIMIT_PER_HOUR", 150)        # tool runs per visitor per hour
UPLOADS_PER_HOUR = _env_int("UPLOADS_PER_HOUR", 400)        # files uploaded per visitor per hour
JOBS_PER_VISITOR = _env_int("JOBS_PER_VISITOR", 2)           # tools running at the same time per visitor
MAX_JOBS = _env_int("MAX_JOBS", max(2, os.cpu_count() or 2))  # tools running at the same time in total
QUEUE_WAIT = _env_int("QUEUE_WAIT_SECONDS", 90)              # how long a job may wait for a free slot


WHY = os.environ.get("LIMIT_NOTE") or (
    "Kaagaz is a free, independent project. It currently runs on a free server with limited capacity, "
    "because the project has no funding. To keep the service available for everyone, each visitor can "
    "process a limited number of files at a time and per hour.")


class LimitError(ToolError):
    """Raised when a visitor goes over a limit. status is the HTTP status code."""

    def __init__(self, title: str, message: str, status: int = 429, retry_after: int = 60):
        super().__init__(f"{title}. {message}")
        self.title = title
        self.detail = message
        self.status = status
        self.retry_after = retry_after

    def to_json(self) -> dict:
        return {"error": str(self), "limit": {"title": self.title, "message": self.detail, "why": WHY,
                                              "retry_after": self.retry_after}}


def public_limits() -> dict:
    return {"per_hour": RUNS_PER_HOUR, "per_minute": RUNS_PER_MINUTE, "why": WHY}


_lock = threading.Lock()
_events: dict[str, dict[str, deque]] = defaultdict(lambda: defaultdict(deque))
_running: dict[str, int] = defaultdict(int)
_slots = threading.BoundedSemaphore(MAX_JOBS) if MAX_JOBS > 0 else None
_last_sweep = time.time()


def _count(ip: str, kind: str, window: float, now: float) -> int:
    q = _events[ip][kind]
    while q and now - q[0] > window:
        q.popleft()
    return len(q)


def _sweep(now: float):
    """Forget visitors we haven't seen for an hour (keeps memory small)."""
    global _last_sweep
    if now - _last_sweep < 600:
        return
    _last_sweep = now
    for ip in list(_events):
        if all(not q or now - q[-1] > 3600 for q in _events[ip].values()) and not _running.get(ip):
            del _events[ip]
            _running.pop(ip, None)


def _wait(ip: str, kind: str, window: float, now: float) -> int:
    """Seconds until the oldest counted event leaves the window."""
    q = _events[ip][kind]
    return max(5, int(window - (now - q[0])) + 1) if q else 60


def check_upload(ip: str):
    if not UPLOADS_PER_HOUR:
        return
    now = time.time()
    with _lock:
        _sweep(now)
        if _count(ip, "upload", 3600, now) >= UPLOADS_PER_HOUR:
            raise LimitError("Upload limit reached",
                             f"You have uploaded the maximum of {UPLOADS_PER_HOUR} files allowed per hour.",
                             retry_after=_wait(ip, "upload", 3600, now))
        _events[ip]["upload"].append(now)


@contextmanager
def job(ip: str):
    """Use around a tool run: checks the visitor's limits and waits for a free slot on the server."""
    now = time.time()
    with _lock:
        _sweep(now)
        if RUNS_PER_HOUR and _count(ip, "run", 3600, now) >= RUNS_PER_HOUR:
            raise LimitError("Hourly limit reached",
                             f"You have used all {RUNS_PER_HOUR} tasks allowed per hour on this free server.",
                             retry_after=_wait(ip, "run", 3600, now))
        if RUNS_PER_MINUTE and _count(ip, "run", 60, now) >= RUNS_PER_MINUTE:
            raise LimitError("Please slow down a little",
                             f"You can run up to {RUNS_PER_MINUTE} tasks per minute.",
                             retry_after=_wait(ip, "run", 60, now))
        if JOBS_PER_VISITOR and _running[ip] >= JOBS_PER_VISITOR:
            raise LimitError("Your files are still being processed",
                             f"You can run up to {JOBS_PER_VISITOR} tasks at the same time. "
                             "Please wait for the current one to finish.", retry_after=15)
        _events[ip]["run"].append(now)
        _running[ip] += 1
    got = True
    try:
        if _slots is not None:
            got = _slots.acquire(timeout=QUEUE_WAIT)
            if not got:
                raise LimitError("The server is busy",
                                 "Many people are using Kaagaz right now and every processing slot is taken.",
                                 status=503, retry_after=60)
        yield
    finally:
        if _slots is not None and got:
            _slots.release()
        with _lock:
            _running[ip] = max(0, _running[ip] - 1)


def reset():
    """Clear all counters (used by tests)."""
    with _lock:
        _events.clear()
        _running.clear()
