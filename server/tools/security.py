"""Security and privacy: protect, unlock, redact, remove metadata, Aadhaar masking, password generator."""
from __future__ import annotations

import re

import pikepdf
from PIL import ImageDraw

from ..core import ToolError, render_pages
from ..pdfops import reader
from ..registry import Ctx, Result, opt, tool
from .optimize import _save_pike, open_pike


@tool("protect", "Protect PDF", "security", "lock",
      "Add a password so only people who know it can open the PDF.",
      options=[opt("password", "Password to open the PDF", "password", "", required=True),
               opt("owner", "Separate password for changing permissions (optional)", "password", ""),
               opt("allow_print", "Allow printing", "checkbox", True),
               opt("allow_copy", "Allow copying text", "checkbox", True),
               opt("allow_edit", "Allow editing", "checkbox", False)],
      keywords="encrypt password lock secure")
def protect(ctx: Ctx):
    pw = str(ctx.get("password", ""))
    if len(pw) < 1:
        raise ToolError("Enter a password.")
    pdf = open_pike(ctx.first.path)
    allow = pikepdf.Permissions(
        print_lowres=ctx.flag("allow_print", True), print_highres=ctx.flag("allow_print", True),
        extract=ctx.flag("allow_copy", True), accessibility=True,
        modify_other=ctx.flag("allow_edit"), modify_annotation=ctx.flag("allow_edit"),
        modify_form=ctx.flag("allow_edit"), modify_assembly=ctx.flag("allow_edit"))
    out = ctx.out("protected.pdf")
    pdf.save(out, encryption=pikepdf.Encryption(user=pw, owner=str(ctx.get("owner") or pw), R=6, allow=allow))
    return Result(out, f"{ctx.first.stem}-protected.pdf")


@tool("unlock", "Unlock PDF", "security", "lock-open",
      "Remove the password and restrictions from a PDF (you need to know the password).",
      options=[opt("password", "Current password (leave empty if it opens without one)", "password", "")],
      keywords="decrypt remove password")
def unlock(ctx: Ctx):
    try:
        pdf = pikepdf.open(ctx.first.path, password=str(ctx.get("password", "")))
    except pikepdf.PasswordError:
        raise ToolError("That password is wrong. Enter the password used to open this PDF.")
    out = ctx.out("unlocked.pdf")
    pdf.save(out)
    return Result(out, f"{ctx.first.stem}-unlocked.pdf")


def strip_metadata(pdf: pikepdf.Pdf):
    with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
        for k in list(meta.keys()):
            del meta[k]
    if "/Metadata" in pdf.Root:
        del pdf.Root["/Metadata"]
    for k in list(pdf.docinfo.keys()):
        del pdf.docinfo[k]
    for page in pdf.pages:
        for k in ("/PieceInfo", "/Metadata"):
            if k in page.obj:
                del page.obj[k]
    if "/PieceInfo" in pdf.Root:
        del pdf.Root["/PieceInfo"]


@tool("remove_metadata", "Remove PDF metadata", "security", "user-off",
      "Delete hidden details like author, software and dates.", keywords="privacy author")
def remove_metadata(ctx: Ctx):
    pdf = open_pike(ctx.first.path)
    strip_metadata(pdf)
    return Result(_save_pike(pdf, ctx.out("clean.pdf")), f"{ctx.first.stem}-clean.pdf")


def _word_boxes(path, terms: list[str], regexes: list[re.Pattern]):
    """Find text to redact. Returns {page: [(x0, top, x1, bottom, page_w, page_h)]}."""
    import pdfplumber

    hits: dict[int, list] = {}
    with pdfplumber.open(path) as pdf:
        for pno, page in enumerate(pdf.pages):
            boxes = []
            for t in terms:
                if t.strip():
                    for m in page.search(t, regex=False, case=False):
                        boxes.append((m["x0"], m["top"], m["x1"], m["bottom"]))
            for rx in regexes:
                for m in page.search(rx.pattern, regex=True, case=False):
                    boxes.append((m["x0"], m["top"], m["x1"], m["bottom"]))
            if boxes:
                hits[pno] = [(*b, float(page.width), float(page.height)) for b in boxes]
    return hits


