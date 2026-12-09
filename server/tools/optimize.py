"""Optimize and repair: compress, grayscale, invert, linearize, OCR, repair, rasterize, flatten, PDF/A."""
from __future__ import annotations

import io
import shutil
from pathlib import Path

import pikepdf
from PIL import Image
from pypdf import PdfReader, PdfWriter, Transformation

from .. import core
from ..core import GS, TESSERACT, ToolError, render_pages, run
from ..pdfops import normalize_rotation, page_box, reader, save
from ..registry import Ctx, Result, opt, tool


def open_pike(path: Path, password: str = "") -> pikepdf.Pdf:
    try:
        return pikepdf.open(path, password=password)
    except pikepdf.PasswordError:
        raise ToolError("This PDF is password-protected. Unlock it first with the Unlock PDF tool.")
    except pikepdf.PdfError as e:
        raise ToolError(f"This PDF is damaged ({str(e)[:120]}). Try the Repair PDF tool.")


def _save_pike(pdf: pikepdf.Pdf, out: Path, **kw) -> Path:
    pdf.remove_unreferenced_resources()
    pdf.save(out, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate, **kw)
    return out


# --------------------------------------------------------------------------
# Compress
# --------------------------------------------------------------------------
LEVELS = {  # max image side in px, jpeg quality, ghostscript preset
    "low": (2400, 82, "/printer"),
    "medium": (1600, 70, "/ebook"),
    "high": (1100, 55, "/screen"),
}


def recompress_images(pdf: pikepdf.Pdf, max_side: int, quality: int, gray: bool = False) -> int:
    from pikepdf import PdfImage

    done, saved = set(), 0
    for page in pdf.pages:
        for _, raw in page.images.items():
            if raw.objgen in done:
                continue
            done.add(raw.objgen)
            try:
                if raw.get("/ImageMask", False) or raw.get("/BitsPerComponent", 8) < 8:
                    continue
                if "/Decode" in raw or "/Mask" in raw:
                    continue
                pimg = PdfImage(raw)
                img = pimg.as_pil_image()
                if img.mode not in ("RGB", "L", "CMYK"):
                    img = img.convert("RGB")
                if img.mode == "CMYK":
                    img = img.convert("RGB")
                if gray and img.mode != "L":
                    img = img.convert("L")
                w, h = img.size
                scale = min(1.0, max_side / max(w, h))
                if scale < 1:
                    img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
                buf = io.BytesIO()
                img.save(buf, "JPEG", quality=quality, optimize=True)
                data = buf.getvalue()
                old = len(raw.read_raw_bytes())
                if len(data) >= old * 0.95 and scale == 1 and not gray:
                    continue
                raw.write(data, filter=pikepdf.Name.DCTDecode)
                raw.Width, raw.Height = img.size
                raw.ColorSpace = pikepdf.Name.DeviceGray if img.mode == "L" else pikepdf.Name.DeviceRGB
                raw.BitsPerComponent = 8
                for k in ("/DecodeParms", "/SMaskInData"):
                    if k in raw:
                        del raw[k]
                saved += max(0, old - len(data))
            except Exception:
                continue
    return saved


def gs_pdfwrite(src: Path, out: Path, *args: str):
    core.need(GS, "Ghostscript")
    run([GS, "-dBATCH", "-dNOPAUSE", "-dSAFER", "-dQUIET", "-sDEVICE=pdfwrite",
         "-dCompatibilityLevel=1.6", *args, f"-sOutputFile={out}", str(src)], timeout=900)
    return out


@tool("compress", "Compress PDF", "optimize", "arrows-minimize",
      "Make a PDF smaller so it's easier to email or upload.", also=("popular",),
      options=[opt("level", "Compression", "select", "medium", choices=[
          ["low", "Light: best quality"], ["medium", "Recommended"], ["high", "Strong: smallest file"]]),
               opt("gray", "Also convert to black and white", "checkbox", False)],
      keywords="reduce size smaller shrink")
