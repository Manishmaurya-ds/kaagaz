"""Runs every tool against sample files. Use:  python tests/test_tools.py   (or pytest)"""
from __future__ import annotations

import io
import json
import os
import sys
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_DIR", "/tmp/kaagaz-test-data")
for _k in ("RATE_LIMIT_PER_MINUTE", "RATE_LIMIT_PER_HOUR", "UPLOADS_PER_HOUR", "JOBS_PER_VISITOR"):
    os.environ.setdefault(_k, "0")  # the test runs many tools quickly from one address

from fixtures import build_all  # noqa: E402

from server.app import app  # noqa: E402
from server.registry import TOOLS  # noqa: E402

PIXEL = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
INVOICE = {
    "number": "INV-42", "date": "2024-05-01", "due_date": "2024-05-15", "currency": "INR", "tax_mode": "gst_intra",
    "seller": {"name": "Sharma Traders", "address": "12 MG Road", "city": "Varanasi", "pin": "221001",
               "gstin": "09ABCDE1234F1Z5", "email": "a@b.in", "phone": "9876543210"},
    "buyer": {"name": "Gupta Stores", "address": "4 Hazratganj", "city": "Lucknow", "pin": "226001",
              "gstin": "09PQRST6789K1Z2"},
    "items": [{"name": "Notebook", "hsn": "4820", "qty": 10, "unit": "Nos", "price": 45, "tax": 12},
              {"name": "Design service", "hsn": "998391", "qty": 2, "unit": "Hrs", "price": 1500, "tax": 18}],
    "bank": {"name": "SBI", "account": "1234567890", "ifsc": "SBIN0000123", "upi": "sharma@upi"},
    "upi_qr": PIXEL, "notes": "Thanks!", "round_off": True,
}

