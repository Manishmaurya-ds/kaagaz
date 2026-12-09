"""Create: images to PDF, write PDF, camera scan, straighten, web page, collage, cards, forms, job application, QR."""
from __future__ import annotations

import html as htmlmod
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from pypdf import PdfWriter

from .. import core
from ..core import ToolError, html_to_pdf, images_to_pdf, open_image, render_pages
from ..pdfops import DOC_CSS, register_fonts, save, to_pdf, wrap_html
from ..registry import Ctx, Result, opt, tool

PAGE_OPTS = [
    opt("page_size", "Page size", "select", "a4", choices=[["fit", "Same as image"], ["a4", "A4"],
                                                           ["letter", "Letter"], ["a5", "A5"]]),
    opt("orientation", "Orientation", "select", "auto", choices=[["auto", "Automatic"], ["portrait", "Portrait"],
                                                                  ["landscape", "Landscape"]]),
    opt("margin", "Margin (mm)", "number", 0, min=0, max=40),
]


@tool("images_to_pdf", "Images to PDF", "create", "photo-plus", "Turn photos and images into one PDF.",
      accept="image", multiple=True, also=("popular", "convert_to"), options=PAGE_OPTS,
      keywords="jpg png photos to pdf")
def images_to_pdf_tool(ctx: Ctx):
    out = ctx.out("images.pdf")
    images_to_pdf([f.path for f in ctx.files], out, ctx.get("page_size", "a4"), ctx.get("orientation", "auto"),
                  ctx.num("margin", 0))
    return Result(out, f"{ctx.first.stem}.pdf")


@tool("write_pdf", "Write PDF", "create", "writing", "Type a document with headings, lists and tables, and save it as PDF.",
      accept=set(), min_files=0, ui="writer",
      options=[opt("page_size", "Page size", "select", "A4", choices=[["A4", "A4"], ["Letter", "Letter"], ["A5", "A5"]]),
               opt("title", "File name", "text", "document")])
def write_pdf(ctx: Ctx):
    body = str(ctx.get("html", "")).strip()
    if not body:
        raise ToolError("Write something first.")
    body = _sanitize(body)
    out = ctx.out("doc.pdf")
    css = DOC_CSS.replace("size: A4", f"size: {ctx.get('page_size', 'A4')}")
    html_to_pdf(out, html=wrap_html(body, ctx.get("title", "document"), css), margin="0",
                page_size=ctx.get("page_size", "A4"))
    return Result(out, core.safe_name(ctx.get("title", "document"), "pdf"))


def _sanitize(html: str) -> str:
    import re

    html = re.sub(r"(?is)<(script|iframe|object|embed|link|meta)[^>]*>.*?(</\1>)?", "", html)
    html = re.sub(r"(?i)\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", html)
    html = re.sub(r"(?i)(href|src)\s*=\s*([\"'])\s*javascript:[^\"']*\2", "", html)
    html = re.sub(r"(?i)(src)\s*=\s*([\"'])(?!data:|https?:)[^\"']*\2", "", html)  # no local files
    return html