OCR_FIX = str.maketrans({"A": "4", "O": "0", "o": "0", "D": "0", "I": "1", "l": "1", "|": "1", "S": "5",
                         "s": "5", "B": "8", "Z": "2", "z": "2", "G": "6", "b": "6", "q": "9", "g": "9"})


def _digits(tok: str) -> str:
    """Fix common OCR mix-ups in tokens that are mostly digits (e.g. 'A567' -> '4567')."""
    t = tok.strip(".,:;")
    if t and sum(ch.isdigit() for ch in t) >= len(t) - 1 and len(t) in (4, 12):
        return t.translate(OCR_FIX)
    return t


AADHAAR = re.compile(r"\b[2-9]\d{3}\s?\d{4}\s?\d{4}\b")
PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")


def burn_redactions(src, out, rects_by_page: dict[int, list], dpi=200, images: dict | None = None):
    """Rasterize only the affected pages and paint black boxes, so the hidden text is really gone.
    `images` can supply ready page images (e.g. straightened scans); rects are fractions of those images."""
    import img2pdf
    from pypdf import PdfReader, PdfWriter
    import io

    r = PdfReader(str(src))
    w = PdfWriter()
    images = images or {}
    affected = set(rects_by_page)
    todo = sorted(affected - set(images))
    rendered = dict(render_pages(src, todo, dpi=dpi)) if todo else {}
    rendered.update(images)
    for i, page in enumerate(r.pages):
        if i not in affected:
            w.add_page(page)
            continue
        img = rendered[i].convert("RGB")
        d = ImageDraw.Draw(img)
        W, H = img.size
        for fx0, fy0, fx1, fy1 in rects_by_page[i]:
            d.rectangle([fx0 * W - 2, fy0 * H - 2, fx1 * W + 2, fy1 * H + 2], fill="black")
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=90, dpi=(dpi, dpi))
        pw, ph = float(page.cropbox.width), float(page.cropbox.height)
        if page.get("/Rotate", 0) % 180:
            pw, ph = ph, pw
        layout = img2pdf.get_layout_fun((pw, ph), None, None, img2pdf.FitMode.exact)
        p = PdfReader(io.BytesIO(img2pdf.convert(buf.getvalue(), layout_fun=layout))).pages[0]
        w.add_page(p)
    w.metadata = None
    with open(out, "wb") as f:
        w.write(f)
    return out


@tool("redact", "Redact PDF", "security", "eraser",
      "Black out private information so it can't be read or copied.",
      ui="editor", preset={"mode": "redact"},
      options=[opt("terms", "Also black out these words (one per line)", "textarea", ""),
               opt("find_aadhaar", "Find Aadhaar numbers", "checkbox", False),
               opt("find_pan", "Find PAN numbers", "checkbox", False),
               opt("find_phone", "Find phone numbers and emails", "checkbox", False)],
      note="Pages with redactions are turned into images, so the hidden text is removed for real.",
      keywords="blackout censor hide privacy")
