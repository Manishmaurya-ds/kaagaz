"""Edit: page editor (text, images, shapes, drawing), annotate, sign, forms, page numbers, watermark, crop, overlay."""
from __future__ import annotations

import math
from pathlib import Path

import pikepdf
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfWriter, Transformation
from pypdf.generic import RectangleObject

from .. import core
from ..core import ToolError, hex_to_rgb, image_from_data_url, needs_complex_shaping, parse_ranges
from ..pdfops import normalize_rotation, overlay_page, page_box, reader, register_fonts, save
from ..registry import Ctx, Result, opt, tool

# --------------------------------------------------------------------------
# Drawing editor items onto pages
# --------------------------------------------------------------------------
FONT_KEYS = {"sans": "sans", "serif": "serif", "mono": "mono"}


def _text_image(text: str, size_pt: float, color: str, bold: bool) -> tuple[Image.Image, float, float]:
    """Render text with full shaping (Hindi, Arabic...) to a transparent PNG. Returns (img, w_pt, h_pt)."""
    scale = 4
    px = max(8, int(size_pt * scale))
    path = core.font_for_text(text, bold) or core.find_font("sans")
    try:
        font = ImageFont.truetype(path, px, layout_engine=ImageFont.Layout.RAQM)
    except Exception:
        font = ImageFont.truetype(path, px) if path else ImageFont.load_default()
    lines = text.split("\n")
    line_h = int(px * 1.25)
    widths = [font.getbbox(l or " ")[2] for l in lines]
    W, H = max(widths) + 4, line_h * len(lines) + 4
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    rgb = tuple(int(c * 255) for c in hex_to_rgb(color))
    for i, l in enumerate(lines):
        d.text((0, i * line_h + int(px * 0.06)), l, font=font, fill=rgb + (255,))
    return img, W / scale, H / scale