# --------------------------------------------------------------------------
# Scanning helpers (OpenCV)
# --------------------------------------------------------------------------
def deskew_angle(img: Image.Image) -> float:
    """Find the skew angle of text with a projection-profile search (robust for documents)."""
    import cv2

    g = ImageOps.grayscale(img)
    scale = 1000 / max(g.size)
    if scale < 1:
        g = g.resize((int(g.width * scale), int(g.height * scale)))
    a = np.array(g)
    # adaptive threshold picks out text strokes and ignores big dark areas (like a table behind the paper)
    thr = cv2.adaptiveThreshold(a, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 15)
    # remove long straight lines (paper edges, table borders) so only text decides the angle
    for k in ((max(15, a.shape[1] // 8), 1), (1, max(15, a.shape[0] // 8))):
        lines = cv2.morphologyEx(thr, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, k))
        thr = cv2.subtract(thr, lines)
    if (thr > 0).sum() < 50:
        return 0.0
    small = Image.fromarray(thr)

    def score(angle):
        r = np.array(small.rotate(angle, expand=False, fillcolor=0)) > 127
        prof = r.sum(axis=1).astype(float)
        return float(np.var(prof))

    best, best_s = 0.0, score(0)
    for ang in np.arange(-15, 15.01, 1.0):
        s = score(ang)
        if s > best_s:
            best, best_s = ang, s
    for ang in np.arange(best - 1, best + 1.01, 0.1):
        s = score(ang)
        if s > best_s:
            best, best_s = ang, s
    return round(float(best), 2)


def find_document(img: Image.Image):
    """Find the 4 corners of a sheet of paper in a photo. Returns warped image or None."""
    import cv2

    arr = np.array(img.convert("RGB"))
    h, w = arr.shape[:2]
    scale = 800 / max(h, w)
    small = cv2.resize(arr, (int(w * scale), int(h * scale)))
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(gray, 40, 140)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8))
    cnts, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    cnts = sorted(cnts, key=cv2.contourArea, reverse=True)[:8]
    area = small.shape[0] * small.shape[1]
    for c in cnts:
        peri = cv2.arcLength(c, True)
        approx = cv2.approxPolyDP(c, 0.02 * peri, True)
        if len(approx) == 4 and cv2.contourArea(approx) > 0.2 * area:
            pts = approx.reshape(4, 2).astype("float32") / scale
            s = pts.sum(axis=1)
            d = np.diff(pts, axis=1).ravel()
            tl, br = pts[np.argmin(s)], pts[np.argmax(s)]
            tr, bl = pts[np.argmin(d)], pts[np.argmax(d)]
            W = int(max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl)))
            H = int(max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl)))
            M = cv2.getPerspectiveTransform(np.array([tl, tr, br, bl]),
                                            np.array([[0, 0], [W - 1, 0], [W - 1, H - 1], [0, H - 1]], "float32"))
            return Image.fromarray(cv2.warpPerspective(arr, M, (W, H)))
    return None


def enhance(img: Image.Image, mode: str) -> Image.Image:
    import cv2

    if mode == "color":
        return ImageOps.autocontrast(img.convert("RGB"), cutoff=1)
    g = np.array(img.convert("L"))
    if mode == "gray":
        return Image.fromarray(cv2.equalizeHist(g)) if g.std() < 40 else ImageOps.autocontrast(Image.fromarray(g), 1)
    bw = cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 12)
    return Image.fromarray(bw)


SCAN_OPTS = [
    opt("detect", "Find the page edges and straighten the photo", "checkbox", True),
    opt("deskew", "Fix slightly tilted text", "checkbox", True),
    opt("look", "Look", "select", "color", choices=[["original", "Original"], ["color", "Clean colour"],
                                                     ["gray", "Grey"], ["bw", "Black and white (sharpest text)"]]),
    opt("page_size", "Page size", "select", "a4", choices=[["a4", "A4"], ["fit", "Same as photo"],
                                                           ["letter", "Letter"]]),
]


def _scan_images(images: list[Image.Image], ctx: Ctx) -> Path:
    paths = []
    for n, img in enumerate(images):
        img = core.flatten_alpha(img)
        if ctx.flag("detect", True):
            doc = find_document(img)
            if doc is not None:
                img = doc
        if ctx.flag("deskew", True):
            ang = deskew_angle(img)
            if abs(ang) > 0.15:
                img = img.rotate(ang, expand=True, fillcolor="white", resample=Image.BICUBIC)
        look = ctx.get("look", "color")
        if look != "original":
            img = enhance(img, look)
        p = ctx.out(f"scan{n}.{'png' if look == 'bw' else 'jpg'}")
        if look == "bw":
            img.save(p, "PNG", optimize=True)
        else:
            img.convert("RGB").save(p, "JPEG", quality=85)
        paths.append(p)
    out = ctx.out("scan.pdf")
    images_to_pdf(paths, out, ctx.get("page_size", "a4"), "auto", 0)
    return out


