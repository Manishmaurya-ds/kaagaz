"""Conversions: anything to PDF, PDF to anything, image conversions."""
from __future__ import annotations

import re
from pathlib import Path

from PIL import Image
from pypdf import PdfWriter

from .. import core
from ..core import (PANDOC, PDFTOCAIRO, PDFTOHTML, ToolError, open_image,
                    render_pages, run, save_image, soffice, zip_files)
from ..pdfops import reader, save, text_pages, to_pdf, wrap_html
from ..registry import Ctx, Result, opt, register, tool

# --------------------------------------------------------------------------
# To PDF
# --------------------------------------------------------------------------
MERGE_OPT = opt("merge", "Combine everything into one PDF", "checkbox", True)


def convert_to_pdf(ctx: Ctx):
    pdfs = [(to_pdf(f.path, ctx.work, f.name), f) for f in ctx.files]
    if len(pdfs) == 1:
        p, f = pdfs[0]
        return Result(p, f"{f.stem}.pdf")
    if ctx.flag("merge", True):
        w = PdfWriter()
        for p, f in pdfs:
            w.append(str(p), outline_item=f.stem)
        return Result(save(w, ctx.out("combined.pdf")), f"{ctx.first.stem}-combined.pdf")
    return Result(zip_files([p for p, _ in pdfs], ctx.out("pdfs.zip"), [f"{f.stem}.pdf" for _, f in pdfs]),
                  "converted-pdfs.zip")


TO_PDF = [
    # id, name, accept, icon, description, also
    ("convert_to_pdf", "Convert to PDF", "any", "file-arrow-right",
     "Turn Word, Excel, PowerPoint, images, web pages, e-books and more into PDF.", ("popular", "create")),
    ("word_to_pdf", "Word to PDF", "doc,docx,odt,rtf", "file-type-doc", "Convert Word documents to PDF.", ()),
    ("ppt_to_pdf", "PowerPoint to PDF", "ppt,pptx,odp", "presentation", "Convert presentations to PDF.", ()),
    ("excel_to_pdf", "Excel to PDF", "xls,xlsx,ods,csv", "table", "Convert spreadsheets to PDF.", ()),
    ("publisher_to_pdf", "Publisher to PDF", "pub", "news", "Convert Microsoft Publisher files to PDF.", ()),
    ("jpg_to_pdf", "JPG to PDF", "jpg,jpeg", "photo", "Convert JPG photos to PDF.", ()),
    ("png_to_pdf", "PNG to PDF", "png", "photo", "Convert PNG images to PDF.", ()),
    ("webp_to_pdf", "WEBP to PDF", "webp", "photo", "Convert WEBP images to PDF.", ()),
    ("heic_to_pdf", "HEIC to PDF", "heic,heif", "device-mobile", "Convert iPhone photos to PDF.", ()),
    ("svg_to_pdf", "SVG to PDF", "svg", "vector", "Convert SVG graphics to PDF, keeping them sharp.", ()),
    ("tiff_to_pdf", "TIFF to PDF", "tif,tiff", "photo", "Convert TIFF images to PDF.", ()),
    ("docx_to_pdf", "DOCX to PDF", "docx", "file-type-docx", "Convert DOCX files to PDF.", ()),
    ("pptx_to_pdf", "PPTX to PDF", "pptx", "file-type-ppt", "Convert PPTX files to PDF.", ()),
    ("xlsx_to_pdf", "XLSX to PDF", "xlsx", "file-type-xls", "Convert XLSX files to PDF.", ()),
    ("doc_to_pdf", "DOC to PDF", "doc", "file-type-doc", "Convert old Word DOC files to PDF.", ()),
    ("ppt_old_to_pdf", "PPT to PDF", "ppt", "file-type-ppt", "Convert old PowerPoint PPT files to PDF.", ()),
    ("xls_to_pdf", "XLS to PDF", "xls", "file-type-xls", "Convert old Excel XLS files to PDF.", ()),
    ("odt_to_pdf", "ODT to PDF", "odt", "file-text", "Convert OpenDocument text to PDF.", ()),
    ("odg_to_pdf", "ODG to PDF", "odg", "shape", "Convert OpenDocument drawings to PDF.", ()),
    ("ods_to_pdf", "ODS to PDF", "ods", "table", "Convert OpenDocument spreadsheets to PDF.", ()),
    ("odp_to_pdf", "ODP to PDF", "odp", "presentation", "Convert OpenDocument presentations to PDF.", ()),
    ("text_to_pdf", "Text to PDF", "txt", "file-text", "Convert plain text files to PDF.", ()),
    ("rtf_to_pdf", "RTF to PDF", "rtf", "file-text", "Convert RTF documents to PDF.", ()),
    ("epub_to_pdf", "EPUB to PDF", "epub", "book-2", "Convert e-books to PDF.", ()),
    ("ps_to_pdf", "PS to PDF", "ps,eps", "file-code", "Convert PostScript files to PDF.", ()),
    ("markdown_to_pdf", "Markdown to PDF", "md,markdown", "markdown", "Convert Markdown files to a clean PDF.", ()),
    ("html_to_pdf", "HTML to PDF", "html,htm", "file-type-html", "Convert saved web pages to PDF.", ()),
    ("pub_to_pdf", "PUB to PDF", "pub", "news", "Convert PUB files to PDF.", ()),
    ("udf_to_pdf", "UDF to PDF", "udf", "file-certificate", "Convert UYAP UDF documents to PDF.", ()),
    ("ofd_to_pdf", "OFD to PDF", "ofd", "file-certificate", "Convert OFD documents to PDF.", ()),
    ("eml_to_pdf", "EML to PDF", "eml", "mail", "Save emails (.eml) as PDF.", ()),
]
for _id, _name, _acc, _icon, _desc, _also in TO_PDF:
    register(_id, _name, "convert_to", _icon, _desc, convert_to_pdf, accept=_acc, multiple=True,
             options=[MERGE_OPT], also=_also)