# (tool, [fixture keys], options, check)
CASES = [
    ("merge", ["pdf", "docx", "jpg"], {}, "pdf:6"),
    ("assemble", ["pdf", "pdf2"], {"pages": [{"f": 1, "p": 0}, {"f": 0, "p": 2, "r": 90}]}, "pdf:2"),
    ("split", ["pdf"], {"mode": "each"}, "zip:4"),
    ("split", ["pdf"], {"mode": "ranges", "ranges": "1-2, 3-4"}, "zip:2"),
    ("split", ["pdf"], {"mode": "every", "n": 3}, "zip:2"),
    ("rearrange", ["pdf"], {"pages": [{"p": 3}, {"p": 0, "r": 180}, {"p": 1, "removed": True}]}, "pdf:2"),
    ("remove_pages", ["pdf"], {"ranges": "2,4"}, "pdf:2"),
    ("extract_pages", ["pdf"], {"pages": [{"p": 1, "selected": True}, {"p": 2, "selected": True}]}, "pdf:2"),
    ("rotate", ["pdf"], {"angle": "90"}, "pdf:4"),
    ("nup", ["pdf"], {"n": "4", "border": True}, "pdf:1"),
    ("nup", ["pdf"], {"n": "2"}, "pdf:2"),
    ("booklet", ["pdf"], {}, "pdf:2"),
    ("poster", ["pdf"], {"page": 1, "tiles": "2x2"}, "pdf:4"),
    ("halve", ["pdf"], {}, "pdf:8"),
    ("bookmarks_read", ["pdf"], {}, "report"),
    ("bookmark", ["pdf"], {"bookmarks": [{"title": "Intro", "page": 1}, {"title": "Sub", "page": 2, "level": 1}]}, "pdf:4"),
    ("extract_images", ["pdf"], {}, "file"),
    ("copy_text", ["pdf"], {}, "report"),
    ("print_pdf", ["docx"], {}, "pdf"),
    ("compress", ["pdf"], {"level": "high"}, "pdf"),
    ("compress_kb", ["pdf"], {"target_kb": 15}, "pdf"),
    ("grayscale", ["pdf"], {}, "pdf:4"),
    ("invert", ["pdf"], {}, "pdf:4"),
    ("web_optimize", ["pdf"], {}, "pdf:4"),
    ("ocr", ["scan"], {"lang": "eng"}, "pdf:1"),
    ("ocr", ["pdf"], {"lang": ["eng", "hin"], "skip_text": False}, "pdf:4"),
    ("repair", ["pdf"], {}, "pdf"),
    ("rasterize", ["pdf"], {"dpi": "100"}, "pdf:4"),
    ("flatten", ["form"], {}, "pdf"),
    ("pdfa", ["pdf"], {"part": "2"}, "pdf"),
    ("protect", ["pdf"], {"password": "secret"}, "file"),
    ("remove_metadata", ["pdf"], {}, "pdf"),
    ("redact", ["pdf"], {"items": [{"type": "rect", "page": 0, "x": 0.1, "y": 0.1, "w": 0.3, "h": 0.05}],
                         "find_aadhaar": True, "find_pan": True, "find_phone": True, "terms": "lazy"}, "pdf:4"),
    ("mask_aadhaar", ["pdf"], {}, "pdf"),
    ("mask_aadhaar", ["scan"], {}, "pdf"),
    ("edit", ["pdf"], {"items": [
        {"type": "text", "page": 0, "x": 0.1, "y": 0.05, "text": "Hello Kaagaz\nLine 2", "size": 18, "color": "#c00000", "bold": True},
        {"type": "text", "page": 0, "x": 0.1, "y": 0.12, "text": "नमस्ते दुनिया", "size": 18},
        {"type": "image", "page": 1, "x": 0.5, "y": 0.5, "w": 0.2, "h": 0.1, "src": PIXEL},
        {"type": "rect", "page": 1, "x": 0.1, "y": 0.6, "w": 0.2, "h": 0.1, "color": "#0000ff", "fill": "#ffeeaa"},
        {"type": "whiteout", "page": 2, "x": 0.1, "y": 0.1, "w": 0.3, "h": 0.05},
        {"type": "ellipse", "page": 2, "x": 0.4, "y": 0.4, "w": 0.2, "h": 0.1},
        {"type": "arrow", "page": 2, "x": 0.1, "y": 0.8, "x2": 0.5, "y2": 0.7, "color": "#ff0000"},
        {"type": "path", "page": 3, "points": [[0.1, 0.1], [0.2, 0.2], [0.3, 0.1]], "width": 3},
        {"type": "check", "page": 3, "x": 0.5, "y": 0.5, "w": 0.04, "h": 0.03},
        {"type": "highlight", "page": 0, "x": 0.1, "y": 0.2, "w": 0.5, "h": 0.02}]}, "pdf:4"),
    ("annotate", ["pdf"], {"items": [{"type": "note", "page": 0, "x": 0.6, "y": 0.1, "w": 0.3, "h": 0.08, "text": "Check this", "size": 11}]}, "pdf"),
    ("sign", ["pdf"], {"items": [{"type": "signature", "page": 0, "x": 0.6, "y": 0.85, "w": 0.25, "h": 0.06, "src": PIXEL}]}, "pdf"),
    ("fill", ["form"], {"values": {"name": "Ravi", "agree": True, "city": "Varanasi"}}, "pdf"),
    ("fill", ["form"], {"values": {"name": "Ravi"}, "flatten": True}, "pdf"),
    ("make_fillable", ["pdf"], {"items": [
        {"type": "field", "page": 0, "ftype": "text", "name": "full_name", "x": 0.1, "y": 0.1, "w": 0.4, "h": 0.03},
        {"type": "field", "page": 0, "ftype": "checkbox", "name": "ok", "x": 0.6, "y": 0.1, "w": 0.03, "h": 0.02},
        {"type": "field", "page": 1, "ftype": "dropdown", "name": "pick", "x": 0.1, "y": 0.2, "w": 0.3, "h": 0.03, "options": ["A", "B"]},
        {"type": "field", "page": 1, "ftype": "multiline", "name": "notes", "x": 0.1, "y": 0.3, "w": 0.6, "h": 0.1}]}, "pdf"),
    ("page_numbers", ["pdf"], {"format": "Page {n} of {total}", "position": "bottom-right"}, "pdf:4"),
    ("watermark", ["pdf"], {"text": "CONFIDENTIAL"}, "pdf:4"),
    ("watermark", ["pdf"], {"text": "गोपनीय", "layout": "tile"}, "pdf:4"),
    ("watermark", ["pdf"], {"kind": "image", "image": "@png", "under": True}, "pdf:4"),
    ("crop", ["pdf"], {"mode": "auto"}, "pdf:4"),
    ("crop", ["pdf"], {"mode": "manual", "top": 20, "bottom": 20, "left": 15, "right": 15}, "pdf:4"),
    ("overlay", ["pdf"], {"overlay": "@pdf2"}, "pdf:4"),
    ("images_to_pdf", ["jpg", "png", "webp", "tiff"], {"page_size": "a4", "margin": 10}, "pdf:4"),
    ("write_pdf", [], {"html": "<h1>Title</h1><p>Hello <b>bold</b> नमस्ते</p><ul><li>One</li></ul><script>alert(1)</script>"}, "pdf"),
    ("camera", ["scan"], {"look": "bw"}, "pdf:1"),
    ("straighten", ["scan"], {}, "pdf:1"),
    ("straighten", ["pdf"], {}, "pdf:4"),
    ("collage", ["jpg", "png", "webp"], {}, "pdf"),
    ("collage", ["jpg", "webp"], {"format": "jpg", "page": "square"}, "file"),
    ("card", [], {"kind": "greeting"}, "pdf:2"),
    ("card", ["jpg"], {"kind": "business", "title": "Ravi Kumar", "subtitle": "Designer", "message": "ravi@example.com\n+91 98765 43210"}, "pdf:1"),
    ("card", ["jpg"], {"kind": "postcard", "title": "शुभ दीपावली"}, "pdf:2"),
    ("create_form", [], {"title": "Admission form", "intro": "Fill all fields.", "fields": [
        {"label": "Full name", "type": "text", "required": True}, {"label": "Address", "type": "multiline"},
        {"label": "Class", "type": "choice", "options": ["5", "6", "7"]}, {"label": "Date of birth", "type": "date"},
        {"label": "I agree", "type": "checkbox"}, {"label": "Signature", "type": "signature"}]}, "pdf"),
    ("job_application", ["docx", "pdf", "jpg"], {"name": "Ravi Kumar", "position": "Designer", "company": "Acme",
                                                 "email": "ravi@example.com", "cover_text": "Dear Sir,\nI am applying."}, "pdf"),
    ("convert_to_pdf", ["docx", "xlsx", "pptx", "txt", "md", "html", "svg", "eml", "udf", "ofd", "epub", "jpg"],
     {"merge": False}, "zip:12"),
    ("convert_to_pdf", ["docx", "xlsx"], {}, "pdf"),
    ("view", ["pptx"], {}, "pdf"),
    ("pdf_to_jpg", ["pdf"], {"dpi": "72"}, "zip:4"),
    ("pdf_to_png", ["pdf"], {"ranges": "1"}, "file"),
    ("pdf_to_tiff", ["pdf"], {"dpi": "72"}, "file"),
    ("pdf_to_svg", ["pdf"], {"ranges": "1-2"}, "zip:2"),
    ("pdf_to_images", ["pdf"], {"format": "webp", "dpi": "72"}, "zip:4"),
    ("pdf_to_word", ["pdf"], {"mode": "layout"}, "file"),
    ("pdf_to_word", ["pdf"], {"mode": "flow"}, "file"),
    ("pdf_to_ppt", ["pdf"], {}, "file"),
    ("pdf_to_excel", ["pdf"], {}, "file"),
    ("pdf_to_odt", ["pdf"], {}, "file"),
    ("pdf_to_ods", ["pdf"], {}, "file"),
    ("pdf_to_odp", ["pdf"], {}, "file"),
    ("pdf_to_rtf", ["pdf"], {}, "file"),
    ("pdf_to_text", ["pdf"], {}, "file"),
    ("pdf_to_markdown", ["pdf"], {}, "file"),
    ("pdf_to_html", ["pdf"], {}, "file"),
    ("pdf_to_epub", ["pdf"], {"title": "My book"}, "file"),
    ("convert_from_pdf", ["pdf"], {"target": "xlsx"}, "file"),
    ("compress_images", ["jpg", "png"], {"quality": 60, "max_width": 800}, "zip:2"),
    ("webp_to_jpg", ["webp"], {}, "file"),
    ("webp_to_png", ["webp"], {}, "file"),
    ("svg_to_png", ["svg"], {}, "file"),
    ("svg_to_jpg", ["svg"], {}, "file"),
    ("image_convert", ["png"], {"format": "webp"}, "file"),
    ("photo_kb", ["jpg"], {"preset": "photo"}, "file"),
    ("photo_kb", ["png"], {"preset": "signature"}, "file"),
    ("compare", ["pdf", "pdf2"], {}, "report"),
    ("search", ["pdf", "pdf2"], {"query": "fox"}, "report"),
    ("check_pdfa", ["pdf"], {}, "report"),
    ("verify_signatures", ["signed"], {}, "report"),
    ("verify_signatures", ["tampered"], {}, "report"),
    ("verify_signatures", ["pdf"], {}, "report"),
    ("viewer_prefs", ["pdf"], {"layout": "TwoPageLeft", "mode": "UseOutlines", "zoom": "Fit", "page": 2, "title": True}, "pdf"),
    ("create_invoice", [], {"invoice": INVOICE}, "pdf"),
    ("invoice_template", [], {}, "report"),
    ("invoice_visual", [], {"html": "<html><body><h1>Invoice</h1><p>Total 100</p></body></html>"}, "pdf"),
    ("create_einvoice", [], {"invoice": INVOICE, "format": "all"}, "zip:4"),
    ("create_einvoice", [], {"invoice": {**INVOICE, "currency": "EUR", "tax_mode": "vat",
                                         "seller": {**INVOICE["seller"], "country": "DE", "gstin": "DE123456789"},
                                         "buyer": {**INVOICE["buyer"], "country": "DE"}}, "format": "facturx"}, "pdf"),
    ("invoice_extract", ["pdf"], {}, "report"),
    ("pdf_to_einvoice", ["pdf"], {"invoice": INVOICE, "format": "facturx"}, "pdf"),
    ("unlock", ["locked"], {"password": "secret"}, "pdf:4"),
    ("xml_to_pdf", ["cii"], {}, "pdf"),
    ("xml_to_pdf", ["ubl"], {}, "pdf"),
    ("xml_to_pdf", ["facturx"], {}, "pdf"),
    ("validate_einvoice", ["cii"], {}, "report:ok"),
    ("validate_einvoice", ["ubl"], {}, "report:ok"),
    ("validate_einvoice", ["facturx"], {}, "report:ok"),
    ("validate_einvoice", ["bad_ubl"], {}, "report:notok"),
    ("webpage", [], {"url": "@web"}, "pdf"),
]


