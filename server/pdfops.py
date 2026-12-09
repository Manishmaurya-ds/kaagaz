"""PDF helpers shared by many tools: convert anything to PDF, overlays, text extraction."""
from __future__ import annotations

import base64
import email
import html as htmlmod
import io
import re
import zipfile
from email import policy
from pathlib import Path

from pypdf import PdfReader, PdfWriter, PageObject

from . import core
from .core import (GS, IMAGE_EXT, OFFICE_EXT, PANDOC, ToolError, html_to_pdf,
                   images_to_pdf, run, soffice)

DOC_CSS = """
@page { size: A4; margin: 18mm; }
body { font-family: 'Inter', 'Noto Sans', 'DejaVu Sans', 'FreeSans', sans-serif; font-size: 11pt;
       line-height: 1.55; color: #1d1d1f; }
h1, h2, h3 { line-height: 1.25; margin: 1.2em 0 .5em; }
h1 { font-size: 22pt; } h2 { font-size: 16pt; } h3 { font-size: 13pt; }
img { max-width: 100%; }
pre, code { font-family: 'DejaVu Sans Mono', monospace; font-size: 9.5pt; background: #f4f4f5; }
pre { padding: 10px; border-radius: 6px; white-space: pre-wrap; }
table { border-collapse: collapse; width: 100%; }
td, th { border: 1px solid #d4d4d8; padding: 6px 8px; text-align: left; vertical-align: top; }
blockquote { border-left: 3px solid #d4d4d8; margin: 0; padding-left: 12px; color: #52525b; }
"""


def wrap_html(body: str, title: str = "", css: str = DOC_CSS) -> str:
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>{htmlmod.escape(title)}</title>"
            f"<style>{css}</style></head><body>{body}</body></html>")


# --------------------------------------------------------------------------
# Anything -> PDF
# --------------------------------------------------------------------------
def to_pdf(src: Path, work: Path, name: str | None = None) -> Path:
    ext = src.suffix.lower().lstrip(".")
    stem = Path(name or src.name).stem
    out = work / f"{stem}.pdf"
    n = 2
    while out.exists():
        out = work / f"{stem} ({n}).pdf"
        n += 1
    if ext == "pdf":
        return src
    if ext in IMAGE_EXT:
        images_to_pdf([src], out)
    elif ext == "svg":
        if core.RSVG:
            run([core.RSVG, "-f", "pdf", "-o", str(out), str(src)])
        else:
            html_to_pdf(out, html=wrap_html(src.read_text("utf-8", "replace"), css="@page{margin:0}"),
                        page_size="auto", margin="0")
    elif ext in OFFICE_EXT or ext == "txt":
        res = soffice(src, "pdf", work / "_lo", )
        res.replace(out)
    elif ext in ("html", "htm"):
        html_to_pdf(out, file=src, margin="12mm")
    elif ext in ("md", "markdown"):
        import markdown

        body = markdown.markdown(src.read_text("utf-8", "replace"),
                                 extensions=["tables", "fenced_code", "sane_lists", "toc"])
        html_to_pdf(out, html=wrap_html(body, stem), margin="0")
    elif ext == "epub":
        core.need(PANDOC, "Pandoc")
        h = work / f"{stem}.epub.html"
        run([PANDOC, str(src), "-s", "--embed-resources", "-o", str(h), "--metadata", f"title={stem}",
             "-c", str(_css_file(work))], cwd=str(work))
        html_to_pdf(out, file=h, margin="15mm")
    elif ext in ("ps", "eps"):
        core.need(GS, "Ghostscript")
        run([GS, "-dBATCH", "-dNOPAUSE", "-dSAFER", "-sDEVICE=pdfwrite",
             *(["-dEPSCrop"] if ext == "eps" else []), f"-sOutputFile={out}", str(src)])
    elif ext == "eml":
        html_to_pdf(out, html=eml_to_html(src), margin="0")
    elif ext == "udf":
        html_to_pdf(out, html=udf_to_html(src), margin="0")
    elif ext == "ofd":
        html_to_pdf(out, html=ofd_to_html(src), margin="0", page_size="auto")
    else:
        raise ToolError(f"I can't convert .{ext} files to PDF yet.")
    return out