def draw_item(c, it: dict, x0: float, y0: float, pw: float, ph: float, fonts: dict):
    from reportlab.lib.utils import ImageReader

    t = it.get("type")
    fx, fy = float(it.get("x", 0)), float(it.get("y", 0))
    X, Y = x0 + fx * pw, y0 + ph - fy * ph  # top-left of the item in PDF space
    w, h = float(it.get("w", 0)) * pw, float(it.get("h", 0)) * ph
    color = hex_to_rgb(it.get("color"), (0, 0, 0))
    opacity = float(it.get("opacity", 1))
    c.saveState()
    c.setFillAlpha(opacity)
    c.setStrokeAlpha(opacity)
    if t in ("text", "note"):
        text = str(it.get("text", ""))
        size = float(it.get("size", 14))
        bold = bool(it.get("bold"))
        if t == "note":
            c.setFillColorRGB(1, 0.95, 0.6)
            c.setStrokeColorRGB(0.85, 0.7, 0.2)
            c.roundRect(X, Y - h, w, h, 3, stroke=1, fill=1)
            X, Y = X + 4, Y - 4
        if needs_complex_shaping(text) or any(ord(ch) > 0x24F and not 0x2000 <= ord(ch) <= 0x20CF for ch in text):
            img, iw, ih = _text_image(text, size, it.get("color", "#000"), bold)
            c.drawImage(ImageReader(img), X, Y - ih, iw, ih, mask="auto")
        else:
            fam = FONT_KEYS.get(it.get("font", "sans"), "sans")
            fname = fonts.get(f"{fam}-bold" if bold and f"{fam}-bold" in fonts else fam)
            c.setFillColorRGB(*color)
            c.setFont(fname, size)
            for i, line in enumerate(text.split("\n")):
                c.drawString(X, Y - size * 0.93 - i * size * 1.2, line)
            if it.get("underline"):
                c.setStrokeColorRGB(*color)
                c.setLineWidth(max(0.5, size / 16))
                for i, line in enumerate(text.split("\n")):
                    lw = c.stringWidth(line, fname, size)
                    yy = Y - size * 1.05 - i * size * 1.2
                    c.line(X, yy, X + lw, yy)
    elif t in ("image", "signature"):
        img = image_from_data_url(it["src"])
        c.drawImage(ImageReader(img), X, Y - h, w, h, mask="auto", preserveAspectRatio=False)
    elif t in ("rect", "whiteout", "highlight", "ellipse"):
        fill = it.get("fill")
        if t == "whiteout":
            fill, stroke = "#ffffff", None
        elif t == "highlight":
            fill, stroke = it.get("color", "#ffe14d"), None
            c.setFillAlpha(float(it.get("opacity", 0.38)))
        else:
            stroke = it.get("color", "#000000")
        lw = float(it.get("width", 2))
        if fill:
            c.setFillColorRGB(*hex_to_rgb(fill))
        if stroke:
            c.setStrokeColorRGB(*hex_to_rgb(stroke))
            c.setLineWidth(lw)
        if t == "ellipse":
            c.ellipse(X, Y - h, X + w, Y, stroke=1 if stroke else 0, fill=1 if fill else 0)
        else:
            c.rect(X, Y - h, w, h, stroke=1 if stroke else 0, fill=1 if fill else 0)
    elif t in ("line", "arrow"):
        x1, y1 = x0 + float(it["x2"]) * pw, y0 + ph - float(it["y2"]) * ph
        lw = float(it.get("width", 2))
        c.setStrokeColorRGB(*color)
        c.setFillColorRGB(*color)
        c.setLineWidth(lw)
        c.setLineCap(1)
        c.line(X, Y, x1, y1)
        if t == "arrow":
            ang = math.atan2(y1 - Y, x1 - X)
            L = max(8, lw * 4)
            p = c.beginPath()
            p.moveTo(x1, y1)
            p.lineTo(x1 - L * math.cos(ang - 0.45), y1 - L * math.sin(ang - 0.45))
            p.lineTo(x1 - L * math.cos(ang + 0.45), y1 - L * math.sin(ang + 0.45))
            p.close()
            c.drawPath(p, stroke=0, fill=1)
    elif t == "path":
        pts = it.get("points") or []
        if len(pts) > 1:
            c.setStrokeColorRGB(*color)
            c.setLineWidth(float(it.get("width", 2)))
            c.setLineCap(1)
            c.setLineJoin(1)
            p = c.beginPath()
            p.moveTo(x0 + pts[0][0] * pw, y0 + ph - pts[0][1] * ph)
            for px_, py_ in pts[1:]:
                p.lineTo(x0 + px_ * pw, y0 + ph - py_ * ph)
            c.drawPath(p, stroke=1, fill=0)
    elif t in ("check", "cross"):
        c.setStrokeColorRGB(*color)
        c.setLineWidth(max(1.2, min(w, h) / 7))
        c.setLineCap(1)
        if t == "check":
            p = c.beginPath()
            p.moveTo(X + w * 0.1, Y - h * 0.55)
            p.lineTo(X + w * 0.4, Y - h * 0.85)
            p.lineTo(X + w * 0.9, Y - h * 0.15)
            c.drawPath(p, stroke=1, fill=0)
        else:
            c.line(X + w * 0.15, Y - h * 0.15, X + w * 0.85, Y - h * 0.85)
            c.line(X + w * 0.85, Y - h * 0.15, X + w * 0.15, Y - h * 0.85)
    c.restoreState()


def apply_items(src: Path, items: list[dict], out: Path) -> Path:
    r = reader(src)
    w = PdfWriter(clone_from=r)
    fonts = register_fonts()
    by_page: dict[int, list] = {}
    for it in items:
        by_page.setdefault(int(it.get("page", 0)), []).append(it)
    for pno, its in by_page.items():
        if not 0 <= pno < len(w.pages):
            continue
        page = w.pages[pno]
        normalize_rotation(page)
        x0, y0, pw, ph = page_box(page)
        page.merge_page(overlay_page(pw, ph, lambda c, its=its: [draw_item(c, i, x0, y0, pw, ph, fonts)
                                                                   for i in its]))
    return save(w, out)


def _editor_run(ctx: Ctx, suffix: str):
    items = ctx.opts.get("items") or []
    if not items:
        raise ToolError("Add something to the page first.")
    out = apply_items(ctx.first.path, items, ctx.out("edited.pdf"))
    return Result(out, f"{ctx.first.stem}-{suffix}.pdf")