@tool("camera", "Create PDF with camera", "create", "camera",
      "Take photos of documents with your phone. Edges are found and pages straightened automatically.",
      accept="image", multiple=True, ui="camera", options=SCAN_OPTS, keywords="scan scanner phone photo")
def camera(ctx: Ctx):
    out = _scan_images([open_image(f.path) for f in ctx.files], ctx)
    return Result(out, "scan.pdf")


@tool("straighten", "Straighten scans", "create", "angle",
      "Fix crooked scans and photos of documents.", accept="pdf,image", multiple=True,
      options=SCAN_OPTS[:3], also=("optimize",), keywords="deskew rotate crooked tilted")
def straighten(ctx: Ctx):
    images = []
    for f in ctx.files:
        if f.ext == "pdf":
            images += [img for _, img in render_pages(f.path, dpi=200)]
        else:
            images.append(open_image(f.path))
    ctx.opts.setdefault("page_size", "fit")
    out = _scan_images(images, ctx)
    return Result(out, f"{ctx.first.stem}-straightened.pdf")


@tool("webpage", "Webpage to PDF", "create", "world-www", "Save any web page as a PDF by pasting its link.",
      accept=set(), min_files=0, options=[
          opt("url", "Web page address", "url", "", required=True, placeholder="https://example.com"),
          opt("page_size", "Page size", "select", "A4", choices=[["A4", "A4"], ["Letter", "Letter"], ["A3", "A3"]]),
          opt("landscape", "Landscape", "checkbox", False),
          opt("background", "Include background colours and images", "checkbox", True)],
      button="Convert to PDF", keywords="url website link")
def webpage(ctx: Ctx):
    from urllib.parse import urlparse

    url = str(ctx.get("url", "")).strip()
    if not url:
        raise ToolError("Paste a web address.")
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    if not core.is_public_url(url):
        raise ToolError("That address can't be reached from this server.")
    out = ctx.out("page.pdf")
    try:
        html_to_pdf(out, url=url, page_size=ctx.get("page_size", "A4"), landscape=ctx.flag("landscape"),
                    background=ctx.flag("background", True), margin="10mm", wait_ms=800, guard_urls=True)
    except ToolError:
        raise
    except Exception as e:
        raise ToolError(f"Couldn't open that page: {str(e).splitlines()[0][:200]}")
    host = urlparse(url).hostname or "page"
    return Result(out, core.safe_name(host, "pdf"))


@tool("collage", "Create photo collage", "create", "layout-collage",
      "Arrange several photos neatly on one page.", accept="image", multiple=True, min_files=1,
      options=[opt("columns", "Columns (0 = automatic)", "number", 0, min=0, max=8),
               opt("spacing", "Space between photos (mm)", "number", 4, min=0, max=30),
               opt("background", "Background colour", "color", "#ffffff"),
               opt("fit", "Photo fit", "select", "cover", choices=[["cover", "Fill the box (crop edges)"],
                                                                   ["contain", "Show the whole photo"]]),
               opt("page", "Page", "select", "a4-portrait", choices=[["a4-portrait", "A4 portrait"],
                                                                     ["a4-landscape", "A4 landscape"],
                                                                     ["square", "Square (Instagram)"]]),
               opt("format", "Save as", "select", "pdf", choices=[["pdf", "PDF"], ["jpg", "JPG image"],
                                                                 ["png", "PNG image"]])])
