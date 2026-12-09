"""Shared helpers: running external programs, rendering pages, converting files."""
from __future__ import annotations

import functools
import io
import ipaddress
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import zipfile
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image, ImageOps

try:  # optional: better HEIC support
    import pillow_heif  # type: ignore

    pillow_heif.register_heif_opener()
except Exception:  # pragma: no cover
    pillow_heif = None

Image.MAX_IMAGE_PIXELS = 300_000_000


class ToolError(Exception):
    """An error message that is safe to show to the user."""


# --------------------------------------------------------------------------
# File type groups
# --------------------------------------------------------------------------
IMAGE_EXT = {"jpg", "jpeg", "png", "webp", "heic", "heif", "avif", "gif", "bmp", "tif", "tiff"}
VECTOR_EXT = {"svg"}
OFFICE_EXT = {
    "doc", "docx", "odt", "rtf", "wpd", "pages",
    "ppt", "pptx", "odp", "key",
    "xls", "xlsx", "ods", "csv",
    "odg", "vsd", "vsdx", "pub",
}
TEXT_EXT = {"txt"}
WEB_EXT = {"html", "htm", "md", "markdown"}
OTHER_EXT = {"epub", "ps", "eps", "eml", "udf", "ofd"}
ANY_EXT = {"pdf"} | IMAGE_EXT | VECTOR_EXT | OFFICE_EXT | TEXT_EXT | WEB_EXT | OTHER_EXT


def which(*names: str) -> str | None:
    for n in names:
        if n and (p := shutil.which(n)):
            return p
    return None


SOFFICE = which(os.environ.get("SOFFICE_BIN", ""), "soffice", "libreoffice")
GS = which("gs", "gswin64c")
QPDF = which("qpdf")
TESSERACT = which("tesseract")
PANDOC = which("pandoc")
PDFTOCAIRO = which("pdftocairo")
PDFTOHTML = which("pdftohtml")
PDFIMAGES = which("pdfimages")
RSVG = which("rsvg-convert")
MAGICK = which("magick", "convert")
CHROME = which(os.environ.get("CHROME_BIN", ""), "chromium", "chromium-browser", "google-chrome",
               "google-chrome-stable")

_pdfium_lock = threading.Lock()  # PDFium is not thread-safe


@functools.lru_cache(maxsize=1)
def capabilities() -> dict:
    return {
        "libreoffice": bool(SOFFICE),
        "ghostscript": bool(GS),
        "qpdf": bool(QPDF),
        "ocr": bool(TESSERACT),
        "ocr_languages": ocr_languages(),
        "chrome": bool(CHROME),
        "pandoc": bool(PANDOC),
    }


def ocr_languages() -> list[str]:
    if not TESSERACT:
        return []
    try:
        out = run([TESSERACT, "--list-langs"], timeout=20)
        langs = [l.strip() for l in out.splitlines()[1:] if l.strip() and l.strip() != "osd"]
        return sorted(langs)
    except Exception:
        return []


def run(cmd: list[str], timeout: int = 300, cwd: str | None = None, env: dict | None = None) -> str:
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=timeout, cwd=cwd,
                             env={**os.environ, **(env or {})})
    except subprocess.TimeoutExpired:
        raise ToolError(f"{Path(cmd[0]).name} took too long and was stopped.")
    except FileNotFoundError:
        raise ToolError(f"{cmd[0]} is not installed on this server.")
    if res.returncode != 0:
        err = (res.stderr or res.stdout).decode("utf-8", "replace").strip()
        raise ToolError(f"{Path(cmd[0]).name} failed: {err[-400:]}")
    return res.stdout.decode("utf-8", "replace")


def need(binary: str | None, what: str):
    if not binary:
        raise ToolError(f"This tool needs {what}, which isn't installed on this server. "
                        f"The Docker image includes it.")


# --------------------------------------------------------------------------
# Page ranges
# --------------------------------------------------------------------------
def parse_ranges(spec: str | None, count: int) -> list[int]:
    """'1-3, 5, 8-' -> zero-based indexes. Empty -> all pages. Supports 'last' and 'odd'/'even'."""
    spec = (spec or "").strip().lower()
    if not spec or spec == "all":
        return list(range(count))
    if spec == "odd":
        return list(range(0, count, 2))
    if spec == "even":
        return list(range(1, count, 2))
    out: list[int] = []
    for part in re.split(r"[,\s]+", spec):
        if not part:
            continue
        part = part.replace("last", str(count))
        m = re.fullmatch(r"(\d*)-(\d*)", part)
        try:
            if m:
                a = int(m.group(1) or 1)
                b = int(m.group(2) or count)
                step = 1 if b >= a else -1
                out.extend(range(a - 1, b - 1 + step, step))
            else:
                out.append(int(part) - 1)
        except ValueError:
            raise ToolError(f"I couldn't read the page range '{part}'. Use something like 1-3, 5, 8-.")
    bad = [i + 1 for i in out if i < 0 or i >= count]
    if bad:
        raise ToolError(f"Page {bad[0]} doesn't exist. The document has {count} pages.")
    return out


