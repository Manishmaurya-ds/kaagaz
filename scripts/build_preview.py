"""Build a static, server-less demo of the Kaagaz website into ./preview (or a folder you pass).

Every screen works in the demo, but files are not processed. You can host it for free on GitHub Pages
as a live demo for your README:  python scripts/build_preview.py docs/demo
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from server import tools  # noqa: E402,F401
from server.core import render_page  # noqa: E402
from server.limits import public_limits  # noqa: E402
from server.registry import CATEGORIES, public_tools  # noqa: E402
from server.tools.invoice import invoice_html, render_invoice_pdf, sample_invoice  # noqa: E402

DEMO_API = r"""// Demo build: the same UI, with no server behind it. Screens work; files are not processed.
import { DATA, INVOICE_TEMPLATE } from './demo-data.js';

const DEMO_MSG = 'This is a demo, so files aren’t processed here. Run Kaagaz on a computer or server (docker compose up) to use this tool for real.';
let n = 0;
const metas = {};

export const getTools = async () => DATA;
export const pageUrl = (id, p) => `static/img/sample-${(p % 4) + 1}.jpg`;
export const downloadUrl = () => '#';
export const fileInfo = async (id) => metas[id];
export async function formFields() {
  return { fields: [
    { name: 'full_name', label: 'Full name', type: 'text', value: '', options: [], states: [] },
    { name: 'address', label: 'Address', type: 'text', value: '', multiline: true, options: [], states: [] },
    { name: 'city', label: 'City', type: 'choice', value: '', options: ['Delhi', 'Mumbai', 'Varanasi', 'Lucknow'], states: [] },
    { name: 'agree', label: 'I agree to the terms', type: 'checkbox', value: '', options: [], states: ['/Yes'] },
  ] };
}
export async function run(tool) {
  if (tool === 'invoice_template') return { report: { html: INVOICE_TEMPLATE } };
  if (tool === 'bookmarks_read') return { report: { bookmarks: [{ title: 'Introduction', page: 1, level: 0 }, { title: 'Chapter 1', page: 2, level: 0 }], pages: 4 } };
  if (tool === 'invoice_extract') throw new Error('Reading invoices needs the server.');
  await new Promise((r) => setTimeout(r, 400));
  throw new Error(DEMO_MSG);
}
export function upload(file, onProgress) {
  return new Promise((resolve) => {
    let p = 0;
    const t = setInterval(() => {
      p += 0.34;
      if (onProgress) onProgress(Math.min(1, p));
      if (p >= 1) {
        clearInterval(t);
        const ext = (file.name.split('.').pop() || '').toLowerCase();
        const id = 'demo' + (++n);
        const meta = { id, name: file.name, size: file.size, ext };
        if (ext === 'pdf') Object.assign(meta, { pages: 4, sizes: Array(4).fill([595.28, 841.89]) });
        metas[id] = meta;
        resolve(meta);
      }
    }, 120);
  });
}
export const uploadBlob = (blob, name, cb) => upload(new File([blob], name, { type: blob.type }), cb);
"""


def main(out: Path):
    marker = out / ".kaagaz-demo"
    if out.exists() and any(out.iterdir()):
        if not marker.exists():
            raise SystemExit(f"{out} isn't empty and wasn't made by this script. Choose an empty folder.")
        for p in sorted(out.rglob("*"), reverse=True):
            p.unlink() if p.is_file() else p.rmdir()
    out.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "static", out / "static")
    (out / "static" / "index.html").replace(out / "index.html")
    for f in ("manifest.webmanifest", "img/icon-192.png", "img/icon-512.png"):
        (out / "static" / f).unlink(missing_ok=True)

    # Sample pages for the editor and page grid
    tmp = Path(tempfile.mkdtemp())
    from fixtures import make_pdf

    inv = sample_invoice()
    inv["items"] = [{"name": "Notebook (A4, 200 pages)", "hsn": "4820", "qty": 10, "unit": "Nos", "price": 45, "tax": 12},
                    {"name": "Logo design", "hsn": "998391", "qty": 1, "unit": "Nos", "price": 2500, "tax": 18}]
    render_invoice_pdf(inv, tmp / "inv.pdf")
    make_pdf(tmp / "s.pdf")
    img = out / "static" / "img"
    render_page(tmp / "inv.pdf", 0, width=900).convert("RGB").save(img / "sample-1.jpg", quality=80)
    for i in range(3):
        render_page(tmp / "s.pdf", i, width=900).convert("RGB").save(img / f"sample-{i + 2}.jpg", quality=80)

    upi = os.environ.get("DONATE_UPI", "").strip()
    site = {
        "github": os.environ.get("SITE_GITHUB") or None, "ttl_minutes": 60, "max_upload_mb": 200,
        "limits": public_limits(),
        # Donations stay hidden unless you build with DONATE_UPI set
        "donate": {"upi": upi, "name": os.environ.get("DONATE_NAME", "Kaagaz"), "message": "", "links": []} if upi else None,
    }
    caps = {"libreoffice": True, "ghostscript": True, "qpdf": True, "ocr": True, "chrome": True, "pandoc": True,
            "ocr_languages": ["eng", "hin", "ben", "mar", "tam", "tel", "guj", "pan", "kan", "mal", "urd", "ori",
                              "san", "ara", "fra", "deu", "spa"]}
    data = {"tools": public_tools(), "categories": [{"id": c, "name": n} for c, n in CATEGORIES],
            "capabilities": caps, "site": site}
    js = out / "static" / "js"
    (js / "demo-data.js").write_text("// Data for the static demo build.\nexport const DATA = " +
                                     json.dumps(data, ensure_ascii=False) + ";\nexport const INVOICE_TEMPLATE = " +
                                     json.dumps(invoice_html(sample_invoice(), editable=True), ensure_ascii=False) + ";\n")
    (js / "api.js").write_text(DEMO_API)

    # Relative paths, demo banner, and simple #name routes (they work everywhere, including embedded viewers)
    def edit(path: Path, pairs):
        s = path.read_text()
        for a, b in pairs:
            s = s.replace(a, b)
        path.write_text(s)

    edit(out / "index.html", [
        ('href="/static/', 'href="static/'), ('src="/static/', 'src="static/'),
        ('  <link rel="manifest" href="/manifest.webmanifest">\n', ''),
        ('  <link rel="apple-touch-icon" href="static/img/icon-192.png">\n', ''),
        ('<title>Kaagaz: free PDF tools</title>', '<title>Kaagaz demo</title>'),
        ('href="#/"', 'href="#home"'), ('href="#/support"', 'href="#support"'),
        ('<main id="app" aria-live="polite"></main>',
         '<div class="preview-banner"><b>Demo.</b> Every screen works, so tap around. Files aren\'t processed or '
         'downloaded here. That needs your own copy running with Docker.</div>\n  <main id="app" aria-live="polite"></main>'),
    ])
    edit(js / "app.js", [
        ("const m = location.hash.match(/^#\\/tool\\/([\\w-]+)/);\n  if (m && S.byId[m[1]]) renderTool(S.byId[m[1]]);",
         "const m = location.hash.match(/^#tool-([\\w-]+)/);\n  const id = m && m[1].replace(/-/g, '_');\n  if (id && S.byId[id]) renderTool(S.byId[id]);"),
        ("if (location.hash === `#/tool/${toolId}`) route();\n  else location.hash = `#/tool/${toolId}`;",
         "const hash = `#tool-${toolId.replace(/_/g, '-')}`;\n  if (location.hash === hash) route();\n  else location.hash = hash;"),
        ('href="#/tool/${t.id}"', 'href="#tool-${t.id.replace(/_/g, \'-\')}"'),
        ("location.hash = '#/';", "location.hash = '#home';"),
        ("location.hash === '#/support'", "location.hash === '#support'"),
    ])
    edit(js / "ui" / "support.js", [("location.hash = '#/';", "location.hash = '#home';"),
                                    ('href="#/support"', 'href="#support"')])
    edit(js / "util.js", [('href="#/support"', 'href="#support"')])
    edit(js / "ui" / "fill.js", [("#/tool/edit", "#tool-edit"), ("#/tool/make_fillable", "#tool-make-fillable")])
    with open(out / "static" / "css" / "app.css", "a") as f:
        f.write("\n.preview-banner { max-width: 1180px; margin: 10px auto 0; padding: 10px 14px; border-radius: 12px; "
                "background: var(--accent-soft); color: var(--text); font-size: 13.5px; width: calc(100% - 28px); }\n")
    marker.write_text("Built by scripts/build_preview.py. Safe to delete and rebuild.\n")
    print(f"Demo written to {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "preview").resolve())