@tool("edit", "Edit PDF", "edit", "edit", "Add text, images, shapes and drawings, or white out parts of a page.",
      ui="editor", preset={"mode": "edit"}, also=("popular",), keywords="write add text image")
def edit(ctx: Ctx):
    return _editor_run(ctx, "edited")


@tool("annotate", "Annotate PDF", "edit", "highlight",
      "Highlight, underline, draw, add notes, arrows and boxes.", ui="editor", preset={"mode": "annotate"},
      keywords="highlight comment note mark")
def annotate(ctx: Ctx):
    return _editor_run(ctx, "annotated")


@tool("sign", "Sign PDF", "security", "signature",
      "Draw, type or upload your signature and place it on the document.",
      ui="editor", preset={"mode": "sign"}, also=("popular", "edit"), keywords="signature esign")
def sign(ctx: Ctx):
    return _editor_run(ctx, "signed")


# --------------------------------------------------------------------------
# Forms
# --------------------------------------------------------------------------
def read_fields(path: Path) -> list[dict]:
    r = reader(path)
    fields = r.get_fields() or {}
    out = []
    for name, f in fields.items():
        ft = f.get("/FT")
        if ft is None:
            continue
        flags = int(f.get("/Ff", 0) or 0)
        kind = {"/Tx": "text", "/Btn": "checkbox", "/Ch": "choice", "/Sig": "signature"}.get(ft, "text")
        if kind == "checkbox" and flags & (1 << 15):
            kind = "radio"
        if kind == "checkbox" and flags & (1 << 16):
            continue  # push button
        val = f.get("/V")
        states = [str(s) for s in (f.get("/_States_") or []) if str(s) != "/Off"]
        opts = []
        for o in f.get("/Opt") or []:
            opts.append(str(o[1] if isinstance(o, list) else o))
        out.append({"name": name, "type": kind, "value": str(val) if val is not None else "",
                    "multiline": bool(flags & (1 << 12)), "options": opts, "states": states,
                    "label": str(f.get("/TU", "")) or name})
    return out


@tool("fill", "Fill out PDF", "edit", "forms", "Type into the form fields of a PDF form and save it.",
      ui="fill", keywords="form fields fillable")
def fill(ctx: Ctx):
    values = ctx.opts.get("values") or {}
    r = reader(ctx.first.path)
    if not r.get_fields():
        raise ToolError("This PDF has no form fields. Use Edit PDF to type on it, or Make PDF fillable to add fields.")
    w = PdfWriter(clone_from=r)
    fields = {f["name"]: f for f in read_fields(ctx.first.path)}
    clean = {}
    for k, v in values.items():
        f = fields.get(k)
        if not f:
            continue
        if f["type"] == "checkbox":
            clean[k] = (f["states"][0] if f["states"] else "/Yes") if v in (True, "true", "on", 1) else "/Off"
        elif f["type"] == "radio":
            clean[k] = v if str(v).startswith("/") else f"/{v}"
        else:
            clean[k] = str(v)
    for page in w.pages:
        if "/Annots" in page:
            w.update_page_form_field_values(page, clean, auto_regenerate=False)
    w.set_need_appearances_writer(True)
    out = save(w, ctx.out("filled.pdf"), compress=False)
    if ctx.flag("flatten"):
        pdf = pikepdf.open(out)
        try:
            pdf.generate_appearance_streams()
        except Exception:
            pass
        pdf.flatten_annotations(mode="all")
        if "/AcroForm" in pdf.Root:
            del pdf.Root["/AcroForm"]
        out2 = ctx.out("flat.pdf")
        pdf.save(out2)
        out = out2
    return Result(out, f"{ctx.first.stem}-filled.pdf")


def map_display(rotate: int, box, fx: float, fy: float) -> tuple[float, float]:
    """Display fractions (top-left origin, after /Rotate) -> PDF user space."""
    x0, y0, x1, y1 = box
    W, H = x1 - x0, y1 - y0
    r = rotate % 360
    if r == 90:
        return x0 + fy * W, y0 + fx * H
    if r == 180:
        return x1 - fx * W, y0 + fy * H
    if r == 270:
        return x1 - fy * W, y1 - fx * H
    return x0 + fx * W, y1 - fy * H