def extra_fixtures(fx: dict):
    """Fixtures that need the server code itself."""
    import pikepdf
    import threading
    import http.server
    import functools

    from server.tools.invoice import build_cii, build_ubl, embed_facturx, render_invoice_pdf

    d = fx["pdf"].parent
    fx["locked"] = d / "locked.pdf"
    pikepdf.open(fx["pdf"]).save(fx["locked"], encryption=pikepdf.Encryption(user="secret", owner="secret"))
    fx["cii"] = d / "invoice-cii.xml"
    fx["cii"].write_bytes(build_cii(INVOICE))
    fx["ubl"] = d / "invoice-ubl.xml"
    fx["ubl"].write_bytes(build_ubl(INVOICE))
    fx["bad_ubl"] = d / "bad-ubl.xml"
    fx["bad_ubl"].write_bytes(build_ubl(INVOICE).replace(b"<cbc:PayableAmount currencyID=\"INR\">", b"<cbc:PayableAmount currencyID=\"INR\">9"))
    vis = render_invoice_pdf(INVOICE, d / "inv-visual.pdf")
    fx["facturx"] = d / "facturx.pdf"
    embed_facturx(vis, build_cii(INVOICE), fx["facturx"], "Invoice")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(d))
    handler.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.environ["ALLOW_PRIVATE_URLS"] = "1"
    return f"http://127.0.0.1:{srv.server_address[1]}/page.html"