def collage(ctx: Ctx):
    dpi = 150
    sizes = {"a4-portrait": (210, 297), "a4-landscape": (297, 210), "square": (200, 200)}
    wmm, hmm = sizes.get(ctx.get("page", "a4-portrait"), (210, 297))
    W, H = int(wmm / 25.4 * dpi), int(hmm / 25.4 * dpi)
    imgs = [core.flatten_alpha(open_image(f.path)) for f in ctx.files]
    n = len(imgs)
    cols = int(ctx.num("columns", 0)) or max(1, round(math.sqrt(n * W / H)))
    rows = math.ceil(n / cols)
    gap = int(ctx.num("spacing", 4) / 25.4 * dpi)
    bg = ctx.get("background", "#ffffff")
    canvas = Image.new("RGB", (W, H), bg)
    cw = (W - gap * (cols + 1)) // cols
    ch = (H - gap * (rows + 1)) // rows
    for i, img in enumerate(imgs):
        r, c = divmod(i, cols)
        if ctx.get("fit") == "contain":
            tile = ImageOps.contain(img, (cw, ch), Image.LANCZOS)
            ox, oy = (cw - tile.width) // 2, (ch - tile.height) // 2
        else:
            tile = ImageOps.fit(img, (cw, ch), Image.LANCZOS)
            ox = oy = 0
        canvas.paste(tile, (gap + c * (cw + gap) + ox, gap + r * (ch + gap) + oy))
    fmt = ctx.get("format", "pdf")
    if fmt == "pdf":
        out = ctx.out("collage.pdf")
        canvas.save(out, "PDF", resolution=dpi)
    else:
        out = ctx.out(f"collage.{fmt}")
        core.save_image(canvas, out, fmt, 92)
    return Result(out, out.name)


@tool("card", "Create card", "create", "cards",
      "Make a greeting card, invitation or business cards ready to print.", accept="image", min_files=0,
      options=[opt("kind", "Card type", "select", "greeting", choices=[
          ["greeting", "Greeting card / invitation (fold A4 in half)"],
          ["business", "Business cards (10 per A4 sheet)"], ["postcard", "Postcard (A6)"]]),
               opt("title", "Title or name", "text", "Happy Diwali"),
               opt("subtitle", "Second line", "text", "Wishing you light and joy"),
               opt("message", "Message or details (one item per line)", "textarea",
                   "Dear friends,\nMay this festival bring happiness to your home.\n\nWith love"),
               opt("accent", "Colour", "color", "#c2410c"),
               opt("style", "Style", "select", "elegant", choices=[["elegant", "Elegant (serif)"],
                                                                   ["modern", "Modern (sans)"]])],
      note="Optional: add a photo or logo above, it goes on the front.")