def compress(ctx: Ctx):
    src = ctx.first.path
    level = ctx.get("level", "medium")
    max_side, q, preset = LEVELS.get(level, LEVELS["medium"])
    candidates = []
    pdf = open_pike(src)
    recompress_images(pdf, max_side, q, gray=ctx.flag("gray"))
    a = _save_pike(pdf, ctx.out("a.pdf"))
    candidates.append(a)
    if GS:
        args = [f"-dPDFSETTINGS={preset}", "-dDetectDuplicateImages=true", "-dCompressFonts=true"]
        if ctx.flag("gray"):
            args += ["-sColorConversionStrategy=Gray", "-dProcessColorModel=/DeviceGray"]
        try:
            candidates.append(gs_pdfwrite(src, ctx.out("b.pdf"), *args))
        except ToolError:
            pass
    best = min(candidates, key=lambda p: p.stat().st_size)
    before, after = src.stat().st_size, best.stat().st_size
    if after >= before:
        best, after = src, before
    pct = round(100 * (1 - after / before)) if before else 0
    return Result(best, f"{ctx.first.stem}-compressed.pdf",
                  report={"type": "stats", "before": before, "after": after, "saved_percent": pct,
                          "message": "This PDF was already well compressed." if pct <= 1 else None})


@tool("compress_kb", "Compress to exact size", "india", "ruler-measure",
      "Squeeze a PDF under a size limit like 100 KB or 200 KB for government and exam forms.",
      also=("optimize",), options=[
          opt("target_kb", "Maximum size (KB)", "number", 200, min=10),
          opt("allow_gray", "Allow black and white if needed", "checkbox", True)],
      keywords="ssc upsc form kb limit size")
def compress_kb(ctx: Ctx):
    src = ctx.first.path
    target = ctx.num("target_kb", 200) * 1024
    if src.stat().st_size <= target:
        return Result(src, f"{ctx.first.stem}.pdf", report={"type": "stats", "before": src.stat().st_size,
                      "after": src.stat().st_size, "message": "Already under the limit."})
    best = src
    attempts = [(2000, 75, False), (1600, 65, False), (1300, 55, False), (1000, 45, False),
                (800, 40, False), (1000, 45, True), (800, 35, True), (650, 30, True), (500, 25, True)]
    for i, (side, q, gray) in enumerate(attempts):
        if gray and not ctx.flag("allow_gray", True):
            continue
        pdf = open_pike(src)
        recompress_images(pdf, side, q, gray=gray)
        out = _save_pike(pdf, ctx.out(f"try{i}.pdf"))
        if out.stat().st_size < best.stat().st_size:
            best = out
        if best.stat().st_size <= target:
            break
    # Last resort: rasterize pages
    if best.stat().st_size > target:
        for dpi, q in ((110, 50), (90, 40), (72, 30)):
            out = ctx.out(f"r{dpi}.pdf")
            rasterize_to(src, out, dpi, q, gray=ctx.flag("allow_gray", True))
            if out.stat().st_size < best.stat().st_size:
                best = out
            if best.stat().st_size <= target:
                break
    ok = best.stat().st_size <= target
    return Result(best, f"{ctx.first.stem}-{int(best.stat().st_size / 1024)}kb.pdf", report={
        "type": "stats", "before": src.stat().st_size, "after": best.stat().st_size,
        "message": None if ok else "I couldn't get it under the limit without making it unreadable. "
                                   "This is the smallest readable version."})


# --------------------------------------------------------------------------
# Grayscale (vector-preserving)
# --------------------------------------------------------------------------
def _gray(vals):
    if len(vals) == 3:
        r, g, b = vals
        return 0.299 * r + 0.587 * g + 0.114 * b
    if len(vals) == 4:
        c, m, y, k = vals
        return max(0.0, 1 - min(1.0, 0.299 * c + 0.587 * m + 0.114 * y + k))
    return vals[0] if vals else 0


def _cs_components(cs, resources) -> int:
    try:
        if isinstance(cs, pikepdf.Name):
            name = str(cs)
            if name in ("/DeviceRGB", "/CalRGB"):
                return 3
            if name == "/DeviceCMYK":
                return 4
            if name in ("/DeviceGray", "/CalGray"):
                return 1
            csd = resources.get("/ColorSpace", {}).get(name) if resources is not None else None
            if csd is not None:
                return _cs_components(csd, None)
            return 0
        if isinstance(cs, pikepdf.Array) and len(cs) >= 2 and str(cs[0]) == "/ICCBased":
            return int(cs[1].get("/N", 3))
        if isinstance(cs, pikepdf.Array) and str(cs[0]) in ("/CalRGB",):
            return 3
    except Exception:
        return 0
    return 0