def _css_file(work: Path) -> Path:
    p = work / "_doc.css"
    p.write_text(DOC_CSS)
    return p


def eml_to_html(path: Path) -> str:
    msg = email.message_from_bytes(path.read_bytes(), policy=policy.default)
    esc = htmlmod.escape
    head = "".join(
        f"<tr><th style='width:80px;border:none;color:#71717a'>{k}</th><td style='border:none'>{esc(str(msg.get(k, '')))}</td></tr>"
        for k in ("From", "To", "Cc", "Date", "Subject") if msg.get(k))
    body_part = msg.get_body(preferencelist=("html", "plain"))
    cids = {}
    attachments = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        cid = part.get("Content-ID")
        disp = part.get_content_disposition()
        if cid and part.get_content_maintype() == "image":
            data = base64.b64encode(part.get_payload(decode=True) or b"").decode()
            cids[cid.strip("<>")] = f"data:{part.get_content_type()};base64,{data}"
        elif disp == "attachment":
            attachments.append(part.get_filename() or "attachment")
    if body_part is None:
        body = "<p>(empty message)</p>"
    elif body_part.get_content_type() == "text/html":
        body = body_part.get_content()
        body = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", body)
        for cid, url in cids.items():
            body = body.replace(f"cid:{cid}", url)
    else:
        body = f"<pre style='background:none;font-family:inherit;font-size:11pt'>{esc(body_part.get_content())}</pre>"
    att = ("<p style='color:#71717a'>Attachments: " + ", ".join(esc(a) for a in attachments) + "</p>") if attachments else ""
    return wrap_html(f"<table style='width:auto;margin-bottom:16px'>{head}</table>{att}<hr>{body}",
                     str(msg.get("Subject", "")))


def udf_to_html(path: Path) -> str:
    """UDF (UYAP document format): a zip with content.xml holding the text in CDATA."""
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("content.xml").decode("utf-8", "replace")
    except Exception:
        raise ToolError("This UDF file couldn't be read.")
    m = re.search(r"<content>\s*<!\[CDATA\[(.*?)\]\]>", xml, re.S)
    text = m.group(1) if m else re.sub(r"<[^>]+>", " ", xml)
    paras = "".join(f"<p>{htmlmod.escape(p)}</p>" for p in text.split("\n") if p.strip())
    return wrap_html(paras, path.stem)


def ofd_to_html(path: Path) -> str:
    """OFD (Chinese fixed-layout format). Text and images are placed at their positions."""
    from lxml import etree

    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise ToolError("This OFD file couldn't be read.")

    def xml(name):
        return etree.fromstring(z.read(name))

    def local(el):
        return etree.QName(el).localname

    root = xml("OFD.xml")
    doc_root = next(e.text for e in root.iter() if local(e) == "DocRoot").strip("/")
    base = doc_root.rsplit("/", 1)[0] if "/" in doc_root else ""
    doc = xml(doc_root)
    box = next((e.text for e in doc.iter() if local(e) == "PhysicalBox"), "0 0 210 297")
    pw, ph = [float(v) for v in box.split()][2:4]
    media = {}
    for res_tag in ("PublicRes", "DocumentRes"):
        for e in doc.iter():
            if local(e) == res_tag and e.text:
                rp = f"{base}/{e.text}".strip("/")
                try:
                    res = xml(rp)
                except KeyError:
                    continue
                res_base = rp.rsplit("/", 1)[0]
                bdir = res.get("BaseLoc", "")
                for mm in res.iter():
                    if local(mm) == "MultiMedia":
                        loc = next((c.text for c in mm if local(c) == "MediaFile"), None)
                        if loc:
                            media[mm.get("ID")] = "/".join(x for x in (res_base, bdir, loc) if x)
    pages_html = []
    for pg in doc.iter():
        if local(pg) != "Page":
            continue
        loc = f"{base}/{pg.get('BaseLoc')}".strip("/")
        content = xml(loc)
        items = []
        for obj in content.iter():
            tag = local(obj)
            if tag == "TextObject":
                x, y = [float(v) for v in obj.get("Boundary").split()[:2]]
                size = float(obj.get("Size", "3.5"))
                for tc in obj:
                    if local(tc) == "TextCode" and tc.text:
                        tx = x + float(tc.get("X", 0))
                        ty = y + float(tc.get("Y", 0)) - size * 0.88
                        items.append(f"<span style='left:{tx}mm;top:{ty}mm;font-size:{size}mm'>"
                                     f"{htmlmod.escape(tc.text)}</span>")
            elif tag == "ImageObject":
                x, y, w, h = [float(v) for v in obj.get("Boundary").split()]
                rid = obj.get("ResourceID")
                if rid in media:
                    try:
                        data = base64.b64encode(z.read(media[rid])).decode()
                        items.append(f"<img src='data:image/*;base64,{data}' style='left:{x}mm;top:{y}mm;"
                                     f"width:{w}mm;height:{h}mm'>")
                    except KeyError:
                        pass
        pages_html.append(f"<div class='pg'>{''.join(items)}</div>")
    css = (f"@page{{size:{pw}mm {ph}mm;margin:0}}body{{margin:0;font-family:'Noto Sans CJK SC','Noto Sans',sans-serif}}"
           f".pg{{position:relative;width:{pw}mm;height:{ph}mm;overflow:hidden;page-break-after:always}}"
           ".pg span,.pg img{position:absolute;white-space:pre;line-height:1}")
    return wrap_html("".join(pages_html), path.stem, css)


