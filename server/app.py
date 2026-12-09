"""Kaagaz web server. Run with:  python -m server.app   (or gunicorn "server.app:app")"""
from __future__ import annotations

import logging
import mimetypes
import os
import tempfile
import time
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_file, send_from_directory

from . import limits, store
from .core import ToolError, capabilities, pdf_info, render_page
from .pdfops import to_pdf
from .registry import CATEGORIES, TOOLS, Ctx, InFile, public_tools
from . import tools  # noqa: F401  (registers all tools)

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = int(os.environ.get("MAX_UPLOAD_MB", "200")) * 1024 * 1024
if os.environ.get("BEHIND_PROXY") == "1":  # running behind Caddy/nginx: trust its X-Forwarded-For header
    from werkzeug.middleware.proxy_fix import ProxyFix

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
log = logging.getLogger("kaagaz")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
store.start_cleanup()


# --------------------------------------------------------------------------
# Static frontend
# --------------------------------------------------------------------------
@app.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


@app.get("/static/<path:p>")
def static_files(p):
    resp = send_from_directory(STATIC, p)
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/manifest.webmanifest")
def manifest():
    return send_from_directory(STATIC, "manifest.webmanifest", mimetype="application/manifest+json")


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
@app.errorhandler(ToolError)
def tool_error(e):
    return jsonify(error=str(e)), 400


@app.errorhandler(limits.LimitError)
def limit_error(e):
    resp = jsonify(e.to_json())
    resp.status_code = e.status
    resp.headers["Retry-After"] = str(e.retry_after)
    return resp


def client_ip() -> str:
    return request.remote_addr or "unknown"


def site_config() -> dict:
    """Public settings for the website, from environment variables (see README)."""
    links = []
    for part in os.environ.get("DONATE_LINKS", "").split(","):
        if "|" in part:
            label, url = part.split("|", 1)
            if url.strip().startswith(("https://", "http://")):
                links.append({"label": label.strip()[:40], "url": url.strip()})
    upi = os.environ.get("DONATE_UPI", "").strip()
    donate = None
    if upi or links:
        donate = {"upi": upi, "name": os.environ.get("DONATE_NAME", "Kaagaz").strip(),
                  "message": os.environ.get("DONATE_MESSAGE", "").strip(), "links": links}
    return {"donate": donate, "github": os.environ.get("SITE_GITHUB", "").strip() or None,
            "ttl_minutes": store.TTL // 60, "max_upload_mb": app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
            "limits": limits.public_limits()}


@app.errorhandler(KeyError)
def missing(e):
    return jsonify(error="That file has expired or doesn't exist. Upload it again."), 404


@app.errorhandler(413)
def too_big(e):
    mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    return jsonify(error=f"That file is too large. The limit is {mb} MB."), 413


@app.get("/api/tools")
def api_tools():
    return jsonify(tools=public_tools(), categories=[{"id": c, "name": n} for c, n in CATEGORIES],
                   capabilities=capabilities(), site=site_config())


def _file_json(fid: str) -> dict:
    m = store.meta(fid)
    if m["ext"] == "pdf":
        try:
            m.update(pdf_info(store.path(fid)))
        except ToolError as e:
            m["error"] = str(e)
    return m


@app.post("/api/upload")
def api_upload():
    f = request.files.get("file")
    if not f or not f.filename:
        raise ToolError("No file received.")
    limits.check_upload(client_ip())
    tmp = Path(tempfile.mkstemp(dir=store.DATA_DIR, suffix=".upload")[1])
    f.save(tmp)
    fid = store.put(tmp, os.path.basename(f.filename))
    return jsonify(_file_json(fid))


def _view_pdf(fid: str) -> Path:
    """The file itself if it's a PDF, otherwise a cached PDF conversion for previews."""
    p = store.path(fid)
    if p.suffix.lower() == ".pdf":
        return p
    cached = store.cache_dir(fid) / "view.pdf"
    if not cached.exists():
        work = Path(tempfile.mkdtemp(dir=store.cache_dir(fid)))
        res = to_pdf(p, work, store.meta(fid)["name"])
        res.replace(cached)
    return cached


@app.get("/api/file/<fid>/info")
def api_info(fid):
    m = store.meta(fid)
    m.update(pdf_info(_view_pdf(fid)))
    return jsonify(m)


@app.get("/api/file/<fid>/page/<int:n>")
def api_page(fid, n):
    w = max(60, min(int(request.args.get("w", 300)), 2400))
    cache = store.cache_dir(fid) / f"p{n}_{w}.jpg"
    if not cache.exists():
        pdf = _view_pdf(fid)
        try:
            img = render_page(pdf, n, width=w)
        except IndexError:
            abort(404)
        img.save(cache, "JPEG", quality=82)
    resp = send_file(cache, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


@app.get("/api/file/<fid>/fields")
def api_fields(fid):
    from .tools.edit import read_fields

    return jsonify(fields=read_fields(store.path(fid)))


@app.get("/api/file/<fid>/download")
def api_download(fid):
    m = store.meta(fid)
    inline = request.args.get("inline") == "1"
    mime = mimetypes.guess_type(m["name"])[0] or "application/octet-stream"
    return send_file(store.path(fid), mimetype=mime, as_attachment=not inline, download_name=m["name"])


@app.post("/api/run/<tool_id>")
def api_run(tool_id):
    t = TOOLS.get(tool_id)
    if not t:
        abort(404)
    body = request.get_json(force=True, silent=True) or {}
    ids = body.get("files") or []
    files = [InFile(store.path(i), store.meta(i)["name"], i) for i in ids]
    if len(files) < t["min_files"]:
        raise ToolError("Add a file first." if t["min_files"] == 1 else f"Add at least {t['min_files']} files.")
    defaults = {o["key"]: o["default"] for o in t["options"] if o.get("default") is not None and o["type"] != "file"}
    opts = {**defaults, **t["preset"], **(body.get("options") or {})}
    for o in t["options"]:  # resolve secondary file uploads
        if o["type"] == "file" and opts.get(o["key"]):
            fid = opts[o["key"]]
            opts[o["key"]] = InFile(store.path(fid), store.meta(fid)["name"], fid)
    if t["ui"] in ("qr", "password"):
        raise ToolError("This tool runs in your browser.")
    ctx = Ctx(files=files, opts=opts)
    started = time.time()
    try:
        if t["hidden"]:  # small helper calls (reading bookmarks, invoice template) don't count
            res = t["fn"](ctx)
        else:
            with limits.job(client_ip()):
                res = t["fn"](ctx)
        out = {"report": res.report}
        if res.file:
            fid = store.put(res.file, res.name or res.file.name)
            out.update(_file_json(fid))
        log.info("tool %s ok in %.1fs", tool_id, time.time() - started)
        return jsonify(out)
    except ToolError:
        raise
    except Exception as e:  # unexpected: log it, show a short message
        log.exception("tool %s failed", tool_id)
        return jsonify(error=f"Something went wrong: {type(e).__name__}: {str(e)[:300]}"), 500
    finally:
        ctx.cleanup()


@app.get("/healthz")
def health():
    return "ok"


def main():
    port = int(os.environ.get("PORT", "8080"))
    app.run(host=os.environ.get("HOST", "0.0.0.0"), port=port, threaded=True)


if __name__ == "__main__":
    main()