def redact(ctx: Ctx):
    src = ctx.first.path
    reader(src)  # password check
    rects: dict[int, list] = {}
    for it in ctx.opts.get("items") or []:
        if it.get("type") in ("rect", "redact"):
            p = int(it.get("page", 0))
            x, y, w, h = (float(it[k]) for k in ("x", "y", "w", "h"))
            rects.setdefault(p, []).append((x, y, x + w, y + h))
    terms = [t.strip() for t in str(ctx.get("terms", "")).splitlines() if t.strip()]
    regexes = []
    if ctx.flag("find_aadhaar"):
        regexes.append(AADHAAR)
    if ctx.flag("find_pan"):
        regexes.append(PAN)
    if ctx.flag("find_phone"):
        regexes += [re.compile(r"(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}"),
                    re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")]
    if terms or regexes:
        for p, boxes in _word_boxes(src, terms, regexes).items():
            for x0, top, x1, bottom, W, H in boxes:
                rects.setdefault(p, []).append((x0 / W, top / H, x1 / W, bottom / H))
    if not rects:
        raise ToolError("Draw boxes over the parts to hide, or type words to find.")
    out = burn_redactions(src, ctx.out("redacted.pdf"), rects)
    n = sum(len(v) for v in rects.values())
    return Result(out, f"{ctx.first.stem}-redacted.pdf",
                  report={"type": "message", "message": f"{n} area(s) blacked out on {len(rects)} page(s)."})


@tool("mask_aadhaar", "Mask Aadhaar number", "india", "id-badge-2",
      "Hide the first 8 digits of Aadhaar numbers so only the last 4 show, like UIDAI's masked Aadhaar.",
      accept="pdf,image", also=("security",),
      options=[opt("also_qr", "Also cover QR codes", "checkbox", True)],
      note="Works on digital PDFs and on scans (scans are read with OCR).",
      keywords="aadhar uidai privacy masked kyc")
def mask_aadhaar(ctx: Ctx):
    from ..pdfops import to_pdf
    import pytesseract
    import cv2
    import numpy as np

    src = to_pdf(ctx.first.path, ctx.work, ctx.first.name)
    rects: dict[int, list] = {}
    # 1) digital text
    import pdfplumber

    with pdfplumber.open(src) as pdf:
        for pno, page in enumerate(pdf.pages):
            W, H = float(page.width), float(page.height)
            for m in page.search(AADHAAR.pattern, regex=True):
                chars = [c for c in m["chars"] if c["text"].isdigit()]
                if len(chars) >= 12:
                    first8 = chars[:8]
                    x0 = min(c["x0"] for c in first8)
                    x1 = max(c["x1"] for c in first8)
                    rects.setdefault(pno, []).append((x0 / W, m["top"] / H, x1 / W, m["bottom"] / H))
    # 2) scans: straighten, then OCR the words
    from .create import deskew_angle
    from PIL import Image as PILImage

    found_qr = 0
    straightened = {}
    for pno, img in render_pages(src, dpi=250):
        if pno not in rects:
            ang = deskew_angle(img)
            if abs(ang) > 0.2:
                img = img.rotate(ang, expand=False, fillcolor="white", resample=PILImage.BICUBIC)
            W, H = img.size
            for psm in ("6", "11"):
                data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT, config=f"--psm {psm}")
                words = [(_digits(data["text"][i].strip()), data["left"][i], data["top"][i], data["width"][i],
                          data["height"][i]) for i in range(len(data["text"])) if data["text"][i].strip()]
                for i in range(len(words)):
                    a = words[i]
                    if re.fullmatch(r"[2-9]\d{11}", a[0]):
                        rects.setdefault(pno, []).append((a[1] / W, a[2] / H, (a[1] + a[3] * 8 / 12) / W, (a[2] + a[4]) / H))
                    if i + 2 < len(words):
                        b, c = words[i + 1], words[i + 2]
                        if all(re.fullmatch(r"\d{4}", t[0]) for t in (a, b, c)) and a[0][0] in "23456789":
                            top = min(a[2], b[2]) - 2
                            bottom = max(a[2] + a[4], b[2] + b[4]) + 2
                            rects.setdefault(pno, []).append((a[1] / W, top / H, (b[1] + b[3]) / W, bottom / H))
                if pno in rects:
                    straightened[pno] = img
                    break
        if ctx.flag("also_qr", True):
            det = cv2.QRCodeDetector()
            page_img = straightened.get(pno, img)
            arr = np.array(page_img.convert("RGB"))
            ok, pts = det.detect(arr)
            if ok and pts is not None:
                W, H = page_img.size
                xs, ys = pts[0][:, 0], pts[0][:, 1]
                rects.setdefault(pno, []).append((xs.min() / W, ys.min() / H, xs.max() / W, ys.max() / H))
                found_qr += 1
    if not rects:
        raise ToolError("I couldn't find an Aadhaar number in this file. If it's a photo, make sure it's sharp "
                        "and straight, or use the Redact PDF tool to cover it by hand.")
    out = burn_redactions(src, ctx.out("masked.pdf"), rects, dpi=250, images=straightened)
    n = sum(len(v) for v in rects.values()) - found_qr
    msg = f"Masked {n} Aadhaar number(s)" + (f" and covered {found_qr} QR code(s)." if found_qr else ".")
    return Result(out, f"{ctx.first.stem}-masked.pdf", report={"type": "message", "message": msg})


@tool("password_gen", "Generate password", "security", "key",
      "Create a strong random password. Generated on your device, never sent anywhere.",
      accept=set(), min_files=0, ui="password")
def password_gen(ctx: Ctx):  # runs in the browser
    return Result(report={})