def _upload(client, path: Path) -> str:
    with open(path, "rb") as fh:
        r = client.post("/api/upload", data={"file": (fh, path.name)}, content_type="multipart/form-data")
    assert r.status_code == 200, r.get_json()
    return r.get_json()["id"]


def run(verbose=True):
    fx = build_all()
    web_url = extra_fixtures(fx)
    client = app.test_client()
    ids = {}

    def fid(key):
        if key not in ids:
            ids[key] = _upload(client, fx[key])
        return ids[key]

    results = []
    covered = set()
    extra_outputs = {}
    for tool, inputs, opts, check in CASES:
        covered.add(tool)
        opts = {k: (web_url if v == "@web" else fid(v[1:]) if isinstance(v, str) and v.startswith("@") else v)
                for k, v in opts.items()}
        t0 = time.time()
        r = client.post(f"/api/run/{tool}", json={"files": [fid(k) for k in inputs], "options": opts})
        dt = time.time() - t0
        body = r.get_json()
        ok, detail = r.status_code == 200, ""
        if not ok:
            detail = body.get("error", "")[:300]
        else:
            kind, _, num = check.partition(":")
            if kind in ("pdf", "file", "zip"):
                if "id" not in body:
                    ok, detail = False, "no file returned"
                else:
                    data = client.get(f"/api/file/{body['id']}/download").data
                    if kind == "pdf":
                        ok = data[:5] == b"%PDF-"
                        if ok and num and body.get("pages") != int(num):
                            ok, detail = False, f"expected {num} pages, got {body.get('pages')}"
                    if kind == "zip":
                        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
                        if num and len(names) != int(num):
                            ok, detail = False, f"expected {num} files, got {len(names)}"
                    detail = detail or f"{body['name']} ({len(data) // 1024} KB)"
                    extra_outputs[(tool, json.dumps(opts, sort_keys=True)[:40])] = body
            elif kind == "report":
                ok = body.get("report") is not None
                if num == "ok":
                    ok = ok and body["report"].get("ok") is True
                if num == "notok":
                    ok = ok and body["report"].get("ok") is False
                detail = json.dumps(body.get("report"), ensure_ascii=False)[:160]
        results.append((tool, ok, dt, detail, body))
        if verbose:
            print(f"{'OK ' if ok else 'FAIL'} {tool:20} {dt:5.1f}s  {detail}")
    missing = [t for t, m in TOOLS.items() if t not in covered and m["ui"] not in ("password", "qr")
               and t not in {"word_to_pdf", "ppt_to_pdf", "excel_to_pdf", "publisher_to_pdf", "jpg_to_pdf", "png_to_pdf",
                             "webp_to_pdf", "heic_to_pdf", "svg_to_pdf", "tiff_to_pdf", "docx_to_pdf", "pptx_to_pdf",
                             "xlsx_to_pdf", "doc_to_pdf", "ppt_old_to_pdf", "xls_to_pdf", "odt_to_pdf", "odg_to_pdf",
                             "ods_to_pdf", "odp_to_pdf", "text_to_pdf", "rtf_to_pdf", "epub_to_pdf", "ps_to_pdf",
                             "markdown_to_pdf", "html_to_pdf", "pub_to_pdf", "udf_to_pdf", "ofd_to_pdf", "eml_to_pdf",
                             "pdf_to_docx", "pdf_to_pptx", "pdf_to_xlsx", "heic_to_jpg", "heic_to_png"}]
    return results, missing, extra_outputs, client, ids, fx


def test_all_tools():
    results, missing, *_ = run(verbose=False)
    failed = [(t, d) for t, ok, _, d, _ in results if not ok]
    assert not failed, failed
    assert not missing, missing


if __name__ == "__main__":
    results, missing, *_ = run()
    fails = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(fails)}/{len(results)} passed. Untested tools: {missing or 'none'}")