# --------------------------------------------------------------------------
# From PDF
# --------------------------------------------------------------------------
DPI_OPT = opt("dpi", "Image quality", "select", "150", choices=[
    ["72", "Low (72 DPI)"], ["150", "Medium (150 DPI)"], ["300", "High (300 DPI)"], ["600", "Print (600 DPI)"]])


def pdf_to_images(ctx: Ctx, fmt: str):
    src = ctx.first.path
    r = reader(src)
    n = len(r.pages)
    dpi = int(ctx.get("dpi", 150))
    pages = core.parse_ranges(ctx.get("ranges"), n)
    if fmt == "svg":
        core.need(PDFTOCAIRO, "Poppler (pdftocairo)")
        outs = []
        for i in pages:
            p = ctx.out(f"{ctx.first.stem}-page-{i + 1}.svg")
            run([PDFTOCAIRO, "-svg", "-f", str(i + 1), "-l", str(i + 1), str(src), str(p)])
            outs.append(p)
    elif fmt in ("tif", "tiff") and ctx.flag("multipage", True) and len(pages) > 1:
        imgs = [img for _, img in render_pages(src, pages, dpi=dpi)]
        p = ctx.out(f"{ctx.first.stem}.tiff")
        imgs[0].save(p, "TIFF", save_all=True, append_images=imgs[1:], compression="tiff_deflate",
                     dpi=(dpi, dpi))
        return Result(p, p.name)
    else:
        outs = []
        for i, img in render_pages(src, pages, dpi=dpi):
            p = ctx.out(f"{ctx.first.stem}-page-{i + 1}.{fmt}")
            save_image(img, p, fmt, quality=int(ctx.num("quality", 88)))
            outs.append(p)
    if len(outs) == 1:
        return Result(outs[0], outs[0].name)
    return Result(zip_files(outs, ctx.out("images.zip")), f"{ctx.first.stem}-{fmt}.zip")


