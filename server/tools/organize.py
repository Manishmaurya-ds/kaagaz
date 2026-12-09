"""Organize: merge, split, rearrange, rotate, N-up, booklet, poster, bookmarks..."""
from __future__ import annotations

from pathlib import Path

from pypdf import PageObject, PdfWriter, Transformation

from ..core import ToolError, parse_ranges, zip_files
from ..pdfops import normalize_rotation, overlay_page, page_box, reader, save, to_pdf
from ..registry import Ctx, Result, opt, tool

A4 = (595.28, 841.89)
A3 = (841.89, 1190.55)
LETTER = (612.0, 792.0)
SHEETS = {"a4": A4, "a3": A3, "letter": LETTER, "a5": (419.53, 595.28)}
SHEET_OPT = opt("sheet", "Paper size", "select", "a4",
                choices=[["a4", "A4"], ["a3", "A3"], ["a5", "A5"], ["letter", "Letter"]])


def pdf_inputs(ctx: Ctx) -> list[Path]:
    return [to_pdf(f.path, ctx.work, f.name) for f in ctx.files]


def place(sheet: PageObject, page: PageObject, x: float, y: float, w: float, h: float, border=False):
    """Scale `page` to fit inside the rectangle (x, y, w, h) on `sheet`, centred."""
    normalize_rotation(page)
    bx, by, bw, bh = page_box(page)
    s = min(w / bw, h / bh)
    dx = x + (w - bw * s) / 2
    dy = y + (h - bh * s) / 2
    t = Transformation().translate(-bx, -by).scale(s, s).translate(dx, dy)
    sheet.merge_transformed_page(page, t)
    if border:
        def draw(c):
            c.setLineWidth(0.5)
            c.setStrokeGray(0.6)
            c.rect(dx, dy, bw * s, bh * s)
        sheet.merge_page(overlay_page(float(sheet.mediabox.width), float(sheet.mediabox.height), draw))


# --------------------------------------------------------------------------
@tool("merge", "Merge PDF", "organize", "files", "Combine several files into one PDF, in the order you choose.",
      accept="any", multiple=True, min_files=2, also=("popular",),
      options=[opt("bookmarks", "Add a bookmark for each file", "checkbox", True)],
      keywords="combine join")
def merge(ctx: Ctx):
    w = PdfWriter()
    for f, p in zip(ctx.files, pdf_inputs(ctx)):
        w.append(str(p), outline_item=f.stem if ctx.flag("bookmarks", True) else None)
    out = save(w, ctx.out("merged.pdf"))
    return Result(out, f"{ctx.first.stem}-merged.pdf")


@tool("assemble", "Assemble PDF", "organize", "layout-grid-add",
      "Pick pages from several PDFs and put them together in any order.",
      accept="any", multiple=True, ui="pages", preset={"mode": "assemble"},
      keywords="combine pages pick")
def assemble(ctx: Ctx):
    pdfs = pdf_inputs(ctx)
    readers = [reader(p) for p in pdfs]
    sel = ctx.opts.get("pages") or [{"f": i, "p": j} for i, r in enumerate(readers) for j in range(len(r.pages))]
    w = PdfWriter()
    for item in sel:
        if item.get("removed"):
            continue
        page = readers[int(item.get("f", 0))].pages[int(item["p"])]
        wp = w.add_page(page)
        if item.get("r"):
            wp.rotate(int(item["r"]))
    if not w.pages:
        raise ToolError("Choose at least one page.")
    return Result(save(w, ctx.out("assembled.pdf")), f"{ctx.first.stem}-assembled.pdf")


@tool("split", "Split PDF", "organize", "cut", "Split a PDF into several files.",
      also=("popular",), options=[
          opt("mode", "How to split", "select", "each", choices=[
              ["each", "Every page as its own PDF"], ["every", "Every N pages"],
              ["ranges", "By page ranges"], ["half", "Into two halves"]]),
          opt("n", "Pages per file", "number", 2, min=1, show_if={"mode": "every"}),
          opt("ranges", "Page ranges (each range becomes a file)", "pages", "1-3, 4-6",
              show_if={"mode": "ranges"}),
      ])