def _ap_stream(pdf, w, h, content: bytes, resources=None):
    d = pikepdf.Dictionary(Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Form, BBox=[0, 0, w, h])
    if resources is not None:
        d.Resources = resources
    s = pdf.make_stream(content)
    for k, v in d.items():
        s[k] = v
    return s


def add_form_fields(pdf: pikepdf.Pdf, fields: list[dict]):
    if "/AcroForm" not in pdf.Root:
        pdf.Root.AcroForm = pdf.make_indirect(pikepdf.Dictionary(Fields=pikepdf.Array()))
    acro = pdf.Root.AcroForm
    if "/Fields" not in acro:
        acro.Fields = pikepdf.Array()
    helv = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica,
                                                Encoding=pikepdf.Name.WinAnsiEncoding))
    zadb = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.ZapfDingbats))
    acro.DR = pikepdf.Dictionary(Font=pikepdf.Dictionary(Helv=helv, ZaDb=zadb))
    acro.DA = pikepdf.String("/Helv 0 Tf 0 g")
    acro.NeedAppearances = True
    used = {str(f.get("/T", "")) for f in acro.Fields}
    for i, f in enumerate(fields):
        page = pdf.pages[int(f.get("page", 0))]
        rot = int(page.obj.get("/Rotate", 0))
        box = [float(v) for v in page.cropbox]
        fx, fy, fw, fh = (float(f[k]) for k in ("x", "y", "w", "h"))
        ax, ay = map_display(rot, box, fx, fy)
        bx, by = map_display(rot, box, fx + fw, fy + fh)
        rect = [min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)]
        rw, rh = rect[2] - rect[0], rect[3] - rect[1]
        name = str(f.get("name") or f"field{i + 1}").strip().replace(".", "_")
        base, k = name, 2
        while name in used:
            name = f"{base}_{k}"
            k += 1
        used.add(name)
        kind = f.get("ftype", "text")
        d = pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget, T=pikepdf.String(name),
                               Rect=rect, F=4, P=page.obj,
                               MK=pikepdf.Dictionary(BC=[0.55, 0.55, 0.6], BG=[0.95, 0.96, 1.0]))
        if f.get("label"):
            d.TU = pikepdf.String(str(f["label"]))
        if rot:
            d.MK.R = rot
        fs = float(f.get("size", 0) or 0)
        helv_res = pikepdf.Dictionary(Font=pikepdf.Dictionary(Helv=helv))
        box_ops = (f"q 0.95 0.96 1 rg 0 0 {rw:.2f} {rh:.2f} re f Q "
                   f"q 0.55 0.55 0.6 RG 0.8 w 0.4 0.4 {rw - 0.8:.2f} {rh - 0.8:.2f} re S Q ")
        if kind in ("text", "multiline", "date", "number", "email", "dropdown"):
            # background + border, with an empty /Tx block that viewers (and qpdf) fill with the value
            d.AP = pikepdf.Dictionary(N=_ap_stream(pdf, rw, rh, (box_ops + "/Tx BMC EMC").encode(), helv_res))
        elif kind == "signature":
            d.AP = pikepdf.Dictionary(N=_ap_stream(pdf, rw, rh, box_ops.encode()))
        if kind in ("text", "multiline", "date", "number", "email"):
            d.FT = pikepdf.Name.Tx
            d.DA = pikepdf.String(f"/Helv {fs:g} Tf 0 g")
            if kind == "multiline":
                d.Ff = 4096
            if f.get("value"):
                d.V = pikepdf.String(str(f["value"]))
        elif kind == "checkbox":
            d.FT = pikepdf.Name.Btn
            d.V = pikepdf.Name.Off
            d.AS = pikepdf.Name.Off
            d.DA = pikepdf.String("/ZaDb 0 Tf 0 g")
            d.MK.CA = pikepdf.String("4")
            s = min(rw, rh) * 0.8
            res = pikepdf.Dictionary(Font=pikepdf.Dictionary(ZaDb=zadb))
            on = _ap_stream(pdf, rw, rh, f"q 0.95 0.96 1 rg 0 0 {rw} {rh} re f Q q 0.55 0.55 0.6 RG 1 w 0.5 0.5 {rw - 1} {rh - 1} re S Q BT /ZaDb {s:.2f} Tf 0 g {(rw - s * 0.8) / 2:.2f} {(rh - s * 0.7) / 2:.2f} Td (4) Tj ET".encode(), res)
            off = _ap_stream(pdf, rw, rh, f"q 0.95 0.96 1 rg 0 0 {rw} {rh} re f Q q 0.55 0.55 0.6 RG 1 w 0.5 0.5 {rw - 1} {rh - 1} re S Q".encode())
            d.AP = pikepdf.Dictionary(N=pikepdf.Dictionary(Yes=on, Off=off))
        elif kind == "dropdown":
            d.FT = pikepdf.Name.Ch
            d.Ff = 131072
            opts = [str(o) for o in (f.get("options") or []) if str(o).strip()] or ["Option 1", "Option 2"]
            d.Opt = pikepdf.Array([pikepdf.String(o) for o in opts])
            d.DA = pikepdf.String(f"/Helv {fs:g} Tf 0 g")
        elif kind == "signature":
            d.FT = pikepdf.Name.Sig
        annot = pdf.make_indirect(d)
        if "/Annots" not in page.obj:
            page.obj.Annots = pikepdf.Array()
        page.obj.Annots.append(annot)
        acro.Fields.append(annot)
    try:
        pdf.generate_appearance_streams()
    except Exception:
        pass