def card(ctx: Ctx):
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as rl

    fonts = register_fonts()
    serif = ctx.get("style", "elegant") == "elegant"
    F, FB = (fonts["serif"], fonts["serif-bold"]) if serif else (fonts["sans"], fonts["sans-bold"])
    accent = core.hex_to_rgb(ctx.get("accent", "#c2410c"))
    title, sub = str(ctx.get("title", "")), str(ctx.get("subtitle", ""))
    lines = str(ctx.get("message", "")).split("\n")
    photo = core.flatten_alpha(open_image(ctx.files[0].path)) if ctx.files else None
    kind = ctx.get("kind", "greeting")
    out = ctx.out("card.pdf")
    mm = 72 / 25.4

    def text_or_image(c, s, x, y, size, font, centre=True, color=(0.1, 0.1, 0.1)):
        if core.needs_complex_shaping(s):
            from .edit import _text_image

            img, w, h = _text_image(s, size, "#%02x%02x%02x" % tuple(int(v * 255) for v in color), False)
            c.drawImage(ImageReader(img), x - (w / 2 if centre else 0), y - h * 0.25, w, h, mask="auto")
        else:
            c.setFont(font, size)
            c.setFillColorRGB(*color)
            (c.drawCentredString if centre else c.drawString)(x, y, s)

    if kind == "business":
        W, H = 210 * mm, 297 * mm
        cw, chh = 85 * mm, 55 * mm
        c = rl.Canvas(str(out), pagesize=(W, H))
        mx, my = (W - 2 * cw) / 2, (H - 5 * chh) / 2
        for r in range(5):
            for col in range(2):
                x, y = mx + col * cw, my + r * chh
                c.setStrokeGray(0.85)
                c.setLineWidth(0.3)
                c.rect(x, y, cw, chh)
                c.setFillColorRGB(*accent)
                c.rect(x, y + chh - 3 * mm, cw, 3 * mm, stroke=0, fill=1)
                if photo:
                    c.drawImage(ImageReader(photo), x + cw - 22 * mm, y + chh - 24 * mm, 17 * mm, 17 * mm,
                                preserveAspectRatio=True, mask="auto")
                text_or_image(c, title, x + 6 * mm, y + chh - 15 * mm, 13, FB, centre=False)
                text_or_image(c, sub, x + 6 * mm, y + chh - 21 * mm, 8.5, F, centre=False, color=accent)
                for i, ln in enumerate([l for l in lines if l.strip()][:4]):
                    text_or_image(c, ln, x + 6 * mm, y + 18 * mm - i * 4.2 * mm, 7.5, F, centre=False,
                                  color=(0.3, 0.3, 0.3))
        c.save()
        return Result(out, "business-cards.pdf")

    if kind == "postcard":
        W, H = 148 * mm, 105 * mm
        c = rl.Canvas(str(out), pagesize=(W, H))
        if photo:
            c.drawImage(ImageReader(ImageOps.fit(photo, (1400, 990))), 0, 0, W, H)
            c.setFillColorRGB(0, 0, 0)
            c.setFillAlpha(0.35)
            c.rect(0, 0, W, 30 * mm, stroke=0, fill=1)
            c.setFillAlpha(1)
            text_or_image(c, title, W / 2, 16 * mm, 22, FB, color=(1, 1, 1))
            text_or_image(c, sub, W / 2, 8 * mm, 11, F, color=(1, 1, 1))
        else:
            c.setFillColorRGB(*accent)
            c.rect(0, 0, W, H, stroke=0, fill=1)
            text_or_image(c, title, W / 2, H / 2 + 6 * mm, 26, FB, color=(1, 1, 1))
            text_or_image(c, sub, W / 2, H / 2 - 6 * mm, 12, F, color=(1, 1, 1))
        c.showPage()
        c.line(W / 2, 12 * mm, W / 2, H - 12 * mm)
        for i, ln in enumerate(lines[:10]):
            text_or_image(c, ln, 10 * mm, H - 18 * mm - i * 6 * mm, 10, F, centre=False)
        c.save()
        return Result(out, "postcard.pdf")

    # Greeting card: A4 landscape. Page 1 = outside (back | front), page 2 = inside (left | right)
    W, H = 297 * mm, 210 * mm
    c = rl.Canvas(str(out), pagesize=(W, H))
    half = W / 2
    fx = half  # front is the right half
    c.setFillColorRGB(*accent)
    c.rect(fx, 0, half, H, stroke=0, fill=1)
    c.setStrokeColorRGB(1, 1, 1)
    c.setLineWidth(1.2)
    c.rect(fx + 8 * mm, 8 * mm, half - 16 * mm, H - 16 * mm)
    if photo:
        ph = ImageOps.fit(photo, (900, 700))
        c.drawImage(ImageReader(ph), fx + 20 * mm, H / 2 - 10 * mm, half - 40 * mm, (half - 40 * mm) * 7 / 9)
        text_or_image(c, title, fx + half / 2, 40 * mm, 26, FB, color=(1, 1, 1))
        text_or_image(c, sub, fx + half / 2, 28 * mm, 12, F, color=(1, 1, 1))
    else:
        text_or_image(c, title, fx + half / 2, H / 2 + 8 * mm, 30, FB, color=(1, 1, 1))
        text_or_image(c, sub, fx + half / 2, H / 2 - 8 * mm, 13, F, color=(1, 1, 1))
    c.setFont(F, 7)
    c.setFillGray(0.6)
    c.drawCentredString(half / 2, 12 * mm, "Made with Kaagaz")
    c.showPage()
    c.setStrokeGray(0.9)
    c.setDash(2, 3)
    c.line(half, 0, half, H)
    c.setDash()
    y = H - 45 * mm
    for ln in lines:
        text_or_image(c, ln, half + half / 2, y, 14, F, color=(0.15, 0.15, 0.15))
        y -= 9 * mm
    c.setFillColorRGB(*accent)
    c.rect(half + half / 2 - 15 * mm, 25 * mm, 30 * mm, 1.2 * mm, stroke=0, fill=1)
    c.save()
    return Result(out, "greeting-card.pdf",
                  report={"type": "message", "message": "Print double-sided (flip on short edge), then fold in half."})