# --------------------------------------------------------------------------
# PDF rendering (PDFium)
# --------------------------------------------------------------------------
def pdf_info(path: Path) -> dict:
    import pypdfium2 as pdfium

    with _pdfium_lock:
        try:
            doc = pdfium.PdfDocument(str(path))
        except pdfium.PdfiumError as e:
            if "password" in str(e).lower():
                return {"pages": 0, "sizes": [], "encrypted": True}
            raise ToolError("This file doesn't look like a valid PDF. Try the Repair PDF tool.")
        sizes = []
        for i in range(len(doc)):
            w, h = doc.get_page_size(i)
            rot = doc[i].get_rotation()
            if rot in (90, 270):
                w, h = h, w
            sizes.append([round(w, 2), round(h, 2)])
        doc.close()
    return {"pages": len(sizes), "sizes": sizes, "encrypted": False}


def render_pages(path: Path, pages: list[int] | None = None, dpi: float = 150, width: int | None = None,
                 gray: bool = False, password: str | None = None):
    """Yield (index, PIL.Image) for the requested pages."""
    import pypdfium2 as pdfium

    with _pdfium_lock:
        doc = pdfium.PdfDocument(str(path), password=password)
        try:
            doc.init_forms()  # draw form fields too
        except Exception:
            pass
        idx = pages if pages is not None else range(len(doc))
        for i in idx:
            page = doc[i]
            scale = (width / page.get_width()) if width else dpi / 72
            if page.get_rotation() in (90, 270) and width:
                scale = width / page.get_height()
            bmp = page.render(scale=scale, grayscale=gray, may_draw_forms=True)
            img = bmp.to_pil()
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            yield i, img.copy()
            page.close()
        doc.close()


def render_page(path: Path, index: int, **kw) -> Image.Image:
    return next(render_pages(path, [index], **kw))[1]


# --------------------------------------------------------------------------
# Images
# --------------------------------------------------------------------------
def open_image(path: Path) -> Image.Image:
    ext = path.suffix.lower().lstrip(".")
    if ext == "svg":
        png = path.with_suffix(".render.png")
        svg_to_png(path, png, width=2000)
        return Image.open(png)
    try:
        img = Image.open(path)
        img.load()
    except Exception:
        if not MAGICK:
            raise ToolError(f"Can't open {path.name}. The image format isn't supported here.")
        png = path.with_suffix(".conv.png")
        run([MAGICK, f"{path}[0]", str(png)])
        img = Image.open(png)
    return ImageOps.exif_transpose(img)


def flatten_alpha(img: Image.Image, bg=(255, 255, 255)) -> Image.Image:
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        img = img.convert("RGBA")
        base = Image.new("RGB", img.size, bg)
        base.paste(img, mask=img.split()[-1])
        return base
    if img.mode not in ("RGB", "L"):
        return img.convert("RGB")
    return img


def svg_to_png(src: Path, out: Path, width: int | None = None):
    if RSVG:
        cmd = [RSVG, "-o", str(out)]
        if width:
            cmd += ["-w", str(width), "--keep-aspect-ratio"]
        run(cmd + [str(src)])
    elif MAGICK:
        run([MAGICK, "-density", "200", "-background", "none", str(src), str(out)])
    else:
        _chrome_screenshot(src, out)