def _gray_stream(ops, resources):
    out = []
    fill_n = stroke_n = 1
    for operands, op in ops:
        o = str(op)
        nums = [float(x) for x in operands if isinstance(x, (int, float, pikepdf.Object)) and _isnum(x)]
        if o in ("rg", "RG", "k", "K") and len(nums) == len(operands):
            g = _gray(nums)
            out.append(([g], pikepdf.Operator("g" if o in ("rg", "k") else "G")))
        elif o in ("cs", "CS"):
            n = _cs_components(operands[0], resources)
            if o == "cs":
                fill_n = n
            else:
                stroke_n = n
            if n in (3, 4):
                out.append(([pikepdf.Name.DeviceGray], op))
            else:
                out.append((operands, op))
        elif o in ("sc", "scn", "SC", "SCN"):
            n = fill_n if o in ("sc", "scn") else stroke_n
            if n in (3, 4) and len(nums) == len(operands) == n:
                out.append(([_gray(nums)], op))
            else:
                out.append((operands, op))
        else:
            out.append((operands, op))
    return out


def _isnum(x):
    try:
        float(x)
        return True
    except Exception:
        return False


def own_resources(page: pikepdf.Page) -> pikepdf.Dictionary:
    """Return the page's /Resources, copying inherited resources onto the page if needed."""
    obj = page.obj
    if "/Resources" not in obj:
        node, res = obj, None
        while "/Parent" in node:
            node = node.Parent
            if "/Resources" in node:
                res = node.Resources
                break
        obj.Resources = res if res is not None else pikepdf.Dictionary()
    return obj.Resources


def _gray_container(pdf, obj, seen, is_page=False):
    key = obj.objgen
    if key in seen and key != (0, 0):
        return
    seen.add(key)
    res = obj.get("/Resources", None)
    ops = pikepdf.parse_content_stream(obj)
    new = _gray_stream(ops, res)
    data = pikepdf.unparse_content_stream(new)
    if is_page:
        obj.Contents = pdf.make_stream(data)
    else:
        obj.write(data)
    if res is not None:
        xobjs = res.get("/XObject", None)
        if xobjs is not None:
            for k in list(xobjs.keys()):
                xo = xobjs[k]
                if xo.get("/Subtype") == "/Form":
                    _gray_container(pdf, xo, seen)


@tool("grayscale", "PDF to grayscale", "optimize", "contrast",
      "Turn colours into shades of grey, for cheaper printing.")
def grayscale(ctx: Ctx):
    src = ctx.first.path
    out = ctx.out("gray.pdf")
    if GS:
        try:
            gs_pdfwrite(src, out, "-sColorConversionStrategy=Gray", "-dProcessColorModel=/DeviceGray")
            return Result(out, f"{ctx.first.stem}-grayscale.pdf")
        except ToolError:
            pass
    try:
        pdf = open_pike(src)
        seen = set()
        for page in pdf.pages:
            own_resources(page)
            _gray_container(pdf, page.obj, seen, is_page=True)
        recompress_images(pdf, 100000, 88, gray=True)
        _save_pike(pdf, out)
    except ToolError:
        raise
    except Exception:
        rasterize_to(src, out, 150, 80, gray=True)
    return Result(out, f"{ctx.first.stem}-grayscale.pdf")


@tool("invert", "Invert PDF colors", "optimize", "color-swatch",
      "Swap light and dark, like a dark mode for your PDF.")
def invert(ctx: Ctx):
    pdf = open_pike(ctx.first.path)
    gs_dict = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.ExtGState, BM=pikepdf.Name.Difference))
    for page in pdf.pages:
        box = page.cropbox if "/CropBox" in page.obj else page.mediabox
        x0, y0, x1, y1 = [float(v) for v in box]
        res = own_resources(page)
        if "/ExtGState" not in res:
            res.ExtGState = pikepdf.Dictionary()
        res.ExtGState["/KInv"] = gs_dict
        rect = f"{x0 - 5} {y0 - 5} {x1 - x0 + 10} {y1 - y0 + 10} re f"
        page.contents_add(pdf.make_stream(f"q 1 1 1 rg {rect} Q".encode()), prepend=True)  # opaque white paper
        page.contents_add(pdf.make_stream(f"q /KInv gs 1 1 1 rg {rect} Q".encode()), prepend=False)
    return Result(_save_pike(pdf, ctx.out("inv.pdf")), f"{ctx.first.stem}-inverted.pdf")