@tool("make_fillable", "Make PDF fillable", "edit", "forms",
      "Draw boxes on a PDF to turn it into a form people can type into.",
      ui="editor", preset={"mode": "fields"}, keywords="form fields interactive")
def make_fillable(ctx: Ctx):
    fields = [i for i in (ctx.opts.get("items") or []) if i.get("type") == "field"]
    if not fields:
        raise ToolError("Draw at least one field on the page.")
    from .optimize import open_pike

    pdf = open_pike(ctx.first.path)
    add_form_fields(pdf, fields)
    out = ctx.out("form.pdf")
    pdf.save(out)
    return Result(out, f"{ctx.first.stem}-fillable.pdf")


# --------------------------------------------------------------------------
# Page numbers, watermark, crop, overlay
# --------------------------------------------------------------------------
POSITIONS = [["bottom-center", "Bottom centre"], ["bottom-right", "Bottom right"], ["bottom-left", "Bottom left"],
             ["top-center", "Top centre"], ["top-right", "Top right"], ["top-left", "Top left"]]


@tool("page_numbers", "Add page numbers", "edit", "list-numbers", "Number the pages of a PDF.",
      options=[opt("position", "Position", "select", "bottom-center", choices=POSITIONS),
               opt("format", "Style", "select", "{n}", choices=[["{n}", "1"], ["Page {n}", "Page 1"],
                                                                 ["Page {n} of {total}", "Page 1 of 10"],
                                                                 ["{n} / {total}", "1 / 10"], ["- {n} -", "- 1 -"]]),
               opt("start", "First number", "number", 1),
               opt("skip_first", "Don't number the first page", "checkbox", False),
               opt("size", "Font size", "number", 11, min=6, max=48),
               opt("margin", "Distance from edge (mm)", "number", 10, min=2, max=50),
               opt("color", "Colour", "color", "#333333")])
def page_numbers(ctx: Ctx):
    r = reader(ctx.first.path)
    w = PdfWriter(clone_from=r)
    fonts = register_fonts()
    total = len(w.pages)
    pos = ctx.get("position", "bottom-center")
    size = ctx.num("size", 11)
    m = ctx.num("margin", 10) * 72 / 25.4
    fmt = ctx.get("format", "{n}")
    start = int(ctx.num("start", 1))
    color = hex_to_rgb(ctx.get("color", "#333333"))
    skip = ctx.flag("skip_first")
    for i, page in enumerate(w.pages):
        if skip and i == 0:
            continue
        n = start + i - (1 if skip else 0)
        text = fmt.format(n=n, total=total - (1 if skip else 0) + start - 1)
        normalize_rotation(page)
        x0, y0, pw, ph = page_box(page)

        def draw(c, text=text, x0=x0, y0=y0, pw=pw, ph=ph):
            c.setFont(fonts["sans"], size)
            c.setFillColorRGB(*color)
            y = y0 + m if pos.startswith("bottom") else y0 + ph - m - size
            if pos.endswith("center"):
                c.drawCentredString(x0 + pw / 2, y, text)
            elif pos.endswith("right"):
                c.drawRightString(x0 + pw - m, y, text)
            else:
                c.drawString(x0 + m, y, text)
        page.merge_page(overlay_page(pw, ph, draw))
    return Result(save(w, ctx.out("numbered.pdf")), f"{ctx.first.stem}-numbered.pdf")