for _fmt, _name, _icon, _also in (("jpg", "PDF to JPG", "photo", ("popular",)), ("png", "PDF to PNG", "photo", ()),
                                  ("tiff", "PDF to TIFF", "photo", ()), ("svg", "PDF to SVG", "vector", ())):
    opts = [DPI_OPT, opt("ranges", "Pages (empty = all)", "pages", "")]
    if _fmt == "tiff":
        opts.append(opt("multipage", "One multi-page TIFF file", "checkbox", True))
    if _fmt == "svg":
        opts = [opts[1]]
    register(f"pdf_to_{_fmt}", _name, "convert_from", _icon, f"Save PDF pages as {_fmt.upper()} images.",
             (lambda f: (lambda ctx: pdf_to_images(ctx, f)))(_fmt), options=opts, also=_also)

register("pdf_to_images", "PDF to Images", "convert_from", "photo-down",
         "Save every page of a PDF as a picture.", lambda ctx: pdf_to_images(ctx, ctx.get("format", "jpg")),
         options=[opt("format", "Image format", "select", "jpg", choices=[["jpg", "JPG"], ["png", "PNG"],
                                                                          ["webp", "WEBP"], ["tiff", "TIFF"]]),
                  DPI_OPT, opt("ranges", "Pages (empty = all)", "pages", "")], also=("popular",))


def pdf_to_docx(src: Path, work: Path, mode: str = "layout") -> Path:
    if mode == "layout":
        try:
            from pdf2docx import Converter  # optional, best layout

            out = work / f"{src.stem}.docx"
            cv = Converter(str(src))
            cv.convert(str(out))
            cv.close()
            return out
        except ImportError:
            pass
        except Exception:
            pass
        try:
            return soffice(src, "docx:MS Word 2007 XML", work / "_docx", infilter="writer_pdf_import")
        except ToolError:
            pass
    # Text-flow mode: paragraphs and headings, easiest to edit
    import docx
    import pdfplumber
    from docx.shared import Pt

    d = docx.Document()
    with pdfplumber.open(src) as pdf:
        for pno, page in enumerate(pdf.pages):
            if pno:
                d.add_page_break()
            for block in _blocks(page):
                if block["heading"]:
                    d.add_heading(block["text"], level=1 if block["size"] > 16 else 2)
                else:
                    para = d.add_paragraph(block["text"])
                    para.style.font.size = Pt(11)
            for table in page.extract_tables():
                if not table:
                    continue
                t = d.add_table(rows=len(table), cols=max(len(r) for r in table))
                t.style = "Table Grid"
                for i, row in enumerate(table):
                    for j, cell in enumerate(row):
                        t.cell(i, j).text = cell or ""
    out = work / f"{src.stem}.docx"
    d.save(out)
    return out