# --------------------------------------------------------------------------
# Writers and overlays
# --------------------------------------------------------------------------
def reader(path: Path, password: str | None = None) -> PdfReader:
    try:
        r = PdfReader(str(path), strict=False)
    except Exception:
        raise ToolError(f"{path.name} doesn't look like a valid PDF. Try the Repair PDF tool first.")
    if r.is_encrypted:
        try:
            ok = r.decrypt(password or "")
        except Exception:
            ok = 0
        if not ok:
            raise ToolError("This PDF is password-protected. Unlock it first with the Unlock PDF tool.")
    return r


def save(writer: PdfWriter, out: Path, compress: bool = True) -> Path:
    if compress:
        for p in writer.pages:
            try:
                p.compress_content_streams()
            except Exception:
                pass
    with open(out, "wb") as f:
        writer.write(f)
    return out


def page_box(page: PageObject):
    """Visible box (x0, y0, w, h) in PDF user space, after rotation has been normalized."""
    b = page.cropbox
    return float(b.left), float(b.bottom), float(b.width), float(b.height)


def normalize_rotation(page: PageObject):
    if page.get("/Rotate", 0) % 360:
        page.transfer_rotation_to_content()


def overlay_page(width: float, height: float, draw, origin=(0.0, 0.0)) -> PageObject:
    """Build a one-page PDF with reportlab and return it as a page to merge.
    draw(canvas) receives a reportlab canvas whose origin is translated to `origin`."""
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(width + abs(origin[0]), height + abs(origin[1])))
    c.translate(*origin)
    draw(c)
    c.showPage()
    c.save()
    buf.seek(0)
    return PdfReader(buf).pages[0]


def text_pages(path: Path, layout: bool = False) -> list[str]:
    if core.which("pdftotext"):
        try:
            out = run(["pdftotext", "-enc", "UTF-8", *(["-layout"] if layout else []), str(path), "-"])
            pages = out.split("\f")
            if pages and pages[-1].strip() == "":
                pages = pages[:-1]
            return pages
        except ToolError:
            pass
    r = reader(path)
    return [(p.extract_text() or "") for p in r.pages]


def register_fonts():
    """Register a Unicode TTF font with reportlab (falls back to Helvetica)."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    fonts = {}
    for key, spec in (("sans", "DejaVu Sans"), ("sans-bold", "DejaVu Sans:bold"),
                      ("serif", "DejaVu Serif"), ("serif-bold", "DejaVu Serif:bold"),
                      ("mono", "DejaVu Sans Mono")):
        path = core.find_font(spec)
        name = f"K-{key}"
        if path and path.endswith(".ttf"):
            try:
                if name not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(name, path))
                fonts[key] = name
                continue
            except Exception:
                pass
        fonts[key] = {"sans": "Helvetica", "sans-bold": "Helvetica-Bold", "serif": "Times-Roman",
                      "serif-bold": "Times-Bold", "mono": "Courier"}[key]
    return fonts