@tool("web_optimize", "Web optimize PDF", "optimize", "world-upload",
      "Linearize a PDF so it opens page by page while still downloading.", keywords="linearize fast web view")
def web_optimize(ctx: Ctx):
    pdf = open_pike(ctx.first.path)
    out = ctx.out("web.pdf")
    pdf.remove_unreferenced_resources()
    pdf.save(out, linearize=True, compress_streams=True)
    return Result(out, f"{ctx.first.stem}-web.pdf")


# --------------------------------------------------------------------------
# OCR
# --------------------------------------------------------------------------
@tool("ocr", "PDF OCR", "optimize", "text-scan-2",
      "Make scanned PDFs searchable and copyable. Supports Hindi and many other languages.",
      also=("india",), accept="pdf,image", multiple=True,
      options=[opt("lang", "Language of the text", "select", "eng", choices="ocr_languages", multi=True),
               opt("skip_text", "Skip pages that already have text", "checkbox", True)],
      keywords="scan searchable text recognition hindi")
def ocr(ctx: Ctx):
    import pytesseract

    core.need(TESSERACT, "Tesseract OCR")
    from ..pdfops import to_pdf
    from pypdf import PdfWriter as W

    lang = ctx.get("lang", "eng")
    if isinstance(lang, list):
        lang = "+".join(lang)
    available = set(core.ocr_languages())
    for l in lang.split("+"):
        if l not in available:
            raise ToolError(f"The OCR language '{l}' isn't installed on this server.")
    merged = W()
    for f in ctx.files:
        src = to_pdf(f.path, ctx.work, f.name)
        r = reader(src)
        dpi = 300
        for i, page in enumerate(r.pages):
            existing = (page.extract_text() or "").strip()
            if ctx.flag("skip_text", True) and len(existing) > 25:
                merged.add_page(page)
                continue
            normalize_rotation(page)
            img = next(render_pages(src, [i], dpi=dpi))[1]
            pdf_bytes = pytesseract.image_to_pdf_or_hocr(img, extension="pdf", lang=lang,
                                                         config="-c textonly_pdf=1")
            layer = PdfReader(io.BytesIO(pdf_bytes)).pages[0]
            bx, by, bw, bh = page_box(page)
            lw, lh = float(layer.mediabox.width), float(layer.mediabox.height)
            t = Transformation().scale(bw / lw, bh / lh).translate(bx, by)
            page.merge_transformed_page(layer, t, over=True)
            merged.add_page(page)
    name = ctx.first.stem + ("-ocr.pdf" if len(ctx.files) == 1 else "-ocr-combined.pdf")
    return Result(save(merged, ctx.out("ocr.pdf")), name)


# --------------------------------------------------------------------------
@tool("repair", "Repair PDF", "optimize", "first-aid-kit",
      "Try to fix a damaged PDF that won't open.", keywords="fix broken corrupt")
def repair(ctx: Ctx):
    src = ctx.first.path
    out = ctx.out("repaired.pdf")
    errors = []
    try:
        with pikepdf.open(src, attempt_recovery=True) as pdf:
            pdf.save(out)
        return Result(out, f"{ctx.first.stem}-repaired.pdf", report={"type": "message",
                      "message": "The PDF structure was rebuilt."})
    except pikepdf.PasswordError:
        raise ToolError("This PDF is password-protected. Unlock it first.")
    except Exception as e:
        errors.append(str(e))
    if GS:
        try:
            gs_pdfwrite(src, out)
            return Result(out, f"{ctx.first.stem}-repaired.pdf")
        except ToolError as e:
            errors.append(str(e))
    try:
        r = PdfReader(str(src), strict=False)
        w = PdfWriter()
        for p in r.pages:
            try:
                w.add_page(p)
            except Exception:
                continue
        if w.pages:
            return Result(save(w, out), f"{ctx.first.stem}-repaired.pdf",
                          report={"type": "message", "message": "Some pages may have been lost."})
    except Exception as e:
        errors.append(str(e))
    raise ToolError("Sorry, this file is too damaged to repair.")


def rasterize_to(src: Path, out: Path, dpi: int = 150, quality: int = 85, gray: bool = False):
    import img2pdf

    tmp = out.parent / f"_r{dpi}"
    tmp.mkdir(exist_ok=True)
    paths = []
    for i, img in render_pages(src, dpi=dpi, gray=gray):
        p = tmp / f"{i:05d}.jpg"
        (img.convert("L") if gray else img.convert("RGB")).save(p, "JPEG", quality=quality, dpi=(dpi, dpi))
        paths.append(str(p))
    with open(out, "wb") as f:
        f.write(img2pdf.convert(paths))
    shutil.rmtree(tmp, ignore_errors=True)