@tool("watermark", "Add watermark", "edit", "droplet", "Stamp text like CONFIDENTIAL or a logo on every page.",
      options=[opt("kind", "Watermark", "select", "text", choices=[["text", "Text"], ["image", "Image / logo"]]),
               opt("text", "Text", "text", "CONFIDENTIAL", show_if={"kind": "text"}),
               opt("image", "Image", "file", None, accept="image", show_if={"kind": "image"}),
               opt("layout", "Layout", "select", "diagonal", choices=[["diagonal", "Diagonal, centre"],
                                                                      ["center", "Straight, centre"],
                                                                      ["tile", "Repeat across page"]]),
               opt("size", "Size (% of page width)", "number", 60, min=5, max=100),
               opt("opacity", "Opacity (%)", "number", 20, min=3, max=100),
               opt("color", "Colour", "color", "#d32f2f", show_if={"kind": "text"}),
               opt("under", "Put it behind the content", "checkbox", False),
               opt("ranges", "Pages (empty = all)", "pages", "")])
def watermark(ctx: Ctx):
    from reportlab.lib.utils import ImageReader

    r = reader(ctx.first.path)
    w = PdfWriter(clone_from=r)
    fonts = register_fonts()
    pages = set(parse_ranges(ctx.get("ranges"), len(w.pages)))
    kind = ctx.get("kind", "text")
    text = str(ctx.get("text", "CONFIDENTIAL"))
    img = None
    if kind == "image":
        f = ctx.opts.get("image")
        if not f:
            raise ToolError("Choose an image for the watermark.")
        img = core.open_image(f.path).convert("RGBA")
    elif needs_complex_shaping(text):
        img, _, _ = _text_image(text, 60, ctx.get("color", "#d32f2f"), True)
        kind = "image"
    alpha = ctx.num("opacity", 20) / 100
    frac = ctx.num("size", 60) / 100
    layout = ctx.get("layout", "diagonal")
    color = hex_to_rgb(ctx.get("color", "#d32f2f"))
    for i, page in enumerate(w.pages):
        if i not in pages:
            continue
        normalize_rotation(page)
        x0, y0, pw, ph = page_box(page)

        def stamp(c, cx, cy, target_w):
            c.saveState()
            c.translate(cx, cy)
            if layout == "diagonal" or layout == "tile":
                c.rotate(math.degrees(math.atan2(ph, pw)) if layout == "diagonal" else 30)
            c.setFillAlpha(alpha)
            if kind == "image":
                iw, ih = img.size
                hh = target_w * ih / iw
                c.drawImage(ImageReader(img), -target_w / 2, -hh / 2, target_w, hh, mask="auto")
            else:
                fs = 10
                tw = c.stringWidth(text, fonts["sans-bold"], fs)
                fs = fs * target_w / max(tw, 1)
                c.setFont(fonts["sans-bold"], fs)
                c.setFillColorRGB(*color)
                c.drawCentredString(0, -fs * 0.35, text)
            c.restoreState()

        def draw(c, x0=x0, y0=y0, pw=pw, ph=ph):
            if layout == "tile":
                tw = pw * frac / 2.2
                for yy in range(4):
                    for xx in range(3):
                        stamp(c, x0 + pw * (xx + 0.5) / 3, y0 + ph * (yy + 0.5) / 4, tw)
            else:
                diag = math.hypot(pw, ph) if layout == "diagonal" else pw
                stamp(c, x0 + pw / 2, y0 + ph / 2, diag * frac)
        page.merge_page(overlay_page(pw, ph, draw), over=not ctx.flag("under"))
    return Result(save(w, ctx.out("wm.pdf")), f"{ctx.first.stem}-watermarked.pdf")