@tool("create_form", "Create PDF form", "create", "forms",
      "Build a fillable PDF form from a list of questions.", accept=set(), min_files=0, ui="formbuilder",
      options=[opt("title", "Form title", "text", "Registration form"),
               opt("intro", "Short description", "textarea", "")])
def create_form(ctx: Ctx):
    from reportlab.pdfgen import canvas as rl

    from .edit import add_form_fields
    import pikepdf

    qs = [q for q in (ctx.opts.get("fields") or []) if str(q.get("label", "")).strip()]
    if not qs:
        raise ToolError("Add at least one question.")
    fonts = register_fonts()
    W, H = 595.28, 841.89
    m = 50
    base = ctx.out("base.pdf")
    c = rl.Canvas(str(base), pagesize=(W, H))
    page, y, fields = 0, H - m, []

    def newpage():
        nonlocal page, y
        c.showPage()
        page += 1
        y = H - m

    c.setFont(fonts["sans-bold"], 20)
    c.drawString(m, y - 20, str(ctx.get("title", "Form")))
    y -= 34
    intro = str(ctx.get("intro", "")).strip()
    if intro:
        c.setFont(fonts["sans"], 10)
        c.setFillGray(0.35)
        for line in _wrap(intro, fonts["sans"], 10, W - 2 * m, c):
            c.drawString(m, y - 10, line)
            y -= 14
        c.setFillGray(0)
    y -= 12
    for i, q in enumerate(qs):
        kind = q.get("type", "text")
        hgt = {"multiline": 70, "checkbox": 16}.get(kind, 22)
        need = hgt + (18 if kind != "checkbox" else 0) + 14
        if y - need < m:
            newpage()
        label = str(q["label"]) + (" *" if q.get("required") else "")
        c.setFont(fonts["sans-bold"] if kind != "checkbox" else fonts["sans"], 10.5)
        if kind == "checkbox":
            c.drawString(m + 22, y - 12, label)
            box = (m, y - 16, 16, 16)
            y -= 16 + 14
        else:
            c.drawString(m, y - 11, label)
            box = (m, y - 18 - hgt, W - 2 * m if kind != "date" else 160, hgt)
            y -= 18 + hgt + 14
        x, by, bw, bh = box
        fields.append({"page": page, "x": x / W, "y": (H - (by + bh)) / H, "w": bw / W, "h": bh / H,
                       "ftype": "dropdown" if kind == "choice" else kind, "name": q.get("name") or f"q{i + 1}",
                       "label": q["label"], "options": q.get("options") or []})
    c.save()
    pdf = pikepdf.open(base)
    add_form_fields(pdf, fields)
    out = ctx.out("form.pdf")
    pdf.save(out)
    return Result(out, core.safe_name(str(ctx.get("title", "form")), "pdf"))


def _wrap(text, font, size, width, c):
    out = []
    for para in text.split("\n"):
        line = ""
        for word in para.split():
            t = (line + " " + word).strip()
            if c.stringWidth(t, font, size) > width and line:
                out.append(line)
                line = word
            else:
                line = t
        out.append(line)
    return out