def split(ctx: Ctx):
    r = reader(ctx.first.path)
    n = len(r.pages)
    mode = ctx.get("mode", "each")
    groups: list[list[int]] = []
    if mode == "each":
        groups = [[i] for i in range(n)]
    elif mode == "every":
        k = max(1, int(ctx.num("n", 2)))
        groups = [list(range(i, min(i + k, n))) for i in range(0, n, k)]
    elif mode == "half":
        h = (n + 1) // 2
        groups = [list(range(h)), list(range(h, n))]
    else:
        for part in str(ctx.get("ranges", "")).split(","):
            if part.strip():
                groups.append(parse_ranges(part, n))
    groups = [g for g in groups if g]
    if not groups:
        raise ToolError("Nothing to split. Check the page ranges.")
    outs, names = [], []
    for g in groups:
        w = PdfWriter()
        for i in g:
            w.add_page(r.pages[i])
        label = f"{g[0] + 1}" if len(g) == 1 else f"{g[0] + 1}-{g[-1] + 1}"
        p = save(w, ctx.out(f"part-{len(outs)}.pdf"))
        outs.append(p)
        names.append(f"{ctx.first.stem}-pages-{label}.pdf")
    if len(outs) == 1:
        return Result(outs[0], names[0])
    return Result(zip_files(outs, ctx.out("split.zip"), names), f"{ctx.first.stem}-split.zip")


def _pages_from_grid(ctx: Ctx, n: int) -> list[dict]:
    items = ctx.opts.get("pages")
    if not items:
        return [{"p": i} for i in range(n)]
    return items


@tool("rearrange", "Rearrange PDF pages", "organize", "arrows-sort",
      "Drag pages into a new order, rotate or delete them.", ui="pages", preset={"mode": "reorder"},
      keywords="reorder sort move pages")
def rearrange(ctx: Ctx):
    r = reader(ctx.first.path)
    w = PdfWriter()
    for item in _pages_from_grid(ctx, len(r.pages)):
        if item.get("removed"):
            continue
        wp = w.add_page(r.pages[int(item["p"])])
        if item.get("r"):
            wp.rotate(int(item["r"]))
    if not w.pages:
        raise ToolError("You removed every page. Keep at least one.")
    return Result(save(w, ctx.out("out.pdf")), f"{ctx.first.stem}-rearranged.pdf")


@tool("remove_pages", "Remove PDF pages", "organize", "file-minus",
      "Tap the pages you want to delete.", ui="pages", preset={"mode": "remove"},
      options=[opt("ranges", "Or type pages to remove", "pages", "")], keywords="delete pages")
def remove_pages(ctx: Ctx):
    r = reader(ctx.first.path)
    n = len(r.pages)
    drop = set(parse_ranges(ctx.get("ranges"), n)) if ctx.get("ranges") else set()
    drop |= {int(i["p"]) for i in (ctx.opts.get("pages") or []) if i.get("selected")}
    if not drop:
        raise ToolError("Select the pages you want to remove.")
    if len(drop) >= n:
        raise ToolError("You can't remove every page.")
    w = PdfWriter()
    for i in range(n):
        if i not in drop:
            w.add_page(r.pages[i])
    return Result(save(w, ctx.out("out.pdf")), f"{ctx.first.stem}-removed.pdf")


@tool("extract_pages", "Extract PDF pages", "organize", "file-export",
      "Tap the pages you want and get them as a new PDF.", ui="pages", preset={"mode": "select"},
      options=[opt("ranges", "Or type pages to extract", "pages", ""),
               opt("separate", "Save each page as a separate file", "checkbox", False)])
def extract_pages(ctx: Ctx):
    r = reader(ctx.first.path)
    n = len(r.pages)
    keep = parse_ranges(ctx.get("ranges"), n) if ctx.get("ranges") else []
    keep += [int(i["p"]) for i in (ctx.opts.get("pages") or []) if i.get("selected") and int(i["p"]) not in keep]
    if not keep:
        raise ToolError("Select the pages you want to extract.")
    if ctx.flag("separate"):
        outs, names = [], []
        for i in keep:
            w = PdfWriter()
            w.add_page(r.pages[i])
            outs.append(save(w, ctx.out(f"p{i}.pdf")))
            names.append(f"{ctx.first.stem}-page-{i + 1}.pdf")
        return Result(zip_files(outs, ctx.out("pages.zip"), names), f"{ctx.first.stem}-pages.zip")
    w = PdfWriter()
    for i in keep:
        w.add_page(r.pages[i])
    return Result(save(w, ctx.out("out.pdf")), f"{ctx.first.stem}-extracted.pdf")