def _blocks(page) -> list[dict]:
    """Group words into paragraphs; larger-than-body text becomes headings."""
    words = page.extract_words(extra_attrs=["size"], keep_blank_chars=False, use_text_flow=True)
    if not words:
        return []
    sizes = sorted(w["size"] for w in words)
    body = sizes[len(sizes) // 2]
    lines: list[dict] = []
    for w in words:
        if lines and abs(w["top"] - lines[-1]["top"]) < 2.5:
            lines[-1]["text"] += " " + w["text"]
            lines[-1]["size"] = max(lines[-1]["size"], w["size"])
            lines[-1]["bottom"] = max(lines[-1]["bottom"], w["bottom"])
        else:
            lines.append({"text": w["text"], "top": w["top"], "bottom": w["bottom"], "size": w["size"]})
    blocks: list[dict] = []
    for ln in lines:
        heading = ln["size"] > body * 1.18 and len(ln["text"]) < 120
        prev = blocks[-1] if blocks else None
        if (prev and not heading and not prev["heading"] and ln["top"] - prev["bottom"] < body * 0.9):
            prev["text"] += " " + ln["text"]
            prev["bottom"] = ln["bottom"]
        else:
            blocks.append({"text": ln["text"], "heading": heading, "size": ln["size"], "bottom": ln["bottom"]})
    return blocks


@tool("pdf_to_word", "PDF to Word", "convert_from", "file-type-doc", "Turn a PDF into an editable Word document.",
      also=("popular",), options=[opt("mode", "Style", "select", "layout", choices=[
          ["layout", "Keep the look of the PDF"], ["flow", "Simple editable text"]])],
      keywords="docx editable")
def pdf_to_word(ctx: Ctx):
    reader(ctx.first.path)
    out = pdf_to_docx(ctx.first.path, ctx.work, ctx.get("mode", "layout"))
    return Result(out, f"{ctx.first.stem}.docx")


register("pdf_to_docx", "PDF to DOCX", "convert_from", "file-type-docx", "Convert a PDF to a DOCX file.",
         pdf_to_word, options=[opt("mode", "Style", "select", "layout", choices=[
             ["layout", "Keep the look of the PDF"], ["flow", "Simple editable text"]])])


def pdf_to_pptx(src: Path, out: Path):
    from pptx import Presentation
    from pptx.util import Emu

    prs = Presentation()
    blank = prs.slide_layouts[6]
    texts = text_pages(src)
    first = True
    for i, img in render_pages(src, dpi=150):
        w, h = img.size
        if first:
            prs.slide_width = Emu(int(12192000))
            prs.slide_height = Emu(int(12192000 * h / w))
            first = False
        p = out.parent / f"_s{i}.jpg"
        img.save(p, "JPEG", quality=88)
        slide = prs.slides.add_slide(blank)
        slide.shapes.add_picture(str(p), 0, 0, width=prs.slide_width, height=prs.slide_height)
        if i < len(texts) and texts[i].strip():
            slide.notes_slide.notes_text_frame.text = texts[i].strip()
    prs.save(out)
    return out


@tool("pdf_to_ppt", "PDF to PowerPoint", "convert_from", "presentation",
      "Turn each PDF page into a PowerPoint slide. The page text goes into the slide notes.")
def pdf_to_ppt(ctx: Ctx):
    reader(ctx.first.path)
    return Result(pdf_to_pptx(ctx.first.path, ctx.out("slides.pptx")), f"{ctx.first.stem}.pptx")


register("pdf_to_pptx", "PDF to PPTX", "convert_from", "file-type-ppt", "Convert a PDF to a PPTX file.", pdf_to_ppt)


def pdf_to_xlsx(src: Path, out: Path):
    import pdfplumber
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Page 1"
    found = False
    with pdfplumber.open(src) as pdf:
        for pno, page in enumerate(pdf.pages):
            sheet = ws if pno == 0 else wb.create_sheet(f"Page {pno + 1}")
            row = 1
            tables = page.extract_tables()
            if not tables:
                tables = page.extract_tables({"vertical_strategy": "text", "horizontal_strategy": "text"})
            for t in tables:
                for r in t:
                    if r and any(c for c in r):
                        found = True
                        for j, cell in enumerate(r, 1):
                            sheet.cell(row=row, column=j, value=_num(cell))
                        row += 1
                row += 1
            if row == 1:
                for line in (page.extract_text() or "").splitlines():
                    sheet.cell(row=row, column=1, value=line)
                    row += 1
            for cell in sheet[1]:
                cell.font = Font(bold=True)
    wb.save(out)
    return out, found


def _num(v):
    if v is None:
        return None
    s = str(v).strip()
    t = s.replace(",", "").replace("₹", "").replace("Rs.", "").strip()
    if re.fullmatch(r"-?\d+(\.\d+)?", t):
        return float(t) if "." in t else int(t)
    return s


@tool("pdf_to_excel", "PDF to Excel", "convert_from", "table", "Pull tables out of a PDF into an Excel sheet.",
      keywords="xlsx table spreadsheet")
def pdf_to_excel(ctx: Ctx):
    reader(ctx.first.path)
    out, found = pdf_to_xlsx(ctx.first.path, ctx.out("tables.xlsx"))
    return Result(out, f"{ctx.first.stem}.xlsx", report=None if found else {
        "type": "message", "message": "No clear tables were found, so the text was put into the sheet line by line."})


register("pdf_to_xlsx", "PDF to XLSX", "convert_from", "file-type-xls", "Convert a PDF to an XLSX file.", pdf_to_excel)


def _via(ctx: Ctx, first_fmt: str, final_fmt: str):
    reader(ctx.first.path)
    if first_fmt == "docx":
        mid = pdf_to_docx(ctx.first.path, ctx.work, ctx.get("mode", "layout"))
    elif first_fmt == "xlsx":
        mid, _ = pdf_to_xlsx(ctx.first.path, ctx.out(f"{ctx.first.stem}.xlsx"))
    else:
        mid = pdf_to_pptx(ctx.first.path, ctx.out(f"{ctx.first.stem}.pptx"))
    out = soffice(mid, final_fmt, ctx.work / "_out")
    return Result(out, f"{ctx.first.stem}.{final_fmt}")


register("pdf_to_odt", "PDF to ODT", "convert_from", "file-text", "Convert a PDF to an OpenDocument text file.",
         lambda ctx: _via(ctx, "docx", "odt"))
register("pdf_to_ods", "PDF to ODS", "convert_from", "table", "Convert PDF tables to an OpenDocument spreadsheet.",
         lambda ctx: _via(ctx, "xlsx", "ods"))
register("pdf_to_odp", "PDF to ODP", "convert_from", "presentation", "Convert a PDF to an OpenDocument presentation.",
         lambda ctx: _via(ctx, "pptx", "odp"))
register("pdf_to_rtf", "PDF to RTF", "convert_from", "file-text", "Convert a PDF to an RTF document.",
         lambda ctx: _via(ctx, "docx", "rtf"))


@tool("pdf_to_text", "PDF to Text", "convert_from", "txt", "Save the text of a PDF as a .txt file.",
      options=[opt("layout", "Keep the page layout", "checkbox", True)])
def pdf_to_text(ctx: Ctx):
    reader(ctx.first.path)
    pages = text_pages(ctx.first.path, layout=ctx.flag("layout", True))
    out = ctx.out("text.txt")
    out.write_text("\n\f\n".join(pages), encoding="utf-8")
    return Result(out, f"{ctx.first.stem}.txt")


def pdf_to_markdown_text(src: Path) -> str:
    import pdfplumber

    parts = []
    with pdfplumber.open(src) as pdf:
        for page in pdf.pages:
            for b in _blocks(page):
                if b["heading"]:
                    parts.append(("# " if b["size"] > 16 else "## ") + b["text"])
                else:
                    t = b["text"]
                    t = re.sub(r"^[•●▪◦]\s*", "- ", t)
                    parts.append(t)
            for table in page.extract_tables():
                if table and len(table) > 1:
                    cols = max(len(r) for r in table)
                    rows = [[(c or "").replace("\n", " ").replace("|", "\\|") for c in r] + [""] * (cols - len(r))
                            for r in table]
                    parts.append("| " + " | ".join(rows[0]) + " |\n|" + "---|" * cols + "\n" +
                                 "\n".join("| " + " | ".join(r) + " |" for r in rows[1:]))
    return "\n\n".join(parts) + "\n"


@tool("pdf_to_markdown", "PDF to Markdown", "convert_from", "markdown",
      "Turn a PDF into Markdown with headings, lists and tables.")
def pdf_to_markdown(ctx: Ctx):
    reader(ctx.first.path)
    out = ctx.out("doc.md")
    out.write_text(pdf_to_markdown_text(ctx.first.path), encoding="utf-8")
    return Result(out, f"{ctx.first.stem}.md")


@tool("pdf_to_html", "PDF to HTML", "convert_from", "file-type-html",
      "Turn a PDF into a single web page file.")
def pdf_to_html(ctx: Ctx):
    reader(ctx.first.path)
    out = ctx.out(f"{ctx.first.stem}.html")
    if PDFTOHTML:
        run([PDFTOHTML, "-s", "-noframes", "-dataurls", "-q", "-enc", "UTF-8", str(ctx.first.path), str(out)])
        if not out.exists():
            alt = list(ctx.work.glob("*.html"))
            if alt:
                out = alt[0]
    else:
        import markdown

        body = markdown.markdown(pdf_to_markdown_text(ctx.first.path), extensions=["tables"])
        out.write_text(wrap_html(body, ctx.first.stem), encoding="utf-8")
    return Result(out, f"{ctx.first.stem}.html")


@tool("pdf_to_epub", "PDF to EPUB", "convert_from", "book-2", "Turn a PDF into an e-book for phones and e-readers.",
      options=[opt("title", "Book title", "text", ""), opt("author", "Author", "text", "")])
def pdf_to_epub(ctx: Ctx):
    core.need(PANDOC, "Pandoc")
    reader(ctx.first.path)
    md = ctx.out("book.md")
    md.write_text(pdf_to_markdown_text(ctx.first.path), encoding="utf-8")
    out = ctx.out("book.epub")
    title = ctx.get("title") or ctx.first.stem
    cmd = [PANDOC, str(md), "-o", str(out), "--metadata", f"title={title}"]
    if ctx.get("author"):
        cmd += ["--metadata", f"author={ctx.get('author')}"]
    run(cmd)
    return Result(out, f"{ctx.first.stem}.epub")


FORMATS = [["docx", "Word (DOCX)"], ["xlsx", "Excel (XLSX)"], ["pptx", "PowerPoint (PPTX)"], ["jpg", "JPG images"],
           ["png", "PNG images"], ["txt", "Text"], ["html", "HTML"], ["md", "Markdown"], ["epub", "EPUB"],
           ["odt", "ODT"], ["ods", "ODS"], ["odp", "ODP"], ["rtf", "RTF"], ["svg", "SVG"], ["tiff", "TIFF"],
           ["pdfa", "PDF/A"]]


@tool("convert_from_pdf", "Convert PDF to …", "convert_from", "file-arrow-left",
      "Convert a PDF to Word, Excel, PowerPoint, images, text and more.",
      options=[opt("target", "Convert to", "select", "docx", choices=FORMATS)])
def convert_from_pdf(ctx: Ctx):
    from ..registry import TOOLS

    target = ctx.get("target", "docx")
    mapping = {"docx": "pdf_to_word", "xlsx": "pdf_to_excel", "pptx": "pdf_to_ppt", "jpg": "pdf_to_jpg",
               "png": "pdf_to_png", "txt": "pdf_to_text", "html": "pdf_to_html", "md": "pdf_to_markdown",
               "epub": "pdf_to_epub", "odt": "pdf_to_odt", "ods": "pdf_to_ods", "odp": "pdf_to_odp",
               "rtf": "pdf_to_rtf", "svg": "pdf_to_svg", "tiff": "pdf_to_tiff", "pdfa": "pdfa"}
    return TOOLS[mapping[target]]["fn"](ctx)


# --------------------------------------------------------------------------
# Images
# --------------------------------------------------------------------------
def convert_images(ctx: Ctx):
    fmt = ctx.get("format", "jpg")
    q = int(ctx.num("quality", 90))
    max_w = int(ctx.num("max_width", 0))
    outs = []
    for f in ctx.files:
        img = open_image(f.path)
        if max_w and img.width > max_w:
            img = img.resize((max_w, round(img.height * max_w / img.width)), Image.LANCZOS)
        target = f.ext if fmt == "keep" else fmt
        if target in ("jpeg",):
            target = "jpg"
        if target not in ("jpg", "png", "webp", "tiff"):
            target = "jpg"
        p = ctx.out(f"{f.stem}.{target}")
        save_image(img, p, target, quality=q)
        outs.append(p)
    if len(outs) == 1:
        return Result(outs[0], outs[0].name)
    return Result(zip_files(outs, ctx.out("images.zip")), "images.zip")


QUALITY_OPT = opt("quality", "Quality", "number", 85, min=10, max=100)
register("compress_images", "Compress images", "images", "photo-scan",
         "Make photos smaller in size while keeping them sharp.", convert_images, accept="image", multiple=True,
         options=[QUALITY_OPT, opt("max_width", "Maximum width in pixels (0 = keep)", "number", 1920, min=0),
                  opt("format", "Format", "select", "keep", choices=[["keep", "Keep format"], ["jpg", "JPG"],
                                                                    ["webp", "WEBP"]])])
for _src, _dst, _acc in (("HEIC", "JPG", "heic,heif"), ("HEIC", "PNG", "heic,heif"), ("WEBP", "JPG", "webp"),
                         ("WEBP", "PNG", "webp"), ("SVG", "JPG", "svg"), ("SVG", "PNG", "svg")):
    register(f"{_src.lower()}_to_{_dst.lower()}", f"{_src} to {_dst}", "images", "transform",
             f"Convert {_src} images to {_dst}.", convert_images, accept=_acc, multiple=True,
             preset={"format": _dst.lower()}, options=[QUALITY_OPT] if _dst == "JPG" else [])
register("image_convert", "Convert images", "images", "photo-cog",
         "Convert images between JPG, PNG, WEBP and TIFF.", convert_images, accept="image", multiple=True,
         options=[opt("format", "Convert to", "select", "jpg", choices=[["jpg", "JPG"], ["png", "PNG"],
                                                                         ["webp", "WEBP"], ["tiff", "TIFF"]]),
                  QUALITY_OPT])


@tool("photo_kb", "Resize photo to KB", "india", "photo-check",
      "Resize a photo or signature to the exact size and KB limit that exam and job forms ask for.",
      accept="image", also=("images",), options=[
          opt("preset", "Form type", "select", "photo", choices=[
              ["photo", "Passport photo (3.5 × 4.5 cm, 20–50 KB)"],
              ["signature", "Signature (3.5 × 1.5 cm, 10–20 KB)"],
              ["custom", "Custom"]]),
          opt("width", "Width (px)", "number", 350, show_if={"preset": "custom"}),
          opt("height", "Height (px)", "number", 450, show_if={"preset": "custom"}),
          opt("min_kb", "Minimum KB", "number", 20, show_if={"preset": "custom"}),
          opt("max_kb", "Maximum KB", "number", 50, show_if={"preset": "custom"})],
      keywords="ssc upsc ibps photo signature 20kb 50kb")
def photo_kb(ctx: Ctx):
    import io

    from PIL import ImageOps

    presets = {"photo": (350, 450, 20, 50), "signature": (350, 150, 10, 20)}
    p = ctx.get("preset", "photo")
    if p in presets:
        w, h, lo, hi = presets[p]
    else:
        w, h = int(ctx.num("width", 350)), int(ctx.num("height", 450))
        lo, hi = ctx.num("min_kb", 20), ctx.num("max_kb", 50)
    img = core.flatten_alpha(open_image(ctx.first.path))
    img = ImageOps.fit(img, (w, h), Image.LANCZOS) if p != "signature" else ImageOps.pad(img, (w, h), color="white")
    best = None
    for q in range(95, 9, -5):
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=q, optimize=True, dpi=(200, 200))
        kb = len(buf.getvalue()) / 1024
        best = (buf.getvalue(), kb, q)
        if kb <= hi:
            break
    data, kb, q = best
    if kb < lo:  # too small: try a slightly larger image at high quality
        for scale in (1.25, 1.5, 2.0):
            big = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
            buf = io.BytesIO()
            big.save(buf, "JPEG", quality=95, dpi=(200, 200))
            if lo <= len(buf.getvalue()) / 1024 <= hi:
                data, kb = buf.getvalue(), len(buf.getvalue()) / 1024
                break
    out = ctx.out("photo.jpg")
    out.write_bytes(data)
    return Result(out, f"{ctx.first.stem}-{int(kb)}kb.jpg",
                  report={"type": "message", "message": f"Final size {kb:.1f} KB."})