def _chrome_screenshot(src: Path, out: Path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = _launch(p)
        pg = b.new_page()
        pg.goto(src.resolve().as_uri())
        pg.locator("svg").first.screenshot(path=str(out), omit_background=True)
        b.close()


def save_image(img: Image.Image, out: Path, fmt: str, quality: int = 90):
    fmt = fmt.lower()
    if fmt in ("jpg", "jpeg"):
        flatten_alpha(img).save(out, "JPEG", quality=quality, optimize=True, progressive=True)
    elif fmt == "png":
        img.save(out, "PNG", optimize=True)
    elif fmt == "webp":
        img.save(out, "WEBP", quality=quality, method=5)
    elif fmt in ("tif", "tiff"):
        img.save(out, "TIFF", compression="tiff_deflate")
    else:
        img.save(out)


def images_to_pdf(paths: list[Path], out: Path, page_size: str = "fit", orientation: str = "auto",
                  margin_mm: float = 0, quality: int = 92):
    """Combine images into a PDF. JPEGs are embedded without re-compression."""
    import img2pdf

    work = Path(tempfile.mkdtemp(dir=out.parent))
    prepared = []
    for n, p in enumerate(paths):
        ext = p.suffix.lower().lstrip(".")
        img = open_image(p)
        exif_rot = False
        try:
            exif_rot = Image.open(p).getexif().get(0x0112, 1) not in (1, None)
        except Exception:
            pass
        if ext in ("jpg", "jpeg") and img.mode in ("RGB", "L", "CMYK") and not exif_rot:
            prepared.append(str(p))
            continue
        img = flatten_alpha(img)
        if ext in ("jpg", "jpeg", "webp", "heic", "heif", "avif"):
            q = work / f"{n}.jpg"
            img.save(q, "JPEG", quality=quality)
        else:
            q = work / f"{n}.png"
            img.save(q, "PNG")
        prepared.append(str(q))

    sizes = {"a4": img2pdf.mm_to_pt(210), "letter": img2pdf.in_to_pt(8.5)}
    border = (img2pdf.mm_to_pt(margin_mm),) * 2 if margin_mm else None
    if page_size == "fit":
        layout = img2pdf.get_layout_fun(None, None, border) if border else None
    else:
        if page_size == "a4":
            w, h = img2pdf.mm_to_pt(210), img2pdf.mm_to_pt(297)
        elif page_size == "letter":
            w, h = img2pdf.in_to_pt(8.5), img2pdf.in_to_pt(11)
        elif page_size == "a5":
            w, h = img2pdf.mm_to_pt(148), img2pdf.mm_to_pt(210)
        else:
            w, h = sizes["a4"], img2pdf.mm_to_pt(297)
        if orientation == "landscape":
            w, h = h, w
        layout = img2pdf.get_layout_fun((w, h), None, border, img2pdf.FitMode.into,
                                        auto_orient=(orientation == "auto"))
    with open(out, "wb") as f:
        f.write(img2pdf.convert(prepared, layout_fun=layout) if layout else img2pdf.convert(prepared))
    shutil.rmtree(work, ignore_errors=True)


# --------------------------------------------------------------------------
# LibreOffice
# --------------------------------------------------------------------------
_lo_lock = threading.Semaphore(int(os.environ.get("LIBREOFFICE_JOBS", "2")))


def soffice(src: Path, fmt: str, outdir: Path, infilter: str | None = None, timeout: int = 300) -> Path:
    need(SOFFICE, "LibreOffice")
    outdir.mkdir(parents=True, exist_ok=True)
    profile = tempfile.mkdtemp(prefix="lo_profile_")
    cmd = [SOFFICE, f"-env:UserInstallation=file://{profile}", "--headless", "--norestore",
           "--nologo", "--nolockcheck", "--nodefault"]
    if infilter:
        cmd.append(f"--infilter={infilter}")
    cmd += ["--convert-to", fmt, "--outdir", str(outdir), str(src)]
    with _lo_lock:
        try:
            run(cmd, timeout=timeout)
        finally:
            shutil.rmtree(profile, ignore_errors=True)
    ext = fmt.split(":")[0]
    out = outdir / f"{src.stem}.{ext}"
    if not out.exists():
        raise ToolError(f"LibreOffice couldn't convert {src.name}. The file may be damaged or password-protected.")
    return out


# --------------------------------------------------------------------------
# HTML -> PDF (Chrome via Playwright, with fallbacks)
# --------------------------------------------------------------------------
def _launch(p):
    args = ["--no-sandbox", "--disable-dev-shm-usage", "--font-render-hinting=none"]
    if CHROME:
        return p.chromium.launch(executable_path=CHROME, args=args)
    return p.chromium.launch(args=args)


def is_public_url(url: str) -> bool:
    if os.environ.get("ALLOW_PRIVATE_URLS") == "1":
        return True
    try:
        host = urlparse(url).hostname
        if not host:
            return False
        for info in socket.getaddrinfo(host, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        return True
    except Exception:
        return False


def html_to_pdf(out: Path, html: str | None = None, url: str | None = None, file: Path | None = None,
                page_size: str = "A4", landscape: bool = False, margin: str = "15mm",
                background: bool = True, wait_ms: int = 0, guard_urls: bool = False):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sync_playwright = None

    if sync_playwright:
        with sync_playwright() as p:
            browser = _launch(p)
            page = browser.new_page()
            if guard_urls:
                def _route(route):
                    u = route.request.url
                    if u.startswith(("data:", "blob:")) or is_public_url(u):
                        return route.continue_()
                    return route.abort()
                page.route("**/*", _route)
            if html is not None:
                tmp = out.with_suffix(".src.html")
                tmp.write_text(html, encoding="utf-8")
                page.goto(tmp.resolve().as_uri(), wait_until="networkidle")
            elif file is not None:
                page.goto(file.resolve().as_uri(), wait_until="networkidle")
            else:
                page.goto(url, wait_until="networkidle", timeout=60000)
            if wait_ms:
                page.wait_for_timeout(wait_ms)
            kw = dict(path=str(out), landscape=landscape, print_background=background,
                      margin={k: margin for k in ("top", "bottom", "left", "right")},
                      prefer_css_page_size=True)
            if page_size and page_size.lower() != "auto":
                kw["format"] = page_size
            page.pdf(**kw)
            browser.close()
        return out

    # Fallbacks without Playwright
    src = file
    if html is not None:
        src = out.with_suffix(".src.html")
        src.write_text(html, encoding="utf-8")
    if CHROME:
        target = url or src.resolve().as_uri()
        run([CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
             f"--print-to-pdf={out}", target], timeout=120)
        return out
    if src is not None:
        res = soffice(src, "pdf", out.parent)
        res.replace(out)
        return out
    raise ToolError("Converting web pages needs Chrome or Chromium on the server.")


# --------------------------------------------------------------------------
# Fonts
# --------------------------------------------------------------------------
_font_cache: dict[str, str | None] = {}


def find_font(spec: str) -> str | None:
    """fc-match wrapper, e.g. find_font(':lang=hi') or find_font('DejaVu Sans:bold')."""
    if spec in _font_cache:
        return _font_cache[spec]
    path = None
    if which("fc-match"):
        try:
            path = run(["fc-match", "-f", "%{file}", spec], timeout=10).strip() or None
        except Exception:
            path = None
    if path and not path.lower().endswith((".ttf", ".otf", ".ttc")):
        path = None
    _font_cache[spec] = path
    return path


def needs_complex_shaping(text: str) -> bool:
    return bool(re.search(r"[֐-ࣿऀ-෿฀-໿က-႟　-鿿가-힯]", text))


def font_for_text(text: str, bold: bool = False) -> str | None:
    if re.search(r"[ऀ-ॿ]", text):
        return find_font(":lang=hi" + (":bold" if bold else ""))
    if re.search(r"[ঀ-৿]", text):
        return find_font(":lang=bn")
    if re.search(r"[઀-૿]", text):
        return find_font(":lang=gu")
    if re.search(r"[਀-੿]", text):
        return find_font(":lang=pa")
    if re.search(r"[஀-௿]", text):
        return find_font(":lang=ta")
    if re.search(r"[ఀ-౿]", text):
        return find_font(":lang=te")
    if re.search(r"[؀-ۿ]", text):
        return find_font(":lang=ar")
    if re.search(r"[　-鿿]", text):
        return find_font(":lang=zh-cn")
    return find_font("DejaVu Sans" + (":bold" if bold else ""))


# --------------------------------------------------------------------------
# Misc
# --------------------------------------------------------------------------
def zip_files(paths: list[Path], out: Path, names: list[str] | None = None) -> Path:
    used = set()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for i, p in enumerate(paths):
            name = names[i] if names else p.name
            base, ext = os.path.splitext(name)
            k = 2
            while name in used:
                name = f"{base} ({k}){ext}"
                k += 1
            used.add(name)
            z.write(p, name)
    return out


def hex_to_rgb(color: str | None, default=(0, 0, 0)) -> tuple[float, float, float]:
    if not color:
        return default
    c = color.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        return tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore
    except ValueError:
        return default


def safe_name(name: str, ext: str | None = None) -> str:
    stem = re.sub(r"[^\w\-. ()ऀ-ॿ]+", "_", Path(name).stem).strip() or "file"
    return f"{stem[:80]}.{ext}" if ext else f"{stem[:80]}{Path(name).suffix}"


def data_url_bytes(data_url: str) -> bytes:
    import base64

    if "," not in data_url:
        raise ToolError("Invalid image data.")
    return base64.b64decode(data_url.split(",", 1)[1])


def image_from_data_url(data_url: str) -> Image.Image:
    return Image.open(io.BytesIO(data_url_bytes(data_url)))