@tool("crop", "Crop PDF", "edit", "crop", "Trim the margins of PDF pages, by hand or automatically.",
      options=[opt("mode", "Crop", "select", "auto", choices=[["auto", "Remove white margins automatically"],
                                                              ["manual", "Set margins myself"]]),
               opt("top", "Top (mm)", "number", 10, show_if={"mode": "manual"}),
               opt("bottom", "Bottom (mm)", "number", 10, show_if={"mode": "manual"}),
               opt("left", "Left (mm)", "number", 10, show_if={"mode": "manual"}),
               opt("right", "Right (mm)", "number", 10, show_if={"mode": "manual"}),
               opt("padding", "Keep a small border (mm)", "number", 3, show_if={"mode": "auto"}),
               opt("same", "Same crop for all pages", "checkbox", True, show_if={"mode": "auto"})])
def crop(ctx: Ctx):
    import numpy as np

    src = ctx.first.path
    r = reader(src)
    w = PdfWriter(clone_from=r)
    mm = 72 / 25.4
    boxes = []
    if ctx.get("mode", "auto") == "auto":
        pad = ctx.num("padding", 3) * mm
        for i, img in core.render_pages(src, dpi=50, gray=True):
            a = np.array(img.convert("L"))
            ys, xs = np.where(a < 235)
            H, W = a.shape
            if len(xs) == 0:
                boxes.append((0, 0, 1, 1))
            else:
                boxes.append((xs.min() / W, ys.min() / H, (xs.max() + 1) / W, (ys.max() + 1) / H))
        if ctx.flag("same", True):
            u = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
            boxes = [u] * len(boxes)
        for page, (fx0, fy0, fx1, fy1) in zip(w.pages, boxes):
            normalize_rotation(page)
            x0, y0, pw, ph = page_box(page)
            nb = RectangleObject([max(x0, x0 + fx0 * pw - pad), max(y0, y0 + ph - fy1 * ph - pad),
                                  min(x0 + pw, x0 + fx1 * pw + pad), min(y0 + ph, y0 + ph - fy0 * ph + pad)])
            page.cropbox = nb
            page.mediabox = nb
    else:
        t, b, l, rr = (ctx.num(k, 10) * mm for k in ("top", "bottom", "left", "right"))
        for page in w.pages:
            normalize_rotation(page)
            x0, y0, pw, ph = page_box(page)
            if l + rr >= pw or t + b >= ph:
                raise ToolError("Those margins are bigger than the page.")
            nb = RectangleObject([x0 + l, y0 + b, x0 + pw - rr, y0 + ph - t])
            page.cropbox = nb
            page.mediabox = nb
    return Result(save(w, ctx.out("crop.pdf")), f"{ctx.first.stem}-cropped.pdf")


@tool("overlay", "Overlay PDF", "edit", "stack-push",
      "Lay a second PDF (like a letterhead or stamp) over or under every page.",
      options=[opt("overlay", "Letterhead / overlay PDF", "file", None, accept="pdf", required=True),
               opt("under", "Put it behind the content (letterhead)", "checkbox", True),
               opt("repeat", "Which overlay page", "select", "first",
                   choices=[["first", "Use its first page on every page"], ["match", "Page by page"]])])
def overlay(ctx: Ctx):
    f = ctx.opts.get("overlay")
    if not f:
        raise ToolError("Choose the overlay PDF.")
    r = reader(ctx.first.path)
    o = reader(f.path)
    w = PdfWriter(clone_from=r)
    for i, page in enumerate(w.pages):
        if ctx.get("repeat") == "match" and i >= len(o.pages):
            continue
        op = o.pages[i if ctx.get("repeat") == "match" else 0]
        normalize_rotation(page)
        x0, y0, pw, ph = page_box(page)
        normalize_rotation(op)
        ox, oy, ow, oh = page_box(op)
        s = min(pw / ow, ph / oh)
        t = Transformation().translate(-ox, -oy).scale(s, s).translate(x0 + (pw - ow * s) / 2, y0 + (ph - oh * s) / 2)
        page.merge_transformed_page(op, t, over=not ctx.flag("under", True))
    return Result(save(w, ctx.out("overlay.pdf")), f"{ctx.first.stem}-overlay.pdf")