@tool("rasterize", "Rasterize PDF", "optimize", "photo",
      "Turn every page into an image. Text can no longer be selected or edited.",
      options=[opt("dpi", "Resolution", "select", "150", choices=[["100", "100 DPI"], ["150", "150 DPI"],
                                                                     ["200", "200 DPI"], ["300", "300 DPI"]]),
               opt("gray", "Black and white", "checkbox", False)])
def rasterize(ctx: Ctx):
    out = ctx.out("raster.pdf")
    rasterize_to(ctx.first.path, out, int(ctx.get("dpi", 150)), 85, ctx.flag("gray"))
    return Result(out, f"{ctx.first.stem}-rasterized.pdf")


@tool("flatten", "Flatten PDF", "optimize", "stack-2",
      "Merge form fields, comments and stamps into the page so they can't be changed.",
      also=("security",))
def flatten(ctx: Ctx):
    pdf = open_pike(ctx.first.path)
    try:
        pdf.generate_appearance_streams()
    except Exception:
        pass
    pdf.flatten_annotations(mode="all")
    if "/AcroForm" in pdf.Root:
        del pdf.Root["/AcroForm"]
    return Result(_save_pike(pdf, ctx.out("flat.pdf")), f"{ctx.first.stem}-flattened.pdf")


# --------------------------------------------------------------------------
# PDF/A
# --------------------------------------------------------------------------
def to_pdfa(src: Path, out: Path, part: int = 2) -> Path:
    if GS:
        icc = next((p for p in (Path("/usr/share/color/icc/ghostscript/srgb.icc"),
                                Path("/usr/share/ghostscript/iccprofiles/srgb.icc"),
                                *Path("/usr/share").glob("ghostscript/*/iccprofiles/srgb.icc"))
                    if p.exists()), None)
        if icc:
            defs = out.parent / "PDFA_def.ps"
            defs.write_text(f"""%!
/ICCProfile ({icc}) def
[/_objdef {{icc_PDFA}} /type /stream /OBJ pdfmark
[{{icc_PDFA}} << /N 3 >> /PUT pdfmark
[{{icc_PDFA}} ICCProfile (r) file /PUT pdfmark
[/_objdef {{OutputIntent_PDFA}} /type /dict /OBJ pdfmark
[{{OutputIntent_PDFA}} << /Type /OutputIntent /S /GTS_PDFA1 /DestOutputProfile {{icc_PDFA}}
  /OutputConditionIdentifier (sRGB) >> /PUT pdfmark
[{{Catalog}} << /OutputIntents [ {{OutputIntent_PDFA}} ] >> /PUT pdfmark
""")
            try:
                run([GS, f"-dPDFA={part}", "-dBATCH", "-dNOPAUSE", "-dSAFER", "-dNOOUTERSAVE",
                     "--permit-file-read=" + str(icc), "-sColorConversionStrategy=RGB",
                     "-sDEVICE=pdfwrite", "-dPDFACompatibilityPolicy=1", f"-sOutputFile={out}",
                     str(defs), str(src)], timeout=900)
                return out
            except ToolError:
                pass
    # Fallback: LibreOffice re-exports the PDF as PDF/A (layout may shift slightly)
    filt = 'pdf:draw_pdf_Export:{"SelectPdfVersion":{"type":"long","value":"%d"}}' % part
    res = core.soffice(src, filt, out.parent / "_pdfa")
    res.replace(out)
    return out


@tool("pdfa", "PDF to PDF/A", "optimize", "archive",
      "Convert to PDF/A, the archive format many courts and government offices ask for.",
      also=("convert_from",), options=[opt("part", "PDF/A version", "select", "2", choices=[
          ["1", "PDF/A-1b"], ["2", "PDF/A-2b (recommended)"], ["3", "PDF/A-3b"]])],
      keywords="archive court")
def pdfa(ctx: Ctx):
    out = to_pdfa(ctx.first.path, ctx.out("pdfa.pdf"), int(ctx.get("part", 2)))
    return Result(out, f"{ctx.first.stem}-pdfa.pdf")