@tool("job_application", "Create PDF job application", "create", "briefcase",
      "Combine your cover letter, CV and certificates into one neat PDF with a cover page.",
      accept="any", multiple=True, min_files=1,
      options=[opt("name", "Your name", "text", "", required=True),
               opt("position", "Job you're applying for", "text", ""),
               opt("company", "Company", "text", ""),
               opt("email", "Email", "text", ""), opt("phone", "Phone", "text", ""),
               opt("city", "City", "text", ""),
               opt("cover_text", "Cover letter (optional, if you don't upload one)", "textarea", ""),
               opt("contents", "Add a contents page", "checkbox", True)],
      note="Upload in order: cover letter, CV, then certificates. You can reorder them.")
def job_application(ctx: Ctx):
    esc = htmlmod.escape
    name = str(ctx.get("name", "")).strip()
    if not name:
        raise ToolError("Enter your name.")
    docs = [(f.stem.replace("_", " ").replace("-", " ").strip().title(), to_pdf(f.path, ctx.work, f.name))
            for f in ctx.files]
    contact = " · ".join(esc(str(ctx.get(k))) for k in ("email", "phone", "city") if ctx.get(k))
    position = esc(str(ctx.get("position", "")))
    company = esc(str(ctx.get("company", "")))
    cover_css = """@page{size:A4;margin:0} body{margin:0;font-family:'Inter','DejaVu Sans',sans-serif;color:#18181b}
    .c{height:297mm;display:flex;flex-direction:column;justify-content:center;padding:0 28mm;box-sizing:border-box}
    .bar{width:40mm;height:3px;background:#2563eb;margin:8mm 0}
    h1{font-size:30pt;margin:0;font-weight:600} .k{font-size:11pt;color:#71717a;letter-spacing:.08em}
    .p{font-size:15pt;margin-top:4mm} .ct{margin-top:14mm;font-size:10.5pt;color:#52525b}
    ol{font-size:12pt;line-height:2} .toc{padding:28mm} .toc h2{font-size:18pt}"""
    body = f"""<div class='c'><div class='k'>APPLICATION</div><h1>{esc(name)}</h1><div class='bar'></div>
    {'<div class=p>for the position of <b>' + position + '</b></div>' if position else ''}
    {'<div class=p>at ' + company + '</div>' if company else ''}<div class='ct'>{contact}</div></div>"""
    if ctx.flag("contents", True):
        items = (["Cover letter"] if ctx.get("cover_text") else []) + [t for t, _ in docs]
        body += "<div class='toc' style='page-break-before:always'><h2>Contents</h2><ol>" + \
                "".join(f"<li>{esc(t)}</li>" for t in items) + "</ol></div>"
    cover = ctx.out("cover.pdf")
    html_to_pdf(cover, html=wrap_html(body, name, cover_css), margin="0")
    w = PdfWriter()
    w.append(str(cover), outline_item="Cover")
    if ctx.get("cover_text"):
        letter = ctx.out("letter.pdf")
        paras = "".join(f"<p>{esc(p)}</p>" for p in str(ctx.get("cover_text")).split("\n") if p.strip())
        html_to_pdf(letter, html=wrap_html(paras, "Cover letter"), margin="0")
        w.append(str(letter), outline_item="Cover letter")
    for title, p in docs:
        w.append(str(p), outline_item=title)
    w.page_mode = "/UseOutlines"
    return Result(save(w, ctx.out("application.pdf")), core.safe_name(f"Application {name}", "pdf"))


@tool("qr", "Generate QR code", "create", "qrcode",
      "Make QR codes for links, Wi-Fi, UPI payments, contacts and more. Made on your device.",
      accept=set(), min_files=0, ui="qr", also=("india",), keywords="upi payment wifi barcode")
def qr(ctx: Ctx):  # runs in the browser
    return Result(report={})