@tool("rotate", "Rotate PDF pages", "organize", "rotate-clockwise",
      "Rotate all pages or just some of them.", ui="pages", preset={"mode": "rotate"},
      options=[opt("angle", "Rotate selected pages (or all if none selected)", "select", "90",
                    choices=[["90", "90° right"], ["180", "180°"], ["270", "90° left"]])])
def rotate(ctx: Ctx):
    r = reader(ctx.first.path)
    n = len(r.pages)
    items = ctx.opts.get("pages") or []
    per_page = {int(i["p"]): int(i.get("r", 0)) for i in items}
    any_manual = any(per_page.values())
    selected = {int(i["p"]) for i in items if i.get("selected")}
    angle = int(ctx.get("angle", 90))
    w = PdfWriter()
    for i in range(n):
        wp = w.add_page(r.pages[i])
        rot = per_page.get(i, 0)
        if not any_manual:
            rot = angle if (not selected or i in selected) else 0
        if rot % 360:
            wp.rotate(rot % 360)
    return Result(save(w, ctx.out("out.pdf")), f"{ctx.first.stem}-rotated.pdf")


NUP = {2: (2, 1, True), 4: (2, 2, False), 6: (3, 2, True), 8: (4, 2, True), 9: (3, 3, False), 16: (4, 4, False)}


@tool("nup", "Pages per sheet", "organize", "layout-grid",
      "Put 2, 4, 6, 8, 9 or 16 pages on one sheet to save paper.",
      options=[opt("n", "Pages per sheet", "select", "4", choices=[[str(k), str(k)] for k in NUP]),
               SHEET_OPT,
               opt("border", "Draw a thin border around each page", "checkbox", False),
               opt("margin", "Margin (mm)", "number", 8, min=0, max=40)],
      keywords="n-up multiple pages one sheet")
def nup(ctx: Ctx):
    r = reader(ctx.first.path)
    n = int(ctx.get("n", 4))
    cols, rows, landscape = NUP.get(n, (2, 2, False))
    W, H = SHEETS.get(ctx.get("sheet", "a4"), A4)
    if landscape:
        W, H = H, W
    m = ctx.num("margin", 8) * 72 / 25.4
    gap = 6.0
    cw = (W - 2 * m - (cols - 1) * gap) / cols
    ch = (H - 2 * m - (rows - 1) * gap) / rows
    w = PdfWriter()
    pages = list(r.pages)
    for start in range(0, len(pages), n):
        sheet = PageObject.create_blank_page(width=W, height=H)
        for k, page in enumerate(pages[start:start + n]):
            col, row = k % cols, k // cols
            x = m + col * (cw + gap)
            y = H - m - (row + 1) * ch - row * gap
            place(sheet, page, x, y, cw, ch, ctx.flag("border"))
        w.add_page(sheet)
    return Result(save(w, ctx.out("out.pdf")), f"{ctx.first.stem}-{n}-per-sheet.pdf")


@tool("booklet", "Create booklet", "organize", "book",
      "Arrange pages so you can print double-sided, fold in the middle and staple.",
      options=[SHEET_OPT,
               opt("binding", "Binding", "select", "left", choices=[["left", "Left (normal)"],
                                                                     ["right", "Right (Urdu/Arabic style)"]])])
def booklet(ctx: Ctx):
    r = reader(ctx.first.path)
    pages: list = list(r.pages)
    while len(pages) % 4:
        pages.append(None)
    n = len(pages)
    W, H = SHEETS.get(ctx.get("sheet", "a4"), A4)
    W, H = H, W  # landscape sheet, two portrait halves
    w = PdfWriter()
    rtl = ctx.get("binding") == "right"
    for i in range(n // 4):
        for left, right in ((n - 1 - 2 * i, 2 * i), (2 * i + 1, n - 2 - 2 * i)):
            if rtl:
                left, right = right, left
            sheet = PageObject.create_blank_page(width=W, height=H)
            for idx, x in ((left, 0), (right, W / 2)):
                if pages[idx] is not None:
                    place(sheet, pages[idx], x, 0, W / 2, H)
            w.add_page(sheet)
    return Result(save(w, ctx.out("out.pdf")), f"{ctx.first.stem}-booklet.pdf")


@tool("poster", "Print PDF as poster", "organize", "layout-board",
      "Enlarge a page across several sheets that you tape together.",
      options=[opt("page", "Page number", "number", 1, min=1),
               opt("tiles", "Poster size", "select", "2x2", choices=[
                   ["2x1", "2 sheets (2 × 1)"], ["2x2", "4 sheets (2 × 2)"], ["3x3", "9 sheets (3 × 3)"],
                   ["4x4", "16 sheets (4 × 4)"]]),
               SHEET_OPT,
               opt("overlap", "Overlap for gluing (mm)", "number", 10, min=0, max=30)])
def poster(ctx: Ctx):
    r = reader(ctx.first.path)
    idx = int(ctx.num("page", 1)) - 1
    if not 0 <= idx < len(r.pages):
        raise ToolError(f"Page {idx + 1} doesn't exist.")
    page = r.pages[idx]
    normalize_rotation(page)
    bx, by, pw, ph = page_box(page)
    cols, rows = (int(v) for v in ctx.get("tiles", "2x2").split("x"))
    tw, th = SHEETS.get(ctx.get("sheet", "a4"), A4)
    if (pw > ph) != (cols * tw > rows * th):  # pick sheet orientation that wastes least
        if (pw > ph) == (cols * th > rows * tw):
            tw, th = th, tw
    ov = ctx.num("overlap", 10) * 72 / 25.4
    tot_w = cols * tw - (cols - 1) * ov
    tot_h = rows * th - (rows - 1) * ov
    s = min(tot_w / pw, tot_h / ph)
    ew, eh = pw * s, ph * s
    offx, offy = (tot_w - ew) / 2, (tot_h - eh) / 2
    w = PdfWriter()
    for row in range(rows):
        for col in range(cols):
            tile = PageObject.create_blank_page(width=tw, height=th)
            x0 = col * (tw - ov) - offx
            ytop = row * (th - ov) - offy
            ty = -(eh - ytop - th)
            t = Transformation().translate(-bx, -by).scale(s, s).translate(-x0, ty)
            tile.merge_transformed_page(page, t)
            w.add_page(tile)
    return Result(save(w, ctx.out("out.pdf")), f"{ctx.first.stem}-poster.pdf")


@tool("halve", "Halve PDF pages", "organize", "columns-2",
      "Cut every page in two, for example a scan of two book pages side by side.",
      options=[opt("direction", "Cut", "select", "vertical",
                   choices=[["vertical", "Left and right halves"], ["horizontal", "Top and bottom halves"]]),
               opt("reverse", "Right half first (right-to-left books)", "checkbox", False)])
def halve(ctx: Ctx):
    r = reader(ctx.first.path)
    w = PdfWriter()
    for page in r.pages:
        normalize_rotation(page)
        x0, y0, pw, ph = page_box(page)
        if ctx.get("direction") == "horizontal":
            halves = [(x0, y0 + ph / 2, pw, ph / 2), (x0, y0, pw, ph / 2)]
        else:
            halves = [(x0, y0, pw / 2, ph), (x0 + pw / 2, y0, pw / 2, ph)]
        if ctx.flag("reverse"):
            halves.reverse()
        for hx, hy, hw, hh in halves:
            half = PageObject.create_blank_page(width=hw, height=hh)
            half.merge_transformed_page(page, Transformation().translate(-hx, -hy))
            w.add_page(half)
    return Result(save(w, ctx.out("out.pdf")), f"{ctx.first.stem}-halved.pdf")


def read_outline(path: Path) -> list[dict]:
    r = reader(path)
    items: list[dict] = []

    def walk(nodes, level):
        for node in nodes:
            if isinstance(node, list):
                walk(node, level + 1)
            else:
                try:
                    page = r.get_destination_page_number(node) + 1
                except Exception:
                    page = 1
                items.append({"title": str(node.title), "page": page, "level": level})

    try:
        walk(r.outline, 0)
    except Exception:
        pass
    return items


@tool("bookmarks_read", "Read bookmarks", "organize", "bookmark", "", hidden=True)
def bookmarks_read(ctx: Ctx):
    return Result(report={"bookmarks": read_outline(ctx.first.path), "pages": len(reader(ctx.first.path).pages)})


@tool("bookmark", "Bookmark PDF", "organize", "bookmark",
      "Add, edit or remove the bookmarks (table of contents) of a PDF.", ui="bookmarks")
def bookmark(ctx: Ctx):
    r = reader(ctx.first.path)
    w = PdfWriter(clone_from=r)
    if "/Outlines" in w._root_object:
        del w._root_object["/Outlines"]
    parents: list = []
    n = len(w.pages)
    for b in ctx.opts.get("bookmarks") or []:
        title = str(b.get("title", "")).strip()
        if not title:
            continue
        page = min(max(int(b.get("page", 1)), 1), n) - 1
        level = max(0, int(b.get("level", 0)))
        parents = parents[:level]
        parent = parents[-1] if parents else None
        item = w.add_outline_item(title, page, parent=parent)
        parents.append(item)
    w.page_mode = "/UseOutlines"
    return Result(save(w, ctx.out("out.pdf"), compress=False), f"{ctx.first.stem}-bookmarked.pdf")


@tool("extract_images", "Extract PDF images", "organize", "photo-down",
      "Save every picture inside a PDF as an image file.",
      options=[opt("min_size", "Skip images smaller than (pixels)", "number", 40, min=0)])
def extract_images(ctx: Ctx):
    import pikepdf
    from pikepdf import PdfImage

    out_dir = ctx.out("images")
    out_dir.mkdir()
    minsz = int(ctx.num("min_size", 40))
    seen = set()
    files = []
    try:
        pdf = pikepdf.open(ctx.first.path)
    except pikepdf.PasswordError:
        raise ToolError("This PDF is password-protected. Unlock it first.")
    for pno, page in enumerate(pdf.pages, 1):
        for name, raw in page.images.items():
            if raw.objgen in seen:
                continue
            seen.add(raw.objgen)
            try:
                img = PdfImage(raw)
                if img.width < minsz or img.height < minsz:
                    continue
                files.append(Path(img.extract_to(fileprefix=str(out_dir / f"page{pno}-{len(files) + 1}"))))
            except Exception:
                try:
                    pil = PdfImage(raw).as_pil_image()
                    p = out_dir / f"page{pno}-{len(files) + 1}.png"
                    pil.save(p)
                    files.append(p)
                except Exception:
                    continue
    if not files:
        raise ToolError("No images were found in this PDF.")
    if len(files) == 1:
        return Result(files[0], f"{ctx.first.stem}-{files[0].name}")
    return Result(zip_files(files, ctx.out("images.zip")), f"{ctx.first.stem}-images.zip")


@tool("copy_text", "Copy from PDF", "organize", "copy",
      "Get all the text from a PDF so you can copy it.", ui="report",
      options=[opt("layout", "Keep the page layout (columns, spacing)", "checkbox", False)])
def copy_text(ctx: Ctx):
    from ..pdfops import text_pages

    pages = text_pages(ctx.first.path, layout=ctx.flag("layout"))
    if not "".join(pages).strip():
        return Result(report={"type": "text", "pages": pages,
                              "warning": "No text found. This looks like a scan. Run PDF OCR first."})
    return Result(report={"type": "text", "pages": pages})


@tool("print_pdf", "Print PDF", "organize", "printer",
      "Open any file as a PDF and print it from your browser.", accept="any", ui="print")
def print_pdf(ctx: Ctx):
    p = to_pdf(ctx.first.path, ctx.work, ctx.first.name)
    return Result(p, f"{ctx.first.stem}.pdf")
